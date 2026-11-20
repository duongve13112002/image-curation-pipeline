"""The audit sample of the REMOVED occurrences (T-024, R-001, R-034; `docs/stages/S8-policy.md` failure modes).

A wrong fitted threshold removes many images at once, so every removal reason gets its own bounded, seeded sample that an agent
judges ("is the removal correct?") and a per-reason report of how often the judge agrees. The audit is MEASUREMENT ONLY: its
verdicts are stored in their own table (`audit_reviews`, never `agent_reviews`), no stage reads that table, and no image is
restored or removed by it. A verdict that the removal is wrong tells the user where a threshold is too hard; acting on it is a
later, explicit decision.

- **Pool:** the `decisions` rows the export profile REMOVES (`export.remove.*`, the same `remove_of` S9 applies, so "removed"
  means what the manifest says), except the `review` outcome (a doubt-review item already has its own path and judge).
- **Strata (removal reasons):** one per reason code the row carries; a removed row without a code is one stratum
  `outcome:<outcome>`; a row removed by an `export.remove.flags` flag adds `flag:<flag>`. Every stratum present gets its own
  quota `review.audit.per_reason_max`, so the sampler reaches every reason code that exists, rare ones included.
- **Sampler:** the keyed, streaming `SampleBuilder` of the monitoring sample (`monitor.py`, decision 291), one list per stratum
  (`per_stratum`): `choose_sample` caps the TOTAL and lets strata take turns, so it cannot give each reason its own quota.
  Deterministic (SHA-256 of seed, run, item), memory bounded by quota times strata, never the pool.
- **Auditable by image (decision 395):** a row whose decode status is not `ok` has no thumbnail (`files.status`: `animated`,
  `truncated`, `non_image`, `corrupt`, `too_large`, `unprocessed`), so an image judge could only answer `unsure`. It is decided
  from the data, not from a list of reasons: such a row is not sampled, and the report lists its reasons as "not auditable by
  image, decided by file checks" with their counts (`audit-unauditable.parquet`, written by the export).
- **Duplicates:** a removed duplicate is judged against its cluster representative: both thumbnails go on the sheet, the
  representative in the cell after it, labelled `<n>R`.

The sheet row of an item carries the `audit` struct; the judge answers with the S8 verdict vocabulary read as: `reject` = the
removal is correct (agree), `keep` = the image should not have been removed (disagree), `unsure`, `refused`."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

from .monitor import Candidate, ItemKey, SampleBuilder

S = pa.string()
SALT = "review.audit.v1"  # artifact-bound: bumping it changes every audit key
AUDIT_COLUMN = "audit"  # protocol-bound: the batch column that marks an audit item
REMOVED_QUEUE = "removed"  # protocol-bound: the `queue_reason` of an audit item
OUTCOME_STRATUM, FLAG_STRATUM = "outcome:", "flag:"  # protocol-bound: prefixes of the non-reason-code strata
REP_SUFFIX = "R"  # protocol-bound: the cell label of the representative of item `n` is `<n>R`
REVIEW_OUTCOME, NO_MATCH_OUTCOME, DUPLICATE_OUTCOME = (
    "review",
    "no_match",
    "duplicate",
)  # protocol-bound: S8 outcomes
AGREE, DISAGREE, UNSURE, REFUSED = "reject", "keep", "unsure", "refused"  # protocol-bound: verdict -> meaning
CONFIDENCE = 0.95  # protocol-bound: the named interval of the report is the Wilson 95% interval
AUDIT_STAGE, AUDIT_FILE = (
    "audit_reviews",
    "audit_reviews.parquet",
)  # protocol-bound: stage and file of the audit verdicts
UNAUDITABLE_FILE = (
    "audit-unauditable.parquet"  # protocol-bound: file under review/<run>/ (reasons with no thumbnail)
)
UNAUDITABLE_TITLE = (
    "Not auditable by image, decided by file checks"  # protocol-bound: heading of the report section
)
REPORT_PARQUET, REPORT_MARKDOWN = (
    "audit-report.parquet",
    "audit-report.md",
)  # protocol-bound: files under review/<run>/

AUDIT = pa.struct(
    [
        pa.field(
            "strata", pa.list_(pa.field("item", S, nullable=False)), nullable=False
        ),  # reasons it was drawn for
        pa.field("outcome", S, nullable=False),
        pa.field("rep_content_id", S),  # the cluster representative of a removed duplicate (null: none shown)
        pa.field("rep_thumb_shard", S),
        pa.field("rep_thumb_offset", pa.int64()),
    ]
)
REPORT_SCHEMA = pa.schema(
    [
        pa.field("reason", S, nullable=False),
        pa.field("count", pa.int64(), nullable=False),  # items sampled for the reason
        pa.field("judged", pa.int64(), nullable=False),  # agree + disagree + unsure (refused is no judgement)
        pa.field("agree", pa.int64(), nullable=False),
        pa.field("disagree", pa.int64(), nullable=False),
        pa.field("unsure", pa.int64(), nullable=False),
        pa.field("refused", pa.int64(), nullable=False),
        pa.field("pending", pa.int64(), nullable=False),  # sampled, no verdict yet
        pa.field("agree_rate", pa.float64()),  # agree / judged; null before any judgement
        pa.field("wilson_low_95", pa.float64()),
        pa.field("wilson_high_95", pa.float64()),
    ]
)
UNAUDITABLE_SCHEMA = pa.schema(
    [
        pa.field(
            "reason", S, nullable=False
        ),  # a stratum with at least one removed row that has no thumbnail
        pa.field("removed", pa.int64(), nullable=False),  # removed rows that carry the reason
        pa.field("without_thumbnail", pa.int64(), nullable=False),  # of them, not auditable by image
    ]
)


def unauditable_rows(removed: Mapping[str, int], without: Mapping[str, int]) -> list[dict[str, Any]]:
    """One row per reason that has a removed row without a thumbnail, sorted: `removed` is the removed rows per reason,
    `without` the ones with no thumbnail (a reason is listed whatever share of its rows has none)."""
    return [
        {"reason": r, "removed": removed.get(r, 0), "without_thumbnail": n}
        for r, n in sorted(without.items())
        if n > 0
    ]


def audit_key(seed: int, run_id: str, item: ItemKey) -> str:
    """The sampling key of one item: a pure function of the seed, the run and the item (NUL-separated)."""
    source, path, content = item
    raw = "\0".join((SALT, str(seed), run_id, source, path, content or "")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def removal_strata(
    outcome: str,
    reasons: Iterable[str],
    flags: Iterable[str],
    *,
    removed_outcome: bool,
    remove_flags: Iterable[str],
) -> tuple[str, ...]:
    """The strata of one decision row; empty when the row is not removed or is a doubt-review item. `removed_outcome` says
    the outcome itself removes (`export.remove.outcomes`, or `no_match` with its key); `remove_flags` is `export.remove.flags`."""
    if outcome == REVIEW_OUTCOME:
        return ()
    found: set[str] = set()
    if removed_outcome:
        found.update(reasons)
        if not found:
            found.add(OUTCOME_STRATUM + outcome)
    gone = set(remove_flags)
    found.update(FLAG_STRATUM + f for f in flags if f in gone)
    return tuple(sorted(found))


@dataclass(slots=True)
class AuditSample:
    chosen: list[Candidate]  # sorted by item; each carries every stratum it was drawn for in `drawn`
    drawn: dict[ItemKey, tuple[str, ...]]
    pool: dict[str, int] = field(default_factory=dict)  # stratum -> removed rows that carry it
    total: int = 0  # removed rows seen


def sample_audit(candidates: Iterable[Candidate], per_reason_max: int) -> AuditSample:
    """At most `per_reason_max` items per stratum (their smallest keys), the union sorted by item. An item in two strata
    counts against both quotas and is sent once. Every stratum with a candidate is reached when the quota is above 0."""
    builder = SampleBuilder(per_reason_max)
    pool: dict[str, int] = {}
    total = 0
    for cand in candidates:
        total += 1
        for s in cand.strata:
            pool[s] = pool.get(s, 0) + 1
        builder.add(cand)
    drawn: dict[ItemKey, list[str]] = {}
    by_item: dict[ItemKey, Candidate] = {}
    for stratum, kept in builder.per_stratum().items():
        for cand in kept:
            by_item[cand.item] = cand
            drawn.setdefault(cand.item, []).append(stratum)
    chosen = sorted(by_item.values(), key=lambda c: (c.item[0], c.item[1], c.item[2] or ""))
    return AuditSample(
        chosen, {k: tuple(sorted(v)) for k, v in drawn.items()}, dict(sorted(pool.items())), total
    )


def plan_cells(has_rep: Sequence[bool], max_items: int, max_cells: int) -> list[list[int]]:
    """Indices of the items of each audit batch, in order: at most `max_items` items and `max_cells` sheet cells per batch
    (an item takes one cell, two with its representative). An item that needs more cells than a sheet has is a batch of its own."""
    batches: list[list[int]] = []
    cells = 0
    for i, rep in enumerate(has_rep):
        need = 2 if rep else 1
        if not batches or len(batches[-1]) >= max_items or cells + need > max_cells:
            batches.append([])
            cells = 0
        batches[-1].append(i)
        cells += need
    return batches


def is_audit_batch(table: pa.Table) -> bool:
    """Whether a batch table holds audit items (a batch is all audit or none; a batch written before T-024 has no column)."""
    return AUDIT_COLUMN in table.column_names and any(a is not None for a in table[AUDIT_COLUMN].to_pylist())


def report_rows(
    batch_rows: Iterable[Mapping[str, Any]], verdicts: Mapping[ItemKey, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """One row per stratum drawn: the items sampled for it, the effective audit verdicts by meaning and the Wilson 95%
    interval of the agreement `agree / judged`. `batch_rows` are the rows of every audit batch of the run; an item sent
    twice counts once; `verdicts` are the effective audit verdicts keyed by (source, path, content)."""
    # imported here: `curation.fit` imports `curation.review.export` at package import (a cycle if this were at the top)
    from curation.fit.intervals import interval

    items: dict[str, dict[ItemKey, None]] = {}
    for r in batch_rows:
        audit = r.get(AUDIT_COLUMN)
        if audit is None:
            continue
        occ = r["occurrence_id"]
        item = (occ["source_id"], occ["relative_path"], r["content_id"])
        for s in audit["strata"]:
            items.setdefault(s, {})[item] = None
    out = []
    for stratum in sorted(items):
        counts = {AGREE: 0, DISAGREE: 0, UNSURE: 0, REFUSED: 0}
        pending = 0
        for item in items[stratum]:
            v = verdicts.get(item)
            if v is None:
                pending += 1
            else:
                counts[str(v["verdict"])] += 1
        judged = counts[AGREE] + counts[DISAGREE] + counts[UNSURE]
        low = high = rate = None
        if judged:
            rate = counts[AGREE] / judged
            low, high = interval(counts[AGREE], judged, "wilson", CONFIDENCE)
        out.append(
            {
                "reason": stratum,
                "count": len(items[stratum]),
                "judged": judged,
                "agree": counts[AGREE],
                "disagree": counts[DISAGREE],
                "unsure": counts[UNSURE],
                "refused": counts[REFUSED],
                "pending": pending,
                "agree_rate": rate,
                "wilson_low_95": low,
                "wilson_high_95": high,
            }
        )
    return out


def report_table(rows: Sequence[Mapping[str, Any]]) -> pa.Table:
    return pa.Table.from_pylist(list(rows), schema=REPORT_SCHEMA)


def report_markdown(
    run_id: str, rows: Sequence[Mapping[str, Any]], unauditable: Sequence[Mapping[str, Any]] = ()
) -> str:
    """The short summary. Agreement is `agree / judged`, so an `unsure` answer counts against it (R-001: doubt is not
    agreement); `disagree` is the judge saying the image should have been kept. Measurement only: no decision changes."""

    def pct(x: float | None) -> str:
        return "n/a" if x is None else f"{100 * x:.1f}%"

    lines = [
        f"# Removal audit of run `{run_id}`",
        "",
        "Measurement only: these verdicts never change a decision. `agree` = the judge confirms the removal, `disagree` = the "
        "judge says the image should have been kept. Agreement = agree / judged (unsure counts against it); the interval is "
        "the Wilson 95% interval.",
        "",
        "| reason | sampled | judged | agree | disagree | unsure | refused | pending | agreement | Wilson 95% |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for r in rows:
        span = (
            "n/a"
            if r["wilson_low_95"] is None
            else f"{pct(r['wilson_low_95'])} to {pct(r['wilson_high_95'])}"
        )
        lines.append(
            f"| {r['reason']} | {r['count']} | {r['judged']} | {r['agree']} | {r['disagree']} | {r['unsure']} | "
            f"{r['refused']} | {r['pending']} | {pct(r['agree_rate'])} | {span} |"
        )
    if unauditable:
        lines += [
            "",
            f"## {UNAUDITABLE_TITLE}",
            "",
            "Removed rows with no thumbnail (their decode status is not `ok`) are never sampled: an image judge could only "
            "answer `unsure`. Their removal is a file fact, checked when the file was decoded.",
            "",
            "| reason | removed rows | without a thumbnail |",
            "|---|---:|---:|",
            *(f"| {u['reason']} | {u['removed']} | {u['without_thumbnail']} |" for u in unauditable),
        ]
    return "\n".join(lines) + "\n"


__all__ = [
    "AUDIT",
    "AUDIT_COLUMN",
    "REPORT_SCHEMA",
    "UNAUDITABLE_FILE",
    "UNAUDITABLE_SCHEMA",
    "AuditSample",
    "audit_key",
    "is_audit_batch",
    "plan_cells",
    "removal_strata",
    "report_markdown",
    "report_rows",
    "report_table",
    "sample_audit",
    "unauditable_rows",
]
