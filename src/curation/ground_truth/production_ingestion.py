"""Preflight a user-reviewed production sample before opening writable storage."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .errors import GroundTruthError

if TYPE_CHECKING:
    from .production_provenance import ValidatedProductionInputs


def validate_production_input(
    config: Mapping[str, Any],
    *,
    manifest_paths: tuple[Path, ...],
    reviewed_digests: tuple[str, ...],
    project_root: Path,
    data_root: Path,
    source_id: str,
    snapshot_id: str,
) -> ValidatedProductionInputs:
    """Validate every input and the user's review, without producing any output."""
    if not manifest_paths:
        raise GroundTruthError("production ingestion needs at least one manifest")
    if not reviewed_digests or len(set(reviewed_digests)) != len(reviewed_digests):
        raise GroundTruthError("reviewed manifest digests must be present and unique")
    sources: Sequence[Mapping[str, Any]] = config["input"]["sources"]
    matches = [source for source in sources if source.get("id") == source_id]
    if len(matches) != 1:
        raise GroundTruthError(f"production source {source_id!r} must name exactly one configured source")
    raw_root = matches[0].get("root")
    if not isinstance(raw_root, str) or not raw_root or "://" in raw_root:
        raise GroundTruthError(f"production source {source_id!r} needs a local configured root")
    source_root = Path(raw_root)
    if not source_root.is_absolute():
        source_root = project_root / source_root

    from .production_provenance import validate_manifests

    validated = validate_manifests(
        manifest_paths,
        project_root=project_root,
        data_root=data_root,
        source_root=source_root,
        expected_source_id=source_id,
        expected_snapshot_id=snapshot_id,
    )
    if tuple(sorted(reviewed_digests)) != validated.provenance_digests:
        raise GroundTruthError("reviewed manifest digests do not match the validated manifest set")
    if not validated.items or any(item.labels.annotator != "user" for item in validated.items):
        raise GroundTruthError("production gold requires every label annotator to be user")
    return validated
