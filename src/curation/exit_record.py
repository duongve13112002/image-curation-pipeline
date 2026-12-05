"""Process-exit evidence. The supervisor only publishes to mappings reserved on the command's threads."""

from __future__ import annotations

import json
import mmap
import os
import struct
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

# Little-endian protocol. Marker 1 is written last. Times are perf-counter seconds, zero means absent.
# Header: marker, forced, body ended, notice queue drained, status, deadline, seal time, notice writer ID.
HEADER = struct.Struct("<BBBBIddQ")
# Start: marker, starter thread, PID, observed exit code, phase, issued, entered, returned, failed, confirmed.
START = struct.Struct("<BQQqBddBBB")
# Stream: sealed, recorded PID (zero before adoption), stream owner thread and phase.
STREAM = struct.Struct("<BQQB")
STREAM_PHASES = ("reserved", "reading", "closing", "closed", "close failed")
# Pending starts (extra round 2, RR4-3), `pending.bin`, mapped with `command.bin` before any start. Table header:
# overflow count (pending starts without a free slot). Slot: state, start ID, starter thread, phase, admitted time,
# kind (ASCII, truncated). A slot is written in memory only, so a starter held in its first file operation is
# already visible to an external reader after a forced seal.
PENDING_HEAD = struct.Struct("<Q")
PENDING = struct.Struct("<BQQBd16s")
# protocol-bound: a bounded evidence table; a start beyond it is counted in the overflow field
PENDING_SLOTS = 64
# protocol-bound slot states; MAPPED: the START row supersedes the slot
SLOT_FREE, SLOT_PENDING, SLOT_MAPPED = range(3)
PENDING_PHASES = ("start file", "stream files", "mapped")  # protocol-bound phase codes of a pending start


class Sealed(RuntimeError):
    """The exit record was sealed: the published artifact set is frozen and a late starter writes nothing."""


@dataclass(slots=True)
class Stream:
    thread_id: int | None = None
    phase: str = "reserved"
    backing: mmap.mmap | None = None

    def publish(self, pid: int | None) -> None:
        if self.backing is not None and not self.backing[0]:
            STREAM.pack_into(
                self.backing, 0, 0, pid or 0, self.thread_id or 0, STREAM_PHASES.index(self.phase)
            )
            self.backing[0] = 1


RESERVED, STARTING, FEEDING, RELEASING, RELEASED = range(5)


def _mapping(path: Path, size: int, metadata: bytes = b"") -> mmap.mmap:
    with path.open("x+b") as stream:
        stream.write(bytes(size) + metadata)
        stream.flush()
        return mmap.mmap(stream.fileno(), size, access=mmap.ACCESS_WRITE)


class ExitRecord:
    def __init__(self, project: Path, run: str) -> None:
        from .storage.errors import StorageKeyError
        from .storage.keys import local_path, validate_component

        project = project.resolve(strict=True)
        try:
            validate_component(run, what="run id")
            parent = local_path(project / ".tmp" / "teardown", run).resolve()
        except StorageKeyError as exc:
            raise ValueError(str(exc)) from exc
        if not parent.is_relative_to(project):
            raise ValueError("teardown evidence directory escapes the project")
        parent.mkdir(parents=True, exist_ok=True)
        self.folder = Path(tempfile.mkdtemp(prefix=f"{os.getpid()}-", dir=parent))
        self.header = _mapping(self.folder / "command.bin", HEADER.size)
        self.pending = _mapping(self.folder / "pending.bin", PENDING_HEAD.size + PENDING_SLOTS * PENDING.size)
        self.frozen = False  # set first by `freeze`/`seal`; every later write of a starter is refused
        self._slots = threading.Lock()  # guards slot choice and memory stores only, never a file operation

    def _check(self) -> None:
        if self.frozen:
            raise Sealed("the exit record is sealed: a late start publishes nothing")

    def admit(self, start_id: int, thread_id: int, kind: str) -> int | None:
        """Publish a pending start in pre-mapped memory before its first file operation (RR4-3). Returns the
        slot, or None when the table is full (counted in the overflow field)."""
        with self._slots:
            self._check()
            for slot in range(PENDING_SLOTS):
                offset = PENDING_HEAD.size + slot * PENDING.size
                if self.pending[offset] != SLOT_PENDING:
                    label = kind.encode("ascii", "replace")[:16]
                    PENDING.pack_into(
                        self.pending, offset, SLOT_FREE, start_id, thread_id, 0, time.monotonic(), label
                    )
                    self.pending[offset] = SLOT_PENDING  # the state byte is written last
                    return slot
            (overflow,) = PENDING_HEAD.unpack_from(self.pending, 0)
            PENDING_HEAD.pack_into(self.pending, 0, overflow + 1)
            return None

    def phase(self, slot: int | None, phase: int) -> None:
        """Advance a pending start's phase (`PENDING_PHASES`); refused once sealed."""
        with self._slots:
            self._check()
            if slot is not None:
                offset = PENDING_HEAD.size + slot * PENDING.size
                self.pending[offset + 1 + 8 + 8] = phase
                if phase == PENDING_PHASES.index("mapped"):
                    self.pending[offset] = SLOT_MAPPED

    def freeze(self) -> None:
        """Freeze the published artifact set: no slot, START or stream file is written after this."""
        self.frozen = True

    def _create(self, path: Path, size: int, metadata: bytes) -> mmap.mmap:
        self._check()
        mapping = _mapping(path, size, metadata)
        if self.frozen:  # sealed while this file was being created: the starter removes its own file
            mapping.close()
            path.unlink(missing_ok=True)
            raise Sealed("the exit record was sealed during this start's file operation")
        return mapping

    def reserve(self, start_id: int, kind: str, label: str, streams: tuple[str, ...]) -> mmap.mmap:
        """The START row. Its metadata names the streams reserved next, so a sealed row whose stream files are
        missing shows the backing a forced seal could not wait for (RR3-3)."""
        metadata = json.dumps(
            {"kind": kind, "label": label, "streams": list(streams)}, ensure_ascii=True
        ).encode("ascii")
        return self._create(self.folder / f"start-{start_id}.bin", START.size, metadata)

    def reserve_streams(self, start_id: int, streams: dict[str, Stream]) -> None:
        for index, (name, stream) in enumerate(streams.items()):
            stream.backing = self._create(
                self.folder / f"stream-{start_id}-{index}.bin", STREAM.size, name.encode("utf-8")
            )

    def seal(
        self, status: int, *, forced: bool, ended: bool, delivered: bool, deadline: float, writer_id: int
    ) -> None:
        self.freeze()
        if self.header[0]:
            return
        HEADER.pack_into(
            self.header,
            0,
            0,
            forced,
            ended,
            delivered,
            status & 0xFFFFFFFF,
            deadline,
            time.monotonic(),
            writer_id,
        )
        self.header[0] = 1
