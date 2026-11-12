"""The apply journal (T-013b, R-030, R-031): `<apply.journal>/<plan hex>/` holds `plan.parquet`, the reports, and Arrow
IPC segments: `intents/` (written before a chunk acts: each operation, its attempt token and every temporary or tomb
name the attempt may create) and `segments/` (written after: the outcome of each operation and its token); `undo/`
holds the same pair for the undo command. Every file is written to a temporary name and renamed, so a segment is whole
or absent. An intent without an outcome of the same token is an interrupted attempt: the next run removes the
temporary files that intent names (proof of ownership: a random token), puts a tomb back, and only then reruns it.

Callers create and check the directories (`fsops.ensure_dir` under `apply.journal`) before writing here."""

from __future__ import annotations

import io
import json
import os
import re
import time
import uuid
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.ipc as ipc
import pyarrow.parquet as pq

from .errors import ApplyRefused
from .fsops import UnsafePath, ensure_dir, native

PLAN_FILE = "plan.parquet"
SEGMENTS = "segments"
INTENTS = "intents"
UNDO = "undo"
STATUSES = ("done", "conflict", "failed")  # protocol-bound: outcome of one operation
_PLAN_ID = re.compile(r"(?:sha256:)?([0-9a-f]{64})")  # protocol-bound: the plan id format of `build_plan`

RECORD_SCHEMA = pa.schema(
    [
        pa.field("op_id", pa.string(), nullable=False),
        pa.field("token", pa.string(), nullable=False),
        pa.field("kind", pa.string(), nullable=False),
        pa.field("status", pa.string(), nullable=False),
        pa.field("detail", pa.string(), nullable=False),
        pa.field("source", pa.string()),
        pa.field("destinations", pa.list_(pa.string()), nullable=False),
        pa.field("sha256", pa.string()),
        pa.field("size", pa.int64()),
        # temporary files and tombs of this attempt that still existed when the outcome was written (a clean-up or a
        # tomb restore failed); every later run retries them and reports what stays (`recover.sweep`)
        pa.field("leftovers", pa.list_(pa.string()), nullable=False),
        pa.field("time_ns", pa.int64(), nullable=False),
    ]
)
INTENT_SCHEMA = pa.schema(
    [
        pa.field("op_id", pa.string(), nullable=False),
        pa.field("token", pa.string(), nullable=False),
        pa.field("kind", pa.string(), nullable=False),
        pa.field("source", pa.string()),
        pa.field(
            "temps", pa.list_(pa.string()), nullable=False
        ),  # `.part` files and the tomb, absolute paths
        pa.field("time_ns", pa.int64(), nullable=False),
    ]
)


def plan_hex(plan_id: str) -> str:
    """The 64 hex digits of a plan id (`sha256:<hex>` or `<hex>`); anything else, a path included, is refused."""
    m = _PLAN_ID.fullmatch(plan_id)
    if m is None:
        raise ApplyRefused(
            f"{plan_id!r} is not a plan id (sha256:<64 lowercase hex digits>, as `run` prints it)"
        )
    return m.group(1)


def plan_dir(journal: Path, plan_id: str) -> Path:
    return journal / plan_hex(plan_id)


def make_dirs(journal: Path, *directories: Path) -> None:
    """Create journal directories below `journal` without passing through a link or junction (F6); refused otherwise."""
    for directory in directories:
        try:
            ensure_dir(directory, journal)
        except UnsafePath as exc:
            raise ApplyRefused(f"the apply journal is not safe to write: {exc}") from exc


def new_token() -> str:
    return uuid.uuid4().hex


def write_atomic(path: Path, data: bytes) -> None:
    """Write our own journal file into an existing directory: a temporary sibling, fsync, then rename onto the name."""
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


def write_segment(
    directory: Path, records: Iterable[Mapping[str, Any]], schema: pa.Schema = RECORD_SCHEMA
) -> Path | None:
    rows = list(records)
    if not rows:
        return None
    table = pa.Table.from_pylist(rows, schema=schema)
    buf = io.BytesIO()
    with ipc.new_file(buf, schema) as writer:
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


def unfinished(directory: Path, intents: str = INTENTS, outcomes: str = SEGMENTS) -> list[dict[str, Any]]:
    """Intents of `directory` without an outcome record of the same op id and token (interrupted attempts)."""
    seen = {(r["op_id"], r["token"]) for r in read_records(directory / outcomes)}
    return [i for i in read_records(directory / intents) if (i["op_id"], i["token"]) not in seen]


def intent(
    op_id: str, token: str, kind: str, *, source: Path | None, temps: Iterable[Path]
) -> dict[str, Any]:
    return {
        "op_id": op_id,
        "token": token,
        "kind": kind,
        "source": None if source is None else str(source),
        "temps": [str(t) for t in temps],
        "time_ns": time.time_ns(),
    }


def record(
    op_id: str,
    token: str,
    kind: str,
    status: str,
    detail: str,
    *,
    source: Path | None,
    destinations: Iterable[Path],
    sha256: str | None = None,
    size: int | None = None,
    leftovers: Iterable[Path] = (),
) -> dict[str, Any]:
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r}")
    return {
        "leftovers": [str(p) for p in leftovers],
        "op_id": op_id,
        "token": token,
        "kind": kind,
        "status": status,
        "detail": detail,
        "source": None if source is None else str(source),
        "destinations": [str(d) for d in destinations],
        "sha256": sha256,
        "size": size,
        "time_ns": time.time_ns(),
    }
