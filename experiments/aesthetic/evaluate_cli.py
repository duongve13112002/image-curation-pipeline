"""Evaluate a Parquet score table with explicit run provenance metadata."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from .evidence import ImageScore, build_evidence, write_run_evidence
from .flag_fit import FIT_FROM_TUNE
from .flag_fit_cli import flag_fit_section, read_flag_fit_report
from .locking import file_digest
from .score_table import assert_dataset_identities_unique, read_score_table, unchanged


def assert_scores_in_test_split(score_rows: list[dict[str, Any]], dataset_rows: list[dict[str, Any]]) -> None:
    """The evaluated identities must be test rows with the dataset's own human scores, so a tune table (or a train
    one) copied over `paths.score_table` can never be reported as held-out test figures. A subset, not equality: the
    VLM route scores the seeded `vlm.sample` of the test split."""
    assert_dataset_identities_unique(dataset_rows)
    test = {row["identity"]: row["score"] for row in dataset_rows if row["split"] == "test"}
    scored = [row["identity"] for row in score_rows]
    if (
        not scored
        or any(not isinstance(name, str) or not name for name in scored)
        or len(set(scored)) != len(scored)
    ):
        raise ValueError("score identities must be unique and nonempty")
    if any(name not in test for name in scored):
        raise ValueError("scored identities are not all in the test split")
    if any(row["human"] != test[row["identity"]] for row in score_rows):
        raise ValueError("score table human scores differ from the dataset table")


def evaluate_profile(profile: dict[str, Any], project_root: Path, profile_path: Path) -> Path:
    """Evaluate scored rows and persist evidence bound to profile and input hashes."""
    source = profile["paths"]["score_table"]
    chunk_bytes = profile["download"]["chunk_bytes"]
    loaded = read_score_table(profile, profile_path, source)
    run, artifacts = loaded.run, loaded.artifact_sha256
    dataset_path = Path(profile["paths"]["dataset_table"])
    if dataset_path.is_symlink() or not dataset_path.is_file():
        raise ValueError("dataset table is missing or linked")
    dataset_hash = file_digest(dataset_path, chunk_bytes)
    dataset = pq.read_table(dataset_path)
    if set(dataset.column_names) != {"identity", "relative_path", "score", "split", "group"}:
        raise ValueError("dataset table columns are invalid")
    assert_scores_in_test_split(loaded.table.to_pylist(), dataset.to_pylist())
    rows = [
        ImageScore(row["identity"], row["human"], row["predicted"], row["group"])
        for row in loaded.table.to_pylist()
    ]
    metrics = profile["metrics"]
    fit_report: tuple[dict[str, Any], str] | None = None
    rank_only = (
        "rank_only" in metrics
    )  # validated by `load_profile`: no cut, no flag_fit, a label and a commit
    human_low_cut = None if rank_only else metrics["human_low_cut"]
    flag_cut = None if rank_only else metrics["flag_cut"]
    if flag_cut == FIT_FROM_TUNE:
        fit_report = read_flag_fit_report(profile, loaded.profile_sha256, artifacts, run["candidate"])
        if fit_report[0]["dataset_sha256"] != dataset_hash:  # the cut was fitted on another dataset table
            raise ValueError("flag_fit report was fitted on a different dataset table; run fit-flag again")
        flag_cut = fit_report[0]["flag_cut"]
    report = build_evidence(
        rows,
        **{
            key: run[key]
            for key in ("candidate", "leak", "leak_source", "elapsed_seconds", "peak_vram_bytes")
        },
        human_low_cut=human_low_cut,
        flag_cut=flag_cut,
    )
    if rank_only:
        report["cut_metrics"] = "not_applicable"
        report["evidence_label"] = metrics["evidence_label"]
        report["label_source_commit"] = metrics["label_source_commit"]
    if run["unscored_images"] != report["unscored_count"] or run["parse_failures"] > run["unscored_images"]:
        raise ValueError("score table counters do not match its rows")
    if (
        not unchanged(source, profile_path, loaded, chunk_bytes)
        or file_digest(dataset_path, chunk_bytes) != dataset_hash
    ):
        raise ValueError("evaluation input changed while reading")
    if fit_report is not None:
        scored = [(row.human, row.predicted) for row in rows if row.predicted is not None]
        report["flag_fit"] = flag_fit_section(
            fit_report[0], fit_report[1], [human for human, _ in scored], [value for _, value in scored]
        )
    report["score_table_sha256"] = loaded.source_sha256
    report["score_input_sha256"] = run["input_sha256"]
    report["parse_failures"] = run["parse_failures"]
    report["reported_unscored_images"] = run["unscored_images"]
    report["warnings"] = run["warnings"]
    if "head_binding" in run:  # a head fitted on another dataset: name both sides (decision 352)
        report["head_binding"] = run["head_binding"]
    report["artifact_hash_scope"] = "declared manifest pins; artifact files not verified by evaluation"
    return write_run_evidence(
        project_root,
        profile["paths"]["evidence_report"].name,
        report,
        profile_sha256=loaded.profile_sha256,
        artifact_sha256=artifacts,
    )
