"""Validated, versioned input pairs for concept-visibility review."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

import pyarrow as pa

from curation.fit.pairs import concept_key_of
from curation.ground_truth.keywords import Compare

from .errors import SilverError

PAIR_VERSION = "concept_review_pairs.v1"  # protocol-bound: the table contract
PAIR_SCHEMA = pa.schema(
    [
        pa.field("version", pa.string(), nullable=False),
        pa.field("content_id", pa.string(), nullable=False),
        pa.field("source_id", pa.string(), nullable=False),
        pa.field("relative_path", pa.string(), nullable=False),
        pa.field("concept_key", pa.string(), nullable=False),
        pa.field("keywords", pa.list_(pa.string()), nullable=False),
        pa.field("split", pa.string(), nullable=False),
        pa.field("role", pa.string(), nullable=False),
    ]
)
ROLES = frozenset({"candidate", "control_positive", "control_negative"})


def resolve_concept(answers: Sequence[Sequence[str]]) -> tuple[bool | None, str | None]:
    """Resolve each positional keyword from independent judge values (decision 205)."""
    if not answers or any(len(values) < 2 for values in answers):
        return None, "not_judged"
    if any(value not in {"visible", "not_visible", "unsure"} for values in answers for value in values):
        raise SilverError("concept verdict: invalid judge value")
    if any("unsure" in values for values in answers):
        return None, "unsure"
    if any(len(set(values)) != 1 for values in answers):
        return None, "judges_disagree"
    values = {values[0] for values in answers}
    if len(values) != 1:
        return None, "mixed"
    return next(iter(values)) == "visible", None


def pair_table(rows: Sequence[Mapping[str, Any]]) -> pa.Table:
    """Build a table with the explicit schema; validation is still required before use."""
    return pa.Table.from_pylist([dict(row) for row in rows], schema=PAIR_SCHEMA)


def questions_and_membership(rows: Sequence[Mapping[str, Any]], seed: int) -> list[dict[str, Any]]:
    """Group pair questions by image, retaining each keyword's position in each pair."""
    if type(seed) is not int or seed < 0:
        raise SilverError("ground_truth.seed: expected a nonnegative integer")
    grouped: dict[str, dict[str, Any]] = {}

    def pair_rank(row: Mapping[str, Any]) -> tuple[str, str, str]:
        payload = json.dumps([seed, row["content_id"], row["concept_key"]], ensure_ascii=False).encode(
            "utf-8"
        )
        return hashlib.sha256(payload).hexdigest(), row["content_id"], row["concept_key"]

    for row in sorted(rows, key=pair_rank):
        content = row["content_id"]
        identity = (row["source_id"], row["relative_path"], row["split"])
        entry = grouped.setdefault(content, {"identity": identity, "keywords": [], "members": []})
        if entry["identity"] != identity:
            raise SilverError(f"concept pairs: ambiguous image identity for {content!r}")
        positions = []
        for word in row["keywords"]:
            if word not in entry["keywords"]:
                entry["keywords"].append(word)
            positions.append(entry["keywords"].index(word))
        entry["members"].append(
            {"concept_key": row["concept_key"], "role": row["role"], "positions": positions}
        )

    def rank(content: str) -> tuple[str, str]:
        payload = json.dumps([seed, content], ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(payload).hexdigest(), content

    return [{"content_id": content, **grouped[content]} for content in sorted(grouped, key=rank)]


def validate_pairs(
    table: pa.Table,
    active: Mapping[tuple[str, str], Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Refuse any table row that does not match a pair from the active build.

    The caller constructs `active` from decoded files, gold truth and scenario concepts;
    its values contain source_id, relative_path, keywords, split and gold_label.
    """
    if not table.schema.equals(PAIR_SCHEMA, check_metadata=False):
        raise SilverError("concept pairs: wrong table schema")
    rows: list[dict[str, Any]] = table.to_pylist()
    if not rows:
        raise SilverError("concept pairs: empty table")
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if any(row[name] is None for name in PAIR_SCHEMA.names):
            raise SilverError("concept pairs: null field")
        if row["version"] != PAIR_VERSION or row["role"] not in ROLES:
            raise SilverError("concept pairs: invalid version or role")
        if any(
            not isinstance(row[n], str) or not row[n]
            for n in ("content_id", "source_id", "relative_path", "concept_key", "split")
        ):
            raise SilverError("concept pairs: empty identity")
        words = row["keywords"]
        if not words or any(not isinstance(w, str) or not w for w in words):
            raise SilverError("concept pairs: invalid keywords")
        try:
            decoded = json.loads(row["concept_key"])
            occurrence = decoded["occurrence"]
            if type(occurrence) is not int or occurrence < 0:
                raise ValueError("invalid occurrence")
            if row["concept_key"] != concept_key_of(words, None, occurrence):
                raise ValueError("inconsistent concept key")
        except (ValueError, TypeError, KeyError) as exc:
            raise SilverError("concept pairs: invalid concept key") from exc
        key = (row["content_id"], row["concept_key"])
        if key in seen:
            raise SilverError(f"concept pairs: duplicate pair {key!r}")
        seen.add(key)
        expected = active.get(key)
        if expected is None:
            raise SilverError(f"concept pairs: unknown pair {key!r}")
        if any(row[name] != expected[name] for name in ("source_id", "relative_path", "keywords", "split")):
            raise SilverError(f"concept pairs: identity or keywords conflict for {key!r}")
        if row["role"] == "candidate" and expected["gold_label"] is not False:
            raise SilverError(f"concept pairs: candidate is not a construction negative {key!r}")
    return rows


def _compare_from_config(config: Any) -> Compare | None:
    from curation.ground_truth.user_verdicts import compare_of
    from curation.profile import thaw

    values = getattr(config, "values", None)
    if not isinstance(values, Mapping):
        return None
    thawed = thaw(values)
    inp = thawed.get("input")
    folder_mode = inp.get("folder_mode") if isinstance(inp, Mapping) else None
    if isinstance(folder_mode, Mapping) and "keyword_compare" in folder_mode:
        return compare_of(thawed)
    return None


def validate_against_build(
    table: pa.Table,
    store: Any,
    config: Any,
    scenario_ids: Sequence[str],
    *,
    compare: Compare | None = None,
) -> list[dict[str, Any]]:
    """Validate pair identities against committed scenario, decode and concept tables."""
    from curation.fit.cal_inputs import _s3_tables, _scenarios
    from curation.fit.inputs import _read_files, one_build
    from curation.fit.pairs import label_concept, truth_of

    scenarios = _scenarios(store, scenario_ids)
    one_build({sid: scenario.scenario for sid, scenario in scenarios.items()})
    if not table.schema.equals(PAIR_SCHEMA, check_metadata=False):
        raise SilverError("concept pairs: wrong table schema")
    sources = {r["source_id"] for r in table.to_pylist()}
    if not sources <= set(scenarios):
        raise SilverError("concept pairs: source is not a named scenario")
    effective_compare = compare if compare is not None else _compare_from_config(config)
    active: dict[tuple[str, str], dict[str, Any]] = {}
    for sid in sources:
        files = _read_files(store, sid)
        truth, _ = truth_of(
            sid,
            scenarios[sid].labels,
            files,
            compare=effective_compare,
        )
        concepts, _, _, _, _ = _s3_tables(store, config, sid)
        occurrences: dict[tuple[str, ...], int] = {}
        keys: dict[str, list[str]] = {}
        for concept in sorted(concepts, key=lambda c: int(c["concept_ordinal"])):
            words = tuple(concept["keywords"])
            occurrence = occurrences.get(words, 0)
            occurrences[words] = occurrence + 1
            keys[concept_key_of(words, None, occurrence)] = list(words)
        files_by_path = {(f["source_id"], f["relative_path"]): f for f in files}
        for row in table.to_pylist():
            if row["source_id"] != sid:
                continue
            file = files_by_path.get((sid, row["relative_path"]))
            item = truth.get(row["content_id"])
            concept_words = keys.get(row["concept_key"])
            if (
                file is None
                or file["status"] != "ok"
                or file["content_id"] != row["content_id"]
                or item is None
                or concept_words is None
            ):
                raise SilverError("concept pairs: identity is not in the active build")
            active[(row["content_id"], row["concept_key"])] = {
                "source_id": sid,
                "relative_path": row["relative_path"],
                "split": item.split,
                "keywords": concept_words,
                "gold_label": label_concept(concept_words, item),
            }
    return validate_pairs(table, active)
