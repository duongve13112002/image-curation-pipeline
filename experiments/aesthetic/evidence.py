"""Build a descriptive evidence record from scored images and explicit provenance."""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .bias import group_metrics, group_rank_metrics
from .metrics import evaluate, mean_cost_per_image, rank_metrics


@dataclass(frozen=True)
class ImageScore:
    identity: str
    human: float
    predicted: float | None
    group: str


def build_evidence(
    rows: list[ImageScore],
    *,
    candidate: str,
    leak: str,
    leak_source: str,
    elapsed_seconds: float,
    peak_vram_bytes: int,
    human_low_cut: float | None,
    flag_cut: float | None,
) -> dict[str, Any]:
    """Both cuts give the cut metrics; both `None` is rank-only (no cut keys, no placeholder numbers)."""
    if (human_low_cut is None) != (flag_cut is None):
        raise ValueError("both cuts or neither (rank-only) are required")
    if not rows or not candidate or not leak_source or leak not in {"yes", "no", "unknown"}:
        raise ValueError("candidate, provenance and image rows are required")
    if type(peak_vram_bytes) is not int or peak_vram_bytes < 0:
        raise ValueError("peak VRAM must be nonnegative")
    if not math.isfinite(elapsed_seconds) or elapsed_seconds < 0:
        raise ValueError("elapsed time must be finite and nonnegative")
    identities = [row.identity for row in rows]
    if len(set(identities)) != len(rows) or any(not identity for identity in identities):
        raise ValueError("image identities must be present and unique")
    if any(not row.group or not math.isfinite(row.human) for row in rows):
        raise ValueError("human scores and group labels are required")
    scored = [row for row in rows if row.predicted is not None]
    human = [row.human for row in scored]
    predicted = [row.predicted for row in scored if row.predicted is not None]
    groups = [row.group for row in scored]
    metrics = None
    breakdown: dict[str, Any] = {}
    if human_low_cut is None or flag_cut is None:
        if len(scored) >= 2:
            metrics = asdict(rank_metrics(human, predicted))
            breakdown = {
                name: asdict(result) if result is not None else None
                for name, result in group_rank_metrics(human, predicted, groups).items()
            }
        elif scored:
            group_rank_metrics(human, predicted, groups)
            breakdown = {groups[0]: None}
    elif len(scored) >= 2:
        metrics = asdict(evaluate(human, predicted, human_low_cut=human_low_cut, flag_cut=flag_cut))
        breakdown = {
            name: asdict(result) if result is not None else None
            for name, result in group_metrics(
                human, predicted, groups, human_low_cut=human_low_cut, flag_cut=flag_cut
            ).items()
        }
    elif scored:
        # Validate singleton scores and cutoffs using the same contract.
        group_metrics(human, predicted, groups, human_low_cut=human_low_cut, flag_cut=flag_cut)
        breakdown = {groups[0]: None}
    elif not math.isfinite(human_low_cut) or not math.isfinite(flag_cut):
        raise ValueError("cutoffs must be finite")
    return {
        "candidate": candidate,
        "leak": leak,
        "leak_source": leak_source,
        "image_count": len(rows),
        "scored_count": len(scored),
        "unscored_count": len(rows) - len(scored),
        "wall_seconds_per_image": mean_cost_per_image(elapsed_seconds, len(rows)),
        "peak_vram_bytes": peak_vram_bytes,
        "metrics": metrics,
        "group_metrics": breakdown,
        "group_audit_method": "per supplied attribute or theme; descriptive, not a demographic inference",
    }


def write_evidence(project_root: Path, filename: str, report: dict[str, Any]) -> Path:
    """Write a new report under the existing experiment evidence directory."""
    root = project_root.resolve(strict=True)
    evidence_dir = root / "evidence"
    requested_dir = evidence_dir / "aesthetic"
    if evidence_dir.is_symlink() or requested_dir.is_symlink():
        raise ValueError("evidence directory is a symlink")
    directory = requested_dir.resolve(strict=True)
    if not directory.is_relative_to(root) or not directory.is_dir():
        raise ValueError("evidence directory escapes project root")
    if not filename or filename in {".", ".."} or any(c in filename for c in '/\\:*?"<>|'):
        raise ValueError("report filename must be a single path component")
    target = directory / filename
    if target.is_symlink():
        raise ValueError("report target is a symlink")
    encoded = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    with target.open("x", encoding="utf-8", newline="\n") as output:
        output.write(encoded)
    return target


def write_run_evidence(
    project_root: Path,
    filename: str,
    report: dict[str, Any],
    *,
    profile_sha256: str,
    artifact_sha256: dict[str, str],
) -> Path:
    """Bind an evidence record to its validated profile and immutable model/data artifacts."""
    if not re.fullmatch(r"[0-9a-f]{64}", profile_sha256):
        raise ValueError("profile SHA-256 is required")
    if not artifact_sha256 or any(
        not name or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
        for name, digest in artifact_sha256.items()
    ):
        raise ValueError("artifact SHA-256 values are required")
    if "profile_sha256" in report or "artifact_sha256" in report:
        raise ValueError("evidence hash bindings cannot be overridden")
    return write_evidence(
        project_root,
        filename,
        {**report, "profile_sha256": profile_sha256, "artifact_sha256": artifact_sha256},
    )
