"""Evaluate a Parquet score table with explicit run provenance metadata."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .evidence import ImageScore, build_evidence, write_run_evidence
from .flag_fit import FIT_FROM_TUNE
from .flag_fit_cli import flag_fit_section, read_flag_fit_report
from .score_table import read_score_table, unchanged


def evaluate_profile(profile: dict[str, Any], project_root: Path, profile_path: Path) -> Path:
    """Evaluate scored rows and persist evidence bound to profile and input hashes."""
    source = profile["paths"]["score_table"]
    chunk_bytes = profile["download"]["chunk_bytes"]
    loaded = read_score_table(profile, profile_path, source)
    run, artifacts = loaded.run, loaded.artifact_sha256
    rows = [
        ImageScore(row["identity"], row["human"], row["predicted"], row["group"])
        for row in loaded.table.to_pylist()
    ]
    metrics = profile["metrics"]
    fit_report: tuple[dict[str, Any], str] | None = None
    flag_cut = metrics["flag_cut"]
    if flag_cut == FIT_FROM_TUNE:
        fit_report = read_flag_fit_report(profile, loaded.profile_sha256, artifacts, run["candidate"])
        flag_cut = fit_report[0]["flag_cut"]
    report = build_evidence(
        rows,
        **{
            key: run[key]
            for key in ("candidate", "leak", "leak_source", "elapsed_seconds", "peak_vram_bytes")
        },
        human_low_cut=metrics["human_low_cut"],
        flag_cut=flag_cut,
    )
    if run["unscored_images"] != report["unscored_count"] or run["parse_failures"] > run["unscored_images"]:
        raise ValueError("score table counters do not match its rows")
    if not unchanged(source, profile_path, loaded, chunk_bytes):
        raise ValueError("evaluation input changed while reading")
    if fit_report is not None:
        scored = [row for row in rows if row.predicted is not None]
        report["flag_fit"] = flag_fit_section(
            fit_report[0],
            fit_report[1],
            [row.human for row in scored],
            [row.predicted for row in scored if row.predicted is not None],
        )
    report["score_table_sha256"] = loaded.source_sha256
    report["score_input_sha256"] = run["input_sha256"]
    report["parse_failures"] = run["parse_failures"]
    report["reported_unscored_images"] = run["unscored_images"]
    report["warnings"] = run["warnings"]
    report["artifact_hash_scope"] = "declared manifest pins; artifact files not verified by evaluation"
    return write_run_evidence(
        project_root,
        profile["paths"]["evidence_report"].name,
        report,
        profile_sha256=loaded.profile_sha256,
        artifact_sha256=artifacts,
    )
