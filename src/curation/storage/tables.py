"""Parquet and Arrow IPC over the layer's file-likes (`pyarrow` encodes and decodes; it never touches a store).

Every table and intermediate is Parquet or Arrow (R-030). Writers are `AtomicWriter`s, so nothing becomes
visible before the commit; readers are `RangeReader`s or scratch handles, so a Parquet footer and a few row
groups are read with ranged requests instead of the whole object.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from .base import AtomicWriter
from .errors import StorageError


def write_parquet(writer: AtomicWriter, table: pa.Table, **options: Any) -> None:
    """Encode `table` as Parquet into `writer` (the caller commits). `options` go to `pyarrow.parquet`."""
    pq.write_table(table, writer, **options)


def write_arrow(writer: AtomicWriter, table: pa.Table) -> None:
    """Encode `table` as an Arrow IPC file into `writer` (the caller commits)."""
    with pa.ipc.new_file(writer, table.schema) as sink:
        sink.write_table(table)


def open_parquet(file: Any) -> pq.ParquetFile:
    """A Parquet reader over a seekable file-like; column and row-group reads become ranged reads."""
    return pq.ParquetFile(file)


def read_arrow(file: Any) -> pa.Table:
    """The whole Arrow IPC file as a table."""
    with pa.ipc.open_file(file) as reader:
        return reader.read_all()


# File identities (artifact-bound): Parquet starts and ends with PAR1, an Arrow IPC *file* with ARROW1. An Arrow
# IPC stream has no such magic; the layer writes files only (`write_arrow`).
PARQUET_MAGIC = b"PAR1"
ARROW_FILE_MAGIC = b"ARROW1"
_ARROW_STREAM_START = b"\xff\xff\xff\xff"


def read_table(file: Any, *, name: str = "the file") -> pa.Table:
    """The whole table of a seekable file-like that holds Parquet or an Arrow IPC file, told apart by the first
    bytes. Anything else raises `StorageError` that names both formats and what the file starts with; so does a
    file whose magic is right but whose body does not decode (truncated, corrupt), with the library error as
    the cause. `name` is what the messages call the file (the layer passes the key)."""
    file.seek(0)
    head = file.read(len(ARROW_FILE_MAGIC))
    file.seek(0)
    if head.startswith(PARQUET_MAGIC):
        try:
            return pq.read_table(file)
        except pa.ArrowException as exc:
            raise StorageError(f"{name} starts like Parquet but cannot be read as Parquet: {exc}") from exc
    if head == ARROW_FILE_MAGIC:
        try:
            return read_arrow(file)
        except pa.ArrowException as exc:
            raise StorageError(
                f"{name} starts like an Arrow IPC file but cannot be read as one: {exc}"
            ) from exc
    kind = (
        " (it looks like an Arrow IPC stream; only Arrow IPC files are read)"
        if head.startswith(_ARROW_STREAM_START)
        else ""
    )
    raise StorageError(
        f"not a Parquet file (starts with {PARQUET_MAGIC!r}) and not an Arrow IPC file (starts with "
        f"{ARROW_FILE_MAGIC!r}): the file starts with {bytes(head)!r}{kind}"
    )
