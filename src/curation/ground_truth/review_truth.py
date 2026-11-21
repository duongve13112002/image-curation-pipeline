"""User-confirmed review verdicts as an evaluation-only label table (T-025, decisions 399, 401, 402; R-007, R-031, R-034).

Agents judge the review batches and the user judges them through the user path (`review.user_path.folder`, decision 398:
a `source: user` row cannot come from an agent's path). The table `review_truth.v1` holds one row per bound key
`(source_id, relative_path, content_id)` that has at least `review.truth.min_agent_judges` agent families and a user
`keep` or `reject` (decision 401). The label is the user's verdict and tags (the user is the gold annotator, decision 387);
`agreement` says whether the agents gave the same outcome, so disagreements stay as rows.

Kept apart from the gold answer key on purpose:
- tier `user_reviewed`, never `gold`: every reader that filters `tier == "gold"` stays blind to it;
- its own stage under `data_root`, never `user_verdicts.v1` (the fit's label override) and never `dataset/`;
- evaluation only (decision 402): the items were routed to review because the pipeline's signals were in doubt
  (`population` `review_band`), so they are not a sample of all images. No fit module reads this table;
  `evaluation_rows` is the one reader and drops every row a scored family judged (R-007).

Pure builder (`build_rows`) plus the store commit; no clock in the digest, sorted rows, resume per (stage, shard, stage hash,
rows digest)."""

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
from curation.decision.verdicts import AGENT, KEEP, REJECT, USER, bound_key, judge_of, panel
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
POPULATION = "review_band"  # protocol-bound: the selection the rows come from (items routed to review)
AGREE, DISAGREE, MIXED = "agree", "disagree", "mixed"  # protocol-bound: `agreement`
AGREEMENTS = (AGREE, DISAGREE, MIXED)
LABELS = (KEEP, REJECT)
SHARD = shard_id_for(STAGE, ALL)

_S = pa.string()
SCHEMA = pa.schema(
    [
        pa.field("version", _S, nullable=False),
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("content_id", _S),  # the content the judges saw (null when the batch row had none)
        pa.field("label", _S, nullable=False),  # the user's verdict: keep | reject
        pa.field("tags", STR_LIST, nullable=False),  # the user's tags (sorted), empty for reject
        pa.field("tier", _S, nullable=False),
        pa.field("annotator", _S, nullable=False),
        pa.field("agreement", _S, nullable=False),
        pa.field("agent_families", STR_LIST, nullable=False),  # `family_key` of every agent judge, sorted
        pa.field("n_agents", pa.int32(), nullable=False),
        pa.field("n_agree", pa.int32(), nullable=False),
        # JSON list, one object per agent judge (sorted by family)
        pa.field("agent_verdicts", _S, nullable=False),
        pa.field("run_id", _S, nullable=False),  # of the user's verdict
        pa.field("batch_id", _S, nullable=False),
        pa.field("user_reviewed_at", _S),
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


def same_outcome(user: Mapping[str, Any], agent: Mapping[str, Any]) -> bool:
    """The agent gave the user's verdict; for `keep` also the same tag set (stored spellings, mapped by the import)."""
    if agent["verdict"] != user["verdict"]:
        return False
    return user["verdict"] != KEEP or set(agent["tags"]) == set(user["tags"])


def _agreement(n_agree: int, n_agents: int) -> str:
    if n_agree == n_agents:
        return AGREE
    return DISAGREE if n_agree == 0 else MIXED


def build_rows(reviews: Iterable[Mapping[str, Any]], settings: ReviewTruthSettings) -> list[dict[str, Any]]:
    """The table rows of the `agent_reviews` rows (any order gives the same list). `panel` keeps one effective verdict per
    judge on each bound key, so a family that judged twice counts once and a verdict of other pixels never joins."""
    out: list[dict[str, Any]] = []
    for key, judges in panel(reviews, key=bound_key).items():
        users = [r for r in judges if r["source"] == USER]
        agents = sorted((r for r in judges if r["source"] == AGENT), key=judge_of)
        if not users or users[0]["verdict"] not in LABELS or len(agents) < settings.min_agent_judges:
            continue
        user = users[0]
        votes = [
            {
                "family": family_key(a["agent"]),
                "agent": a["agent"],
                "model": a["model"],
                "effort": a["effort"],
                "prompt_id": a["prompt_id"],
                "verdict": a["verdict"],
                "tags": sorted(a["tags"]),
                "run_id": a["run_id"],
                "batch_id": a["batch_id"],
                "reviewed_at": a["reviewed_at"],
                "agrees": same_outcome(user, a),
            }
            for a in agents
        ]
        n_agree = sum(1 for v in votes if v["agrees"])
        source_id, relative_path, content_id = key
        out.append(
            {
                "version": FORMAT_VERSION,
                "source_id": source_id,
                "relative_path": relative_path,
                "content_id": content_id,
                "label": user["verdict"],
                "tags": sorted(user["tags"]),
                "tier": TIER,
                "annotator": ANNOTATOR,
                "agreement": _agreement(n_agree, len(votes)),
                "agent_families": [v["family"] for v in votes],
                "n_agents": len(votes),
                "n_agree": n_agree,
                "agent_verdicts": json.dumps(votes, sort_keys=True, ensure_ascii=False),
                "run_id": user["run_id"],
                "batch_id": user["batch_id"],
                "user_reviewed_at": user["reviewed_at"],
                "population": POPULATION,
            }
        )
    out.sort(key=lambda r: (r["source_id"], r["relative_path"], r["content_id"] or ""))
    return out


def canonical_digest(rows: Iterable[Mapping[str, Any]]) -> str:
    """The digest of the rows themselves (sorted, no clock), so equal rows give an equal digest whatever the Parquet bytes."""
    ordered = sorted(
        ([r[name] for name in SCHEMA.names] for r in rows), key=lambda x: json.dumps(x, ensure_ascii=False)
    )
    payload = json.dumps([FORMAT_VERSION, ordered], ensure_ascii=False, sort_keys=True).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def check_rows(rows: Sequence[Mapping[str, Any]], where: str) -> None:
    """Refuse a malformed table: other columns, another version, tier or vocabulary, or a repeated bound key."""
    seen: set[tuple[str, str, str | None]] = set()
    for i, r in enumerate(rows):
        if set(r) != set(SCHEMA.names):
            raise ReviewTruthError(f"{where}: row {i} has columns {sorted(r)}, not {sorted(SCHEMA.names)}")
        identity = (r["version"], r["tier"], r["annotator"], r["population"])
        if identity != (FORMAT_VERSION, TIER, ANNOTATOR, POPULATION):
            raise ReviewTruthError(f"{where}: row {i} is not a {FORMAT_VERSION} {TIER} row")
        if r["label"] not in LABELS or r["agreement"] not in AGREEMENTS or not r["agent_families"]:
            raise ReviewTruthError(f"{where}: row {i}: label {r['label']!r} / agreement {r['agreement']!r}")
        key = (r["source_id"], r["relative_path"], r["content_id"])
        if key in seen:
            raise ReviewTruthError(f"{where}: bound key {key} appears twice")
        seen.add(key)


@dataclass(slots=True)
class Counts:
    items: int = 0
    by_agreement: dict[str, int] = field(default_factory=dict)
    by_label: dict[str, int] = field(default_factory=dict)
    by_family: dict[str, dict[str, int]] = field(default_factory=dict)  # family -> {judged, agree, disagree}


def count(rows: Sequence[Mapping[str, Any]]) -> Counts:
    agreement = Counter(r["agreement"] for r in rows)
    labels = Counter(r["label"] for r in rows)
    family: dict[str, Counter[str]] = {}
    for r in rows:
        for vote in json.loads(r["agent_verdicts"]):
            c = family.setdefault(vote["family"], Counter())
            c["judged"] += 1
            c["agree" if vote["agrees"] else "disagree"] += 1
    return Counts(
        len(rows),
        {a: agreement[a] for a in AGREEMENTS},
        {lab: labels[lab] for lab in LABELS},
        {f: {k: family[f][k] for k in ("judged", "agree", "disagree")} for f in sorted(family)},
    )


def report_markdown(counts: Counts, digest: str, settings: ReviewTruthSettings) -> str:
    """The count report. States the selection bias and the evaluation-only use on every write."""
    lines = [
        f"# Review truth ({FORMAT_VERSION})",
        "",
        f"Population `{POPULATION}`: items the pipeline routed to review because its own signals were in doubt; not a",
        "sample of all images. Evaluation only (decision 402): no threshold fit reads this table. When a verifier is",
        "scored, rows any of whose agent families is the verifier's family are dropped (R-007).",
        "",
        f"Rows digest `{digest}`; `review.truth.min_agent_judges` = {settings.min_agent_judges}.",
        "",
        "| items | agree | disagree | mixed | label keep | label reject |",
        "|---|---|---|---|---|---|",
        f"| {counts.items} | {counts.by_agreement[AGREE]} | {counts.by_agreement[DISAGREE]} | "
        f"{counts.by_agreement[MIXED]} | {counts.by_label[KEEP]} | {counts.by_label[REJECT]} |",
        "",
        "| agent family | items judged | agree with the user | disagree |",
        "|---|---|---|---|",
        *(f"| {f} | {c['judged']} | {c['agree']} | {c['disagree']} |" for f, c in counts.by_family.items()),
        "",
    ]
    return "\n".join(lines)


# ---- the store -------------------------------------------------------------------------------------------------------
def read_agent_reviews(store: Storage) -> list[dict[str, Any]]:
    """The imported `agent_reviews` rows (read only). Refused before the first import: an empty table would look like a
    measured zero."""
    state = store.read_state(REVIEWS_STAGE, shard_id_for(REVIEWS_STAGE, ALL))
    if state is None:
        raise ReviewTruthError(f"there is no imported {REVIEWS_STAGE} table: run `review-import` first")
    rows = read_rows(store, state, REVIEWS_FILE)
    if rows and "content_id" not in rows[0]:
        raise ReviewTruthError(f"{REVIEWS_FILE} has no `content_id` column: import the verdict files again")
    return rows


@dataclass(slots=True)
class CommitReport:
    counts: Counts
    digest: str
    resumed: bool
    report: str


def commit(
    store: Storage, reviews: Iterable[Mapping[str, Any]], settings: ReviewTruthSettings
) -> CommitReport:
    """Write the table, its record and the count report. Idempotent (R-031): equal rows under equal settings resume
    `done`; a new or changed verdict changes the digest and rewrites the shard."""
    rows = build_rows(reviews, settings)
    digest = canonical_digest(rows)
    counts = count(rows)
    text = report_markdown(counts, digest, settings)
    verdict = store.resume_check(STAGE, SHARD, settings.stage_hash, digest)
    if verdict.done and verdict.state is not None:
        return CommitReport(counts, digest, resumed=True, report=text)
    record = {
        "version": FORMAT_VERSION,
        "rows": len(rows),
        "digest": digest,
        "min_agent_judges": settings.min_agent_judges,
        "population": POPULATION,
    }
    with store.shard_writer(STAGE, SHARD, settings.stage_hash, digest) as writer:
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


def evaluation_rows(rows: Iterable[Mapping[str, Any]], scored_family: str) -> list[Mapping[str, Any]]:
    """The rows a verifier or agent of `scored_family` may be scored on (R-007): every row one of whose agent judges is
    that family is dropped, because that family's verdict was in front of the user and chose what reached review.
    The family is required: an unnamed scorer could not be barred."""
    if not family_key(scored_family):
        raise ReviewTruthError("evaluation_rows needs the scored family: an unnamed one cannot be barred")
    return [r for r in rows if not family_barred(r["agent_families"], [scored_family])]
