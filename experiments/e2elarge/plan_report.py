"""The dry plan: counts per source, split, edit operation and defect, from the plan alone (nothing is written; the only
bytes read are the source files, hashed in place so that equal images share a side, F7). The gold copy is built by `composed_crawl`, so its file count is an upper bound from the gold folder listing."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from .label_table import source_hashes, split_plan
from .layout import load_names, plan_corpus
from .spec import CorpusSpec, SpecError


def gold_listing(spec: CorpusSpec) -> dict[str, Any]:
    g = spec["gold_copy"]
    if not g["enabled"]:
        return {"enabled": False}
    root = Path(g["ground_truth"]["gold_source"]["root"])
    root = root if root.is_absolute() else spec.project_root / root
    if not root.is_dir():
        raise SpecError(f"gold_copy root {str(root)!r} does not exist")
    files = [p for p in root.rglob("*") if p.is_file()]
    steps = g["ground_truth"]["scenarios"]["composed_crawl"]
    copies = (
        round(len(files) * steps["copies_fraction"] * steps["copies_per_image"])
        if "near_duplicates" in steps["steps"]
        else 0
    )
    return {
        "enabled": True,
        "gold_files": len(files),
        "copies_upper_bound": copies,
        "files_upper_bound": len(files) + copies,
    }


def dry_plan(spec: CorpusSpec) -> dict[str, Any]:
    plan = plan_corpus(spec, load_names(spec.names_file))
    sp = split_plan(spec, plan, content=source_hashes(plan, spec["parallel"]["workers"]))
    sides = [sp.side[o.group or o.src.item_id] for o in plan.outs]
    fits = [sp.fit.get(o.group or o.src.item_id, "") for o in plan.outs]
    by_side_fit = Counter(f"{s}/{f or '-'}" for s, f in zip(sides, fits, strict=True))
    by_source_fit = Counter(
        f"{o.source_id}/{s}/{f or '-'}" for o, s, f in zip(plan.outs, sides, fits, strict=True)
    )
    by_source_side = Counter((o.source_id, s) for o, s in zip(plan.outs, sides, strict=True))
    ops = Counter((s, c["op"]) for o, s in zip(plan.outs, sides, strict=True) for c in o.chain)
    defects = Counter((s, o.defect) for o, s in zip(plan.outs, sides, strict=True) if o.kind == "defect")
    kinds = Counter(o.kind for o in plan.outs)
    gold = gold_listing(spec)
    non_gold = len(plan.outs)
    return {
        "files_non_gold": non_gold,
        "gold_copy": gold,
        "files_total_upper_bound": non_gold + gold.get("files_upper_bound", 0),
        "folders": len(plan.folders),
        "by_source_and_side": {f"{k[0]}/{k[1]}": n for k, n in sorted(by_source_side.items())},
        "by_kind": dict(sorted(kinds.items())),
        "by_dataset_and_side": {
            f"{k[0]}/{k[1]}": n
            for k, n in sorted(
                Counter((o.src.dataset, s) for o, s in zip(plan.outs, sides, strict=True)).items()
            )
        },
        "by_side": dict(sorted(Counter(sides).items())),
        "by_side_and_fit_split": dict(sorted(by_side_fit.items())),
        "by_source_side_and_fit_split": dict(sorted(by_source_fit.items())),
        "units_merged_by_equal_source_bytes": sp.merged,
        "edit_ops_by_side": {f"{k[0]}/{k[1]}": n for k, n in sorted(ops.items())},
        "defects_by_side": {f"{k[0]}/{k[1]}": n for k, n in sorted(defects.items())},
        "edited_share_non_gold": round(sum(1 for o in plan.outs if o.chain) / max(1, non_gold), 4),
        "notes": plan.notes,
    }


def check_limits(report: dict[str, Any], max_files: int, target_files: int, tolerance: float) -> list[str]:
    """Problems: the hard maximum (decision 362) or a total further than `tolerance` (a share) from the target."""
    total = int(report["files_total_upper_bound"])
    problems = []
    if total > max_files:
        problems.append(f"{total} files exceed the maximum of {max_files}")
    if abs(total - target_files) > tolerance * target_files:
        problems.append(f"{total} files are more than {tolerance:.0%} away from the target {target_files}")
    return problems
