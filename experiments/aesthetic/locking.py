"""Single-owner run lock that a killed process cannot leave stuck.

Liveness is decided by an operating-system lock held on the open lock file, not by the file's presence or
a recorded PID, so a recycled PID can never keep a dead owner alive and a live owner's lock is never taken:
Windows `msvcrt.locking` (a byte-range lock the system releases when the process ends) and POSIX
`fcntl.flock` (released when the last descriptor closes, also at process end). The file is never deleted,
which avoids the unlink race; a clean exit empties it, so non-empty content at acquisition marks a previous
owner that died without cleaning up.

Sources and classes: docs/note/N197-os-file-lock-semantics.md. Win32 documents that the system releases
a terminated process's locks only after a time that "depends upon available system resources", so a resume
right after a kill can be refused for a moment: the refusal says so, and a caller with a short critical
section may pass `wait_seconds` to wait for the lock instead.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import sys
import time
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

# protocol-bound: the Windows byte-range lock sits far beyond the owner record so the record stays readable.
_LOCK_OFFSET = 1 << 30
# implementation-bound: a wait polls this many times per `wait_seconds`; it never changes the outcome.
_POLLS_PER_WAIT = 50
# protocol-bound: the owner record is a small JSON object.
_RECORD_BYTES = 4096


class StaleLockWarning(UserWarning):
    """A previous owner died without releasing its lock; the lock was recovered."""


@dataclass(frozen=True)
class LockInfo:
    recovered: str | None


def _held_errnos() -> frozenset[int]:
    """Errors that mean "another owner holds it" (N197); every other error is a real failure."""
    if sys.platform == "win32":
        return frozenset({errno.EACCES, getattr(errno, "EDEADLOCK", errno.EACCES)})
    return frozenset({errno.EWOULDBLOCK, errno.EAGAIN})


def _try_lock(fd: int) -> bool:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as error:
            if error.errno in _held_errnos():
                return False
            raise
        return True
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno in _held_errnos():
            return False
        raise
    return True


def _unlock(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


def _acquire(fd: int, name: str, wait_seconds: float) -> None:
    deadline = time.monotonic() + wait_seconds
    pause = wait_seconds / _POLLS_PER_WAIT
    while not _try_lock(fd):
        if time.monotonic() >= deadline:
            raise FileExistsError(
                f"{name} is held by a running process (one that has just ended can still hold it for a "
                "moment while the operating system releases it): rerun the same command; never delete "
                "the lock file"
            )
        time.sleep(pause)


@contextmanager
def owned_lock(path: Path, *, wait_seconds: float = 0.0) -> Iterator[LockInfo]:
    """Hold `path` for the block; refuse while another live process holds it; recover a dead owner's.

    `wait_seconds` is how long to keep trying while another owner holds it (0 refuses at once)."""
    if wait_seconds < 0:
        raise ValueError("lock wait must not be negative")
    if path.is_symlink():
        raise ValueError("lock path is a link")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        _acquire(fd, path.name, wait_seconds)
        os.lseek(fd, 0, os.SEEK_SET)
        previous = os.read(fd, _RECORD_BYTES).strip()  # through the held descriptor, not a second open
        recovered = None
        if previous:
            recovered = (
                f"recovered stale lock {path.name} of a dead process: {previous.decode('utf-8', 'replace')}"
            )
            warnings.warn(recovered, StaleLockWarning, stacklevel=3)
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, json.dumps({"pid": os.getpid(), "locked_at": time.time()}).encode())
        try:
            yield LockInfo(recovered)
        finally:
            os.ftruncate(fd, 0)
            _unlock(fd)
    finally:
        os.close(fd)


def file_digest(path: Path, chunk: int) -> str:
    """SHA-256 of a file read in `chunk`-byte blocks (light module: importable without torch)."""
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(chunk), b""):
            value.update(block)
    return value.hexdigest()


@contextmanager
def shard_lock(directory: Path) -> Iterator[LockInfo]:
    """Refuse a live concurrent writer; recover, with a warning, the lock of a dead one."""
    with owned_lock(directory.with_name(directory.name + ".lock")) as info:
        yield info
