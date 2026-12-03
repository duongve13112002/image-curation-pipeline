"""The backend interface, the atomic writer and the range reader every backend and stage shares.

A stage never names a backend: it calls `Storage` (layer.py), which delegates to a `StorageBackend`. The
interface is the smallest set the stages need: read an object or a byte range, write an object atomically,
list a prefix by pages, delete, stat, open for reading and writing. There is no rename, no append and no
in-place update, because an object store has none (N059); `copy` is optional and probed.
"""

from __future__ import annotations

import hashlib
import io
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Protocol

from .errors import StorageError


@dataclass(frozen=True, slots=True)
class ObjectInfo:
    key: str
    size: int
    modified: float  # seconds since the epoch, as the store reports it


@dataclass(frozen=True, slots=True)
class WriteResult:
    key: str
    size: int
    sha256: str


class AtomicWriter(io.RawIOBase):
    """A sink for one object. Nothing is visible until `commit()`; `abort()` discards the bytes.

    It counts bytes and computes the sha256 while they stream through, so the checksum recorded in the state
    file costs no second read. `close()` is a no-op on purpose: Arrow writers may close a file-like they were
    given, and that must never commit or discard anything; only `commit()` and `abort()` end the writer.
    """

    def __init__(self, key: str) -> None:
        super().__init__()
        self.key = key
        self._sha = hashlib.sha256()
        self._size = 0
        self._ended = False
        # F-068: run by the backend as the last step before the object becomes visible (after the bytes are
        # staged, immediately before the replace or upload). It raises to refuse a stale publication.
        self.precondition: Callable[[], None] | None = None

    def _verify(self) -> None:
        if self.precondition is not None:
            self.precondition()

    # -- file-like surface used by pyarrow and by callers
    def writable(self) -> bool:
        return True

    def readable(self) -> bool:
        return False

    def seekable(self) -> bool:
        return False

    def tell(self) -> int:
        return self._size

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None

    def write(self, data: bytes | bytearray | memoryview) -> int:  # type: ignore[override]
        if self._ended:
            raise StorageError(f"writer of {self.key!r} is already committed or aborted")
        view = memoryview(data).cast("B")
        self._sink(view)
        self._sha.update(view)
        self._size += len(view)
        return len(view)

    # -- backend hooks
    def _sink(self, data: memoryview) -> None:
        raise NotImplementedError

    def _commit(self) -> None:
        raise NotImplementedError

    def _abort(self) -> None:
        raise NotImplementedError

    # -- lifecycle
    def commit(self) -> WriteResult:
        if self._ended:
            raise StorageError(f"writer of {self.key!r} is already committed or aborted")
        self._ended = True
        try:
            self._commit()
        except BaseException:
            self._ended = True
            raise
        return WriteResult(self.key, self._size, self._sha.hexdigest())

    def abort(self) -> None:
        if self._ended:
            return
        self._ended = True
        self._abort()

    def __enter__(self) -> AtomicWriter:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if not self._ended:
            self.abort()


@dataclass(frozen=True, slots=True)
class Page:
    """One page of a listing, in key order. `token` is None on the last page.

    `prefixes` is filled only by a shallow listing: the sub-folders one level below the listed prefix, each as a
    full key prefix ending in `/` (S3 `CommonPrefixes`)."""

    items: tuple[ObjectInfo, ...]
    token: str | None
    prefixes: tuple[str, ...] = ()


class StorageBackend(Protocol):
    """What a backend offers. Keys are validated by the caller (`keys.validate_key`)."""

    name: str

    def read(self, key: str) -> bytes: ...

    def read_range(self, key: str, offset: int, length: int) -> bytes: ...

    def stat(self, key: str) -> ObjectInfo | None: ...

    def list_pages(self, prefix: str, *, shallow: bool = False) -> Iterator[Page]:
        """Keys under `prefix/` (the whole root for ''), in full-key order: the UTF-8 bytes of the keys, which is
        the order an object store returns. `shallow` lists one folder level: the objects directly below the
        prefix in `items` and the sub-folders in `prefixes`. The listing is not a snapshot."""
        ...

    def delete(self, key: str) -> None: ...

    def remove_empty_dir(self, key: str) -> None:
        """Remove an empty directory (posix); a no-op on a store that has no directories."""
        ...

    def open_writer(self, key: str) -> AtomicWriter: ...

    def create_if_absent(self, key: str, data: bytes) -> bool:
        """Atomically create one object; return false when the key already exists."""
        ...

    def copy(self, src: str, dst: str) -> None: ...

    def close(self) -> None: ...


def write_bytes(backend: StorageBackend, key: str, data: bytes) -> WriteResult:
    """Write a whole object atomically."""
    with backend.open_writer(key) as writer:
        writer.write(data)
        return writer.commit()


class RangeReader(io.RawIOBase):
    """A seekable, read-only file over ranged reads, for Parquet and Arrow readers.

    `block_bytes` is the read-ahead (`storage.read.range_read_mb`): a read that misses the buffer fetches at
    least one block. Reads are serialised by a lock because Arrow may call from several threads.
    """

    def __init__(self, fetch: Callable[[int, int], bytes], size: int, block_bytes: int) -> None:
        super().__init__()
        if block_bytes < 1:
            raise StorageError("the read-ahead block must be at least one byte")
        self._fetch = fetch
        self._size = size
        self._block = block_bytes
        self._pos = 0
        self._buf = b""
        self._buf_start = 0
        self._lock = threading.Lock()

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def writable(self) -> bool:
        return False

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        with self._lock:
            base = {io.SEEK_SET: 0, io.SEEK_CUR: self._pos, io.SEEK_END: self._size}.get(whence)
            if base is None:
                raise ValueError(f"invalid whence {whence}")
            target = base + offset
            if target < 0:
                raise ValueError("negative seek position")
            self._pos = target
            return target

    def _read_at(self, pos: int, n: int) -> bytes:
        if n < 0:
            n = self._size - pos
        n = max(0, min(n, self._size - pos))
        if n == 0:
            return b""
        if not (self._buf_start <= pos and pos + n <= self._buf_start + len(self._buf)):
            want = min(max(n, self._block), self._size - pos)
            self._buf = self._fetch(pos, want)
            self._buf_start = pos
            if len(self._buf) < n:
                raise StorageError(f"short ranged read: wanted {n} bytes at {pos}, got {len(self._buf)}")
        start = pos - self._buf_start
        return self._buf[start : start + n]

    def read(self, size: int = -1) -> bytes:
        with self._lock:
            out = self._read_at(self._pos, size if size is not None else -1)
            self._pos += len(out)
            return out

    def readall(self) -> bytes:
        return self.read(-1)

    def readinto(self, buffer: bytearray | memoryview) -> int:  # type: ignore[override]
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)

    def close(self) -> None:
        self._buf = b""
        super().close()
