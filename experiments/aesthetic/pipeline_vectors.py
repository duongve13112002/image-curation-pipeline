"""Pipeline S2 vectors as an experiment embedding table (T-AESSCORE part 1, decision 377).

The pipeline's own S0/S1 decode index maps (`source_id`, `relative_path`) to `content_id`, and its S2 `embeddings`
table holds one L2-normalised float16 vector per (`content_id`, `model_id`). This module joins the two for the rows of an
experiment dataset table and writes the table `fit-head`, `score` and `evaluate` read (`identity`, `split`, `score`,
`embedding`), in dataset-row order. It never computes a vector: it only reads committed pipeline outputs, and it fails
closed (a row with no decoded content id, no vector, two different vectors, another model or another width is refused;
nothing is skipped silently). The S2 settings that change a vector go into `embedding.vector_source` of the experiment
profile (see `profile.check_vector_source`), so the fitted head binds to them (decision 352).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from curation.decode import DecodeSettings
from curation.decode import stage_hash_of as decode_stage_hash
from curation.gpu_pass import GpuPassSettings
from curation.gpu_pass.plan import plan_jobs
from curation.gpu_pass.stagehash import stage_hash_of as gpu_stage_hash
from curation.storage import Storage, parse_state

INDEX_COLUMNS = frozenset({"source_id", "relative_path", "content_id", "status"})  # decode index (S0/S1)
VECTOR_COLUMNS = frozenset({"content_id", "model_id", "vector", "stage_hash"})  # S2 vector table
OUTPUT_SCHEMA = pa.schema(
    [
        ("identity", pa.string()),
        ("score", pa.float64()),
        ("split", pa.string()),
        ("embedding", pa.list_(pa.float16())),
    ]
)


def find_tables(data_root: Path, shards: set[str] | None = None) -> tuple[list[Path], list[Path]]:
    """Committed Parquet tables under a pipeline data root, told apart by their columns (index, vectors)."""
    index: list[Path] = []
    vectors: list[Path] = []
    root = data_root.resolve()
    for stage, target in (("decode", index), ("gpu_pass", vectors)):
        registry = root / "registry" / "state" / stage
        if registry.is_symlink():
            raise ValueError("linked state directory")
        for record in sorted(registry.glob("*.json")):
            if shards is not None and record.stem not in shards:
                continue
            if record.is_symlink() or not record.is_file():
                raise ValueError("invalid state file")
            state = parse_state(record.read_bytes())
            if state.stage != stage or state.shard != record.stem:
                raise ValueError("state location disagrees with its identity")
            for entry in state.files:
                if not entry.key.endswith(".parquet"):
                    continue
                path = root.joinpath(*entry.key.split("/"))
                if not path.resolve().is_relative_to(root) or any(
                    p.is_symlink() for p in (path, *path.parents) if p != root
                ):
                    raise ValueError("linked or escaped committed file")
                if not path.is_file() or path.stat().st_size != entry.size:
                    raise ValueError("committed file missing or changed")
                with path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                if digest != entry.sha256:
                    raise ValueError("committed file checksum mismatch")
                names = set(pq.read_schema(path).names)
                if stage == "gpu_pass" and names == VECTOR_COLUMNS:
                    hashes = pq.read_table(path, columns=["stage_hash"])["stage_hash"].to_pylist()
                    if any(value != state.stage_hash for value in hashes):
                        raise ValueError("S2 vector table disagrees with committed stage hash")
                if (stage == "decode" and INDEX_COLUMNS <= names) or (
                    stage == "gpu_pass" and names == VECTOR_COLUMNS
                ):
                    target.append(path)
    return index, vectors


def content_ids(tables: Iterable[pa.Table], source_id: str) -> dict[str, str]:
    """relative_path -> content_id of one source; a path seen twice with two ids is refused."""
    out: dict[str, str] = {}
    for table in tables:
        for row in table.select(["source_id", "relative_path", "content_id"]).to_pylist():
            if row["source_id"] != source_id or row["content_id"] is None:
                continue
            seen = out.setdefault(row["relative_path"], row["content_id"])
            if seen != row["content_id"]:
                raise ValueError(f"{row['relative_path']}: two content ids in the decode index")
    return out


def vectors_by_content(tables: Iterable[pa.Table], model_id: str) -> tuple[dict[str, np.ndarray], set[str]]:
    """content_id -> float16 vector of one model, and the S2 stage hashes seen; conflicting copies are refused."""
    out: dict[str, np.ndarray] = {}
    hashes: set[str] = set()
    width: int | None = None
    for table in tables:
        for row in table.to_pylist():
            if row["model_id"] != model_id:
                continue
            vector = np.asarray(row["vector"], dtype=np.float16)
            if width is None:
                width = vector.shape[0]
            if vector.ndim != 1 or vector.shape[0] != width or not np.isfinite(vector).all():
                raise ValueError(f"{row['content_id']}: vector width or values invalid")
            seen = out.setdefault(row["content_id"], vector)
            if not np.array_equal(seen, vector):
                raise ValueError(f"{row['content_id']}: two different vectors")
            hashes.add(row["stage_hash"])
    return out, hashes


def _convert_unchecked(
    data_root: Path,
    source_id: str,
    model_id: str,
    rows: Sequence[Mapping[str, Any]],
    *,
    path_key: str = "relative_path",
    shards: set[str] | None = None,
) -> tuple[pa.Table, dict[str, Any]]:
    """The experiment embedding table for `rows` (dataset-table rows) and a small report; refuses any unmatched row."""
    index_paths, vector_paths = find_tables(data_root, shards)
    if not index_paths or not vector_paths:
        raise ValueError(f"{data_root}: no decode index or no S2 vector table found")
    ids = content_ids((pq.read_table(p) for p in index_paths), source_id)
    vectors, hashes = vectors_by_content((pq.read_table(p) for p in vector_paths), model_id)
    if not vectors:
        raise ValueError(f"no S2 vector of model {model_id}")
    if len(hashes) != 1 or not all(isinstance(h, str) and h for h in hashes):
        raise ValueError("S2 vector tables have mixed or missing stage hashes")
    out_rows, missing_id, missing_vector = [], [], []
    for row in rows:
        content = ids.get(row[path_key])
        if content is None:
            missing_id.append(row[path_key])
            continue
        vector = vectors.get(content)
        if vector is None:
            missing_vector.append(row[path_key])
            continue
        out_rows.append(
            {
                "identity": row["identity"],
                "score": float(row["score"]),
                "split": row["split"],
                "embedding": vector.tolist(),
            }
        )
    if missing_id or missing_vector:
        raise ValueError(
            f"{len(missing_id)} rows have no decoded content id (first {missing_id[:3]}), "
            f"{len(missing_vector)} have no S2 vector (first {missing_vector[:3]})"
        )
    shared = len(out_rows) - len({ids[r[path_key]] for r in rows})
    report = {
        "rows": len(out_rows),
        "index_tables": len(index_paths),
        "vector_tables": len(vector_paths),
        "s2_stage_hashes": sorted(hashes),
        "rows_sharing_a_content_id": shared,
    }
    return pa.Table.from_pylist(out_rows, schema=OUTPUT_SCHEMA), report


def convert(
    data_root: Path,
    source_id: str,
    model_id: str,
    rows: Sequence[Mapping[str, Any]],
    *,
    store: Storage | None = None,
    config: Any = None,
    path_key: str = "relative_path",
) -> tuple[pa.Table, dict[str, Any]]:
    """Convert only current shards for the active profile, refusing stale identities."""
    if store is None or config is None:
        raise ValueError("active profile and storage are required to validate vector identity")
    backend_root = getattr(store.backend, "root", None)
    if (
        store.backend.name != "posix"
        or backend_root is None
        or Path(backend_root).resolve() != data_root.resolve()
    ):
        raise ValueError("storage data root does not match converter data root")
    gpu = GpuPassSettings.from_config(config)
    decode = DecodeSettings.from_config(config)
    model = next(slot.model for slot in gpu.slots if slot.slot == "main_embedding")
    if model.model_ref != model_id:
        raise ValueError("model identity differs from active main embedding")
    expected_gpu = gpu_stage_hash(gpu)
    expected_decode = decode_stage_hash(decode)

    def snapshot() -> tuple[Any, ...]:
        jobs = plan_jobs(store, gpu, [source_id])
        if not jobs:
            raise ValueError("current decode identity has no shards")
        states = []
        for job in jobs:
            source = store.read_state("decode", job.shard_id)
            state = store.read_state("gpu_pass", job.shard_id)
            if (
                source is None
                or source.attempt_id != job.decode_attempt_id
                or source.stage_hash != expected_decode
            ):
                raise ValueError(f"decode identity is stale for shard {job.shard_id}")
            if state is None or state.stage_hash != expected_gpu:
                raise ValueError(f"S2 profile identity is stale for shard {job.shard_id}")
            if state.input_digest != job.input_digest:
                raise ValueError(f"S2 decode input identity is stale for shard {job.shard_id}")
            states.append((source, state))
        return tuple(jobs), tuple(states)

    before = snapshot()
    result = _convert_unchecked(
        data_root, source_id, model_id, rows, path_key=path_key, shards={j.shard_id for j in before[0]}
    )
    if snapshot() != before:
        raise ValueError("decode or S2 identity changed during conversion")
    return result


def vector_source(decode: Any, slot_model: Any) -> dict[str, Any]:
    """`embedding.vector_source` from the pipeline settings objects (DecodeSettings, the main-embedding ModelSpec)."""
    spec = slot_model.input
    return {
        "kind": "pipeline_s2",
        "settings": {
            "model_id": slot_model.model_id,
            "revision": slot_model.revision,
            "precision": slot_model.precision,
            "model_identity": json.dumps(slot_model.identity(), sort_keys=True, separators=(",", ":")),
            "input": [
                spec.resize,
                spec.size,
                spec.resample,
                None if spec.mean is None else list(spec.mean),
                None if spec.std is None else list(spec.std),
            ],
            "thumb_long_side": decode.thumb_long_side,
            "thumb_jpeg_quality": decode.thumb_jpeg_quality,
            "thumb_resample": decode.thumb_resample,
            "thumb_jpeg_subsampling": decode.thumb_jpeg_subsampling,
            "thumb_color": [
                decode.thumb_color.alpha,
                list(decode.thumb_color.background_rgb),
                decode.thumb_color.icc,
            ],
            "normalisation": "l2",  # src/curation/gpu_pass/tables.py l2_normalise
            "stored": "float16",  # src/curation/gpu_pass/tables.py vector_table
        },
    }
