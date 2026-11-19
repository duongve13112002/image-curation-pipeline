"""Stored dtype of the embedding table: a profile choice, Arrow-native types only (decision 333)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

# protocol-bound: the Arrow value types a profile may select for newly written tables.
WRITE_TYPES: dict[str, pa.DataType] = {"float32": pa.float32(), "float16": pa.float16()}
# Tables written before decision 333 hold float64; readers still accept them.
_READ_TYPES = (pa.float16(), pa.float32(), pa.float64())


def embedding_list_type(name: str) -> pa.DataType:
    """Arrow type of the embedding column for a validated profile value."""
    if name not in WRITE_TYPES:
        raise ValueError("embedding.storage_dtype is unsupported")
    return pa.list_(WRITE_TYPES[name])


def check_readable_embedding(table: pa.Table) -> pa.DataType:
    """Refuse an embedding column that is not a list of float16, float32 or float64 values."""
    kind = table.schema.field("embedding").type
    if not pa.types.is_list(kind) or kind.value_type not in _READ_TYPES:
        raise ValueError("embedding column must be a list of float16, float32 or float64")
    return kind.value_type


def cast_embedding_table(source: Path, destination: Path, dtype: str, *, chunk_bytes: int) -> str:
    """Write a copy of an embedding table with its column stored as `dtype`; return the copy's SHA-256.

    Offline (no model): float64, float32 or float16 in, `WRITE_TYPES[dtype]` out. Arrow's cast rounds to nearest
    and silently overflows to infinity, so a value that is not finite after the cast is refused.
    """
    target_type = embedding_list_type(dtype)
    if source.is_symlink() or not source.is_file() or destination.is_symlink() or destination.exists():
        raise ValueError("cast needs a regular source file and a new destination path")
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    if temporary.is_symlink() or temporary.exists():
        # Nothing proves who wrote it (an interrupted run of ours or another writer), so it is never replaced.
        raise ValueError(f"temporary file {temporary} already exists; remove it and rerun")
    table = pq.read_table(source)
    check_readable_embedding(table)
    column = table.column("embedding").cast(target_type)
    values = np.concatenate([chunk.flatten().to_numpy(zero_copy_only=False) for chunk in column.chunks])
    if not np.isfinite(values).all():
        raise ValueError("embedding is not finite in the requested storage dtype")
    index = table.schema.get_field_index("embedding")
    cast = table.set_column(index, pa.field("embedding", target_type), column)
    try:
        with temporary.open("xb") as stream:
            pq.write_table(cast, stream)
        os.replace(temporary, destination)
    except BaseException:
        temporary.unlink(missing_ok=True)  # an interrupted write must not block the next run
        raise
    digest = hashlib.sha256()
    with destination.open("rb") as stream:
        for block in iter(lambda: stream.read(chunk_bytes), b""):
            digest.update(block)
    return digest.hexdigest()
