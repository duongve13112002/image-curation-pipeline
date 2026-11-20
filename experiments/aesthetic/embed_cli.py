"""Pinned tower embeddings with per-shard input and output identity."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image

from .local_models import load_local_tower, verify_local_files
from .locking import file_digest, shard_lock  # re-exported: tests patch `embed_cli.file_digest`
from .storage import embedding_list_type
from .towers import enforce_vram_budget, image_features


def _require_recorded_dtype(path: Path, expected: str, what: str) -> None:
    """Refuse a shard record written with another storage dtype instead of mixing the two."""
    recorded = json.loads(path.read_text(encoding="utf-8")).get("storage_dtype")
    if recorded != expected:
        raise ValueError(f"{what} was written with storage dtype {recorded!r}, not {expected!r}")


def embedding_stage_config(profile: dict[str, Any]) -> dict[str, Any]:
    """The profile values that change the stored vectors; only these enter the shard identity (R-031).

    Not listed on purpose: `head.*`, `scoring.*`, `metrics.*`, `vlm.*`, `qjudger.*`, `download.*` and the paths of
    later stages (they cannot change a vector), and `runtime.device`, `batch_size`, `decode_workers`, `shard_size`,
    `vram_budget_bytes` (placement and scheduling: the same pinned tower and precision give the same vectors up to
    kernel rounding, and a head refit on CPU must reuse vectors made on a GPU; the shard layout is bound by the
    image hashes in the identity).
    """
    runtime, cfg = profile["runtime"], profile["embedding"]
    config = {
        "tower_kind": cfg["tower_kind"],  # selects the pooling path of the tower
        "precision": runtime["precision"],  # the tower computes in this dtype
        "max_image_pixels": runtime["max_image_pixels"],  # decides which images are accepted
        "storage_dtype": cfg["storage_dtype"],  # the stored column type
    }
    if "vector_source" in cfg:
        # Vectors made by the pipeline's S2 (thumbnail, fp16, L2 norm): bound too, so such a head and a raw-vector head
        # refuse each other. Absent on experiment-embedded profiles, whose binding bytes stay unchanged.
        config["vector_source"] = cfg["vector_source"]
    return config


def embed_profile(
    profile: dict[str, Any], profile_path: Path, *, on_shard: Callable[[int], None] | None = None
) -> Path:
    if "vector_source" in profile["embedding"]:
        raise ValueError(
            "embedding.vector_source is set: these vectors come from the pipeline S2, not from `embed`"
        )
    with shard_lock(profile["paths"]["embedding_shards"]):
        return _embed_profile(profile, profile_path, on_shard=on_shard)


def _embed_profile(
    profile: dict[str, Any], profile_path: Path, *, on_shard: Callable[[int], None] | None = None
) -> Path:
    """Compute missing shards; reject stale state and reassemble their Parquet rows.

    `profile_path` stays in the signature shared by the stages; the identity hashes the stage's own inputs
    (`embedding_stage_config`), not the whole profile file.
    """
    paths, runtime, cfg = profile["paths"], profile["runtime"], profile["embedding"]
    source, image_root, shard_root = (
        Path(paths[key]) for key in ("dataset_table", "images", "embedding_shards")
    )
    chunk = profile["download"]["chunk_bytes"]
    if source.is_symlink() or not source.is_file() or image_root.is_symlink() or not image_root.is_dir():
        raise ValueError("dataset table and image root must exist without links")
    if shard_root.is_symlink() or not shard_root.parent.is_dir():
        raise ValueError("embedding shard directory has an invalid parent")
    shard_root.mkdir(exist_ok=True)
    entries = [
        entry
        for entry in profile["artifacts"]
        if entry["category"] == "model" and entry["id"] in cfg["artifact_ids"]
    ]
    if len(entries) != len(cfg["artifact_ids"]):
        raise ValueError("tower artifact bindings are incomplete")
    directory = entries[0]["path"].parent
    verify_local_files(directory, entries, chunk_bytes=chunk)
    table = pq.read_table(source)
    if set(table.column_names) != {"identity", "relative_path", "score", "split", "group"}:
        raise ValueError("dataset table columns are invalid")
    rows = table.to_pylist()
    identities = [row["identity"] for row in rows]
    if (
        not rows
        or any(not isinstance(x, str) or not x for x in identities)
        or len(set(identities)) != len(rows)
    ):
        raise ValueError("dataset identities must be nonempty and unique")
    if any(row["split"] not in {"train", "tune", "test"} for row in rows):
        raise ValueError("dataset split is invalid")
    root = image_root.resolve(strict=True)

    def image_path(row: dict[str, Any]) -> Path:
        name = row["relative_path"]
        if not isinstance(name, str) or not name or "\\" in name or ":" in name or Path(name).is_absolute():
            raise ValueError("image path must be relative")
        path = (root / name).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("image path escapes its root")
        return path

    source_hash = file_digest(source, chunk)
    stage_config = embedding_stage_config(profile)
    artifact_identity = [{"id": x["id"], "revision": x["revision"], "sha256": x["sha256"]} for x in entries]
    dtype_name = cfg["storage_dtype"]
    schema = pa.schema(
        [
            table.schema.field("identity"),
            table.schema.field("score"),
            table.schema.field("split"),
            pa.field("embedding", embedding_list_type(dtype_name)),
        ]
    )
    model: Any = None
    processor: Any = None
    tables: list[pa.Table] = []
    with ThreadPoolExecutor(max_workers=runtime["decode_workers"]) as pool:
        for shard, start in enumerate(range(0, len(rows), runtime["shard_size"])):
            group = rows[start : start + runtime["shard_size"]]
            image_paths = [image_path(row) for row in group]
            image_hashes = list(pool.map(lambda path: file_digest(path, chunk), image_paths))
            identity = {
                "stage": "embed",
                "shard": shard,
                "config": stage_config,
                "dataset_sha256": source_hash,
                "artifacts": artifact_identity,
                "image_sha256": image_hashes,
                "storage_dtype": dtype_name,
            }
            state_path = shard_root / f"{shard:08d}.json"
            table_path = shard_root / f"{shard:08d}.parquet"
            pending = shard_root / f"{shard:08d}.pending.json"
            if state_path.is_symlink() or table_path.is_symlink() or pending.is_symlink():
                raise ValueError("shard path is a link")
            if pending.exists():
                _require_recorded_dtype(pending, dtype_name, "pending embedding shard")
            if state_path.exists():
                _require_recorded_dtype(state_path, dtype_name, "embedding shard")
            if pending.exists() and json.loads(pending.read_text(encoding="utf-8")) != identity:
                raise ValueError("pending embedding shard has different inputs")
            if state_path.exists():
                state = json.loads(state_path.read_text(encoding="utf-8"))
                if not table_path.is_file() or state != {
                    **identity,
                    "output_sha256": file_digest(table_path, chunk),
                }:
                    raise ValueError("embedding shard state does not match current inputs")
                if pending.exists():
                    pending.unlink()
            else:
                if table_path.exists() and not pending.exists():
                    raise ValueError("uncommitted embedding shard exists")
                if not pending.exists():
                    with pending.open("x", encoding="utf-8") as stream:
                        json.dump(identity, stream, sort_keys=True)
                elif table_path.exists():
                    table_path.unlink()
                for leftover in (table_path.with_suffix(".parquet.tmp"), state_path.with_suffix(".json.tmp")):
                    if leftover.is_symlink():
                        raise ValueError("pending shard temporary is a link")
                    if leftover.exists():
                        leftover.unlink()
                if model is None:
                    enforce_vram_budget(runtime["device"], runtime["vram_budget_bytes"])
                    model, processor = load_local_tower(
                        directory,
                        entries,
                        kind=cfg["tower_kind"],
                        device=runtime["device"],
                        precision=runtime["precision"],
                        cache_dir=paths["cache"],
                        chunk_bytes=chunk,
                    )

                def decode(path: Path) -> Image.Image:
                    with Image.open(path) as image:
                        if image.width * image.height > runtime["max_image_pixels"]:
                            raise ValueError("image exceeds configured pixel limit")
                        return image.convert("RGB")

                vectors: list[Any] = []
                for offset in range(0, len(group), runtime["batch_size"]):
                    batch_paths = image_paths[offset : offset + runtime["batch_size"]]
                    images = list(pool.map(decode, batch_paths))
                    try:
                        features = image_features(
                            model, processor, images, kind=cfg["tower_kind"], device=runtime["device"]
                        )
                        vectors.extend(features.float().cpu().tolist())
                    finally:
                        for image in images:
                            image.close()
                if [file_digest(path, chunk) for path in image_paths] != image_hashes:
                    raise ValueError("image changed during embedding")
                stored = np.asarray(vectors, dtype=np.dtype(dtype_name))
                if not np.isfinite(stored).all():
                    raise ValueError("embedding is not finite in the configured storage dtype")
                output = pa.Table.from_pylist(
                    [
                        {
                            "identity": row["identity"],
                            "score": row["score"],
                            "split": row["split"],
                            "embedding": vector,
                        }
                        for row, vector in zip(group, stored.tolist(), strict=True)
                    ],
                    schema=schema,
                )
                temp_table = table_path.with_suffix(".parquet.tmp")
                with temp_table.open("xb") as binary_stream:
                    pq.write_table(output, binary_stream)
                os.replace(temp_table, table_path)
                state = {**identity, "output_sha256": file_digest(table_path, chunk)}
                temporary = state_path.with_suffix(".json.tmp")
                with temporary.open("x", encoding="utf-8") as stream:
                    json.dump(state, stream, sort_keys=True)
                os.replace(temporary, state_path)
                pending.unlink()
                if on_shard is not None:
                    on_shard(shard)
            shard_table = pq.read_table(table_path)
            if shard_table.schema.field("embedding").type != schema.field("embedding").type:
                raise ValueError("embedding shard stored type differs from embedding.storage_dtype")
            tables.append(shard_table)
    if file_digest(source, chunk) != source_hash:
        raise ValueError("embedding input changed during run")
    merged = pa.concat_tables(tables)
    target = Path(paths["embedding_table"])
    if target.is_symlink():
        raise ValueError("embedding output is a link")
    if target.exists():
        if not pq.read_table(target).equals(merged):
            raise ValueError("existing embedding output differs from current shards")
    else:
        with target.open("xb") as binary_stream:
            pq.write_table(merged, binary_stream)
    return target
