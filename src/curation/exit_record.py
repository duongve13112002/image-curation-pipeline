"""Process-exit evidence. The supervisor only publishes to mappings reserved on the command's threads."""

from __future__ import annotations

import json
import mmap
import os
import struct
import tempfile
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
        project = project.resolve(strict=True)
        parent = (project / ".tmp" / "teardown" / run).resolve()
        if not parent.is_relative_to(project):
            raise ValueError("teardown evidence directory escapes the project")
        parent.mkdir(parents=True, exist_ok=True)
        self.folder = Path(tempfile.mkdtemp(prefix=f"{os.getpid()}-", dir=parent))
        self.header = _mapping(self.folder / "command.bin", HEADER.size)

    def reserve(self, start_id: int, kind: str, label: str, streams: tuple[str, ...]) -> mmap.mmap:
        """The START row. Its metadata names the streams reserved next, so a sealed row whose stream files are
        missing shows the backing a forced seal could not wait for (RR3-3)."""
        metadata = json.dumps(
            {"kind": kind, "label": label, "streams": list(streams)}, ensure_ascii=True
        ).encode("ascii")
        return _mapping(self.folder / f"start-{start_id}.bin", START.size, metadata)

    def reserve_streams(self, start_id: int, streams: dict[str, Stream]) -> None:
        for index, (name, stream) in enumerate(streams.items()):
            stream.backing = _mapping(
                self.folder / f"stream-{start_id}-{index}.bin", STREAM.size, name.encode("utf-8")
            )

    def seal(
        self, status: int, *, forced: bool, ended: bool, delivered: bool, deadline: float, writer_id: int
    ) -> None:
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
