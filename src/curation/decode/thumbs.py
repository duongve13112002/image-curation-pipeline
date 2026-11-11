"""Thumbnails: deterministic JPEG bytes and the tar shard that holds them (docs/note/N123).

A shard member is `<sha256 hex>.jpg` in a plain ustar archive with fixed header fields (mtime 0, owner none), so the
same input and profile give byte-identical members. `thumb_offset` is the byte offset of the member's 512-byte header:
one ranged read of header plus data returns the member without scanning the file.
"""

from __future__ import annotations

import io
import tarfile
from collections.abc import Callable
from contextlib import AbstractContextManager, ExitStack
from typing import Any, Protocol

from PIL import Image

from . import features

BLOCK = 512  # protocol-bound: tar block size
# artifact-bound encoder parameters, recorded in the shard's `decode_meta.json`. `optimize` and `progressive` only change
# how the same quantised coefficients are entropy coded, so the decoded pixels are identical (tests/stages proves it);
# they are fixed so the thumbnail bytes are reproducible. The resize filter and the chroma subsampling change pixels and
# are profile values (`paths.thumb_resample`, `paths.thumb_jpeg_subsampling`, experiment A8).
JPEG_PARAMS: dict[str, Any] = {"optimize": False, "progressive": False, "format": "JPEG"}


def encode_thumbnail(
    rgb: Image.Image, long_side: int, quality: int, *, resample: Image.Resampling, subsampling: str
) -> bytes:
    """The thumbnail at `long_side` (never upscaled) as JPEG at `quality`, without metadata."""
    small = features.resized(rgb, long_side, upscale=False, resample=resample)
    out = io.BytesIO()
    small.save(out, quality=quality, subsampling=subsampling, **JPEG_PARAMS)
    return out.getvalue()


class Sink(Protocol):
    def write(self, data: bytes, /) -> int: ...


Opener = Callable[[str], AbstractContextManager[Sink]]


class TarShardWriter:
    """Streams members into numbered tar files (`<prefix>-00000.tar`, ...) opened through `opener` (a
    `ShardWriter.open`), rolling to a new file once the current one would pass `target_bytes`. A single member
    larger than the target gets a file of its own. Call `close` (or use `with`) to finish the last archive."""

    def __init__(self, opener: Opener, prefix: str, target_bytes: int) -> None:
        self._opener = opener
        self._prefix = prefix
        self._target = target_bytes
        self._stack = ExitStack()
        self._sink: Sink | None = None
        self._size = 0
        self._index = 0
        self.names: list[str] = []

    def add(self, member: str, data: bytes) -> tuple[str, int]:
        """Append one member; returns (tar file name, header offset)."""
        needed = BLOCK + len(data) + (-len(data)) % BLOCK
        if self._sink is not None and self._size > 0 and self._size + needed + 2 * BLOCK > self._target:
            self._finish_current()
        if self._sink is None:
            name = f"{self._prefix}-{self._index:05d}.tar"
            self._index += 1
            self._sink = self._stack.enter_context(self._opener(name))
            self.names.append(name)
            self._size = 0
        info = tarfile.TarInfo(member)
        info.size = len(data)
        info.mtime = 0
        info.mode = 0o644
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        offset = self._size
        header = info.tobuf(tarfile.USTAR_FORMAT, "utf-8", "strict")
        self._sink.write(header)
        self._sink.write(data)
        pad = (-len(data)) % BLOCK
        if pad:
            self._sink.write(b"\0" * pad)
        self._size += len(header) + len(data) + pad
        return self.names[-1], offset

    def _finish_current(self) -> None:
        if self._sink is not None:
            self._sink.write(b"\0" * (2 * BLOCK))  # end-of-archive marker
            self._stack.close()
            self._stack = ExitStack()
            self._sink = None

    def close(self) -> None:
        self._finish_current()

    def abort(self, exc_type: Any, exc: Any, tb: Any) -> None:
        """Release the open sink with the failure, so its writer aborts instead of finishing a partial archive."""
        self._stack.__exit__(exc_type, exc, tb)
        self._sink = None

    def __enter__(self) -> TarShardWriter:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc_type is None:
            self.close()
        else:
            self.abort(exc_type, exc, tb)


def read_member(read_range: Callable[[int, int], bytes], offset: int) -> tuple[str, bytes]:
    """Read one member by header offset: the 512-byte header, then exactly the data it declares."""
    header = read_range(offset, BLOCK)
    info = tarfile.TarInfo.frombuf(header, "utf-8", "strict")
    return info.name, read_range(offset + BLOCK, info.size)
