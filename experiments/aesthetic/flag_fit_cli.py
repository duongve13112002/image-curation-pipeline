"""`fit-flag`: fit the recall-first flag cut on tune scores and read the report back in `evaluate`."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from .evidence import write_run_evidence
from .flag_fit import FIT_FROM_TUNE, FlagFit, FlagFitRefused, fit_flag_cut, wilson_interval
from .locking import file_digest
from .score_table import assert_dataset_identities_unique, read_score_table, unchanged

REPORT_KEYS = {
    "kind",
    "candidate",
    "leak",
    "leak_source",
    "human_low_cut",
    "target_recall",
    "max_flag_rate",
    "fit_split",
    "flag_cut",
    "tune",
    "sensitivity",
    "score_table_sha256",
    "score_input_sha256",
    "dataset_sha256",
    "warnings",
    "caveats",
    "profile_sha256",
    "artifact_sha256",
}
# Protocol-bound: the tune score table is a sibling of `paths.score_table` (written by `score --split tune`).
TUNE_SUFFIX = ".tune"
_CAVEATS = [
    "tune rows may have been used by the candidate for model selection or training; see leak and leak_source",
    "tune recall is an in-sample estimate; the test recall in the evaluate report is the held-out figure",
]


def tune_score_table(score_table: Path) -> Path:
    return score_table.with_name(f"{score_table.stem}{TUNE_SUFFIX}{score_table.suffix}")


def _fit_block(profile: dict[str, Any]) -> dict[str, Any]:
    metrics = profile["metrics"]
    if (
        metrics.get("flag_cut") != FIT_FROM_TUNE or "flag_fit" not in metrics
    ):  # a rank-only profile has no cut
        raise ValueError(f"profile metrics.flag_cut must be {FIT_FROM_TUNE!r} with a flag_fit block")
    block: dict[str, Any] = metrics["flag_fit"]
    return block


def assert_scores_cover_tune_split(
    score_rows: list[dict[str, Any]], dataset_rows: list[dict[str, Any]]
) -> None:
    """The scored identities must be exactly the tune split (so disjoint from train and test).

    Kept in one function: a later sample mode (a tune subset scored inside a call budget) replaces only this
    check, never the fit rule.
    """
    assert_dataset_identities_unique(dataset_rows)
    tune = {row["identity"]: row["score"] for row in dataset_rows if row["split"] == "tune"}
    scored = [row["identity"] for row in score_rows]
    if any(not isinstance(name, str) or not name for name in scored) or len(set(scored)) != len(scored):
        raise ValueError("score identities must be unique and nonempty")
    if set(scored) != set(tune):
        raise ValueError("scored identities are not exactly the tune split")
    if any(row["human"] != tune[row["identity"]] for row in score_rows):
        raise ValueError("score table human scores differ from the dataset table")


def _stats(fit: FlagFit) -> dict[str, Any]:
    data = asdict(fit)
    data["recall_wilson95"] = list(fit.recall_wilson95)
    return data


def fit_flag_profile(profile: dict[str, Any], project_root: Path, profile_path: Path) -> Path:
    """Fit the cut on the tune score table and persist a profile- and table-bound report."""
    block = _fit_block(profile)
    hlc = profile["metrics"]["human_low_cut"]
    chunk = profile["download"]["chunk_bytes"]
    source = tune_score_table(Path(profile["paths"]["score_table"]))
    loaded = read_score_table(profile, profile_path, source)
    rows = loaded.table.to_pylist()
    if loaded.run["unscored_images"] or any(row["predicted"] is None for row in rows):
        raise ValueError("unscored tune rows cannot be fitted")
    dataset_path = Path(profile["paths"]["dataset_table"])
    if dataset_path.is_symlink() or not dataset_path.is_file():
        raise ValueError("dataset table is missing or linked")
    dataset = pq.read_table(dataset_path)
    if set(dataset.column_names) != {"identity", "relative_path", "score", "split", "group"}:
        raise ValueError("dataset table columns are invalid")
    dataset_hash = file_digest(dataset_path, chunk)
    assert_scores_cover_tune_split(rows, dataset.to_pylist())
    human, predicted = [row["human"] for row in rows], [row["predicted"] for row in rows]
    fit = fit_flag_cut(
        human,
        predicted,
        human_low_cut=hlc,
        target_recall=block["target_recall"],
        max_flag_rate=block["max_flag_rate"],
    )
    sensitivity: list[dict[str, Any]] = []
    for target in block["sensitivity_targets"]:
        try:
            other = fit_flag_cut(
                human,
                predicted,
                human_low_cut=hlc,
                target_recall=target,
                max_flag_rate=block["max_flag_rate"],
            )
        except FlagFitRefused as error:
            sensitivity.append({"target_recall": target, "refused": str(error)})
        else:
            sensitivity.append({"target_recall": target, **_stats(other)})
    if not unchanged(source, profile_path, loaded, chunk) or file_digest(dataset_path, chunk) != dataset_hash:
        raise ValueError("fit input changed while reading")
    report = {
        "kind": "flag_fit",
        "candidate": loaded.run["candidate"],
        "leak": loaded.run["leak"],
        "leak_source": loaded.run["leak_source"],
        "human_low_cut": hlc,
        "target_recall": block["target_recall"],
        "max_flag_rate": block["max_flag_rate"],
        "fit_split": block["fit_split"],
        "flag_cut": fit.cut,
        "tune": _stats(fit),
        "sensitivity": sensitivity,
        "score_table_sha256": loaded.source_sha256,
        "score_input_sha256": loaded.run["input_sha256"],
        "dataset_sha256": dataset_hash,
        "warnings": loaded.run["warnings"],
        "caveats": _CAVEATS,
    }
    return write_run_evidence(
        project_root,
        block["report"].name,
        report,
        profile_sha256=loaded.profile_sha256,
        artifact_sha256=loaded.artifact_sha256,
    )


def _reject_constant(name: str) -> Any:
    raise ValueError(f"report contains non-finite constant {name}")


def read_flag_fit_report(
    profile: dict[str, Any], profile_sha256: str, artifact_sha256: dict[str, str], candidate: str
) -> tuple[dict[str, Any], str]:
    """Load the report named by the profile; refuse any mismatch with this profile, pins or candidate."""
    block = _fit_block(profile)
    path: Path = block["report"]
    if path.is_symlink() or not path.is_file():
        raise ValueError("flag_fit report is missing or linked; run fit-flag first")
    raw = path.read_bytes()
    try:
        report = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    except (ValueError, UnicodeDecodeError):
        raise ValueError("flag_fit report is not valid JSON") from None
    if not isinstance(report, dict) or set(report) != REPORT_KEYS or report["kind"] != "flag_fit":
        raise ValueError("flag_fit report has an invalid shape")
    expected = {
        "profile_sha256": profile_sha256,
        "artifact_sha256": artifact_sha256,
        "candidate": candidate,
        "human_low_cut": profile["metrics"]["human_low_cut"],
        "target_recall": block["target_recall"],
        "max_flag_rate": block["max_flag_rate"],
        "fit_split": block["fit_split"],
    }
    if any(report[key] != value for key, value in expected.items()):
        raise ValueError("flag_fit report does not match the current profile, pins and candidate")
    cut = report["flag_cut"]
    if type(cut) not in (int, float) or not math.isfinite(cut):
        raise ValueError("flag_fit report cut is invalid")
    return report, hashlib.sha256(raw).hexdigest()


def flag_fit_section(
    report: dict[str, Any],
    report_sha256: str,
    human: list[float],
    predicted: list[float],
) -> dict[str, Any]:
    """Held-out (test) recall, precision and flag rate at the fitted cut, next to the tune figures."""
    cut, hlc, target = report["flag_cut"], report["human_low_cut"], report["target_recall"]
    low = [y for x, y in zip(human, predicted, strict=True) if x <= hlc]
    caught = sum(y <= cut for y in low)
    flagged = sum(y <= cut for y in predicted)
    test: dict[str, Any] = {
        "low_count": len(low),
        "scored": len(predicted),
        "flagged": flagged,
        "caught_low": caught,
        "recall": caught / len(low) if low else None,
        "precision": caught / flagged if flagged else None,
        "flag_rate": flagged / len(predicted) if predicted else None,
        "recall_wilson95": list(wilson_interval(caught, len(low))) if low else None,
        "recall_gap_to_target": caught / len(low) - target if low else None,
    }
    return {
        "report_sha256": report_sha256,
        "flag_cut": cut,
        "target_recall": target,
        "max_flag_rate": report["max_flag_rate"],
        "tune": report["tune"],
        "test": test,
    }
