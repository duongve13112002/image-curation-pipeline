"""Score an S9 manifest against the label table (R-001, decision 363: expose failures, hide none).

The manifest is joined to the label table by `relative_path` (the corpus path `<source>/<path>`, else the path inside
the source when that is unambiguous). Metrics are computed on one split (default `held_out`; the calibration split is
fit data and is reported only when asked for) with Wilson intervals, overall and sliced by source, seen/unseen by earlier
fits, edit op, edit count, defect and folder-name kind. The report states every metric below its target, every wrong
reject with its reason codes, and every row that could not be scored. What the manifest cannot show (Haiku calibration,
spend, stage wall time, VRAM) is listed as not scorable here, never guessed.
"""

from __future__ import annotations

import json
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from statistics import NormalDist
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from .spec import SpecError, v_float, v_int, v_obj

TARGETS_SCHEMA = {
    "confidence": v_float(0.5, 0.999),
    "max_listed": v_int(0),
    "targets": {"kept_correct_recall": v_float(0, 1), "hard_defect_removed_any": v_float(0, 1)},
}
HARD_REASONS = ("NON_IMAGE", "CORRUPT", "TRUNCATED", "ANIMATED", "ZERO_VARIANCE", "TOO_SMALL")
SPLITS = ("calibration", "held_out", "all")
NOT_SCORABLE = (
    "S7/Haiku accuracy per band and ECE: needs the run's VLM ledger and answers, not the manifest",
    "spend (calls, tokens, USD): from the ledger",
    "per-stage wall time, peak VRAM, GB written, resume checks: from the run record",
)


def load_targets(path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return dict(v_obj(TARGETS_SCHEMA)(raw, ""))


def wilson(k: int, n: int, confidence: float) -> tuple[float, float]:
    """Wilson score interval of a proportion (N149); (0, 1) when n is 0."""
    if n == 0:
        return 0.0, 1.0
    z = NormalDist().inv_cdf((1 + confidence) / 2)
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def fold(text: str) -> str:
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())


CONSTRUCTION_NEGATIVE_NOTE = (
    "off-topic images are construction negatives (assumption): the builder placed an image of another class in the "
    "folder; the key never says the folder concept is absent. Rows whose folder keywords (folded) intersect the tags the "
    "key knows to be present are left out of every negative or off-topic metric and counted"
)


def key_says_folder_present(r: Mapping[str, Any]) -> bool:
    """True when the key knows a folder keyword to be present in the image (the folded keyword sets intersect)."""
    return bool({fold(k) for k in r["folder_concept_tags"]} & {fold(t) for t in r["known_present_tags"]})


def construction_negative(r: Mapping[str, Any]) -> bool:
    """An off-topic row the scorers may treat as a negative of its folder concept (not contradicted by the key)."""
    return bool(r["off_topic"]) and not key_says_folder_present(r)


def norm(path: str) -> str:
    return path.replace("\\", "/").lstrip("/")


Row = dict[str, Any]


def join(
    labels: Sequence[Mapping[str, Any]], manifest: Sequence[Mapping[str, Any]], split: str = "all"
) -> tuple[list[Row], dict[str, Any]]:
    """Scored rows = label row + manifest columns (`m_remove`, `m_tags`, `m_reasons`, `m_uncertain`, `m_outcome`).

    Matching runs against every label row (so a path that is ambiguous across sources is caught even when only one
    of its rows is in scope); a manifest row of a label outside `split` is counted as `manifest_other_split`."""
    full = {r["relative_path"]: r for r in labels}
    by_src: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for r in labels:
        by_src[r["relative_path_in_source"]].append(r)
    joined: list[Row] = []
    seen: set[str] = set()
    stats: dict[str, Any] = {
        "matched_full": 0,
        "matched_in_source": 0,
        "manifest_unmatched": [],
        "manifest_other_split": 0,
        "manifest_ambiguous": [],
        "manifest_duplicates": [],
    }
    for m in manifest:
        p = norm(m["relative_path"])
        lab = full.get(p)
        how = "matched_full"
        if lab is None:
            cands = by_src.get(p, [])
            if len(cands) == 1:
                lab, how = cands[0], "matched_in_source"
            elif len(cands) > 1:
                stats["manifest_ambiguous"].append(p)
                continue
        if lab is None:
            stats["manifest_unmatched"].append(p)
            continue
        if lab["relative_path"] in seen:
            stats["manifest_duplicates"].append(p)
            continue
        seen.add(lab["relative_path"])
        if split != "all" and lab["split"] != split:
            stats["manifest_other_split"] += 1
            continue
        stats[how] += 1
        joined.append(
            {
                **lab,
                "m_remove": bool(m["remove"]),
                "m_tags": [str(t) for t in (m.get("tags") or [])],
                "m_reasons": [str(t) for t in (m.get("reasons") or [])],
                "m_uncertain": m.get("uncertain"),
                "m_outcome": m.get("outcome"),
            }
        )
    stats["label_rows_without_manifest_row"] = sorted(
        r["relative_path"]
        for r in labels
        if r["relative_path"] not in seen and (split == "all" or r["split"] == split)
    )
    return joined, stats


def _kept(rows: Iterable[Row]) -> list[Row]:
    return [r for r in rows if not r["m_remove"]]


def _ratio(rows: list[Row], pick: Callable[[Row], bool], hit: Callable[[Row], bool]) -> tuple[int, int]:
    sel = [r for r in rows if pick(r)]
    return sum(1 for r in sel if hit(r)), len(sel)


def _expects(reason: str) -> Callable[[Row], bool]:
    return lambda r: r["hard_reason_expected"] == reason


def _removed_for(reason: str) -> Callable[[Row], bool]:
    return lambda r: bool(r["m_remove"] and reason in r["m_reasons"])


def _reports(reason: str) -> Callable[[Row], bool]:
    return lambda r: reason in r["m_reasons"]


def metrics(rows: list[Row]) -> dict[str, tuple[int, int] | tuple[float, int]]:
    """metric -> (hits, total). `tag_jaccard_mean` is (mean, total) and has no interval."""
    out: dict[str, Any] = {}
    keep = lambda r: r["expected_outcome"] == "keep"  # noqa: E731
    out["kept_correct_recall"] = _ratio(rows, keep, lambda r: not r["m_remove"])
    out["wrong_reject_rate"] = _ratio(rows, keep, lambda r: r["m_remove"])
    kept = _kept(rows)
    if any(r["m_uncertain"] is not None for r in rows):
        out["uncertain_share_of_kept"] = _ratio(
            kept, lambda r: r["m_uncertain"] is not None, lambda r: bool(r["m_uncertain"])
        )
    hard = lambda r: r["expected_outcome"] in ("invalid", "non_image")  # noqa: E731
    out["hard_defect_removed_any"] = _ratio(rows, hard, lambda r: r["m_remove"])
    for reason in HARD_REASONS:
        out[f"hard_reason_recall:{reason}"] = _ratio(rows, _expects(reason), _removed_for(reason))
        out[f"hard_reason_precision:{reason}"] = _ratio(rows, _reports(reason), _expects(reason))

    def tagged(r: Row) -> bool:
        return bool(r["expected_outcome"] == "keep" and r["expected_tags"] and not r["m_remove"])

    def exact(r: Row) -> bool:
        return {fold(t) for t in r["m_tags"]} == {fold(t) for t in r["expected_tags"]}

    out["tag_exact_match"] = _ratio(rows, tagged, exact)
    sel = [r for r in rows if tagged(r)]
    jac = [
        len(a & b) / len(a | b)
        for r in sel
        if (a := {fold(t) for t in r["m_tags"]}) | (b := {fold(t) for t in r["expected_tags"]})
    ]
    out["tag_jaccard_mean"] = (sum(jac) / len(jac) if jac else 0.0, len(jac))
    off_kept = lambda r: construction_negative(r) and not r["m_remove"]  # noqa: E731
    out["off_topic_kept_with_folder_tag"] = _ratio(
        rows,
        off_kept,
        lambda r: bool({fold(t) for t in r["m_tags"]} & {fold(t) for t in r["folder_concept_tags"]}),
    )
    out["off_topic_removed_share"] = _ratio(rows, construction_negative, lambda r: r["m_remove"])
    out["off_topic_rows_left_out_key_says_present"] = _ratio(
        rows, lambda r: bool(r["off_topic"]), key_says_folder_present
    )
    nofolder = lambda r: r["source_mode"] == "free_style" or r["folder_name"] == ""  # noqa: E731
    out["no_concept_tags_empty"] = _ratio(kept, nofolder, lambda r: not r["m_tags"])
    out["soft_edit_removed_share"] = _ratio(rows, lambda r: r["soft_edit"], lambda r: r["m_remove"])
    groups: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        if r["near_dup_group"]:
            groups[r["near_dup_group"]].append(r)
    full = [g for g in groups.values() if len(g) >= 2]
    out["near_dup_group_all_removed"] = (sum(1 for g in full if all(r["m_remove"] for r in g)), len(full))
    return out


def slice_rows(rows: list[Row]) -> Iterable[tuple[str, str, list[Row]]]:
    yield "overall", "all", rows
    for kind, key in (
        ("source", "source_id"),
        ("defect", "defect"),
        ("folder_name_kind", "folder_name_kind"),
    ):
        for v in sorted({r[key] for r in rows}):
            yield kind, str(v), [r for r in rows if r[key] == v]
    yield "seen_by_earlier_fits", "seen", [r for r in rows if r["seen_by_earlier_fits"]]
    yield "seen_by_earlier_fits", "unseen", [r for r in rows if not r["seen_by_earlier_fits"]]
    ops = sorted({op for r in rows for op in r["edit_ops"]})
    for op in ops:
        yield "edit_op", op, [r for r in rows if op in r["edit_ops"]]
    for c in sorted({r["edit_count"] for r in rows}):
        yield "edit_count", str(c), [r for r in rows if r["edit_count"] == c]


def score_rows(rows: list[Row], cfg: Mapping[str, Any]) -> list[dict[str, Any]]:
    table: list[dict[str, Any]] = []
    targets = cfg["targets"]
    for kind, name, subset in slice_rows(rows):
        for metric, (a, n) in metrics(subset).items():
            is_mean = metric == "tag_jaccard_mean"
            lo, hi = (None, None) if is_mean else wilson(int(a), n, cfg["confidence"])
            value = float(a) if is_mean else (a / n if n else None)
            target = targets.get(metric) if kind == "overall" else None
            status = (
                "no_rows"
                if n == 0
                else "no_target"
                if target is None
                else "below_target"
                if value is not None and value < target
                else "meets_target"
            )
            table.append(
                {"slice_kind": kind, "slice": name, "metric": metric, "k": None if is_mean else int(a), "n": n,
                 "value": value, "ci_low": lo, "ci_high": hi, "target": target, "status": status}
            )  # fmt: skip
    return table


def wrong_rejects(rows: list[Row]) -> list[dict[str, Any]]:
    return [
        {
            "relative_path": r["relative_path"], "source_id": r["source_id"], "true_topic": r["true_topic"],
            "seen_by_earlier_fits": r["seen_by_earlier_fits"], "edit_ops": r["edit_ops"], "defect": r["defect"],
            "reasons": r["m_reasons"], "outcome": r["m_outcome"], "certainty": r["certainty"], "split": r["split"],
        }
        for r in rows
        if r["expected_outcome"] == "keep" and r["m_remove"]
    ]  # fmt: skip


def _fmt(row: Mapping[str, Any]) -> str:
    if row["n"] == 0:
        return "no rows"
    v = row["value"]
    if row["ci_low"] is None:
        return f"{v:.3f} (mean over {row['n']})"
    return f"{v:.3f} ({row['k']}/{row['n']}, 95% CI {row['ci_low']:.3f}-{row['ci_high']:.3f})"


def _names(rows: Sequence[Mapping[str, Any]], seen: bool) -> str:
    """The datasets (and the gold copy) of the scored rows whose `seen_by_earlier_fits` is `seen`, from the rows."""
    names = sorted({str(r["source_dataset"]) for r in rows if bool(r["seen_by_earlier_fits"]) is seen})
    return ", ".join(names) or "none"


def report_markdown(
    split: str,
    scored: list[Row],
    stats: Mapping[str, Any],
    table: list[dict[str, Any]],
    wrongs: list[dict[str, Any]],
    cfg: Mapping[str, Any],
    n_labels: int,
) -> str:
    lines = [f"# E2E large corpus score ({split})", ""]
    lines += [
        f"- Split scored: **{split}**"
        + (
            "; the calibration split is fit data, so these numbers are optimistic"
            if split != "held_out"
            else ""
        ),
        f"- Label rows in this split: {n_labels}; scored (joined to a manifest row): {len(scored)}",
        f"- Join: {stats['matched_full']} by full path, {stats['matched_in_source']} by path inside the source",
        f"- Not scored: {len(stats['label_rows_without_manifest_row'])} label rows have no manifest row; {len(stats['manifest_unmatched'])} manifest rows match no label row at all; {stats['manifest_other_split']} manifest rows belong to another split (left out on purpose); {len(stats['manifest_ambiguous'])} ambiguous; {len(stats['manifest_duplicates'])} duplicate",
        f"- Confidence: Wilson {int(cfg['confidence'] * 100)}%; slices seen by earlier fits (optimistic): {_names(scored, True)}; unseen: {_names(scored, False)} (from the label rows' `seen_by_earlier_fits`)",
        f"- Off-topic metrics: {CONSTRUCTION_NEGATIVE_NOTE}; {sum(1 for r in scored if r['off_topic'] and key_says_folder_present(r))} of {sum(1 for r in scored if r['off_topic'])} scored off-topic rows were left out",
        "",
        "## Metrics below their target",
    ]
    below = [r for r in table if r["status"] == "below_target"]
    lines += [
        f"- **{r['slice_kind']}={r['slice']} {r['metric']}**: {_fmt(r)} < target {r['target']}" for r in below
    ] or ["- none (only metrics with a defined target are checked)"]
    lines += ["", "## Overall", "", "| metric | value | target | status |", "|---|---|---|---|"]
    lines += [
        f"| {r['metric']} | {_fmt(r)} | {r['target'] if r['target'] is not None else '-'} | {r['status']} |"
        for r in table
        if r["slice_kind"] == "overall"
    ]
    lines += ["", "## Wrong rejects (keep expected, manifest removed)", "", f"Total: **{len(wrongs)}**"]
    by_reason: dict[str, int] = defaultdict(int)
    for w in wrongs:
        by_reason[",".join(sorted(w["reasons"])) or "(no reason code)"] += 1
    lines += [f"- {k}: {v}" for k, v in sorted(by_reason.items(), key=lambda t: -t[1])]
    shown = wrongs[: cfg["max_listed"]]
    lines += [
        f"- `{w['relative_path']}` [{w['source_id']}; {w['true_topic']}; edits {w['edit_ops']}; {','.join(w['reasons'])}]"
        for w in shown
    ]
    if len(wrongs) > len(shown):
        lines.append(f"- ... {len(wrongs) - len(shown)} more: all rows are in wrong_rejects.parquet")
    lines += [
        "",
        "## Slices (every slice is in score_metrics.parquet)",
        "",
        "| slice | kept_correct_recall | wrong_reject_rate | hard_defect_removed_any |",
        "|---|---|---|---|",
    ]
    keys = sorted({(r["slice_kind"], r["slice"]) for r in table if r["slice_kind"] != "overall"})
    idx = {(r["slice_kind"], r["slice"], r["metric"]): r for r in table}
    for k in keys:
        lines.append(
            "| "
            + f"{k[0]}={k[1]} | "
            + " | ".join(
                _fmt(idx[(k[0], k[1], m)])
                for m in ("kept_correct_recall", "wrong_reject_rate", "hard_defect_removed_any")
            )
            + " |"
        )
    lines += ["", "## Rows that could not be scored"]
    miss = stats["label_rows_without_manifest_row"]
    lines += [
        f"- label rows with no manifest row: {len(miss)} (first: {miss[:5]}); full list in unscored.parquet"
    ]
    lines += [
        f"- manifest rows with no label row at all: {len(stats['manifest_unmatched'])} (first: {stats['manifest_unmatched'][:5]})"
    ]
    lines += ["", "## Not scorable from the manifest", *[f"- {x}" for x in NOT_SCORABLE]]
    lines += [
        "",
        "Near-duplicate cluster accuracy: the manifest carries no cluster column, so only `near_dup_group_all_removed` (a group with every member removed) is computed; pairwise precision and recall are not scorable here.",
    ]
    return "\n".join(lines) + "\n"


def score(
    labels_path: Path, manifest_path: Path, split: str, out: Path, targets_path: Path
) -> dict[str, Any]:
    if split not in SPLITS:
        raise SpecError(f"--split must be one of {list(SPLITS)}")
    cfg = load_targets(targets_path)
    labels = pq.read_table(labels_path).to_pylist()
    in_split = labels if split == "all" else [r for r in labels if r["split"] == split]
    manifest = pq.read_table(manifest_path).to_pylist()
    scored, stats = join(labels, manifest, split)
    # a manifest row of the other split is not an error: it is reported as unmatched for this split
    table = score_rows(scored, cfg)
    wrongs = wrong_rejects(scored)
    out.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(table), out / "score_metrics.parquet")
    pq.write_table(pa.Table.from_pylist(wrongs, schema=pa.schema([
        ("relative_path", pa.string()), ("source_id", pa.string()), ("true_topic", pa.string()),
        ("seen_by_earlier_fits", pa.bool_()), ("edit_ops", pa.list_(pa.string())), ("defect", pa.string()),
        ("reasons", pa.list_(pa.string())), ("outcome", pa.string()), ("certainty", pa.string()), ("split", pa.string()),
    ])), out / "wrong_rejects.parquet")  # fmt: skip
    pq.write_table(
        pa.Table.from_pylist(
            [
                {"relative_path": p, "why": "label row has no manifest row"}
                for p in stats["label_rows_without_manifest_row"]
            ]
            + [
                {"relative_path": p, "why": "manifest row matches no label row"}
                for p in stats["manifest_unmatched"]
            ]
            + [
                {"relative_path": p, "why": "manifest row path is ambiguous across sources"}
                for p in stats["manifest_ambiguous"]
            ]
            + [{"relative_path": p, "why": "duplicate manifest row"} for p in stats["manifest_duplicates"]],
            schema=pa.schema([("relative_path", pa.string()), ("why", pa.string())]),
        ),
        out / "unscored.parquet",
    )
    (out / "score_report.md").write_text(
        report_markdown(split, scored, stats, table, wrongs, cfg, len(in_split)), encoding="utf-8"
    )
    summary = {"split": split, "label_rows": len(in_split), "scored": len(scored), "wrong_rejects": len(wrongs),
               "below_target": sum(1 for r in table if r["status"] == "below_target")}  # fmt: skip
    (out / "score_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary
