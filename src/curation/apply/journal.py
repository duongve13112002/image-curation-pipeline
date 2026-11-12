"""The apply journal (T-013b, R-030, R-031): `<apply.journal>/<plan hex>/` holds `plan.parquet`, the reports and one Arrow
IPC segment per finished chunk of operations (`segments/`, and `undo/` for the undo command). Segments are written to a
temporary name and renamed, so a segment is either whole or absent; a kill loses at most the records of the chunks in
flight, whose file operations the next run recognises as done (an identical destination, or a moved source)."""

from __future__ import annotations

import io
import json
import os
import time
import uuid
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.ipc as ipc
import pyarrow.parquet as pq

from .fsops import native

PLAN_FILE = "plan.parquet"
SEGMENTS = "segments"
UNDO = "undo"
STATUSES = ("done", "conflict", "failed")  # protocol-bound: outcome of one operation

RECORD_SCHEMA = pa.schema(
    [
        pa.field("op_id", pa.string(), nullable=False),
        pa.field("kind", pa.string(), nullable=False),
        pa.field("status", pa.string(), nullable=False),
        pa.field("detail", pa.string(), nullable=False),
        pa.field("source", pa.string()),
        pa.field("destinations", pa.list_(pa.string()), nullable=False),
        pa.field("sha256", pa.string()),
        pa.field("size", pa.int64()),
        pa.field("time_ns", pa.int64(), nullable=False),
    ]
)


def plan_dir(journal: Path, plan_id: str) -> Path:
    return journal / plan_id.split(":", 1)[-1]


def write_atomic(path: Path, data: bytes) -> None:
    """Write our own journal file: a temporary sibling, fsync, then rename onto the name."""
    os.makedirs(native(path.parent), exist_ok=True)
    tmp = path.parent / f".{path.name}.{uuid.uuid4().hex[:12]}.tmp"
    with open(native(tmp), "xb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(native(tmp), native(path))


def write_json(path: Path, doc: Mapping[str, Any]) -> None:
    write_atomic(path, json.dumps(doc, sort_keys=True, indent=1, ensure_ascii=False).encode("utf-8"))


def write_table(path: Path, table: pa.Table) -> None:
    buf = io.BytesIO()
    pq.write_table(table, buf)
    write_atomic(path, buf.getvalue())


def read_plan(directory: Path) -> pa.Table:
    return pq.read_table(native(directory / PLAN_FILE))


def write_segment(directory: Path, records: Iterable[Mapping[str, Any]]) -> Path | None:
    rows = list(records)
    if not rows:
        return None
    table = pa.Table.from_pylist(rows, schema=RECORD_SCHEMA)
    buf = io.BytesIO()
    with ipc.new_file(buf, RECORD_SCHEMA) as writer:
        writer.write_table(table)
    path = directory / f"seg-{time.time_ns():020d}-{uuid.uuid4().hex[:8]}.arrow"
    write_atomic(path, buf.getvalue())
    return path


def read_records(directory: Path) -> list[dict[str, Any]]:
    """Every record of every whole segment in `directory`, oldest segment first."""
    if not os.path.isdir(native(directory)):
        return []
    out: list[dict[str, Any]] = []
    for name in sorted(os.listdir(native(directory))):
        if not (name.startswith("seg-") and name.endswith(".arrow")):
            continue
        with open(native(directory / name), "rb") as fh:
            table = ipc.open_file(pa.BufferReader(fh.read())).read_all()
        out.extend(table.to_pylist())
    return out


def record(
    op_id: str,
    kind: str,
    status: str,
    detail: str,
    *,
    source: Path | None,
    destinations: Iterable[Path],
    sha256: str | None = None,
    size: int | None = None,
) -> dict[str, Any]:
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r}")
    return {
        "op_id": op_id,
        "kind": kind,
        "status": status,
        "detail": detail,
        "source": None if source is None else str(source),
        "destinations": [str(d) for d in destinations],
        "sha256": sha256,
        "size": size,
        "time_ns": time.time_ns(),
    }
