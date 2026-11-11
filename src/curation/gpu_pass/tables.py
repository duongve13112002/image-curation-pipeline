"""Arrow schemas and builders of the tables one GPU-pass shard commits (contracts/README.md, "GPU pass tables").

Vectors are stored as fixed-size lists of float16, L2-normalised in float32 first. Every table that a model wrote
carries `model_id` and `stage_hash`."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pyarrow as pa

# protocol-bound: file names inside the shard (the state file lists them), and the `index.status` codes
INDEX_FILE = "index.parquet"
EMBEDDING_FILE = "embedding.parquet"
DESCRIPTOR_FILE = "copy_descriptor.parquet"
SCORES_FILE = "scores.parquet"
META_FILE = "gpu_meta.json"
STATUS_OK = "ok"
STATUS_UNREADABLE = "thumb_unreadable"  # the thumbnail member could not be decoded: no model saw the image
STATUS_BAD_OUTPUT = "bad_output"  # a model answered with a non-finite or zero vector or score for the image

INDEX_SCHEMA = pa.schema(
    [
        pa.field("content_id", pa.string(), nullable=False),
        pa.field("status", pa.string(), nullable=False),
        pa.field("problem", pa.string(), nullable=True),  # null when ok
    ]
)
SCORES_SCHEMA = pa.schema(
    [
        pa.field("content_id", pa.string(), nullable=False),
        pa.field("signal", pa.string(), nullable=False),
        pa.field("model_id", pa.string(), nullable=False),
        pa.field("value", pa.float64(), nullable=False),
        pa.field("extra", pa.string(), nullable=True),  # JSON text or null
        pa.field("stage_hash", pa.string(), nullable=False),
    ]
)


def vector_schema(dim: int) -> pa.Schema:
    return pa.schema(
        [
            pa.field("content_id", pa.string(), nullable=False),
            pa.field("model_id", pa.string(), nullable=False),
            pa.field("vector", pa.list_(pa.float16(), dim), nullable=False),
            pa.field("stage_hash", pa.string(), nullable=False),
        ]
    )


def l2_normalise(vectors: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Row-wise L2 normalisation in float32. Returns (normalised, ok) where `ok[i]` is False for a row that is
    non-finite or has zero norm (such a row is dropped by the caller, never written as a guess)."""
    v = np.asarray(vectors, dtype=np.float32)
    finite: np.ndarray[Any, Any] = np.asarray(np.isfinite(v).all(axis=1))
    safe = np.where(finite[:, None], v, 0.0)
    norms = np.linalg.norm(safe, axis=1)
    ok: np.ndarray[Any, Any] = finite & (norms > 0)
    out = np.zeros_like(safe)
    out[ok] = safe[ok] / norms[ok, None]
    return out, ok


def vector_table(
    content_ids: Sequence[str], vectors: np.ndarray, dim: int, model_id: str, stage_hash: str
) -> pa.Table:
    """`vectors` is (n, dim) float32, already normalised; stored as float16."""
    n = len(content_ids)
    if vectors.shape != (n, dim):
        raise ValueError(f"vectors have shape {vectors.shape}, expected {(n, dim)}")
    flat = pa.array(vectors.astype(np.float16).reshape(-1), type=pa.float16())
    column = (
        pa.FixedSizeListArray.from_arrays(flat, dim) if n else pa.array([], type=pa.list_(pa.float16(), dim))
    )
    return pa.table(
        {
            "content_id": pa.array(list(content_ids), type=pa.string()),
            "model_id": pa.array([model_id] * n, type=pa.string()),
            "vector": column,
            "stage_hash": pa.array([stage_hash] * n, type=pa.string()),
        },
        schema=vector_schema(dim),
    )


@dataclass(frozen=True, slots=True)
class ScoreRow:
    content_id: str
    signal: str
    model_id: str
    value: float
    extra: dict[str, Any] | None = None


def scores_table(rows: Sequence[ScoreRow], stage_hash: str) -> pa.Table:
    return pa.table(
        {
            "content_id": pa.array([r.content_id for r in rows], type=pa.string()),
            "signal": pa.array([r.signal for r in rows], type=pa.string()),
            "model_id": pa.array([r.model_id for r in rows], type=pa.string()),
            "value": pa.array([r.value for r in rows], type=pa.float64()),
            "extra": pa.array(
                [
                    None if r.extra is None else json.dumps(r.extra, sort_keys=True, separators=(",", ":"))
                    for r in rows
                ],
                type=pa.string(),
            ),
            "stage_hash": pa.array([stage_hash] * len(rows), type=pa.string()),
        },
        schema=SCORES_SCHEMA,
    )


def index_table(rows: Sequence[tuple[str, str, str | None]]) -> pa.Table:
    return pa.table(
        {
            "content_id": pa.array([r[0] for r in rows], type=pa.string()),
            "status": pa.array([r[1] for r in rows], type=pa.string()),
            "problem": pa.array([r[2] for r in rows], type=pa.string()),
        },
        schema=INDEX_SCHEMA,
    )


def vectors_of(table: pa.Table) -> np.ndarray:
    """Read the `vector` column back as an (n, dim) float16 array (a reader's helper, used by the tests)."""
    column = table["vector"].combine_chunks()
    dim = column.type.list_size
    flat = column.values.to_numpy(zero_copy_only=False)
    return np.asarray(flat).reshape(len(column), dim)
