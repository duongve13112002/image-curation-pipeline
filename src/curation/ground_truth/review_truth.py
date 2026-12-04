"""User-confirmed review verdicts as an evaluation-only label table (T-025, decisions 399, 401, 402; R-007, R-031, R-034).

Agents judge the review and removal-audit batches; the user judges them through the user path (`review.user_path.folder`,
decision 398). The table `review_truth.v1` holds one row per (`review_kind`, bound key `(source_id, relative_path,
content_id)`) whose panel has a user `keep` or `reject` and at least `review.truth.min_agent_judges` named agent families
(decision 401). The label is the user's verdict (the user is the gold annotator, decision 387); `agreement` says whether the
agents gave the same outcome, so disagreements stay as rows.

Evidence binding (fix round 1, S31): nothing stored is taken on trust.
- F1: the effective user row must equal its user-path receipt (`review/receipts.py`, written only by the user-folder branch
  of the import); a legacy row (stored before T-USERSRC, when an agent path could declare `source: user`) makes no row and
  is counted, with how to re-import it.
- F2: only a named family (`family_key` non-empty) counts toward the floor or enters `agent_families`; an unnamed vote is
  counted (`n_unnamed`) and keeps the row out of `evaluation_rows`, because it could be any family.
- F3: `audit_reviews` (T-024) is read too: `review_kind` `audit`, population `removal_audit`. There the question is "is the
  removal correct?": a user `keep` (the removal is wrong) is label `keep`, a user `reject` (it is right) is label `reject`;
  audit items carry no concept judgement, so `agreement` compares the verdict only.
- F4: the bound content must be the occurrence's current content in the S0 `files` read through the decode index (the
  snapshot S8 binds); a stale or vanished occurrence makes no row and is counted; `evaluation_rows` checks it again.
- F5: emitted times are canonical UTC; every other emitted field is part of the merge rank, so equal-ranked rows give equal
  output in any order.

Kept apart from the gold answer key: tier `user_reviewed`, never `gold`; its own stage under `data_root`, never
`user_verdicts.v1` and never `dataset/`; evaluation only (decision 402): the items were chosen because the pipeline was in
doubt (review band) or because they were removed (audit sample), so they are not a sample of all images. No fit module reads
this table."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

from curation.agent_family import barred as family_barred
from curation.agent_family import family_key
from curation.decision.inputs import ALL, REVIEWS_FILE, REVIEWS_STAGE, digest_parts
from curation.decision.tables import STR_LIST
from curation.decision.verdicts import AGENT, KEEP, REJECT, USER, bound_key, judge_of, panel, parse_time
from curation.review.audit import AUDIT_FILE, AUDIT_STAGE
from curation.review.receipts import AUDIT, KINDS, REVIEW, by_slot, read_receipts, vouched
from curation.storage import Storage, shard_id_for

from .build import listed_key, read_rows
from .errors import GroundTruthError

STAGE = "review_truth"  # protocol-bound: the stage name in storage keys and state files
FILE = "review_truth.parquet"  # protocol-bound: file names inside the shard
RECORD = "review_truth_run.json"
REPORT = "review_truth_report.md"
# protocol-bound: a changed layout is a new version and recomputes the shard
FORMAT_VERSION = "review_truth.v1"
TIER = "user_reviewed"  # protocol-bound: never `gold` (decision 402), never `silver`
ANNOTATOR = "user"  # protocol-bound: the label is the user's verdict
# protocol-bound: the selection each kind of row comes from
POPULATIONS = {REVIEW: "review_band", AUDIT: "removal_audit"}
AGREE, DISAGREE, MIXED = "agree", "disagree", "mixed"  # protocol-bound: `agreement`
AGREEMENTS = (AGREE, DISAGREE, MIXED)
LABELS = (KEEP, REJECT)
SHARD = shard_id_for(STAGE, ALL)
REIMPORT_HINT = "move each legacy user verdict file to review/<run id>/<review.user_path.folder>/ and run review-import again"

_S = pa.string()
SCHEMA = pa.schema(
    [
        pa.field("version", _S, nullable=False),
        pa.field("review_kind", _S, nullable=False),  # review | audit
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("content_id", _S),  # the content the judges saw (null when the batch row had none)
        pa.field("label", _S, nullable=False),  # the user's verdict: keep | reject
        pa.field("tags", STR_LIST, nullable=False),  # the user's tags (sorted), empty for reject and audit
        pa.field("tier", _S, nullable=False),
        pa.field("annotator", _S, nullable=False),
        pa.field("agreement", _S, nullable=False),
        pa.field("agent_families", STR_LIST, nullable=False),  # named `family_key`s, sorted, at least one
        pa.field("n_agents", pa.int32(), nullable=False),  # named agent families
        pa.field("n_agree", pa.int32(), nullable=False),
        pa.field("n_unnamed", pa.int32(), nullable=False),  # agent votes with a blank family (never counted)
        # JSON list, one object per agent vote (named ones sorted by family, then unnamed ones)
        pa.field("agent_verdicts", _S, nullable=False),
        pa.field("run_id", _S, nullable=False),  # of the user's verdict
        pa.field("batch_id", _S, nullable=False),
        pa.field("user_reviewed_at", _S),  # canonical UTC
        pa.field("population", _S, nullable=False),
    ]
)


class ReviewTruthError(GroundTruthError):
    """A profile, input or committed table the review-truth stage cannot use."""


@dataclass(frozen=True, slots=True)
class ReviewTruthSettings:
    """`review.truth` of the profile (validated by the profile schema and again here: never defaulted)."""

    min_agent_judges: int

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> ReviewTruthSettings:
        review = values.get("review") if isinstance(values, Mapping) else None
        block = review.get("truth") if isinstance(review, Mapping) else None
        if not isinstance(block, Mapping) or "min_agent_judges" not in block:
            raise ReviewTruthError("review.truth.min_agent_judges is missing: the profile must set it")
        n = block["min_agent_judges"]
        if isinstance(n, bool) or not isinstance(n, int) or n < 1:
            raise ReviewTruthError(f"review.truth.min_agent_judges must be an integer >= 1, got {n!r}")
        return cls(min_agent_judges=n)

    @property
    def stage_hash(self) -> str:
        return digest_parts("review_truth.stage.v1", FORMAT_VERSION, str(self.min_agent_judges))


Current = Mapping[tuple[str, str], str | None]  # (source_id, relative_path) -> current content id


@dataclass(frozen=True, slots=True)
class TruthInputs:
    reviews: Sequence[Mapping[str, Any]]  # `agent_reviews` rows
    audits: Sequence[Mapping[str, Any]]  # `audit_reviews` rows
    receipts: Sequence[Mapping[str, Any]]  # `user_path_receipts` rows
    current: Current  # the S0 snapshot of every occurrence the verdicts name


@dataclass(slots=True)
class Skips:
    """Candidates (a user keep/reject and an agent vote) that made no row, and the unnamed votes seen."""

    unverified_user: int = 0  # F1: no matching user-path receipt
    stale_content: int = 0  # F4: the content is no longer the occurrence's
    below_floor: int = 0  # fewer named families than `min_agent_judges`
    unnamed_votes: int = 0  # F2: agent votes with a blank family on candidates

    def as_dict(self) -> dict[str, int]:
        return {
            "unverified_user": self.unverified_user,
            "stale_content": self.stale_content,
            "below_floor": self.below_floor,
            "unnamed_votes": self.unnamed_votes,
        }


def canonical_time(text: str | None) -> str | None:
    """F5: one spelling per instant (UTC, microseconds)."""
    t = parse_time(text)
    return None if t is None else t.isoformat(timespec="microseconds")


def same_outcome(user: Mapping[str, Any], agent: Mapping[str, Any], kind: str) -> bool:
    """The agent gave the user's verdict; for a review `keep` also the same tag set (stored spellings); an audit compares
    the verdict only (its question has no concept)."""
    if agent["verdict"] != user["verdict"]:
        return False
    return kind == AUDIT or user["verdict"] != KEEP or set(agent["tags"]) == set(user["tags"])


def _agreement(n_agree: int, n_agents: int) -> str:
    if n_agree == n_agents:
        return AGREE
    return DISAGREE if n_agree == 0 else MIXED


def _vote(a: Mapping[str, Any], user: Mapping[str, Any], kind: str) -> dict[str, Any]:
    # R1-3: `_rank` (decision/verdicts.py) ties null and "" on optional provenance, so `panel` may keep either spelling;
    # one emitted spelling (null) keeps the rows a function of the verdicts, not of their order
    return {
        "family": family_key(a["agent"]),
        "agent": a["agent"] or None,
        "model": a["model"] or None,
        "effort": a["effort"] or None,
        "prompt_id": a["prompt_id"] or None,
        "verdict": a["verdict"],
        "tags": sorted(a["tags"]),
        "run_id": a["run_id"],
        "batch_id": a["batch_id"],
        "reviewed_at": canonical_time(a["reviewed_at"]),
        "agrees": same_outcome(user, a, kind),
    }


def _kind_rows(
    rows: Iterable[Mapping[str, Any]],
    kind: str,
    inputs: TruthInputs,
    slots: Mapping[tuple[Any, ...], Mapping[str, Any]],
    settings: ReviewTruthSettings,
    skips: Skips,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for key, judges in panel(rows, key=bound_key).items():
        users = [r for r in judges if r["source"] == USER]
        agents = [r for r in judges if r["source"] == AGENT]
        if not users or users[0]["verdict"] not in LABELS or not agents:
            continue
        user = users[0]
        named = sorted((a for a in agents if family_key(a["agent"])), key=judge_of)
        unnamed = sorted(
            (a for a in agents if not family_key(a["agent"])), key=lambda a: json.dumps(_vote(a, user, kind))
        )
        skips.unnamed_votes += len(unnamed)
        source_id, relative_path, content_id = key
        occurrence = (source_id, relative_path)
        current_id = inputs.current.get(occurrence)
        if (
            not isinstance(content_id, str)
            or not content_id
            or not isinstance(current_id, str)
            or current_id != content_id
        ):
            skips.stale_content += 1
            continue
        if not vouched(user, slots, kind):
            skips.unverified_user += 1
            continue
        if len(named) < settings.min_agent_judges:
            skips.below_floor += 1
            continue
        votes = [_vote(a, user, kind) for a in named]
        n_agree = sum(1 for v in votes if v["agrees"])
        out.append(
            {
                "version": FORMAT_VERSION,
                "review_kind": kind,
                "source_id": source_id,
                "relative_path": relative_path,
                "content_id": content_id,
                "label": user["verdict"],
                "tags": [] if kind == AUDIT else sorted(user["tags"]),
                "tier": TIER,
                "annotator": ANNOTATOR,
                "agreement": _agreement(n_agree, len(votes)),
                "agent_families": [v["family"] for v in votes],
                "n_agents": len(votes),
                "n_agree": n_agree,
                "n_unnamed": len(unnamed),
                "agent_verdicts": json.dumps(
                    [*votes, *(_vote(a, user, kind) for a in unnamed)], sort_keys=True, ensure_ascii=False
                ),
                "run_id": user["run_id"],
                "batch_id": user["batch_id"],
                "user_reviewed_at": canonical_time(user["reviewed_at"]),
                "population": POPULATIONS[kind],
            }
        )
    return out


def build_rows(inputs: TruthInputs, settings: ReviewTruthSettings) -> tuple[list[dict[str, Any]], Skips]:
    """The table rows (any input order gives the same list) and what was left out. `panel` keeps one effective verdict per
    judge on each bound key; a review and an audit judgement of the same key are two rows (two questions)."""
    skips = Skips()
    slots = by_slot(inputs.receipts)
    out = [
        *_kind_rows(inputs.reviews, REVIEW, inputs, slots, settings, skips),
        *_kind_rows(inputs.audits, AUDIT, inputs, slots, settings, skips),
    ]
    out.sort(key=lambda r: (r["review_kind"], r["source_id"], r["relative_path"], r["content_id"] or ""))
    return out, skips


def canonical_digest(rows: Iterable[Mapping[str, Any]]) -> str:
    """The digest of the rows themselves (sorted, no clock), so equal rows give an equal digest whatever the Parquet bytes."""
    ordered = sorted(
        ([r[name] for name in SCHEMA.names] for r in rows), key=lambda x: json.dumps(x, ensure_ascii=False)
    )
    payload = json.dumps([FORMAT_VERSION, ordered], ensure_ascii=False, sort_keys=True).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def check_rows(rows: Sequence[Mapping[str, Any]], where: str) -> None:
    """Refuse a malformed table: other columns, another version, tier or vocabulary, an empty or blank family, or a
    repeated (kind, bound key)."""
    seen: set[tuple[str, str, str, str | None]] = set()
    for i, r in enumerate(rows):
        if set(r) != set(SCHEMA.names):
            raise ReviewTruthError(f"{where}: row {i} has columns {sorted(r)}, not {sorted(SCHEMA.names)}")
        kind = r["review_kind"]
        identity = (r["version"], r["tier"], r["annotator"])
        if (
            kind not in KINDS
            or identity != (FORMAT_VERSION, TIER, ANNOTATOR)
            or r["population"] != POPULATIONS[kind]
        ):
            raise ReviewTruthError(f"{where}: row {i} is not a {FORMAT_VERSION} {TIER} row")
        if r["label"] not in LABELS or r["agreement"] not in AGREEMENTS:
            raise ReviewTruthError(f"{where}: row {i}: label {r['label']!r} / agreement {r['agreement']!r}")
        if not r["agent_families"] or any(not family_key(f) for f in r["agent_families"]):
            raise ReviewTruthError(f"{where}: row {i} names no agent family or a blank one")
        if not isinstance(r["content_id"], str) or not r["content_id"]:
            raise ReviewTruthError(f"{where}: row {i} has absent or empty content_id")
        key = (kind, r["source_id"], r["relative_path"], r["content_id"])
        if key in seen:
            raise ReviewTruthError(f"{where}: {key} appears twice")
        seen.add(key)


@dataclass(slots=True)
class Counts:
    items: int = 0
    by_kind: dict[str, int] = field(default_factory=dict)
    by_agreement: dict[str, int] = field(default_factory=dict)
    by_label: dict[str, int] = field(default_factory=dict)
    by_family: dict[str, dict[str, int]] = field(default_factory=dict)  # family -> {judged, agree, disagree}
    skipped: dict[str, int] = field(default_factory=dict)


def count(rows: Sequence[Mapping[str, Any]], skips: Skips) -> Counts:
    kinds = Counter(r["review_kind"] for r in rows)
    agreement = Counter(r["agreement"] for r in rows)
    labels = Counter(r["label"] for r in rows)
    family: dict[str, Counter[str]] = {}
    for r in rows:
        for vote in json.loads(r["agent_verdicts"]):
            if not vote["family"]:
                continue
            c = family.setdefault(vote["family"], Counter())
            c["judged"] += 1
            c["agree" if vote["agrees"] else "disagree"] += 1
    return Counts(
        len(rows),
        {k: kinds[k] for k in KINDS},
        {a: agreement[a] for a in AGREEMENTS},
        {lab: labels[lab] for lab in LABELS},
        {f: {k: family[f][k] for k in ("judged", "agree", "disagree")} for f in sorted(family)},
        skips.as_dict(),
    )


def report_markdown(counts: Counts, digest: str, settings: ReviewTruthSettings) -> str:
    """The count report. States the selection bias and the evaluation-only use on every write."""
    s = counts.skipped
    lines = [
        f"# Review truth ({FORMAT_VERSION})",
        "",
        f"Populations: `{POPULATIONS[REVIEW]}` (items routed to review because the pipeline's own signals were in doubt)",
        f"and `{POPULATIONS[AUDIT]}` (a seeded sample of removed images, asked whether the removal is correct). Neither is",
        "a sample of all images. Evaluation only (decision 402): no threshold fit reads this table. When a verifier is",
        "scored, rows any of whose agent families is the verifier's family, or with an unnamed agent vote, are dropped",
        "(R-007). A `disagree` vote includes an agent `unsure` or `refused`; `agent_verdicts` keeps each actual verdict.",
        "",
        f"Rows digest `{digest}`; `review.truth.min_agent_judges` = {settings.min_agent_judges}.",
        "",
        "| items | review | audit | agree | disagree | mixed | label keep | label reject |",
        "|---|---|---|---|---|---|---|---|",
        f"| {counts.items} | {counts.by_kind[REVIEW]} | {counts.by_kind[AUDIT]} | {counts.by_agreement[AGREE]} | "
        f"{counts.by_agreement[DISAGREE]} | {counts.by_agreement[MIXED]} | {counts.by_label[KEEP]} | "
        f"{counts.by_label[REJECT]} |",
        "",
        "Left out: "
        f"{s['unverified_user']} user verdict(s) without user-path provenance (legacy; {REIMPORT_HINT}), "
        f"{s['stale_content']} on content that is no longer current, {s['below_floor']} below the floor; "
        f"{s['unnamed_votes']} agent vote(s) with a blank family (never counted).",
        "",
        "| agent family | items judged | agree with the user | disagree |",
        "|---|---|---|---|",
        *(f"| {f} | {c['judged']} | {c['agree']} | {c['disagree']} |" for f, c in counts.by_family.items()),
        "",
    ]
    return "\n".join(lines)


# ---- the store -------------------------------------------------------------------------------------------------------
def _read_all(store: Storage, stage: str, name: str) -> list[dict[str, Any]] | None:
    state = store.read_state(stage, shard_id_for(stage, ALL))
    if state is None:
        return None
    rows = read_rows(store, state, name)
    if rows and "content_id" not in rows[0]:
        raise ReviewTruthError(f"{name} has no `content_id` column: import the verdict files again")
    return rows


def read_agent_reviews(store: Storage) -> list[dict[str, Any]]:
    """The imported `agent_reviews` rows (read only). Refused before the first import: an empty table would look like a
    measured zero."""
    rows = _read_all(store, REVIEWS_STAGE, REVIEWS_FILE)
    if rows is None:
        raise ReviewTruthError(f"there is no imported {REVIEWS_STAGE} table: run `review-import` first")
    return rows


def read_audit_reviews(store: Storage) -> list[dict[str, Any]]:
    """The imported `audit_reviews` rows; empty when no audit batch was ever imported (the audit is optional)."""
    return _read_all(store, AUDIT_STAGE, AUDIT_FILE) or []


def current_contents(store: Storage, source_ids: Iterable[str]) -> dict[tuple[str, str], str | None]:
    """F4: the current content of every occurrence of the given sources, from the S0 `files` of the shards the decode index
    lists (the snapshot S8 binds). A source without a committed or finished index is refused: currency cannot be shown."""
    from curation.decode import IndexStale
    from curation.decode.index import read_current_rows

    out: dict[tuple[str, str], str | None] = {}
    for sid in sorted(set(source_ids)):
        try:
            for r in read_current_rows(store, sid, "files"):
                out[(sid, r["relative_path"])] = r["content_id"]
        except (LookupError, IndexStale) as exc:
            raise ReviewTruthError(
                f"source {sid!r}: {exc}; the current content of its verdicts cannot be checked"
            ) from exc
    return out


def load_inputs(store: Storage) -> TruthInputs:
    reviews, audits = read_agent_reviews(store), read_audit_reviews(store)
    sources = {r["occurrence_id"]["source_id"] for r in [*reviews, *audits]}
    return TruthInputs(reviews, audits, read_receipts(store), current_contents(store, sources))


@dataclass(slots=True)
class CommitReport:
    counts: Counts
    digest: str
    resumed: bool
    report: str


def commit(store: Storage, inputs: TruthInputs, settings: ReviewTruthSettings) -> CommitReport:
    """Write the table, its record and the count report. Idempotent (R-031): equal rows and counts under equal settings
    resume `done`; a new or changed verdict changes the digest and rewrites the shard."""
    rows, skips = build_rows(inputs, settings)
    digest = canonical_digest(rows)
    counts = count(rows, skips)
    text = report_markdown(counts, digest, settings)
    state_digest = digest_parts("review_truth.input.v1", digest, json.dumps(skips.as_dict(), sort_keys=True))
    verdict = store.resume_check(STAGE, SHARD, settings.stage_hash, state_digest)
    if verdict.done and verdict.state is not None:
        return CommitReport(counts, digest, resumed=True, report=text)
    record = {
        "version": FORMAT_VERSION,
        "rows": len(rows),
        "digest": digest,
        "min_agent_judges": settings.min_agent_judges,
        "populations": POPULATIONS,
        "skipped": skips.as_dict(),
    }
    with store.shard_writer(STAGE, SHARD, settings.stage_hash, state_digest) as writer:
        writer.write_parquet(FILE, pa.Table.from_pylist(rows, schema=SCHEMA))
        writer.write_bytes(RECORD, json.dumps(record, sort_keys=True, ensure_ascii=False).encode("utf-8"))
        writer.write_bytes(REPORT, text.encode("utf-8"))
    return CommitReport(counts, digest, resumed=False, report=text)


def read_review_truth(store: Storage) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The committed table and its record; never built is refused, never read as empty; the digest must match."""
    state = store.read_state(STAGE, SHARD)
    if state is None:
        raise ReviewTruthError("no review_truth table: run `ground_truth review-truth` first")
    rows = read_rows(store, state, FILE)
    record = json.loads(store.read_listed(state, listed_key(state, RECORD)))
    check_rows(rows, "review_truth table")
    if canonical_digest(rows) != record["digest"]:
        raise ReviewTruthError(f"review_truth table: its rows do not match the digest {record['digest']}")
    return rows, record


def evaluation_rows(
    rows: Iterable[Mapping[str, Any]], scored_family: str, current: Current
) -> list[Mapping[str, Any]]:
    """The rows a verifier or agent of `scored_family` may be scored on (R-007): a row one of whose agent judges is that
    family is dropped (that verdict was in front of the user and chose what reached review), and so is a row with an
    unnamed vote (it could be that family). F4: a row whose content is no longer the occurrence's `current` content is
    dropped too. The family is required: an unnamed scorer could not be barred."""
    if not family_key(scored_family):
        raise ReviewTruthError("evaluation_rows needs the scored family: an unnamed one cannot be barred")
    return [
        r
        for r in rows
        if not r["n_unnamed"]
        and not family_barred(r["agent_families"], [scored_family])
        and isinstance(r.get("content_id"), str)
        and bool(r["content_id"])
        and isinstance(current.get((r["source_id"], r["relative_path"])), str)
        and current[(r["source_id"], r["relative_path"])] == r["content_id"]
    ]
