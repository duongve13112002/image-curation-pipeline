"""No-clobber file operations of the apply script (T-013b). Nothing here ever replaces an existing destination.

Verified on the project interpreter (CPython 3.12.10, `.tmp/T-013b` experiment, task file "Research evidence"):
`os.link` and, on Windows, `os.rename` raise `FileExistsError` when the destination exists; `os.replace` and
`shutil.copy2` overwrite it silently, so neither is used onto a destination we do not own. A hard link cannot cross a
volume (`EXDEV`, Windows error 17) and some file systems have none (FAT, exFAT, some network shares); the callers then
copy, verify and only afterwards remove a source.

Every path handed to the operating system goes through `native`: on Windows the resolved absolute path gets the
extended-length prefix so a deep tree is not limited to 260 characters whatever the system's long-path setting is.
"""

from __future__ import annotations

import errno
import hashlib
import os
import shutil
import stat
from pathlib import Path

from curation import fspath

# protocol-bound: copy buffer for streaming hash and copy (bounded memory per worker, not a tuning value)
_BUFFER = 1 << 20
# protocol-bound: Windows error codes of a hard link that cannot be made (not same device, invalid function, unsupported)
_WIN_CROSS = frozenset({17})
_WIN_UNSUPPORTED = frozenset({1, 50})
_POSIX_UNSUPPORTED = frozenset({errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EMLINK})


def native(path: Path) -> str:
    """The string the operating system gets for an absolute path (extended-length form on Windows)."""
    text = str(path)
    if os.name != "nt" or text.startswith(fspath.EXTENDED_PREFIX):
        return text
    if text.startswith("\\\\"):
        return fspath.EXTENDED_UNC_PREFIX + text[2:]
    return fspath.EXTENDED_PREFIX + text


def lexists(path: Path) -> bool:
    return os.path.lexists(native(path))


def is_link(path: Path) -> bool:
    """A symbolic link, a junction or any other reparse point (never followed by the apply script)."""
    try:
        st = os.lstat(native(path))
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def is_regular(path: Path) -> bool:
    try:
        return stat.S_ISREG(os.lstat(native(path)).st_mode)
    except FileNotFoundError:
        return False


def size_of(path: Path) -> int:
    return os.stat(native(path)).st_size


def hash_file(path: Path) -> tuple[str, int]:
    """`(sha256:<hex>, size)` of a file, streamed."""
    h = hashlib.sha256()
    n = 0
    with open(native(path), "rb") as fh:
        while chunk := fh.read(_BUFFER):
            h.update(chunk)
            n += len(chunk)
    return "sha256:" + h.hexdigest(), n


def ensure_dir(directory: Path, root: Path) -> None:
    """Create `directory` (and parents) and check that it resolves, links included, inside `root`."""
    if not fspath.is_under(directory, root):
        raise OSError(f"{directory} is not below {root}")
    os.makedirs(native(directory), exist_ok=True)
    if not fspath.is_under(fspath.resolve(directory), fspath.resolve(root)):
        raise OSError(f"{directory} resolves (links included) outside {root}")


def copy_to_part(src: Path, part: Path) -> tuple[str, int]:
    """Copy `src` into the new file `part` (refused when it exists), fsync it, copy the timestamps; returns the sha256
    and size of the bytes written."""
    h = hashlib.sha256()
    n = 0
    with open(native(src), "rb") as fin, open(native(part), "xb") as fout:
        while chunk := fin.read(_BUFFER):
            h.update(chunk)
            fout.write(chunk)
            n += len(chunk)
        fout.flush()
        os.fsync(fout.fileno())
    shutil.copystat(native(src), native(part))
    return "sha256:" + h.hexdigest(), n


def remove(path: Path) -> None:
    os.unlink(native(path))


def remove_if_exists(path: Path) -> None:
    try:
        os.unlink(native(path))
    except FileNotFoundError:
        pass


def hard_link(src: Path, dst: Path) -> str:
    """`linked`, `exists` (the destination is there), `cross` (another volume) or `unsupported` (no hard links)."""
    try:
        os.link(native(src), native(dst))
    except FileExistsError:
        return "exists"
    except OSError as exc:
        win = getattr(exc, "winerror", None)
        if exc.errno == errno.EXDEV or win in _WIN_CROSS:
            return "cross"
        if win in _WIN_UNSUPPORTED or (win is None and exc.errno in _POSIX_UNSUPPORTED):
            return "unsupported"
        raise
    return "linked"


def publish(part: Path, dst: Path) -> bool:
    """Give `part` the name `dst` without replacing an existing `dst`. True when published (`part` is gone), False when
    `dst` already exists (`part` is left for the caller). Known limit: on a POSIX file system without hard links a
    crash between the placeholder and the replace leaves an empty `dst`, which a resume reports as a conflict."""
    outcome = hard_link(part, dst)
    if outcome == "linked":
        remove(part)
        return True
    if outcome == "exists":
        return False
    if os.name == "nt":
        try:
            os.rename(native(part), native(dst))  # Windows never replaces an existing target here
        except FileExistsError:
            return False
        return True
    try:
        fd = os.open(native(dst), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return False
    os.close(fd)
    os.replace(native(part), native(dst))  # replaces only the placeholder this call created
    return True
