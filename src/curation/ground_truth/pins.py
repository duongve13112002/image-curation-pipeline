"""The pinned split (T-020b, `ground_truth.split.pinned`): a small Parquet table of gold folders and the side an
earlier split gave them, so that when the user adds labelled folders the folders already scored keep their side and
only the new ones are split (docs/stages/G-ground-truth.md, Split).

`write_pins` freezes the current assignment (`python -m curation.ground_truth pin-split`); `read_pins` reads it back,
checked: columns, sides, one row per folder, the file inside the project root (links resolved). The SHA-256 of the
file's bytes enters the scenario stage hash, so a changed pin rebuilds the scenarios."""

from __future__ import annotations

import hashlib
import io
import os
from collections.abc import Mapping
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from curation.fspath import is_under, resolve

from .errors import GroundTruthConfigError
from .split import DEV, TEST, SplitResult

# protocol-bound: the columns of the pin table; `split_group` is informational (the group id when the pin was written)
PIN_FOLDER, PIN_SPLIT, PIN_GROUP = "folder", "split", "split_group"
PIN_SCHEMA = pa.schema(
    [
        pa.field(PIN_FOLDER, pa.string(), nullable=False),
        pa.field(PIN_SPLIT, pa.string(), nullable=False),
        pa.field(PIN_GROUP, pa.string(), nullable=False),
    ]
)
PIN_MAX_BYTES = 64 * 1024 * 1024  # protocol-bound: a bounded read (one short row per folder)


def pin_path(project_root: Path, rel: str) -> Path:
    """`<project root>/<rel>` with links resolved; refused when it leaves the project root."""
    root = resolve(project_root)
    target = resolve(root / rel)
    if not is_under(target, root):
        raise GroundTruthConfigError(
            f"ground_truth.split.pinned: {rel!r} resolves (links included) outside the project root"
        )
    return target


def read_pins(project_root: Path, rel: str) -> tuple[dict[str, str], str]:
    """(folder -> side, SHA-256 of the file bytes). Refused: a missing or oversized file, a table that is not the pin
    table, an unknown side, a folder listed twice, an empty table."""
    where = f"ground_truth.split.pinned ({rel})"
    path = pin_path(project_root, rel)
    if not path.is_file():
        raise GroundTruthConfigError(f"{where}: the file does not exist; write it with `pin-split` first")
    if path.stat().st_size > PIN_MAX_BYTES:
        raise GroundTruthConfigError(f"{where}: larger than {PIN_MAX_BYTES} bytes")
    data = path.read_bytes()
    try:
        table = pq.read_table(io.BytesIO(data))
    except (pa.ArrowException, OSError, ValueError) as exc:
        raise GroundTruthConfigError(f"{where}: not a Parquet table: {exc}") from exc
    for name in (PIN_FOLDER, PIN_SPLIT):
        if name not in table.column_names or not pa.types.is_string(table.schema.field(name).type):
            raise GroundTruthConfigError(f"{where}: needs a string column {name!r}")
    folders, sides = table.column(PIN_FOLDER).to_pylist(), table.column(PIN_SPLIT).to_pylist()
    if not folders:
        raise GroundTruthConfigError(f"{where}: lists no folder")
    out: dict[str, str] = {}
    for folder, side in zip(folders, sides, strict=True):
        if not isinstance(folder, str) or not folder:
            raise GroundTruthConfigError(f"{where}: a folder name is empty or null")
        if side not in (DEV, TEST):
            raise GroundTruthConfigError(f"{where}: folder {folder!r} has side {side!r}, not {DEV} or {TEST}")
        if folder in out:
            raise GroundTruthConfigError(f"{where}: folder {folder!r} is listed twice")
        out[folder] = side
    return out, "sha256:" + hashlib.sha256(data).hexdigest()


def pin_table(split: SplitResult) -> pa.Table:
    names = sorted(split.side)
    return pa.table(
        {
            PIN_FOLDER: names,
            PIN_SPLIT: [split.side[n] for n in names],
            PIN_GROUP: [split.group[n] for n in names],
        },
        schema=PIN_SCHEMA,
    )


def write_pins(project_root: Path, rel: str, split: SplitResult) -> Path:
    """Write the pin table of `split` to `<project root>/<rel>`; an existing file is never replaced (a pin of an
    earlier run is evidence). The bytes are built first, then the file is created exclusively (`xb`), so of two
    concurrent runs only one creates it and the other is refused; a failed write removes its own partial file."""
    path = pin_path(project_root, rel)
    buf = io.BytesIO()
    pq.write_table(pin_table(split), buf)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = open(path, "xb")  # noqa: SIM115 - closed below; the except must know the file is ours
    except FileExistsError:
        raise GroundTruthConfigError(
            f"pin-split: {rel!r} exists; a pin is never overwritten (choose a new name)"
        ) from None
    try:
        with handle:
            handle.write(buf.getvalue())
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        path.unlink(missing_ok=True)  # only the file this call created
        raise
    return path


def sides_of(pins: Mapping[str, str]) -> dict[str, int]:
    out = {DEV: 0, TEST: 0}
    for side in pins.values():
        out[side] += 1
    return out
