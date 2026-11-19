"""The S9 report (docs/stages/S9-export.md, Report): one JSON document per export, layout `export_report.v1`.

Everything in it is derived from the `decisions` shards S9 read, the `remove` column it computed and the S8 rows those
shards are bound to (`vlm_calls` warnings, `decide_counts.json`, `review_queue.warnings`), so a rebuild from the same
inputs writes the same bytes (T-013 Q4, decision 167). Folder health and the re-crawl list come from
`decisions` only: an unhealthy folder's rows carry the reason `FOLDER_UNHEALTHY` (S3 health, S6 `folder_review`, S8), and
those folders are the re-crawl list; S3's coherence numbers stay in the S3 report."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc

from curation.source_mode import folder_of, is_concept_folder

from .adopted import REPORT_KEY
from .settings import PROVENANCE_KEY

# protocol-bound: layout name of the report document (bumped on any change of its keys)
LAYOUT = "export_report.v2"  # v2 (T-NOREVIEW): the `uncertain` counts and fractions
FOLDER_MODE = "folder"  # protocol-bound: `input.sources[].mode`
FOLDER_UNHEALTHY = "FOLDER_UNHEALTHY"  # protocol-bound: reason code (contracts/README.md, Enums)
REVIEW = "review"
# protocol-bound: the `vlm_calls` warnings the S9 report lists (docs/stages/S9-export.md, Report)
VLM_WARNINGS = ("SCORING_FALLBACK", "PARAM_UNSUPPORTED", "PROVIDER_REFUSED", "QUOTA_EXHAUSTED")
# protocol-bound: S8 warnings stored with the decisions (contracts/README.md, S8 and review tables)
QUEUE_WARNINGS = ("STALE_VERDICT", "PROVIDER_REFUSED")
ORPHAN_VERDICT = "ORPHAN_VERDICT"
REVIEW_BUDGET_EXCEEDED = "REVIEW_BUDGET_EXCEEDED"
# R-009: stated in every report, never weakened to a screening claim
SAFETY_STATEMENT = (
    "No hash-based CSAM screening ran: no known-content hash list exists in this pipeline. "
    "The NSFW model flags images and agent review judges them; this is not CSAM screening."
)


def _counts(arr: pa.Array | pa.ChunkedArray) -> dict[str, int]:
    if len(arr) == 0:
        return {}
    vc = pc.value_counts(arr)
    values, counts = vc.field("values").to_pylist(), vc.field("counts").to_pylist()
    return {str(v): int(n) for v, n in zip(values, counts, strict=True)}


def _flat(arr: pa.ChunkedArray) -> pa.Array:
    return pc.list_flatten(arr.combine_chunks())


def source_report(
    mode: str,
    decisions: pa.Table,
    remove: pa.Array,
    uncertain: pa.Array,
    generated_tags: pa.Array,
    *,
    generated_concepts: int,
) -> dict[str, Any]:
    """Counts of one source: `decisions` holds the source's rows in manifest order, `remove`, `uncertain` and
    `generated_tags` the manifest columns; `generated_concepts` the S3 concepts of the source with VLM-written keyword
    text (T-CTXGEN)."""
    kept_mask = pc.invert(remove)
    kept = decisions.filter(kept_mask)
    kept_generated = generated_tags.filter(kept_mask)
    tag_len = pc.list_value_length(kept["tags"])
    out: dict[str, Any] = {
        "mode": mode,
        "rows": decisions.num_rows,
        "removed": int(pc.sum(remove).as_py() or 0),
        "kept": kept.num_rows,
        "outcomes": _counts(decisions["outcome"]),
        "reasons": _counts(_flat(decisions["reasons"])),
        "kept_rows_per_tag": _counts(_flat(kept["tags"])),
        "kept_rows_with_several_tags": int(pc.sum(pc.greater(tag_len, 1)).as_py() or 0),
        "kept_untagged_rows": int(pc.sum(pc.equal(tag_len, 0)).as_py() or 0),
        # T-NOREVIEW: rows S8 kept in doubt (the manifest column `uncertain`), whatever `remove` says
        "uncertain": int(pc.sum(uncertain).as_py() or 0),
        # T-CTXGEN: concepts whose keyword text the VLM wrote, and the kept rows carrying such tags
        "generated_concepts": generated_concepts,
        "kept_rows_per_generated_tag": _counts(pc.list_flatten(kept_generated)),
        "kept_rows_with_generated_tags": int(
            pc.sum(pc.greater(pc.list_value_length(kept_generated), 0)).as_py() or 0
        ),
        "folder_health": None,
        "recrawl": None,
    }
    if mode == FOLDER_MODE:
        out["folder_health"], out["recrawl"] = _folders(decisions, remove)
    return out


def _folders(decisions: pa.Table, remove: pa.Array) -> tuple[list[dict[str, Any]], list[str]]:
    paths = pc.struct_field(decisions["occurrence_id"], "relative_path").to_pylist()
    outcomes = decisions["outcome"].to_pylist()
    reasons = decisions["reasons"].to_pylist()
    removed = remove.to_pylist()
    rows: dict[str, dict[str, Any]] = {}
    for path, outcome, why, gone in zip(paths, outcomes, reasons, removed, strict=True):
        folder = folder_of(path)
        if not is_concept_folder(FOLDER_MODE, folder):
            continue  # decision 307: a file directly in the root is free-style, the root is no concept folder
        r = rows.setdefault(
            folder, {"folder": folder, "rows": 0, "kept": 0, "unhealthy_rows": 0, "outcomes": Counter()}
        )
        r["rows"] += 1
        r["kept"] += 0 if gone else 1
        r["unhealthy_rows"] += 1 if FOLDER_UNHEALTHY in why else 0
        r["outcomes"][outcome] += 1
    health = [{**r, "outcomes": dict(sorted(r["outcomes"].items()))} for _, r in sorted(rows.items())]
    return health, [h["folder"] for h in health if h["unhealthy_rows"]]


def warnings_of(
    vlm_rows: Iterable[Mapping[str, Any]],
    decide_counts: Iterable[Mapping[str, int]],
    queue_warnings: Iterable[pa.Array],
) -> dict[str, dict[str, int]]:
    vlm: Counter[str] = Counter()
    for row in vlm_rows:
        for code in set(row["warnings"] or ()):
            if code in VLM_WARNINGS:
                vlm[code] += 1
    dec: Counter[str] = Counter()
    for counts in decide_counts:
        dec[ORPHAN_VERDICT] += int(counts.get(f"warning:{ORPHAN_VERDICT}", 0))
    for arr in queue_warnings:
        for code, n in _counts(pc.list_flatten(arr)).items():
            if code in QUEUE_WARNINGS:
                dec[code] += n
    return {
        "vlm_calls": {c: vlm[c] for c in VLM_WARNINGS},
        "decisions": {c: dec[c] for c in (ORPHAN_VERDICT, *QUEUE_WARNINGS)},
    }


def build_report(
    *,
    run_id: str,
    stage_hash: str,
    input_digest: str,
    fmt: str,
    sources: Mapping[str, dict[str, Any]],
    warnings: dict[str, dict[str, int]],
    review_budget_fraction: float,
    adopted: Mapping[str, Mapping[str, Any]] | None = None,
    provenance: str | None = None,
) -> dict[str, Any]:
    rows = sum(s["rows"] for s in sources.values())
    queued = sum(s["outcomes"].get(REVIEW, 0) for s in sources.values())
    kept_doubt = sum(s["uncertain"] for s in sources.values())
    fraction = None if rows == 0 else queued / rows
    uncertain = None if rows == 0 else kept_doubt / rows
    # the budget bounds the doubt (R-036, T-NOREVIEW): review plus kept in doubt
    exceeded = rows > 0 and (queued + kept_doubt) / rows > review_budget_fraction
    warnings = {k: dict(v) for k, v in warnings.items()}
    warnings["decisions"][REVIEW_BUDGET_EXCEEDED] = 1 if exceeded else 0
    report: dict[str, Any] = {
        "layout": LAYOUT,
        "built_by_run": run_id,
        "stage_hash": stage_hash,
        "input_digest": input_digest,
        "format": fmt,
        "rows": rows,
        "removed": sum(s["removed"] for s in sources.values()),
        "sources": dict(sources),
        "review": {
            "rows": queued,
            "fraction": fraction,
            "uncertain_rows": kept_doubt,
            "uncertain_fraction": uncertain,
            "budget_fraction": review_budget_fraction,
            "exceeded": exceeded,
        },
        "warnings": warnings,
        "safety": SAFETY_STATEMENT,
    }
    if (
        adopted
    ):  # only a profile that lists stages in `runtime.adopt_stale_config`; else the bytes carry no such key
        report[REPORT_KEY] = {stage: dict(counts) for stage, counts in sorted(adopted.items())}
    if (
        provenance is not None
    ):  # T-DEVPROV: the profile declared dev-tested values; absent, the bytes are unchanged
        report[PROVENANCE_KEY] = json.loads(provenance)
    return report


def report_bytes(report: Mapping[str, Any]) -> bytes:
    """Sorted keys, UTF-8 text verbatim (tags in any language), LF line ends: the same inputs give the same bytes."""
    text = json.dumps(report, sort_keys=True, ensure_ascii=False, indent=1, allow_nan=False)
    return (text + "\n").encode("utf-8")


def report_text(report: Mapping[str, Any], sources: Sequence[str] | None = None) -> list[str]:
    """Short human lines of a report (for the run summary)."""
    lines = [f"  rows {report['rows']}, removed {report['removed']}"]
    for sid in sources or sorted(report["sources"]):
        s = report["sources"][sid]
        lines.append(
            f"  source {sid} ({s['mode']}): rows {s['rows']}, kept {s['kept']}, untagged kept {s['kept_untagged_rows']}"
            + ("" if not s["recrawl"] else f", re-crawl {len(s['recrawl'])} folders")
        )
    rv = report["review"]
    if rv["fraction"] is not None:
        lines.append(
            f"  review rate {rv['fraction']:.4f}, kept uncertain {rv['uncertain_fraction']:.4f} "
            f"(budget {rv['budget_fraction']} for both)"
        )
    for group, codes in sorted(report["warnings"].items()):
        lines += [f"  warning {group}:{c}: {n}" for c, n in sorted(codes.items()) if n]
    for stage, a in sorted(report.get(REPORT_KEY, {}).items()):
        lines.append(f"  {REPORT_KEY} {stage}: {a['stale_shards']} stale shards, {a['new_shards']} new")
    lines.append(f"  {report['safety']}")
    return lines
