"""The `agent_reviews` table (contracts/README.md): its schema, the validation of one verdict row and the deterministic
merge that gives the effective verdict of an occurrence. Pure: no storage, no clock, no file order.

Merge rule (PM proposal, note N162): a `user` verdict outranks an `agent` verdict; of two of the same source the later
`reviewed_at` wins (a null `reviewed_at` loses to any date); a remaining tie is broken by a total order over every other
field, never by the order the files were read, so the same set of rows gives the same effective verdict in any order. The stage chooses per (occurrence, content): a verdict
applies only to the content it judged (`bound_key`)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import pyarrow as pa

from curation.agent_family import family_key

from .errors import DecisionInputError
from .tables import OCCURRENCE, STR_LIST

S = pa.string()
# protocol-bound: verdict values and who may sign one (contracts/README.md Enums)
KEEP, REJECT, UNSURE, REFUSED = "keep", "reject", "unsure", "refused"
VERDICTS = (KEEP, REJECT, UNSURE, REFUSED)
AGENT, USER = "agent", "user"
JUDGES = (AGENT, USER)

# the columns the judge writes; the import adds `run_id`, `content_id`, `inputs_digest` and `stage_hash`
JUDGE_SCHEMA = pa.schema(
    [
        pa.field("occurrence_id", OCCURRENCE, nullable=False),
        pa.field("batch_id", S, nullable=False),
        pa.field("verdict", S, nullable=False),
        pa.field("tags", STR_LIST, nullable=False),
        pa.field("source", S, nullable=False),
        pa.field("agent", S),
        pa.field("model", S),
        pa.field("effort", S),
        pa.field("prompt_id", S),
        pa.field("reason", S),
        pa.field("reviewed_at", S),  # ISO 8601 with an offset, or null
    ]
)
REVIEWS_SCHEMA = pa.schema(
    [
        *JUDGE_SCHEMA,
        pa.field("run_id", S, nullable=False),
        # the content the judge saw (the batch row's `content_id`; null when the file had none): a verdict applies only to it
        pa.field("content_id", S),
        pa.field("inputs_digest", S, nullable=False),  # of the batch the verdict answers
        pa.field("stage_hash", S, nullable=False),
    ]
)
JUDGE_COLUMNS = tuple(f.name for f in JUDGE_SCHEMA)


def key_of(row: Mapping[str, Any]) -> tuple[str, str]:
    occ = row["occurrence_id"]
    return (occ["source_id"], occ["relative_path"])


def bound_key(row: Mapping[str, Any]) -> tuple[str, str, str | None]:
    """The occurrence AND the content the verdict judged: the bytes at a path can change between crawls, and a verdict of
    the old pixels says nothing about the new ones."""
    source, path = key_of(row)
    return (source, path, row["content_id"])


def parse_time(text: str | None) -> datetime | None:
    """`reviewed_at` as an aware datetime; None for null. A text that is not an ISO 8601 time with an offset is refused."""
    if text is None:
        return None
    try:
        t = datetime.fromisoformat(text)
    except ValueError as exc:
        raise DecisionInputError(f"reviewed_at {text!r} is not an ISO 8601 time") from exc
    if t.tzinfo is None:
        raise DecisionInputError(f"reviewed_at {text!r} has no UTC offset")
    return t.astimezone(UTC)


def check_row(row: Mapping[str, Any], *, name: str, tags_required: bool = True) -> None:
    """Refuse a verdict row that is malformed on its own (membership in a batch and the run's keywords are checked by the
    import, which knows them). A verdict is final evidence and is never repaired by guessing. `tags_required` is False
    only for an item whose batch row lists no concept (a free-style item): its `keep` carries no tag (contracts)."""
    if row["verdict"] not in VERDICTS:
        raise DecisionInputError(f"{name}: verdict {row['verdict']!r} is not one of {', '.join(VERDICTS)}")
    if row["source"] not in JUDGES:
        raise DecisionInputError(f"{name}: source {row['source']!r} is not one of {', '.join(JUDGES)}")
    tags = list(row["tags"])
    if row["verdict"] == KEEP and not tags and tags_required:
        raise DecisionInputError(f"{name}: a `keep` verdict names at least one tag")
    if row["verdict"] != KEEP and tags:
        raise DecisionInputError(f"{name}: only a `keep` verdict carries tags")
    if any(not t.strip() for t in tags):
        raise DecisionInputError(f"{name}: a tag is empty")
    try:
        parse_time(row["reviewed_at"])
    except DecisionInputError as exc:
        raise DecisionInputError(f"{name}: {exc}") from exc


def _rank(row: Mapping[str, Any]) -> tuple[Any, ...]:
    t = parse_time(row["reviewed_at"])
    return (
        row["source"] == USER,
        t is not None,
        t.timestamp() if t is not None else 0.0,
        # a total order over the rest, so a tie never depends on the order of the files
        row["run_id"],
        row["batch_id"],
        row["content_id"] or "",
        row["verdict"],
        tuple(row["tags"]),
        row["agent"] or "",
        row["model"] or "",
        row["effort"] or "",
        row["prompt_id"] or "",
        row["reason"] or "",
    )


def effective(
    rows: Iterable[Mapping[str, Any]], key: Callable[[Mapping[str, Any]], Any] = key_of
) -> dict[Any, Mapping[str, Any]]:
    """`key(row)` -> its effective verdict row (see the module note); `key_of` by default, `bound_key` to keep the verdicts
    of different contents apart. Order independent."""
    best: dict[Any, Mapping[str, Any]] = {}
    for row in rows:
        k = key(row)
        if k not in best or _rank(row) > _rank(best[k]):
            best[k] = row
    return best


def judge_of(row: Mapping[str, Any]) -> str:
    """Who is behind a verdict row, for the two-judge rule (decision 375): `user`, or `agent:<family>`. The family is the
    row's existing `agent` column (the provider's `review.agents.providers.<name>.agent`, which the profile keeps unique
    per provider), compared stripped and case-folded; the `model`, `effort` and `prompt_id` columns say which version of
    that family judged, so two runs of one family, whatever the model, are one judge. No name list: nothing here knows
    which strings are families."""
    if row["source"] == USER:
        return USER
    return f"{AGENT}:{family_key(row['agent'])}"


def panel(
    rows: Iterable[Mapping[str, Any]], key: Callable[[Mapping[str, Any]], Any] = bound_key
) -> dict[Any, list[Mapping[str, Any]]]:
    """`key(row)` -> the effective verdict of each judge on it (`judge_of`), best first (the order of `_rank`: the user, then
    the later `reviewed_at`). A judge's later run replaces its earlier one, so the panel never counts one judge twice.
    Order independent: the same rows give the same panels in any order."""
    best: dict[tuple[Any, str], Mapping[str, Any]] = {}
    for row in rows:
        k = (key(row), judge_of(row))
        if k not in best or _rank(row) > _rank(best[k]):
            best[k] = row
    out: dict[Any, list[Mapping[str, Any]]] = {}
    for (item, _), row in best.items():
        out.setdefault(item, []).append(row)
    for judges in out.values():
        judges.sort(key=_rank, reverse=True)
    return out


def stored_key(row: Mapping[str, Any]) -> tuple[str, str, str, str, str]:
    """One slot per submission path for each occurrence of a batch (decision 398)."""
    return (row["run_id"], row["batch_id"], *key_of(row), row["source"])


def merged(existing: Sequence[Mapping[str, Any]], fresh: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Accumulate one row per stored key, with the higher-ranked row winning ties on the key.
    Sorting keeps imports deterministic and idempotent."""
    keyed: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}
    for row in [*existing, *fresh]:
        k = stored_key(row)
        if k not in keyed or _rank(row) > _rank(keyed[k]):
            keyed[k] = dict(row)
    return [keyed[k] for k in sorted(keyed)]
