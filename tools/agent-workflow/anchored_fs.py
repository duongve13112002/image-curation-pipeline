"""Directory-anchored file operations: every inspection, listing, read and removal happens relative to a directory
that this module holds open, never by re-resolving a path string (T-TOOL-2 round 1, F2).

A caller opens a chain from a trusted base (`open_chain`) and gets `Dir` objects. Each component below the base is
opened without following links, so a link or junction anywhere in the chain is refused, and the directories stay
held until the caller closes them:

- POSIX: a directory descriptor opened with `O_NOFOLLOW | O_DIRECTORY` relative to its parent descriptor; every
  stat, listing, unlink, rmdir and mkdir is relative to a descriptor (`dir_fd`), and a child is checked by
  `fstat` identity against the entry it was chosen from. A swapped entry can only be refused or removed as an entry;
  a symbolic link is never entered.
- Windows: a handle opened with `FILE_FLAG_OPEN_REPARSE_POINT` that asks for `FILE_LIST_DIRECTORY` and shares only
  read and write (never delete or rename). While it is held the directory and every ancestor in the chain cannot be
  renamed, replaced or deleted by another process (experiment, 2026-11-11: `os.rename` of the held directory and
  of its parent fail with winerror 32 and 5). The handle is verified: a directory, no reparse point of any kind,
  and its final path equals its parent's final path plus the entry name. Operations then name the entry inside a
  held directory and never follow a final link (`DeleteFileW`, `RemoveDirectoryW`).

Where a platform or file system cannot uphold this the module refuses (`Unsafe`); it never falls back to a
path-based removal. Only a true "does not exist" (`ENOENT`) is absence; every other inspection error is `Unsafe`
with the path (a deletion policy: loop, bad-descriptor and permission errors are never "nothing there").

Stdlib only, so a tool running as `python -B -I` can load it by file path.
"""

from __future__ import annotations

import errno
import ntpath
import os
import stat
from collections.abc import Collection, Sequence
from contextlib import ExitStack

IS_WINDOWS = os.name == "nt"
READ_LIMIT_DEFAULT = 16 * 1024 * 1024  # protocol-bound: largest file `read_file` returns by default


class Unsafe(Exception):
    """The boundary cannot be upheld, or an entry cannot be inspected; the message names the path."""


class NotFound(Exception):
    """A directory or file of the chain does not exist (true `ENOENT` only)."""


def checkpoint(stage: str, path: str) -> None:
    """Scheduling point called just before a race-sensitive step. Does nothing; tests replace it to swap an entry
    at a deterministic moment."""


def kind_from_stat(info: os.stat_result) -> str:
    """`link`, `dir`, `file` or `other` from an `lstat` result. Any Windows reparse point counts as a link
    (stricter than `fs_links.link_kind`, which leaves cloud placeholders alone): a deletion never enters one."""
    if stat.S_ISLNK(info.st_mode):
        return "link"
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return "link"
    if stat.S_ISDIR(info.st_mode):
        return "dir"
    return "file" if stat.S_ISREG(info.st_mode) else "other"


def describe(exc: BaseException) -> str:
    return f"{exc.__class__.__name__}: {exc}"


def failure_text(path: object, exc: BaseException) -> str:
    return f"{path}: {describe(exc)}"


def component(name: str) -> str:
    """One plain name: no separator, no drive or stream colon on Windows, no `.` or `..`, no NUL."""
    bad = (
        not isinstance(name, str)
        or name in ("", ".", "..")
        or "/" in name
        or "\\" in name
        or "\0" in name
        or (IS_WINDOWS and ":" in name)
    )
    if bad:
        raise Unsafe(f"{name!r} is not a single plain file name")
    return name


if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    class _Info(ctypes.Structure):
        _fields_ = [
            ("dwFileAttributes", wintypes.DWORD),
            ("ftCreationTime", wintypes.FILETIME),
            ("ftLastAccessTime", wintypes.FILETIME),
            ("ftLastWriteTime", wintypes.FILETIME),
            ("dwVolumeSerialNumber", wintypes.DWORD),
            ("nFileSizeHigh", wintypes.DWORD),
            ("nFileSizeLow", wintypes.DWORD),
            ("nNumberOfLinks", wintypes.DWORD),
            ("nFileIndexHigh", wintypes.DWORD),
            ("nFileIndexLow", wintypes.DWORD),
        ]

    class _Guid(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    _K32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _K32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _K32.CreateFileW.restype = wintypes.HANDLE
    _K32.CloseHandle.argtypes = [wintypes.HANDLE]
    _K32.CloseHandle.restype = wintypes.BOOL
    _K32.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, wintypes.LPVOID]
    _K32.GetFileInformationByHandle.restype = wintypes.BOOL
    _K32.GetFinalPathNameByHandleW.argtypes = [
        wintypes.HANDLE,
        wintypes.LPWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    _K32.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    # artifact-bound: Win32 constants (documented in the CreateFileW and file attribute pages)
    _INVALID = ctypes.c_void_p(-1).value
    _ACCESS = 0x1 | 0x80 | 0x100000  # FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES | SYNCHRONIZE
    _SHARE = 0x1 | 0x2  # FILE_SHARE_READ | FILE_SHARE_WRITE, never FILE_SHARE_DELETE
    _BACKUP, _OPEN_REPARSE, _OPEN_EXISTING = 0x02000000, 0x00200000, 3
    _DIRECTORY_ATTR, _REPARSE_ATTR = 0x10, 0x400

    def _win_open(path: str, follow: bool) -> int:
        flags = _BACKUP | (0 if follow else _OPEN_REPARSE)
        handle = _K32.CreateFileW(path, _ACCESS, _SHARE, None, _OPEN_EXISTING, flags, None)
        if handle is None or handle == _INVALID:
            raise ctypes.WinError(ctypes.get_last_error())
        info = _Info()
        if not _K32.GetFileInformationByHandle(handle, ctypes.byref(info)):
            err = ctypes.WinError(ctypes.get_last_error())
            _K32.CloseHandle(handle)
            raise err
        attrs = info.dwFileAttributes
        if not attrs & _DIRECTORY_ATTR or (not follow and attrs & _REPARSE_ATTR):
            _K32.CloseHandle(handle)
            raise Unsafe(f"{path}: is a link or junction, or not a directory")
        return int(handle)

    def _win_final(handle: int) -> str:
        size = 520
        while True:
            buf = ctypes.create_unicode_buffer(size)
            n = _K32.GetFinalPathNameByHandleW(handle, buf, size, 0)
            if n == 0:
                raise ctypes.WinError(ctypes.get_last_error())
            if n < size:
                return str(buf.value)
            size = n + 1

    def os_account_home() -> str:
        """The profile folder of the current account from the shell's known-folder record
        (`SHGetKnownFolderPath(FOLDERID_Profile)`), never from `USERPROFILE`, `HOME` or `HOMEPATH` (experiment,
        2026-11-11: with all of them redirected `Path.home()` followed them, this call did not)."""
        shell32, ole32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
        shell32.SHGetKnownFolderPath.argtypes = [
            ctypes.POINTER(_Guid),
            wintypes.DWORD,
            wintypes.HANDLE,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        guid_tail = (ctypes.c_ubyte * 8)(0x9A, 0xFE, 0xEA, 0x33, 0x17, 0xB6, 0x71, 0x73)
        profile = _Guid(0x5E6C858F, 0x0E22, 0x4760, guid_tail)  # FOLDERID_Profile
        ptr = ctypes.c_void_p()
        hr = shell32.SHGetKnownFolderPath(ctypes.byref(profile), 0, None, ctypes.byref(ptr))
        if hr != 0 or not ptr.value:
            raise Unsafe(
                f"the account profile folder cannot be read (HRESULT {hr & 0xFFFFFFFF:#x})"
            )
        try:
            return ctypes.wstring_at(ptr.value)
        finally:
            ole32.CoTaskMemFree(ptr)

else:

    def os_account_home() -> str:
        """The home folder of the current account from the account database (`pwd`), never from `$HOME`."""
        import pwd

        try:
            return pwd.getpwuid(os.getuid()).pw_dir
        except (KeyError, OSError) as exc:
            raise Unsafe(
                f"the account home cannot be read: {exc.__class__.__name__}: {exc}"
            ) from exc


# The capability is a fact about the interpreter and the system, so it is read from the functions that `os` held
# when this module loaded (the objects `os.supports_*` contain), never from the current `os` attributes: a caller
# or test that replaces `os.unlink` and the like must still reach the operations, not flip the platform check.
_DIR_FD_OPS = (os.open, os.stat, os.unlink, os.rmdir, os.mkdir)
_FOLLOW_OP = os.stat
_FD_OP = os.listdir


def operations_listed(
    supports_dir_fd: Collection[object],
    supports_follow_symlinks: Collection[object],
    supports_fd: Collection[object],
) -> bool:
    """True when the three `os.supports_*` collections list every descriptor-relative operation used below."""
    return (
        all(fn in supports_dir_fd for fn in _DIR_FD_OPS)
        and _FOLLOW_OP in supports_follow_symlinks
        and _FD_OP in supports_fd
    )


_PLATFORM_READY = IS_WINDOWS or (
    hasattr(os, "O_NOFOLLOW")
    and hasattr(os, "O_DIRECTORY")
    and operations_listed(os.supports_dir_fd, os.supports_follow_symlinks, os.supports_fd)
)


def require_platform() -> None:
    """Refuse where the anchored operations are not available; there is no path-based fallback."""
    if not _PLATFORM_READY:
        raise Unsafe("this platform lacks descriptor-relative file operations; nothing was touched")


class Dir:
    """An open directory (descriptor or handle), held until `close`. Names are single components."""

    def __init__(
        self, path: str, token: int, ident: tuple[int, int] | None = None, final: str | None = None
    ) -> None:
        self.path, self._token, self.ident, self._final = path, token, ident, final
        self._open = True

    def close(self) -> None:
        if not self._open:
            return
        self._open = False
        if IS_WINDOWS:
            _K32.CloseHandle(self._token)
        else:
            os.close(self._token)

    def __enter__(self) -> Dir:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def child(self, name: str) -> str:
        return os.path.join(self.path, name)

    def stat(self) -> os.stat_result:
        """This directory's own status: `fstat` of the held descriptor on POSIX; on Windows the held handle shares no
        delete or rename, so its path still names this directory. A closed `Dir` raises `OSError` (`EBADF`)."""
        if not self._open:
            raise OSError(errno.EBADF, "directory is no longer held", self.path)
        if IS_WINDOWS:
            return os.lstat(self.path)
        return os.fstat(self._token)

    def lstat(self, name: str) -> os.stat_result:
        """Raw `OSError` for the caller to classify."""
        component(name)
        if IS_WINDOWS:
            return os.lstat(self.child(name))
        return os.stat(name, dir_fd=self._token, follow_symlinks=False)

    def kind(self, name: str) -> str:
        """`absent` (true ENOENT only), `link`, `dir`, `file` or `other`; any other error is `Unsafe`."""
        try:
            return kind_from_stat(self.lstat(name))
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                return "absent"
            raise Unsafe(f"{self.child(name)}: cannot be inspected: {describe(exc)}") from exc

    def names(self) -> list[str]:
        try:
            return sorted(os.listdir(self.path if IS_WINDOWS else self._token))
        except OSError as exc:
            raise Unsafe(f"{self.path}: cannot be listed: {describe(exc)}") from exc

    def open_dir(self, name: str) -> Dir:
        """Hold a child directory without following links. A link or non-directory is `Unsafe`, a missing one
        `NotFound`."""
        path = self.child(name)
        try:
            before = self.lstat(name)
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                raise NotFound(path) from exc
            raise Unsafe(f"{path}: cannot be inspected: {describe(exc)}") from exc
        kind = kind_from_stat(before)
        if kind == "link":
            raise Unsafe(f"{path}: is a link or junction")
        if kind != "dir":
            raise Unsafe(f"{path}: is not a directory")
        checkpoint("open_dir", path)
        if IS_WINDOWS:
            try:
                handle = _win_open(path, follow=False)
            except OSError as exc:
                raise Unsafe(f"{path}: cannot be opened: {describe(exc)}") from exc
            try:
                final = _win_final(handle)
                expected = ntpath.normcase(ntpath.join(self._final or "", name))
                if ntpath.normcase(final) != expected:
                    raise Unsafe(f"{path}: resolved to {final}, not inside {self._final}")
            except (OSError, Unsafe) as exc:
                _K32.CloseHandle(handle)
                if isinstance(exc, Unsafe):
                    raise
                raise Unsafe(f"{path}: cannot be verified: {describe(exc)}") from exc
            return Dir(path, handle, None, final)
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
        try:
            fd = os.open(name, flags, dir_fd=self._token)
        except OSError as exc:
            raise Unsafe(
                f"{path}: cannot be opened without following links: {describe(exc)}"
            ) from exc
        try:
            after = os.fstat(fd)
            same = (before.st_dev, before.st_ino) == (after.st_dev, after.st_ino)
            if not stat.S_ISDIR(after.st_mode) or not same:
                raise Unsafe(f"{path}: changed while it was being opened")
        except (OSError, Unsafe) as exc:
            os.close(fd)
            if isinstance(exc, Unsafe):
                raise
            raise Unsafe(f"{path}: cannot be verified: {describe(exc)}") from exc
        return Dir(path, fd, (after.st_dev, after.st_ino))

    def make_dir(self, name: str) -> None:
        component(name)
        if IS_WINDOWS:
            os.mkdir(self.child(name))
        else:
            os.mkdir(name, dir_fd=self._token)

    def read_file(self, name: str, limit: int = READ_LIMIT_DEFAULT) -> bytes:
        """A plain file of this directory, opened without following a link and checked against the entry it was
        chosen from (same device and file number). A missing file is `NotFound`."""
        path = self.child(name)
        try:
            before = self.lstat(name)
        except OSError as exc:
            if exc.errno == errno.ENOENT:
                raise NotFound(path) from exc
            raise Unsafe(f"{path}: cannot be inspected: {describe(exc)}") from exc
        if kind_from_stat(before) != "file":
            raise Unsafe(f"{path}: is not a plain file")
        checkpoint("read_file", path)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
        try:
            if IS_WINDOWS:
                fd = os.open(path, flags)
            else:
                fd = os.open(name, flags | os.O_NOFOLLOW, dir_fd=self._token)
            with os.fdopen(fd, "rb") as handle:
                after = os.fstat(handle.fileno())
                if not stat.S_ISREG(after.st_mode) or not after.st_ino:
                    raise Unsafe(f"{path}: cannot be verified as the entry that was inspected")
                if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
                    raise Unsafe(f"{path}: changed while it was being opened")
                data = handle.read(limit + 1)
        except OSError as exc:
            raise Unsafe(f"{path}: cannot be read: {describe(exc)}") from exc
        if len(data) > limit:
            raise Unsafe(f"{path}: is larger than {limit} bytes")
        return data

    def create_file(self, name: str, data: bytes) -> str:
        """Create a new file exclusively (`FileExistsError` if the name exists, a link included) and write `data`.
        Returns its path."""
        component(name)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_CLOEXEC", 0)
        if IS_WINDOWS:
            try:
                fd = os.open(self.child(name), flags)
            except PermissionError as exc:
                # Windows answers "access denied" when the name is taken by a directory or a junction
                if os.path.lexists(self.child(name)):
                    raise FileExistsError(errno.EEXIST, "already exists", self.child(name)) from exc
                raise
        else:
            fd = os.open(name, flags | os.O_NOFOLLOW, 0o644, dir_fd=self._token)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        return self.child(name)

    def unlink(self, name: str) -> None:
        component(name)
        checkpoint("unlink", self.child(name))
        if IS_WINDOWS:
            os.unlink(self.child(name))
        else:
            os.unlink(name, dir_fd=self._token)

    def rmdir(self, name: str) -> None:
        component(name)
        checkpoint("rmdir", self.child(name))
        if IS_WINDOWS:
            os.rmdir(self.child(name))
        else:
            os.rmdir(name, dir_fd=self._token)

    def remove_link(self, name: str) -> None:
        """Remove the entry itself (a symlink, or a Windows junction by `rmdir`), never what it points to."""
        info = self.lstat(name)
        if IS_WINDOWS and stat.S_ISDIR(info.st_mode):
            self.rmdir(name)
        else:
            self.unlink(name)

    def count_entries(self) -> int:
        """Entries below this directory (a link counts as one and is never entered)."""
        total = 0
        for entry in self.names():
            total += 1
            if self.kind(entry) == "dir":
                try:
                    with self.open_dir(entry) as sub:
                        total += sub.count_entries()
                except NotFound as exc:
                    raise Unsafe(f"{exc}: vanished while it was being counted") from exc
        return total

    def remove_tree(self, name: str, removed: list[str], failed: list[str]) -> bool:
        """Remove the entry `name` of this directory: a file or link as an entry, a directory after its contents
        (entered through its own held handle, never through a link). Failures are collected in `failed` and a
        directory with a failed child stays. True when the entry is gone."""
        path = self.child(name)
        try:
            kind = self.kind(name)
            if kind == "absent":
                return True
            if kind == "dir":
                return self._remove_dir(name, removed, failed)
            if kind == "link":
                self.remove_link(name)
            else:
                self.unlink(name)
        except (OSError, Unsafe) as exc:
            failed.append(str(exc) if isinstance(exc, Unsafe) else failure_text(path, exc))
            return False
        removed.append(path)
        return True

    def _remove_dir(self, name: str, removed: list[str], failed: list[str]) -> bool:
        path = self.child(name)
        try:
            child = self.open_dir(name)
        except (Unsafe, NotFound) as exc:
            failed.append(
                str(exc) if isinstance(exc, Unsafe) else f"{path}: vanished before removal"
            )
            return False
        with child:
            try:
                entries = child.names()
            except Unsafe as exc:
                failed.append(str(exc))
                return False
            clean = True
            for entry in entries:
                clean = child.remove_tree(entry, removed, failed) and clean
            if not clean:
                return False
            if child.ident is not None:  # POSIX: the entry still is the directory that was emptied
                try:
                    now = self.lstat(name)
                except OSError as exc:
                    failed.append(failure_text(path, exc))
                    return False
                if (now.st_dev, now.st_ino) != child.ident:
                    failed.append(f"{path}: changed after it was emptied; not removed")
                    return False
        # the held handle is closed here: Windows cannot remove a directory that is open without delete sharing
        try:
            self.rmdir(name)
        except OSError as exc:
            failed.append(failure_text(path, exc))
            return False
        removed.append(path)
        return True


def open_root(base: str) -> Dir:
    """Hold the trusted base directory (links in `base` itself are followed: it comes from the caller)."""
    require_platform()
    try:
        if IS_WINDOWS:
            handle = _win_open(base, follow=True)
            return Dir(base, handle, None, _win_final(handle))
        fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0))
        info = os.fstat(fd)
        return Dir(base, fd, (info.st_dev, info.st_ino))
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            raise NotFound(base) from exc
        raise Unsafe(f"{base}: cannot be opened: {describe(exc)}") from exc


def open_chain(stack: ExitStack, base: str, parts: Sequence[str], *, create: bool = False) -> Dir:
    """Hold `base` and then each of `parts` below it (no link allowed below the base) until `stack` closes;
    returns the deepest. A missing component is `NotFound`, or created when `create` is set."""
    current = stack.enter_context(open_root(base))
    for part in parts:
        try:
            current = stack.enter_context(current.open_dir(part))
        except NotFound:
            if not create:
                raise
            try:
                current.make_dir(part)
            except FileExistsError:
                pass  # another process created it first; `open_dir` still refuses a link or a file
            current = stack.enter_context(current.open_dir(part))
    return current
