"""Evaluate grouped, provenance-labelled fresh S2 features for one main model."""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np
import pyarrow as pa

from curation.fit.intervals import interval

from .aigc_config import PilotConfig
from .aigc_fit import fit_evaluate
from .aigc_split import SplitRow, split_groups


@dataclass(frozen=True)
class PilotRow:
    content_id: str
    group: str
    family: str
    role: str
    vector: tuple[float, ...]


def resolve_model_profile(root: Path, profile: str) -> Path:
    """Resolve each model profile relative to the project, refusing link escapes."""
    requested = PurePosixPath(profile)
    if not profile or requested.is_absolute() or ".." in requested.parts or "\\" in profile or ":" in profile:
        raise ValueError("model pipeline profile must be project-relative")
    base = root.resolve(strict=True)
    target = (base / requested).resolve(strict=True)
    if not target.is_relative_to(base):
        raise ValueError("model pipeline profile escapes project root")
    return target


def validate_existing_store(pipeline: Any, root: Path) -> Any:
    """Check isolation of a finished S0/S2 store without altering its original settings."""
    from curation.decode import DecodeSettings
    from curation.gpu_pass import GpuPassSettings

    if pipeline.values.get("status") != "ready":
        raise ValueError("pilot profile status must be ready")
    decode = DecodeSettings.from_config(pipeline)
    gpu = GpuPassSettings.from_config(pipeline)
    base = (root / "data" / "t021p").resolve()
    data_root = (root / pipeline.get("storage.data_root")).resolve()
    if not base.is_relative_to(root) or not data_root.is_relative_to(base) or data_root == base:
        raise ValueError("pilot storage.data_root must be a dedicated data/t021p child")
    if gpu.compute != "gpu" or gpu.schedule_mode != "eager" or gpu.download.enabled:
        raise ValueError("pilot requires GPU, eager schedule and disabled downloads")
    if {slot.slot for slot in gpu.slots} != {"main_embedding", "copy_descriptor"}:
        raise ValueError("pilot requires main embedding and copy descriptor slots only")
    if gpu.adopt_stale_config or decode.adopt_stale_config:
        raise ValueError("pilot refuses stale configuration adoption")
    if any(source.mode != "free_style" for source in decode.sources):
        raise ValueError("pilot sources must be free_style")
    return gpu


def validate_materialized_splits(manifest: pa.Table, config: PilotConfig) -> None:
    """Refuse manifests made with incompatible split settings."""
    required = {"status", "group", "family", "split"}
    if not required.issubset(manifest.column_names):
        raise ValueError("materialized split columns are missing")
    rows = [row for row in manifest.to_pylist() if row["status"] == "ok"]
    assignments = split_groups(
        [SplitRow(row["group"], row["family"]) for row in rows],
        seed=config.seed,
        dev_fraction=config.dev_fraction,
        test_fraction=config.test_fraction,
        heldout_family=config.heldout_family,
    )
    if any(row["split"] != split for row, split in zip(rows, assignments, strict=True)):
        raise ValueError("materialized split does not match pilot profile")


def augment_manifest(positive: pa.Table, features: pa.Table, negative_sources: dict[str, str]) -> pa.Table:
    """Add VOC and presumed-real S2 rows to accepted AI records without relabeling rejected images."""
    required = {"source_id", "relative_path", "family", "group", "role", "status"}
    if not required.issubset(positive.column_names):
        raise ValueError("positive provenance manifest columns are missing")
    if not {"source_id", "relative_path", "content_id"}.issubset(features.column_names):
        raise ValueError("S2 features lack source identity")
    if not negative_sources or any(role not in {"real", "presumed"} for role in negative_sources.values()):
        raise ValueError("negative source roles must be real or presumed")
    positives = positive.to_pylist()
    positive_sources = {row["source_id"] for row in positives}
    if positive_sources.intersection(negative_sources):
        raise ValueError("negative source overlaps a positive source")
    rows = [
        {key: row[key] for key in ("source_id", "relative_path", "family", "group", "role")}
        for row in positives
        if row["status"] == "ok"
    ]
    if any(row["role"] != "ai" for row in rows):
        raise ValueError("accepted positive source contains a non-AI role")
    found: set[str] = set()
    for feature in features.to_pylist():
        source = feature["source_id"]
        if source in negative_sources:
            found.add(source)
            path = PurePosixPath(feature["relative_path"])
            if path.is_absolute() or ".." in path.parts or not path.name:
                raise ValueError("negative source path is invalid")
            group = path.stem if negative_sources[source] == "real" else path.parent.as_posix()
            rows.append(
                {
                    "source_id": source,
                    "relative_path": feature["relative_path"],
                    "family": source,
                    "group": f"{source}:{group}",
                    "role": negative_sources[source],
                }
            )
    if found != set(negative_sources):
        raise ValueError("a negative source has no usable S2 features")
    return pa.Table.from_pylist(rows)


def write_report(root: Path, output_dir: str, model_name: str, result: dict[str, Any]) -> Path:
    """Write a model-specific report under this project's pilot results directory."""
    root = root.resolve(strict=True)
    base = (root / "runs" / "t021p").resolve()
    requested = Path(output_dir)
    target_dir = (root / requested).resolve()
    if requested.is_absolute() or not base.is_relative_to(root) or not target_dir.is_relative_to(base):
        raise ValueError("pilot report directory escapes project runs/t021p")
    if not model_name or any(not (c.isascii() and (c.isalnum() or c in "_-")) for c in model_name):
        raise ValueError("invalid model report name")
    target_dir.mkdir(parents=True, exist_ok=True)
    output = target_dir / f"{model_name}.json"
    with output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
    return output


def join_s2_manifest(features: pa.Table, manifest: pa.Table, expected_model: str) -> list[PilotRow]:
    """Match each S2 path exactly once to a provenance and split-group record."""
    expected_feature = {"source_id", "relative_path", "content_id", "model_id", "vector"}
    expected_manifest = {"source_id", "relative_path", "group", "family", "role"}
    if not expected_feature.issubset(features.column_names) or not expected_manifest.issubset(
        manifest.column_names
    ):
        raise ValueError("S2 features or manifest columns are missing")
    labels: dict[tuple[str, str], dict[str, Any]] = {}
    for row in manifest.to_pylist():
        key = (row["source_id"], row["relative_path"])
        if key in labels or any(not isinstance(value, str) or not value for value in key):
            raise ValueError("manifest paths must be unique and nonempty")
        labels[key] = row
    if not labels:
        raise ValueError("manifest is empty")
    seen = set()
    rows: list[PilotRow] = []
    unique: dict[str, PilotRow] = {}
    for feature in sorted(features.to_pylist(), key=lambda row: (row["source_id"], row["relative_path"])):
        key = (feature["source_id"], feature["relative_path"])
        if key in seen or key not in labels:
            raise ValueError("features do not match manifest paths exactly")
        if feature["model_id"] != expected_model:
            raise ValueError("model identity mismatch")
        seen.add(key)
        label = labels[key]
        item = PilotRow(
            feature["content_id"], label["group"], label["family"], label["role"], tuple(feature["vector"])
        )
        if item.content_id in unique:
            prior = unique[item.content_id]
            if (prior.group, prior.family, prior.role) != (item.group, item.family, item.role):
                raise ValueError("duplicate content has conflicting group or provenance")
            continue
        unique[item.content_id] = item
        rows.append(item)
    if seen != set(labels):
        raise ValueError("manifest has images without S2 features")
    return rows


def run_models(
    root: Path,
    config: PilotConfig,
    manifest: pa.Table,
    features: dict[str, pa.Table],
    *,
    grouped_manifests: dict[str, pa.Table] | None = None,
    near_evidence: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Refit each configured model independently and write a report for each."""
    if set(features) != {model.name for model in config.models}:
        raise ValueError("features must cover exactly the configured models")
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, manifest.schema) as writer:
        writer.write_table(manifest)
    manifest_sha256 = hashlib.sha256(sink.getvalue().to_pybytes()).hexdigest()
    results: dict[str, dict[str, Any]] = {}
    for model in config.models:
        selected = grouped_manifests[model.name] if grouped_manifests is not None else manifest
        result = evaluate_population(join_s2_manifest(features[model.name], selected, model.identity), config)
        from .aigc_s2 import duplicate_deviations

        ordered = sorted(features[model.name].to_pylist(), key=lambda r: (r["source_id"], r["relative_path"]))
        result["embedding_duplicates"] = {
            "ordering": "source_id, relative_path (ascending)",
            "comparison": "each later vector against the first representative",
            "identities": duplicate_deviations([(r["content_id"], r["vector"]) for r in ordered]),
        }
        result["model"] = asdict(model)
        result["pilot_config"] = asdict(config)
        result["manifest_arrow_sha256"] = manifest_sha256
        if near_evidence is not None:
            result["near_duplicate_grouping"] = near_evidence[model.name]
        results[model.name] = result
    for name, result in results.items():
        write_report(root, config.output_dir, name, result)
    return results


def evaluate_population(rows: list[PilotRow], config: PilotConfig) -> dict[str, Any]:
    """Fit on train groups, select on dev, evaluate held-out family and real test groups only."""
    content_groups: dict[str, str] = {}
    content_labels: dict[str, tuple[str, str]] = {}
    for row in rows:
        if (
            not row.content_id
            or not row.group
            or not row.family
            or row.role not in {"ai", "real", "presumed"}
        ):
            raise ValueError("row identity, group, family and provenance role are required")
        if row.content_id in content_groups and content_groups[row.content_id] != row.group:
            raise ValueError("one content identity cannot cross groups")
        if row.content_id in content_labels and content_labels[row.content_id] != (row.family, row.role):
            raise ValueError("one content identity has conflicting provenance labels")
        if row.content_id in content_groups:
            raise ValueError("duplicate content must be deduplicated before evaluation")
        content_groups[row.content_id] = row.group
        content_labels[row.content_id] = (row.family, row.role)
    if any(row.family == config.heldout_family and row.role != "ai" for row in rows):
        raise ValueError("held-out generator family must contain only AI positives")
    assignments = split_groups(
        [SplitRow(row.group, row.family) for row in rows],
        seed=config.seed,
        dev_fraction=config.dev_fraction,
        test_fraction=config.test_fraction,
        heldout_family=config.heldout_family,
    )

    def choose(split: str, roles: set[str], *, heldout: bool | None = None) -> list[PilotRow]:
        return [
            row
            for row, assigned in zip(rows, assignments, strict=True)
            if assigned == split
            and row.role in roles
            and (heldout is None or (row.family == config.heldout_family) == heldout)
        ]

    train = choose("train", {"ai", "real", "presumed"}, heldout=False)
    dev = choose("dev", {"ai", "real", "presumed"}, heldout=False)
    real = choose("test", {"real"}, heldout=False)
    presumed = choose("test", {"presumed"}, heldout=False)
    held = choose("test", {"ai"}, heldout=True)
    if not train or not real or not held:
        raise ValueError("split does not contain all required populations")
    result = (
        fit_evaluate(
            [r.vector for r in train],
            [r.role == "ai" for r in train],
            [r.vector for r in dev],
            [r.role == "ai" for r in dev],
            [r.vector for r in real],
            [r.vector for r in held],
            l2=config.l2,
            max_iter=config.max_iter,
            tolerance=config.tolerance,
            dev_fpr_budget=config.dev_fpr_budget,
            confidence=config.confidence,
            max_fpr=config.max_fpr,
            min_recall=config.min_recall,
        )
        if dev
        else {"passed": False, "status": "inconclusive", "reason": "development split is empty"}
    )
    presumed_count = len(presumed)
    presumed_positives = 0
    if presumed and result.get("status") != "inconclusive":
        logits = (
            np.asarray([r.vector for r in presumed]) @ np.asarray(result["coefficients"])
            + result["intercept"]
        )
        scores = 0.5 * (1.0 + np.tanh(0.5 * logits))
        presumed_positives = int(np.count_nonzero(scores >= result["threshold"]))
    result.setdefault("real_count", len(real))
    result.setdefault("positive_count", len(held))
    result.update(
        {
            "heldout_family": config.heldout_family,
            "train_count": len(train),
            "dev_count": len(dev),
            "presumed_count": presumed_count,
            "presumed_positives": presumed_positives if result.get("status") != "inconclusive" else None,
            "presumed_wilson": interval(presumed_positives, presumed_count, "wilson", config.confidence)
            if result.get("status") != "inconclusive"
            else None,
            "split_assignments": [
                {
                    "content_id": row.content_id,
                    "group": row.group,
                    "family": row.family,
                    "role": row.role,
                    "split": split,
                }
                for row, split in zip(rows, assignments, strict=True)
            ],
        }
    )
    return result


def main() -> None:
    """Read current S2 shards, prove their run IDs, fit each model and write reports."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--fitted-cuts-profile", required=True)
    parser.add_argument("--dedup-search-profile", required=True)
    parser.add_argument("--run-id-prefix", required=True)
    parser.add_argument("--real-source", action="append", required=True)
    parser.add_argument("--presumed-source", action="append", required=True)
    args = parser.parse_args()
    root = args.project_root.resolve(strict=True)
    profile_path = (root / args.profile).resolve(strict=True)
    manifest_path = (root / args.manifest).resolve(strict=True)
    if not profile_path.is_relative_to(root) or not manifest_path.is_relative_to(root):
        raise ValueError("pilot profile and manifest must be inside project root")
    if not args.run_id_prefix or any(
        not (c.isascii() and (c.isalnum() or c in "_-")) for c in args.run_id_prefix
    ):
        raise ValueError("invalid run ID prefix")
    config = PilotConfig.from_dict(json.loads(profile_path.read_text(encoding="utf-8")))
    import pyarrow.parquet as pq

    from curation.profile import load_profile
    from curation.storage import Storage, StorageSettings
    from curation.storage.keys import validate_component

    from .aigc_near import fitted_cuts, merge_groups
    from .aigc_s2 import collect_s2_vectors, require_fresh_s2

    manifest = pq.read_table(manifest_path)
    validate_materialized_splits(manifest, config)
    if "source_id" not in manifest.column_names:
        raise ValueError("manifest source_id is missing")
    source_values = manifest.column("source_id").to_pylist()
    if not source_values or any(not isinstance(source, str) or not source for source in source_values):
        raise ValueError("manifest source IDs must be nonempty strings")
    negative_sources = {source: "real" for source in args.real_source}
    if set(negative_sources).intersection(args.presumed_source):
        raise ValueError("real and presumed source IDs must be distinct")
    negative_sources.update({source: "presumed" for source in args.presumed_source})
    if len(negative_sources) != len(args.real_source) + len(args.presumed_source):
        raise ValueError("negative source IDs must be distinct")
    if set(source_values).intersection(negative_sources):
        raise ValueError("positive and negative source IDs must be distinct")
    sources = sorted(set(source_values) | set(negative_sources))
    features: dict[str, pa.Table] = {}
    grouped: dict[str, pa.Table] = {}
    near_evidence: dict[str, Any] = {}
    phash_cut, cosine_cut, cuts_evidence = fitted_cuts(root, args.fitted_cuts_profile)
    search_path = resolve_model_profile(root, args.dedup_search_profile)
    search_profile = load_profile(search_path, project_root=root)
    search_evidence = {
        "search_profile": args.dedup_search_profile,
        "search_profile_sha256": hashlib.sha256(search_path.read_bytes()).hexdigest(),
        "search_config_sha256": hashlib.sha256(search_profile.canonical_json()).hexdigest(),
    }
    unknown_prompts: dict[str, int] = {}
    for row in manifest.to_pylist():
        if row["status"] == "ok":
            unknown_prompts[row["family"]] = unknown_prompts.get(row["family"], 0) + 1
    for model in config.models:
        model_run_id = f"{args.run_id_prefix}-{model.name}"
        validate_component(model_run_id, what="run id")
        model_profile = resolve_model_profile(root, model.pipeline_profile)
        pipeline = load_profile(model_profile, project_root=root)
        gpu = validate_existing_store(pipeline, root)
        store = Storage.open_read_only(StorageSettings.from_config(pipeline), root)
        try:
            require_fresh_s2(store, gpu, sources, model_run_id)
            features[model.name] = pa.concat_tables(
                [collect_s2_vectors(store, gpu, source, model.identity) for source in sources]
            )
            full_manifest = augment_manifest(manifest, features[model.name], negative_sources)
            grouped[model.name], stats = merge_groups(
                store, pipeline, search_profile, full_manifest, features[model.name], phash_cut, cosine_cut
            )
            near_evidence[model.name] = {
                **cuts_evidence,
                **search_evidence,
                **stats,
                "prompt_grouping": "unavailable",
                "unknown_prompt_rows_by_family": unknown_prompts,
            }
        finally:
            store.close()
    full_manifest = augment_manifest(manifest, features[config.models[0].name], negative_sources)
    results = run_models(
        root, config, full_manifest, features, grouped_manifests=grouped, near_evidence=near_evidence
    )
    for model_name, result in results.items():
        print(
            f"{model_name}: {'INCONCLUSIVE' if result.get('status') == 'inconclusive' else 'PASS' if result['passed'] else 'FAIL'}"
        )


if __name__ == "__main__":
    main()
