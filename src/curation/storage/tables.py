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
