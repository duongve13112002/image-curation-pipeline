"""No-clobber file operations of the apply script (T-013b). Nothing here ever replaces an existing destination.

Verified on the project interpreter (CPython 3.12.10, `.tmp/T-013b` experiment, task file "Research evidence"):
`os.link` and, on Windows, `os.rename` raise `FileExistsError` when the destination exists; `os.replace` and
`shutil.copy2` overwrite it silently, so neither is used onto a destination we do not own. A hard link cannot cross a
volume (`EXDEV`, Windows error 17) and some file systems have none (FAT, exFAT, some network shares); cross-volume
copies are verified before a source is removed, and publication refuses when no safe primitive is available.

Every path handed to the operating system goes through `native`: on Windows the resolved absolute path gets the
extended-length prefix so a deep tree is not limited to 260 characters whatever the system's long-path setting is.
"""

from __future__ import annotations

import errno
import hashlib
import os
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


def same_file(a: Path, b: Path) -> bool:
    """`a` and `b` name one file (device and file id of `lstat`; a link is never followed)."""
    try:
        return os.path.samestat(os.lstat(native(a)), os.lstat(native(b)))
    except FileNotFoundError:
        return False


def is_read_only(path: Path) -> bool:
    """Windows: the file carries the READONLY attribute, so it cannot be deleted (the apply script never removes or
    changes such a file). POSIX: False; deleting depends on the directory's permissions and a refused rename or unlink
    fails before or without any change."""
    attrs = getattr(os.lstat(native(path)), "st_file_attributes", 0)
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_READONLY", 0))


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


def holds(path: Path, sha: str, size: int | None = None) -> bool:
    """`path` is a regular file (not a link) whose bytes hash to `sha` (and have `size` bytes when given)."""
    if is_link(path) or not is_regular(path):
        return False
    got, n = hash_file(path)
    return got == sha and (size is None or n == size)


class UnsafePath(ValueError):
    """A path that leaves its root, or passes through a link or junction below it: nothing was done there."""


def _below(path: Path, root: Path) -> tuple[str, ...]:
    if not fspath.is_under(path, root):
        raise UnsafePath(f"{path} is not below {root}")
    return Path(fspath.plain(path)).relative_to(fspath.plain(root)).parts


def check_under(path: Path, root: Path) -> None:
    """Refuse `path` unless it is lexically below `root`, no existing component below `root` (the leaf included) is a
    link, junction or other reparse point, and its resolved location is inside the resolved root. Checked at use,
    before every action; the root itself may be reached through a link (the profile compares resolved roots)."""
    cur = root
    for part in _below(path, root):
        cur = cur / part
        if not lexists(cur):
            break
        if is_link(cur):
            raise UnsafePath(f"{cur} is a link or junction")
    if not fspath.is_under(fspath.resolve(path), fspath.resolve(root)):
        raise UnsafePath(f"{path} resolves (links included) outside {root}")


def ensure_dir(directory: Path, root: Path) -> None:
    """Create `directory` below `root` one level at a time. Every existing component is checked (a directory, not a
    link) before anything below it is created, and each created level is checked again, so nothing is ever created
    through a link or junction. Residual race: a component replaced by a link between its check and the next
    `mkdir`; the final resolved check refuses the result, but the one directory made there stays."""
    parts = _below(directory, root)
    os.makedirs(native(root), exist_ok=True)
    cur = root
    for part in parts:
        cur = cur / part
        if not lexists(cur):
            try:
                os.mkdir(native(cur))
            except FileExistsError:
                pass
        if is_link(cur) or not os.path.isdir(native(cur)):
            raise UnsafePath(f"{cur} is a link, a junction or not a directory")
    if not fspath.is_under(fspath.resolve(directory), fspath.resolve(root)):
        raise UnsafePath(f"{directory} resolves (links included) outside {root}")


def remove_verified(path: Path, tomb: Path, expect: str, capture: Path | None = None) -> bool:
    """Remove `path` only if its bytes still hash to `expect`. The file is first moved without replacement to `tomb` (a name of this
    attempt, journalled before, in the same directory), so a writer that recreates `path` meanwhile never loses its
    file, then hashed and deleted. On a mismatch it is renamed back without clobbering and False is returned; if
    `path` was recreated meanwhile the tomb stays (its name is in the intent journal) and `UnsafePath` is raised."""
    if os.name == "nt":
        if not publish(path, tomb):
            raise FileExistsError(errno.EEXIST, "tomb already exists", str(tomb))
    else:
        if capture is None:
            raise UnsafePath("a journalled private capture is required for POSIX source removal")
        os.mkdir(native(capture.parent), 0o700)
        outcome = hard_link(path, tomb)
        if outcome == "exists":
            raise FileExistsError(errno.EEXIST, "tomb already exists", str(tomb))
        if outcome != "linked":
            raise OSError(errno.ENOTSUP, "atomic no-replace publication requires hard links", str(tomb))
        os.rename(native(path), native(capture))
        if not same_file(capture, tomb):
            try:
                os.link(native(capture), native(path))
            except FileExistsError:
                pass
            else:
                if not same_file(capture, path):
                    raise UnsafePath(
                        f"source changed during restoration: source={path}; capture={capture}; tomb={tomb}"
                    )
                remove(capture)
            raise UnsafePath(f"source changed during removal: source={path}; capture={capture}; tomb={tomb}")
        remove(capture)
        os.rmdir(native(capture.parent))
    sha, _ = hash_file(tomb)
    if sha == expect:
        remove(tomb)
        return True
    if not publish(tomb, path):
        raise UnsafePath(f"{path} was recreated while being removed; the changed file is kept as {tomb}")
    return False


def copy_to_part(src: Path, part: Path) -> tuple[str, int]:
    """Copy `src` into the new file `part` (refused when it exists), fsync it, copy the access and modification times;
    returns the sha256 and size of the bytes written. Mode and attributes are not copied, so a temporary file is always
    ours to remove (a READONLY attribute copied onto it would block its clean-up on Windows, S1 of round 2)."""
    h = hashlib.sha256()
    n = 0
    with open(native(src), "rb") as fin, open(native(part), "xb") as fout:
        st = os.fstat(fin.fileno())
        while chunk := fin.read(_BUFFER):
            h.update(chunk)
            fout.write(chunk)
            n += len(chunk)
        fout.flush()
        os.fsync(fout.fileno())
    os.utime(native(part), ns=(st.st_atime_ns, st.st_mtime_ns))
    return "sha256:" + h.hexdigest(), n


def remove(path: Path) -> None:
    os.unlink(native(path))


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
    """Give `part` (a temporary file or a tomb, in the same directory as `dst`) the name `dst` without replacing an
    existing `dst`. True when published (`part` is gone), False when `dst` exists or is not the file `part` named
    (`part` is left for the caller, so the only copy of a tomb is never unlinked). Windows: one `os.rename`, which
    refuses an existing target (N168) and works on a READONLY file. POSIX: a hard link, then `part` is unlinked only
    if `dst` is the same file (a writer that replaced the new link meanwhile keeps its file and we keep ours). Known
    limit: a POSIX file system without hard links refuses publication rather than risking a replacement."""
    if os.name == "nt":
        try:
            os.rename(native(part), native(dst))  # Windows never replaces an existing target here
        except FileExistsError:
            return False
        return True
    outcome = hard_link(part, dst)
    if outcome == "linked":
        if not same_file(part, dst):
            return False
        remove(part)
        return True
    if outcome == "exists":
        return False
    raise OSError(errno.ENOTSUP, "atomic no-replace publication requires hard links", str(dst))
