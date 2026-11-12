"""The evidence report of a fit run (decision 71): data, metric, interval, chosen value, written below the project root.

Files in `<fit.report_root>/<run_id>/`: `fit_evidence.md` (for the PM), `fit_result.json` (every result, machine readable),
one Parquet per experiment with its candidate curve (`curve_<name>.parquet`) and per exported table
(`<table>.parquet`, for example the unlabelled pairs of the near-duplicate fits). All writes go to a temporary name and
are renamed, so a killed run leaves no half-written report.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from .errors import FitConfigError
from .result import FitResult
from .settings import FitSettings

REPORT_MD = "fit_evidence.md"  # protocol-bound: file names of the report directory
REPORT_JSON = "fit_result.json"


def report_dir(project_root: Path, report_root: str, run_id: str) -> Path:
    """`<project root>/<report_root>/<run_id>`, links resolved, refused when it leaves the project root."""
    if not run_id or any(c in run_id for c in "/\\") or run_id in (".", ".."):
        raise FitConfigError(f"run id {run_id!r} must be one plain path component")
    root = project_root.resolve()
    target = (root / report_root / run_id).resolve()
    if root != target and root not in target.parents:
        raise FitConfigError(f"fit.report_root {report_root!r} resolves outside the project root")
    return target


def _atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _parquet(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    tmp = path.with_name(path.name + ".part")
    pq.write_table(pa.Table.from_pylist([dict(r) for r in rows]), tmp)
    os.replace(tmp, path)


def _fmt(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.4f}"


def render_markdown(
    results: Sequence[FitResult],
    *,
    run_id: str,
    config_hash: str,
    settings: FitSettings,
    info: Mapping[str, Any],
    overlay: str,
) -> str:
    out: list[str] = [
        f"# Fit evidence, run {run_id}",
        "",
        "Fits on gold only (no silver labels, no model call); fitted on `dev`, confirmed on `test`; origin `dev`: "
        "values serve dev runs only (decisions 55, 61, 71).",
        "",
        f"- Profile hash: `{config_hash}`; overlay written: `{overlay}`",
        f"- Interval: {settings.interval_method}, confidence {settings.confidence}; confirmation rule `{settings.confirm}`; "
        f"recall target {settings.recall_target}, review budget {settings.review_budget_fraction}",
        f"- Gold fingerprint(s): {', '.join(f'`{f}`' for f in info.get('gold_fingerprints', [])) or 'none'}; "
        f"split strategy: {', '.join(info.get('split_strategies', [])) or 'none'}",
        "- Scenarios: " + (", ".join(f"`{s}` ({k})" for s, k in info.get("scenarios", {}).items()) or "none"),
    ]
    for key, label in (
        ("ignored_scenarios", "Ignored (kind not used by these fits)"),
        ("skipped_scenarios", "Skipped (no structure)"),
    ):
        if info.get(key):
            out.append(f"- {label}: {', '.join(f'`{s}`' for s in info[key])}")
    out += ["", "| Experiment | Status | Values |", "|---|---|---|"]
    for r in results:
        values = ", ".join(f"`{k}` = {json.dumps(v)}" for k, v in r.values.items()) or "sentinel stays"
        out.append(f"| `{r.name}` | {r.status} | {values} |")
    for r in results:
        out += ["", f"## `{r.name}`", "", f"- Status: **{r.status}**", f"- Reason: {r.reason}"]
        if r.values:
            out.append("- Chosen: " + ", ".join(f"`{k}` = {json.dumps(v)}" for k, v in r.values.items()))
        if r.target:
            out.append("- Targets (from the profile): " + json.dumps(dict(r.target), sort_keys=True))
        if r.counts:
            out.append("- Counts: " + json.dumps(dict(r.counts), sort_keys=True))
        if r.metrics:
            out += [
                "",
                f"| Metric | Split | k / n | Rate | {settings.interval_method} {round(settings.confidence * 100, 2):g}% interval |",
                "|---|---|---|---|---|",
            ]
            for m in r.metrics:
                out.append(
                    f"| {m.name} | {m.split} | {m.k} / {m.n} | {_fmt(m.rate)} | [{_fmt(m.lower)}, {_fmt(m.upper)}] |"
                )
        for note in r.notes:
            out.append(f"- Note: {note}")
        if r.curve:
            out.append(f"- Candidate curve: `curve_{r.name}.parquet` ({len(r.curve)} rows)")
        for table, rows in r.tables.items():
            out.append(f"- Table `{table}.parquet` ({len(rows)} rows)")
    out += [
        "",
        "## Limits",
        "",
        "- Gold holds clean, hand-sorted images only: technical cuts are bounded, not proven right; "
        "`start_retained` means not contradicted by gold.",
        "- Unlabelled audit pairs count as false merges (conservative); pairs across split sides or with a content "
        "the key does not name are excluded and counted.",
        "- Class sizes are small: read each interval before trusting a value outside the dev machine.",
        "",
    ]
    return "\n".join(out)


def write_report(
    directory: Path,
    results: Sequence[FitResult],
    *,
    run_id: str,
    config_hash: str,
    settings: FitSettings,
    info: Mapping[str, Any],
    overlay: str,
) -> list[Path]:
    """Write the report files; returns the paths written (the markdown report first)."""
    written: list[Path] = []
    md = directory / REPORT_MD
    _atomic(
        md,
        render_markdown(
            results, run_id=run_id, config_hash=config_hash, settings=settings, info=info, overlay=overlay
        ).encode("utf-8"),
    )
    written.append(md)
    summary = {
        "run_id": run_id,
        "config_hash": config_hash,
        "info": dict(info),
        "results": [r.to_json() for r in results],
    }
    js = directory / REPORT_JSON
    _atomic(js, json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8"))
    written.append(js)
    for r in results:
        if r.curve:
            p = directory / f"curve_{r.name}.parquet"
            _parquet(p, r.curve)
            written.append(p)
    exported: dict[str, list[Mapping[str, Any]]] = {}
    for r in results:
        for table, rows in r.tables.items():
            exported.setdefault(table, []).extend(rows)
    for table, table_rows in exported.items():
        p = directory / f"{table}.parquet"
        _parquet(p, table_rows)
        written.append(p)
    return written
