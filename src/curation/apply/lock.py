"""One apply or undo per journal at a time (T-013b pre-mortem: concurrent runs on one journal).

An operating-system lock on `<apply.journal>/apply.lock`: `fcntl.flock` on POSIX, `msvcrt.locking` on Windows. The
operating system releases it when the process ends, so a killed run never blocks its own resume, and no PID is ever
probed or signalled. Known limit: some network file systems do not honour these locks; the journal belongs on a
local disk or on a share that does."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .errors import ApplyLocked
from .fsops import is_link, native

LOCK_FILE = "apply.lock"


@contextmanager
def journal_lock(journal: Path) -> Iterator[None]:
    os.makedirs(native(journal), exist_ok=True)
    path = journal / LOCK_FILE
    if is_link(path):
        raise ApplyLocked(
            f"{path} is a link or junction; remove it (the apply script never opens a lock through one)"
        )
    fd = os.open(native(path), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        try:
            _lock(fd)
        except OSError as exc:
            raise ApplyLocked(
                f"another apply or undo holds {path}; wait for it to finish (the lock is released when it ends)"
            ) from exc
        try:
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)


if sys.platform == "win32":
    import msvcrt

    def _lock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)
