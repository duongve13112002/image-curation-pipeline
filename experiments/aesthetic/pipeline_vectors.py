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

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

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


def find_tables(data_root: Path) -> tuple[list[Path], list[Path]]:
    """Committed Parquet tables under a pipeline data root, told apart by their columns (index, vectors)."""
    index, vectors = [], []
    for path in sorted(data_root.rglob("*.parquet")):
        if path.is_symlink() or any(
            part.endswith(".tmp") or part.startswith(".") for part in path.parts[-3:]
        ):
            continue
        names = set(pq.read_schema(path).names)
        if INDEX_COLUMNS <= names:
            index.append(path)
        elif names == VECTOR_COLUMNS:
            vectors.append(path)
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


def convert(
    data_root: Path,
    source_id: str,
    model_id: str,
    rows: Sequence[Mapping[str, Any]],
    *,
    path_key: str = "relative_path",
) -> tuple[pa.Table, dict[str, Any]]:
    """The experiment embedding table for `rows` (dataset-table rows) and a small report; refuses any unmatched row."""
    index_paths, vector_paths = find_tables(data_root)
    if not index_paths or not vector_paths:
        raise ValueError(f"{data_root}: no decode index or no S2 vector table found")
    ids = content_ids((pq.read_table(p) for p in index_paths), source_id)
    vectors, hashes = vectors_by_content((pq.read_table(p) for p in vector_paths), model_id)
    if not vectors:
        raise ValueError(f"no S2 vector of model {model_id}")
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


def vector_source(decode: Any, slot_model: Any) -> dict[str, Any]:
    """`embedding.vector_source` from the pipeline settings objects (DecodeSettings, the main-embedding ModelSpec)."""
    spec = slot_model.input
    return {
        "kind": "pipeline_s2",
        "settings": {
            "model_id": slot_model.model_id,
            "revision": slot_model.revision,
            "precision": slot_model.precision,
            "input": [spec.resize, spec.size, spec.resample, list(spec.mean), list(spec.std)],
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
