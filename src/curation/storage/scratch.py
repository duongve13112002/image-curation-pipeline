"""Node-local scratch: a size-limited cache of hot shard files and the staging area of object uploads.

Scope (decision 92): scratch is a cache on ONE node. No durable result and no shard ownership depends on its
claims or leases; every result is committed to the durable store first, and losing the whole scratch folder
only costs a refill. Multi-machine safety therefore never rests on anything in this module.

How several processes on one node share it without a hidden in-memory lock:
- an entry is complete or absent: it is filled under a private temporary name and atomically renamed;
- one writer per file: an exclusive-create `.claim` file (`O_CREAT|O_EXCL`), visible to every process. A claim
  older than `storage.scratch.claim_stale_s` is taken over by renaming it away (only one taker succeeds);
- a lease is an open handle plus, on Linux, a shared `flock`; the kernel drops it when the process dies, so no
  stale lease marker exists. An evictor needs the exclusive lock, so it skips held files. On Windows an open
  handle blocks deleting the file, so the evictor's delete fails and the file is skipped (never forced);
- the used size is measured by scanning the folder, so every process sees the same numbers; a new file is
  reserved (its size set) before bytes are written, and a second scan rolls the reservation back when
  concurrent admissions overshoot the limit.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

from .errors import QuotaError, StorageError
from .pool import Counters
from .settings import ScratchSettings

if sys.platform == "win32":

    def _lock_shared(fd: int) -> None:
        """Windows: an open handle already blocks deleting the file; there is no flock to take."""

    def _try_lock_exclusive(fd: int) -> bool:
        return True

else:
    import fcntl

    def _lock_shared(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_SH)

    def _try_lock_exclusive(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True


GIB = 1024**3
# The wait between polls of another process's claim is a fixed fraction of the profile's claim age, so it needs
# no value of its own: a waiter checks sixteen times within the time after which it may take the claim over.
POLL_DIVISOR = 16


def entry_name(key: str, size: int, sha256: str | None) -> str:
    """Identity of a cached file: the same key with another size or checksum is another entry."""
    import hashlib

    return hashlib.sha256(f"{key}\0{size}\0{sha256 or ''}".encode()).hexdigest()[:40]


class Lease:
    """A held cache entry: an open read handle. Closing releases it. Not shared across threads."""

    def __init__(self, file: IO[bytes], path: Path) -> None:
        self.file = file
        self.path = path

    def close(self) -> None:
        if not self.file.closed:
            self.file.close()  # closing the descriptor drops the flock

    def __enter__(self) -> Lease:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class ScratchCache:
    def __init__(
        self,
        root: Path,
        settings: ScratchSettings,
        counters: Counters,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.root = root
        self.settings = settings
        self.counters = counters
        self._sleep = sleep
        self._clock = clock
        self.cache_dir = root / "cache"
        self.staging_dir = root / "staging"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.limit_bytes = round(settings.max_gb * GIB)

    # ---- measuring and evicting ------------------------------------------------------------------------
    def used_bytes(self) -> int:
        """Bytes held by entries (`.data`), reservations being filled (`.part`) and staged uploads; claim files
        are bookkeeping and do not count."""
        total = 0
        for folder, suffixes in ((self.cache_dir, (".data", ".part")), (self.staging_dir, (".stage",))):
            for entry in os.scandir(folder):
                try:
                    if entry.name.endswith(suffixes) and entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
                except FileNotFoundError:
                    continue
        return total

    def _try_evict(self, path: Path) -> bool:
        """Remove one entry nobody holds. True when it was removed."""
        try:
            if sys.platform == "win32":
                os.unlink(path)  # refuses while any handle is open: that is the "held" signal
                return True
            with open(path, "r+b") as handle:  # an exclusive flock over NFS emulation needs a writable handle
                if not _try_lock_exclusive(handle.fileno()):
                    return False  # held by a lease of some process
                os.unlink(path)
                return True
        except (PermissionError, FileNotFoundError):
            return False

    def _evict_one(self) -> bool:
        entries: list[tuple[float, Path]] = []
        for entry in os.scandir(self.cache_dir):
            if entry.name.endswith(".data") and entry.is_file(follow_symlinks=False):
                try:
                    entries.append((entry.stat(follow_symlinks=False).st_mtime, Path(entry.path)))
                except FileNotFoundError:
                    continue
        for _, path in sorted(entries):  # least recently used first (mtime is touched on every lease)
            if self._try_evict(path):
                self.counters.inc("scratch.evicted")
                return True
        return False

    def make_room(self, extra: int) -> None:
        """Evict least recently used unheld entries until `extra` more bytes fit, or raise `QuotaError`."""
        used = self.used_bytes()
        while used + extra > self.limit_bytes:
            if not self._evict_one():
                raise QuotaError(
                    f"scratch limit {self.limit_bytes} bytes (storage.scratch.max_gb={self.settings.max_gb}): "
                    f"{used} bytes are in use and cannot be evicted, and {extra} more are needed; raise "
                    "storage.scratch.max_gb or lower the number of shards held at once"
                )
            used = self.used_bytes()

    # ---- leases and claims -----------------------------------------------------------------------------
    def _open_lease(self, entry: Path, size: int) -> Lease | None:
        try:
            handle = open(entry, "rb")
        except FileNotFoundError:
            return None
        try:
            _lock_shared(handle.fileno())
            st = os.fstat(handle.fileno())
            if st.st_nlink == 0 or st.st_size != size:  # evicted between open and lock, or a wrong file
                handle.close()
                return None
            os.utime(entry)  # "recently used" for the LRU order; a failure here only ages the entry
        except FileNotFoundError:
            pass
        except BaseException:
            handle.close()
            raise
        return Lease(handle, entry)

    def _claim_path(self, name: str) -> Path:
        return self.cache_dir / f"{name}.claim"

    def _try_claim(self, name: str) -> bool:
        try:
            fd = os.open(self._claim_path(name), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"host": socket.gethostname(), "pid": os.getpid(), "at": self._clock()}, f)
        return True

    def _claim_is_stale(self, name: str) -> bool:
        try:
            age = self._clock() - self._claim_path(name).stat().st_mtime
        except FileNotFoundError:
            return False
        return age > self.settings.claim_stale_s

    def _break_claim(self, name: str) -> None:
        """Take over a dead writer's claim: rename it away; only one concurrent taker succeeds."""
        away = self._claim_path(name).with_suffix(f".stale-{uuid.uuid4().hex}")
        try:
            os.replace(self._claim_path(name), away)
        except FileNotFoundError:
            return
        self.counters.inc("scratch.claims_taken_over")
        try:
            os.unlink(away)
        except FileNotFoundError:
            pass

    def lease(self, name: str, size: int, fill: Callable[[Path], None]) -> Lease:
        """A held handle on the entry `name`, filled by `fill(part_path)` when absent.

        `fill` writes exactly `size` bytes into the file it is given; it must raise on any failure.
        """
        entry = self.cache_dir / f"{name}.data"
        poll = self.settings.claim_stale_s / POLL_DIVISOR
        filled_here = False
        while True:
            held = self._open_lease(entry, size)
            if held is not None:
                if not filled_here:
                    self.counters.inc("scratch.hits")
                return held
            owns = True
            if self.settings.one_writer_per_file:
                owns = self._try_claim(name)
                if not owns:
                    if self._claim_is_stale(name):
                        self._break_claim(name)
                    else:
                        self._sleep(poll)
                    continue
            try:
                if self._open_ok(entry, size):  # filled by another process while we claimed
                    continue
                self._fill(entry, name, size, fill)
                filled_here = True
                self.counters.inc("scratch.fills")
            finally:
                if self.settings.one_writer_per_file:
                    try:
                        os.unlink(self._claim_path(name))
                    except FileNotFoundError:
                        pass

    def _open_ok(self, entry: Path, size: int) -> bool:
        try:
            return entry.stat().st_size == size
        except FileNotFoundError:
            return False

    def _fill(self, entry: Path, name: str, size: int, fill: Callable[[Path], None]) -> None:
        part = self.cache_dir / f"{name}.{uuid.uuid4().hex}.part"
        reserved = False
        try:
            for round_ in (0, 1):  # the second round only follows a rolled-back concurrent overshoot
                self.make_room(size)
                with open(part, "xb") as f:
                    f.truncate(size)  # the reservation other processes' scans see
                reserved = True
                if self.used_bytes() <= self.limit_bytes:
                    break
                os.unlink(part)
                reserved = False
                if round_ == 1:
                    raise QuotaError(
                        "concurrent processes filled the scratch limit while this file was being reserved; "
                        "raise storage.scratch.max_gb or run fewer readers per node"
                    )
            fill(part)
            if part.stat().st_size != size:
                raise StorageError(
                    f"scratch fill of {name} produced {part.stat().st_size} bytes, expected {size}"
                )
            with open(part, "r+b") as f:  # Windows fsync needs a writable handle
                os.fsync(f.fileno())  # content before the name, like every commit in this layer
            os.replace(part, entry)
            reserved = False
        finally:
            if reserved or part.exists():
                try:
                    os.unlink(part)
                except FileNotFoundError:
                    pass

    # ---- staging for uploads ---------------------------------------------------------------------------
    def staging_file(self) -> StagedFile:
        return StagedFile(self)


class StagedFile:
    """A temporary local file that an object upload is staged from; its growth counts against the limit."""

    def __init__(self, cache: ScratchCache) -> None:
        self.cache = cache
        self.path = cache.staging_dir / f"{uuid.uuid4().hex}.stage"
        self.file: Any = open(self.path, "xb")

    def write(self, data: memoryview) -> None:
        # Room is made for exactly the bytes about to be written: unheld cache entries are evicted, and
        # QuotaError is raised when the files in use leave no room. Nothing is written past the limit.
        self.cache.make_room(len(data))
        self.file.write(data)

    def finish(self) -> Path:
        self.file.flush()
        os.fsync(self.file.fileno())
        self.file.close()
        return self.path

    def discard(self) -> None:
        try:
            self.file.close()
        finally:
            try:
                os.unlink(self.path)
            except FileNotFoundError:
                pass
