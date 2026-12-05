"""Node-local scratch: a size-limited cache of hot shard files and the staging area of object uploads.

Scope (decision 92): scratch is a cache on ONE node. No durable result and no shard ownership depends on its
claims or leases; every result is committed to the durable store first, and losing the whole scratch folder
only costs a refill. Multi-machine safety therefore never rests on anything in this module.

How several processes on one node share it without a hidden in-memory lock (everything a decision rests on is a
file in the scratch folder, visible to every process):
- an entry is complete or absent: it is filled under a private temporary name and atomically renamed;
- one writer per file: an exclusive-create `.claim` file (`O_CREAT|O_EXCL`) holding a random token. While the
  owner's fill PROGRESSES (the part file's modification time moves; the fill touches it after every block it
  writes or checks) a timer refreshes the claim's modification time at an interval below
  `storage.scratch.claim_stale_s`, so a claim is stale when its owner died or stalled. A taker renames a stale
  claim away, checks that it holds the token it judged stale and that the claim is still stale, and puts it back
  otherwise; the owner removes its claim only while the token is its own. An owner whose claim was taken
  notices before it publishes (token check) and publishes with an exclusive hard link, so it can never replace
  the result of the new owner; the cost of a takeover is one repeated download;
- a lease is an open handle plus, on Linux, a shared `flock`; the kernel drops it when the process dies, so no
  stale lease marker exists. An evictor needs the exclusive lock, so it skips held files. On Windows an open
  handle blocks deleting the file, so the evictor's delete fails and the file is skipped (never forced);
- the used size is measured by `os.stat` of every file (a directory entry's size is stale on Windows for a file
  that is open for writing). A new file or a growth is reserved (the file is extended) before bytes are written,
  and a second scan rolls the reservation back when concurrent admissions overshoot the limit; a staged upload
  reserves geometric spare from free room in a separate `.spare` file, so its scans grow with the log of its writes,
  not their number, and any writer short of room drops spares before refusing or evicting;
- `.part` and `.stage` files of dead processes (not written for `claim_stale_s`; a staged file also not held
  open, which includes the whole upload and its retries) are reclaimed when room is needed, and reported
  separately in the quota message, as are `.stale-*` files that a killed taker left.

Ages come from the scratch folder's own clock: the modification time of a file touched with `os.utime(path, None)`,
so a shared (NFS) folder compares server times with server times.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from curation import fspath, teardown

from .errors import QuotaError, StorageConfigError, StorageError
from .keys import WINDOWS_MAX_PATH_CHARS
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
IS_WINDOWS = os.name == "nt"  # a module constant so that a test can exercise the Windows path check anywhere
WINDOWS_ACCESS_DENIED = 5  # protocol-bound: ERROR_ACCESS_DENIED
# The owner of a claim or of a partial file refreshes it this many times within `claim_stale_s`, so two refreshes
# may be missed before anyone treats it as dead. A ratio, not a duration: the time comes from the profile.
HEARTBEAT_DIVISOR = 3
# A staged file's spare reservation takes at most this share of the free room a scan saw, so concurrent writers keep
# the rest (PF-005). A ratio, not a size: the limit comes from the profile.
SPARE_SHARE_DIVISOR = 2
# Longest file name the cache creates (`<40 hex>.stale-<32 hex>`): the Windows path check reserves it.
LONGEST_NAME_CHARS = 40 + len(".stale-") + 32


def entry_name(key: str, size: int, sha256: str | None) -> str:
    """Identity of a cached file: the same key with another size or checksum is another entry."""
    import hashlib

    return hashlib.sha256(f"{key}\0{size}\0{sha256 or ''}".encode()).hexdigest()[:40]


def _vanished_after_denial(entry: Path, exc: PermissionError) -> bool:
    """An access denial is a vanished entry only when a follow-up stat confirms its absence."""
    if not IS_WINDOWS or getattr(exc, "winerror", None) != WINDOWS_ACCESS_DENIED:
        return False
    try:
        entry.stat()
    except FileNotFoundError:
        return True
    except PermissionError:
        return False  # a pending delete and an ACL denial are indistinguishable here
    return False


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


@dataclass(frozen=True, slots=True)
class Usage:
    entries: int  # bytes of complete cache entries (`.data`)
    unfinished: int  # bytes reserved by fills in progress (`.part`) and staged uploads (`.stage`)

    @property
    def total(self) -> int:
        return self.entries + self.unfinished


class _ClaimLost(Exception):
    """The claim this fill ran under now belongs to another process (it was judged stale and taken over)."""


def _unlink_quietly(path: Path) -> None:
    """Remove a staged or spare file. A refusal is quiet too (AF24-N1): on Windows a peer deleting the same file holds
    it (`PermissionError`); whatever stays is counted by every scan and dropped or reclaimed by `make_room`."""
    try:
        os.unlink(path)
    except (FileNotFoundError, PermissionError):
        pass


def mark_progress(path: Path) -> None:
    """A fill calls this after each block it writes or checks: the part file's modification time is the progress
    signal that keeps the owner's claim alive (a write moves it by itself; a read-only step must call this)."""
    try:
        os.utime(path, None)
    except OSError:
        pass  # the part file was reclaimed or replaced: the fill's own checks report that


class _Heartbeat:
    """Vouches for a fill's claim while the fill makes progress, and only then.

    Every `interval` it looks at the part file's modification time. If it moved since the last look, the claim's
    modification time is refreshed (when the claim still holds the owner's token); if not, nothing is refreshed,
    so a stalled owner's claim goes stale after `claim_stale_s` and a waiter takes over. All the shared state is
    in the files' modification times; `lost` only tells the owner's own thread that the token changed."""

    def __init__(
        self, progress: Path, claim: Path | None, still_ours: Callable[[], bool] | None, interval: float
    ) -> None:
        self._progress = progress
        self._claim = claim
        self._still_ours = still_ours
        self._interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="scratch-heartbeat", daemon=True)
        self.lost = False

    def _moved(self) -> int | None:
        try:
            return os.stat(self._progress).st_mtime_ns
        except OSError:
            return None

    def _run(self) -> None:
        seen = self._moved()
        while not self._stop.wait(self._interval):
            now = self._moved()
            if now == seen:
                continue  # no progress since the last look: do not vouch for the owner
            seen = now
            if self._claim is None or self._still_ours is None:
                continue
            if not self._still_ours():
                self.lost = True  # taken over: never refresh another owner's claim
                return
            try:
                os.utime(self._claim, None)
            except OSError:
                continue  # removed or taken over: the next look finds out

    def __enter__(self) -> _Heartbeat:
        self._thread.start()
        return self

    def __exit__(self, kind: object, value: BaseException | None, tb: object) -> None:
        self._stop.set()
        # a stalled mount can hold the stat or touch: the join is bounded by the command clock (T-HANG G5)
        teardown.exit_settled(
            value, lambda: teardown.join_in_command(self._thread, "storage scratch", "claim heartbeat")
        )


class ScratchCache:
    def __init__(
        self,
        root: Path,
        settings: ScratchSettings,
        counters: Counters,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] | None = None,
    ) -> None:
        """`clock`: a test double of the folder's clock; by default the folder supplies its own time."""
        self.root = root
        self.settings = settings
        self.counters = counters
        self._sleep = sleep
        self._clock = clock
        self.cache_dir = root / "cache"
        self.staging_dir = root / "staging"
        self._clock_path = root / ".clock"
        for directory in (self.cache_dir, self.staging_dir, self._clock_path):
            if not fspath.is_under(fspath.resolve(directory), fspath.resolve(root)):
                raise StorageConfigError(f"scratch directory {directory} resolves outside its scratch root")
        if IS_WINDOWS and len(str(self.cache_dir)) + 1 + LONGEST_NAME_CHARS > WINDOWS_MAX_PATH_CHARS:
            raise StorageConfigError(
                f"storage.scratch.path {str(root)[:60]!r}... is too long: its longest file name would pass "
                f"{WINDOWS_MAX_PATH_CHARS} characters, the Windows path limit; choose a shorter folder"
            )
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.limit_bytes = round(settings.max_gb * GIB)

    # ---- time and size ---------------------------------------------------------------------------------
    def now(self) -> float:
        """Now on the scratch folder's own clock (see the module docstring)."""
        if self._clock is not None:
            return self._clock()
        try:
            os.utime(self._clock_path, None)
        except FileNotFoundError:
            self._clock_path.touch()
        return os.stat(self._clock_path).st_mtime

    def usage(self) -> Usage:
        """Real sizes by `os.stat` (never `DirEntry.stat`, whose size is stale for a file open for writing on
        Windows). Claim files are bookkeeping and do not count."""
        entries = unfinished = 0
        for folder, suffixes in (
            (self.cache_dir, (".data", ".part")),
            (self.staging_dir, (".stage", ".spare")),
        ):
            for entry in os.scandir(folder):
                if not entry.name.endswith(suffixes) or entry.is_symlink():
                    continue
                try:
                    info = os.stat(entry.path)
                except FileNotFoundError:
                    continue
                size = info.st_size
                if entry.name.endswith(".part") and info.st_nlink > 1:
                    continue  # already published as an entry (a hard link): the entry is the one that counts
                if entry.name.endswith(".data"):
                    entries += size
                else:
                    unfinished += size
        return Usage(entries, unfinished)

    def used_bytes(self) -> int:
        return self.usage().total

    # ---- evicting and reclaiming -----------------------------------------------------------------------
    def _try_evict(self, path: Path) -> bool:
        """Remove one file nobody holds. True when it was removed."""
        try:
            if sys.platform == "win32":
                os.unlink(path)  # refuses while any handle is open: that is the "held" signal
                return True
            with open(path, "r+b") as handle:  # an exclusive flock over NFS emulation needs a writable handle
                if not _try_lock_exclusive(handle.fileno()):
                    return False  # held by a lease or an upload of some process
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

    def _reclaim_dead(self) -> bool:
        """Remove `.part` and `.stage` files whose owner is gone: not refreshed for `claim_stale_s` and, for a
        staged upload, not held open by any process. True when something was removed."""
        now, stale = self.now(), self.settings.claim_stale_s
        removed = False
        self._remove_taker_leftovers(now, stale)
        for folder, suffix in ((self.cache_dir, ".part"), (self.staging_dir, ".stage")):
            for entry in os.scandir(folder):
                if not entry.name.endswith(suffix) or entry.is_symlink():
                    continue
                try:
                    if now - os.stat(entry.path).st_mtime <= stale:
                        continue
                    if suffix == ".stage":
                        gone = self._try_evict(Path(entry.path))
                    else:
                        os.unlink(entry.path)
                        gone = True
                except (FileNotFoundError, PermissionError):
                    continue
                if gone:
                    self.counters.inc("scratch.dead_reclaimed")
                    removed = True
        return removed

    def _drop_spare(self) -> bool:
        """Remove one `.spare` file (a staged upload's unwritten reservation, live or dead). Always safe: its owner
        notices on its next write (the spare file is gone) and re-checks the growth against the shared scan."""
        for entry in os.scandir(self.staging_dir):
            if not entry.name.endswith(".spare") or entry.is_symlink():
                continue
            try:
                os.unlink(entry.path)
            except (FileNotFoundError, PermissionError):
                continue  # gone already, or (Windows) its owner is resizing it right now
            self.counters.inc("scratch.spare_dropped")
            return True
        return False

    def _remove_taker_leftovers(self, now: float, stale: float) -> None:
        """`<name>.stale-<hex>` is a claim a taker renamed away; a killed taker never removes it."""
        for entry in os.scandir(self.cache_dir):
            if ".stale-" not in entry.name or entry.is_symlink():
                continue
            try:
                if now - os.stat(entry.path).st_mtime > stale:
                    os.unlink(entry.path)
                    self.counters.inc("scratch.taker_leftovers_removed")
            except (FileNotFoundError, PermissionError):
                continue

    def make_room(self, extra: int) -> Usage:
        """Reclaim dead partial files and evict least recently used unheld entries until `extra` more bytes fit,
        or raise `QuotaError`. Returns the usage of the last scan (the one that fitted)."""
        use = self.usage()
        while use.total + extra > self.limit_bytes:
            # spare reservations go before cache entries: they hold no data (fix round 1, AF24-C4)
            if not (self._reclaim_dead() or self._drop_spare() or self._evict_one()):
                raise QuotaError(
                    f"scratch limit {self.limit_bytes} bytes (storage.scratch.max_gb={self.settings.max_gb}): "
                    f"{use.entries} bytes are cache entries in use that cannot be evicted and {use.unfinished} "
                    "bytes belong to fills or uploads that are still running (a dead one is reclaimed after "
                    f"storage.scratch.claim_stale_s={self.settings.claim_stale_s} s), and {extra} more are "
                    "needed; raise storage.scratch.max_gb or lower the number of shards held at once"
                )
            use = self.usage()
        return use

    def reserve_growth(self, file: Any, current: int, extra: int, grow_with: int, spare_path: Path) -> int:
        """Extend `file` (currently `current` bytes) by `extra` bytes before they are written, so that every
        process's scan sees the bytes, and return the spare bytes reserved in `spare_path`. If concurrent admissions
        overshoot the limit the growth is rolled back and tried once more with exactly `extra`; then `QuotaError`.

        PF-005: the first round also reserves up to `grow_with` spare bytes (the caller passes what it has written
        so far, so a growing file doubles and pays O(log n) scans instead of two scans per write). Spare bytes come
        only from free room, at most 1/SPARE_SHARE_DIVISOR of what the scan saw, never from eviction, and pass the
        same shared re-scan as `extra`. They live in their own `.spare` file (AF24-C4): every scan counts it, and any
        writer that needs room removes it before refusing real bytes or evicting entries, so a spare never makes a
        write fail that would fit without it. A dead writer's spare is dropped the same way; no process-local count
        decides anything."""
        for round_ in (0, 1):
            use = self.make_room(extra)
            spare = 0
            if round_ == 0:
                free = self.limit_bytes - use.total - extra
                spare = max(0, min(grow_with, free // SPARE_SHARE_DIVISOR))
            file.truncate(current + extra)
            if spare:
                try:
                    with open(spare_path, "ab") as reserve:
                        reserve.truncate(spare)
                except PermissionError:
                    spare = 0  # AF24-N1: a peer is deleting the old spare (Windows); no spare this time
            if self.used_bytes() <= self.limit_bytes:
                return spare
            file.truncate(current)
            _unlink_quietly(spare_path)
        raise QuotaError(
            "concurrent processes filled the scratch limit while this upload was being staged; "
            "raise storage.scratch.max_gb or run fewer writers per node"
        )

    # ---- leases and claims -----------------------------------------------------------------------------
    def _open_lease(self, entry: Path, size: int) -> Lease | None:
        try:
            handle = open(entry, "rb")
        except FileNotFoundError:
            return None
        except PermissionError as exc:
            if _vanished_after_denial(entry, exc):
                return None
            raise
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

    def _try_claim(self, name: str) -> str | None:
        """Create the claim; returns its random token, or None when another claim exists."""
        token = uuid.uuid4().hex
        try:
            fd = os.open(self._claim_path(name), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return None
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"token": token, "host": socket.gethostname(), "pid": os.getpid()}, f)
        return token

    @staticmethod
    def _read_token(path: Path) -> str | None:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        token = doc.get("token") if isinstance(doc, dict) else None
        return token if isinstance(token, str) else None

    def _claim_state(self, name: str) -> tuple[bool, str | None] | None:
        """(stale, token) of the claim, or None when there is no claim."""
        path = self._claim_path(name)
        try:
            age = self.now() - os.stat(path).st_mtime
        except FileNotFoundError:
            return None
        return age > self.settings.claim_stale_s, self._read_token(path)

    def _break_claim(self, name: str, token: str | None) -> None:
        """Take over a dead writer's claim: rename it away (only one concurrent taker succeeds), then check that
        what was renamed is the claim that was judged stale; otherwise put it back."""
        path = self._claim_path(name)
        away = path.with_suffix(f".stale-{uuid.uuid4().hex}")
        try:
            os.replace(path, away)
        except FileNotFoundError:
            return
        try:
            still_stale = self.now() - os.stat(away).st_mtime > self.settings.claim_stale_s
            if self._read_token(away) == token and still_stale:
                self.counters.inc("scratch.claims_taken_over")
                return
            try:  # a live claim was renamed (it was replaced or refreshed in between): give it back
                os.link(away, path)
            except FileExistsError:
                pass  # someone already made a new claim; the renamed one is discarded
            self.counters.inc("scratch.claim_break_undone")
        finally:
            try:
                os.unlink(away)
            except FileNotFoundError:
                pass

    def _release_claim(self, name: str, token: str) -> None:
        path = self._claim_path(name)
        if self._read_token(path) != token:
            return  # not ours any more: never remove another process's claim
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass

    def lease(self, name: str, size: int, fill: Callable[[Path], None]) -> Lease:
        """A held handle on the entry `name`, filled by `fill(part_path)` when absent.

        `fill` writes exactly `size` bytes into the file it is given; it must raise on any failure.
        """
        entry = self.cache_dir / f"{name}.data"
        filled_here = False
        while True:
            held = self._open_lease(entry, size)
            if held is not None:
                if not filled_here:
                    self.counters.inc("scratch.hits")
                return held
            token: str | None = None
            if self.settings.one_writer_per_file:
                token = self._try_claim(name)
                if token is None:
                    state = self._claim_state(name)
                    if state is not None and state[0]:
                        self._break_claim(name, state[1])
                    elif state is not None:
                        self._sleep(self.settings.claim_poll_s)
                    continue
            try:
                if self._open_ok(entry, size):  # filled by another process while we claimed
                    continue
                self._fill(entry, name, size, fill, token)
                filled_here = True
                self.counters.inc("scratch.fills")
            except _ClaimLost:
                self.counters.inc(
                    "scratch.claims_lost"
                )  # another owner took over: its result is the one used
                continue
            finally:
                if token is not None:
                    self._release_claim(name, token)

    def _open_ok(self, entry: Path, size: int) -> bool:
        try:
            return entry.stat().st_size == size
        except FileNotFoundError:
            return False
        except PermissionError as exc:
            if _vanished_after_denial(entry, exc):
                return False
            raise

    def _fill(
        self, entry: Path, name: str, size: int, fill: Callable[[Path], None], token: str | None
    ) -> None:
        claim = self._claim_path(name) if token is not None else None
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
            interval = self.settings.claim_stale_s / HEARTBEAT_DIVISOR

            def ours() -> bool:
                return claim is not None and self._read_token(claim) == token

            with _Heartbeat(part, claim, ours, interval) as beat:
                fill(part)
            if claim is not None and (beat.lost or not ours()):
                raise _ClaimLost(name)  # noticed before anything is published
            if os.stat(part).st_size != size:
                raise StorageError(
                    f"scratch fill of {name} produced {os.stat(part).st_size} bytes, expected {size}"
                )
            with open(part, "r+b") as synced:  # Windows fsync needs a writable handle
                os.fsync(synced.fileno())  # content before the name, like every commit in this layer
            if claim is not None and not ours():
                raise _ClaimLost(name)
            self._publish(part, entry, size)
            reserved = False
        finally:
            if reserved or part.exists():
                try:
                    os.unlink(part)
                except FileNotFoundError:
                    pass

    def _publish(self, part: Path, entry: Path, size: int) -> None:
        """Make the finished part file the entry without ever replacing a complete entry somebody else published
        (a hard link fails when the name exists); a missing or wrong-sized entry is replaced."""
        try:
            os.link(part, entry)
        except FileExistsError:
            if not self._open_ok(entry, size):
                os.replace(part, entry)  # a broken entry of another size
        except OSError:
            os.replace(part, entry)  # a file system without hard links: the token check above is the guard

    # ---- staging for uploads ---------------------------------------------------------------------------
    def staging_file(self) -> StagedFile:
        return StagedFile(self)


class StagedFile:
    """A temporary local file that an object upload is staged from; its growth counts against the limit.

    A write that does not fit the file's current length first extends it (a reservation every process's scan sees,
    with geometric spare: `ScratchCache.reserve_growth`), then writes into the reserved bytes, so the limit holds for
    many small writes and for several writers at once. The file is held open (and flocked on Linux) from its creation
    until `discard()`, through the whole upload with its retries and backoff (`finish()` cuts the unused spare and
    makes the bytes durable), which is how a reclaiming process tells a live upload from a dead one.
    """

    def __init__(self, cache: ScratchCache) -> None:
        self.cache = cache
        self.path = cache.staging_dir / f"{uuid.uuid4().hex}.stage"
        self.file: Any = open(self.path, "xb", buffering=0)  # unbuffered: the OS sees every byte at once
        _lock_shared(self.file.fileno())
        self.spare_path = self.path.with_suffix(".spare")
        self._size = 0  # bytes written: the staged file's length
        self._spare = 0  # this writer's belief about its `.spare` file; the file itself is what scans count

    def write(self, data: memoryview) -> None:
        view = memoryview(data).cast("B")
        if not len(view):
            return
        if not self._write_into_spare(view):
            _unlink_quietly(self.spare_path)  # its own spare is re-planned with the growth
            self._spare = 0
            self._spare = self.cache.reserve_growth(
                self.file, self._size, len(view), grow_with=self._size, spare_path=self.spare_path
            )
            self._put(view)
        self._size += len(view)

    def _put(self, view: memoryview) -> None:
        self.file.seek(self._size)
        done = 0
        while done < len(view):
            done += self.file.write(view[done:])

    def _write_into_spare(self, view: memoryview) -> bool:
        """Write `view` into the spare without a scan: the staged file grows first and the spare shrinks after, so a
        scan in between over-counts, never under-counts. If another writer dropped the spare meanwhile, the growth is
        checked like a reservation and rolled back when it passes the limit (False: reserve normally)."""
        n = len(view)
        if n > self._spare:
            return False
        self._put(view)
        try:
            os.truncate(self.spare_path, self._spare - n)
            self._spare -= n
            return True
        except (FileNotFoundError, PermissionError):  # gone, or (Windows, AF24-N1) a peer is deleting it now
            self._spare = 0
            if self.cache.used_bytes() <= self.cache.limit_bytes:
                return True
            self.file.truncate(self._size)
            return False

    def finish(self) -> Path:
        """Drop the unused spare, make the staged bytes durable and return the path to upload from. The handle stays
        open: the upload reads the file through another handle (sharing allows it), and this one keeps the file
        protected from reclaiming until `discard()`."""
        _unlink_quietly(self.spare_path)
        self._spare = 0
        os.fsync(self.file.fileno())
        return self.path

    def discard(self) -> None:
        try:
            self.file.close()
        finally:
            _unlink_quietly(self.spare_path)
            _unlink_quietly(self.path)
