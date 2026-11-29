"""Preflight a user-reviewed production sample before opening writable storage."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from curation.fspath import is_nested, is_under, resolve
from curation.storage import Storage, shard_id_for
from curation.storage.keys import OWNED_ROOTS

from .build import FILES_FILE, LABELS_FILE, REPORT_FILE, SCENARIOS_FILE, STAGE, read_rows
from .errors import GroundTruthError
from .gold import GoldFile
from .production_provenance import ValidatedProductionInputs
from .split import SplitResult
from .tables import FILES_SCHEMA, LABELS_SCHEMA, SCENARIOS_SCHEMA, make_table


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


def check_source_write_isolation(source_root: Path, data_root: Path, scratch_root: Path) -> None:
    """Ensure storage cannot write into the input tree."""
    source, data, scratch = resolve(source_root), resolve(data_root), resolve(scratch_root)
    if is_under(data, source) or is_nested(source, scratch):
        raise GroundTruthError("production source overlaps a writable data or scratch root")
    if any(is_nested(source, resolve(data / name)) for name in OWNED_ROOTS):
        raise GroundTruthError("production source overlaps storage-owned directories")


def prepare_scenario_rows(
    validated: ValidatedProductionInputs,
    split: SplitResult,
    gold_files: Mapping[str, GoldFile],
    *,
    seed: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Map attested original occurrences to a baseline key; never infer labels or split sides."""
    rows: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    if {item.relative_path for item in validated.items} != set(gold_files):
        raise GroundTruthError("the production source must contain exactly the manifest-labelled images")
    counts = Counter(item.content_sha256 for item in validated.items)
    for item in validated.items:
        gold = gold_files.get(item.relative_path)
        if gold is None or "sha256:" + gold.sha256 != item.content_sha256:
            raise GroundTruthError(f"manifest source {item.relative_path!r} is absent or changed")
        folder = item.relative_path.rpartition("/")[0]
        if split.side.get(folder) != item.split or split.group.get(folder) != item.split_group:
            raise GroundTruthError(
                f"manifest split for {item.relative_path!r} differs from the builder split"
            )
        if item.labels.annotator != "user":
            raise GroundTruthError("production gold requires every label annotator to be user")
        occurrence = {"source_id": validated.source_id, "relative_path": item.relative_path}
        label = item.labels
        duplicate = f"dg-{gold.sha256[:16]}" if counts[item.content_sha256] > 1 else None
        rows.append(
            {
                "occurrence_id": occurrence,
                "scenario_id": validated.source_id,
                "task": label.task,
                "expected_outcome": None
                if duplicate and label.expected_outcome == "keep"
                else label.expected_outcome,
                "forbidden_outcomes": list(label.forbidden_outcomes),
                "expected_tags": list(label.expected_tags),
                "known_present_tags": list(label.known_present_tags),
                "unknown_tags": list(label.unknown_tags),
                "label_certainty": label.label_certainty,
                "source_occurrence_id": dict(occurrence),
                "dup_group": duplicate,
                "near_dup_group": None,
                "mixed_folder": False,
                "label": None,
                "tier": "gold",
                "annotator": label.annotator,
                "seed": seed,
                "split": item.split,
                "split_group": item.split_group,
                "split_strategy": split.strategy,
            }
        )
        files.append(
            {
                "relative_path": item.relative_path,
                "role": "image",
                "size": gold.size,
                "sha256": gold.sha256,
                "source_relative_path": item.relative_path,
            }
        )
    return rows, files


def publish_scenario(
    store: Storage,
    validated: ValidatedProductionInputs,
    split: SplitResult,
    gold_files: Mapping[str, GoldFile],
    *,
    seed: int,
    config_hash: str,
    gold_fingerprint: str,
    manifest_paths: tuple[Path, ...],
    revalidate: Callable[[], ValidatedProductionInputs],
) -> bool:
    """Publish a baseline key and its manifest evidence as one resumable shard."""
    rows, files = prepare_scenario_rows(validated, split, gold_files, seed=seed)
    evidence = {
        "schema": "production_scenario.v1",
        "source_id": validated.source_id,
        "snapshot_id": validated.snapshot_id,
        "gold_fingerprint": gold_fingerprint,
        "production_provenance_digests": list(validated.provenance_digests),
        "manifests": [m.canonical_bytes.decode("utf-8") for m in validated.manifests],
        "manifest_paths": sorted(path.as_posix() for path in manifest_paths),
    }
    encoded = json.dumps(evidence, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = "sha256:" + hashlib.sha256(encoded).hexdigest()
    stage_hash = (
        "sha256:"
        + hashlib.sha256(
            json.dumps(
                ["production_scenario.v1", config_hash, split.strategy, seed], separators=(",", ":")
            ).encode()
        ).hexdigest()
    )
    shard = shard_id_for(validated.source_id)
    refuse_dev_collision(store, validated.source_id)
    current = revalidate()
    if current != validated:
        raise GroundTruthError("manifest or source changed before scenario publication")
    verdict = store.resume_check(STAGE, shard, stage_hash, digest)
    if verdict.done:
        return True
    scenario = {
        "scenario_id": validated.source_id,
        "kind": "gold_baseline",
        "instance_index": 0,
        "seed": seed,
        "config_hash": config_hash,
        "gold_fingerprint": gold_fingerprint,
        "steps": "[]",
        "materialise": "manifests",
        "root": None,
        "n_rows": len(rows),
        "skipped_reason": None,
    }
    with store.shard_writer(STAGE, shard, stage_hash, digest) as writer:
        writer.write_parquet(LABELS_FILE, make_table(rows, LABELS_SCHEMA))
        writer.write_parquet(FILES_FILE, make_table(files, FILES_SCHEMA))
        writer.write_parquet(SCENARIOS_FILE, make_table([scenario], SCENARIOS_SCHEMA))
        writer.write_bytes(REPORT_FILE, encoded)
        if revalidate() != validated:
            raise GroundTruthError("manifest or source changed before scenario commit")
    return False


def refuse_dev_collision(store: Storage, source_id: str) -> None:
    """Refuse replacing an existing dev scenario, including before writable storage is opened."""
    existing = store.read_state(STAGE, shard_id_for(source_id))
    if existing is not None:
        old_rows = read_rows(store, existing, SCENARIOS_FILE)
        if len(old_rows) != 1 or old_rows[0].get("scenario_id") != source_id:
            raise GroundTruthError("existing scenario does not match the production source")
        from .build import listed_key

        try:
            old_report = json.loads(store.read_listed(existing, listed_key(existing, REPORT_FILE)))
        except (ValueError, OSError, KeyError) as exc:
            raise GroundTruthError(f"existing scenario provenance is unreadable: {exc}") from exc
        if not isinstance(old_report, dict) or old_report.get("schema") != "production_scenario.v1":
            raise GroundTruthError("production ingestion will not replace a dev scenario")
