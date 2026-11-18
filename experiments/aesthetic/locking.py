"""Single-owner run lock that a killed process cannot leave stuck.

Liveness is decided by an operating-system lock held on the open lock file, not by the file's presence or
a recorded PID, so a recycled PID can never keep a dead owner alive and a live owner's lock is never taken:
Windows `msvcrt.locking` (a byte-range lock the system releases when the process ends) and POSIX
`fcntl.flock` (released when the last descriptor closes, also at process end). The file is never deleted,
which avoids the unlink race; a clean exit empties it, so non-empty content at acquisition marks a previous
owner that died without cleaning up.
"""

from __future__ import annotations

import json
import os
import sys
import time
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

# The Windows byte-range lock sits far beyond the owner record so the record stays readable.
_LOCK_OFFSET = 1 << 30


class StaleLockWarning(UserWarning):
    """A previous owner died without releasing its lock; the lock was recovered."""


@dataclass(frozen=True)
class LockInfo:
    recovered: str | None


def _try_lock(fd: int) -> bool:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def owned_lock(path: Path) -> Iterator[LockInfo]:
    """Hold `path` for the block; refuse while another live process holds it; recover a dead owner's."""
    if path.is_symlink():
        raise ValueError("lock path is a link")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0), 0o600)
    try:
        if not _try_lock(fd):
            raise FileExistsError(f"{path.name} is held by a running process")
        with path.open("rb") as stream:
            previous = stream.read(4096).strip()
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
