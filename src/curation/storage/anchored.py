"""Anchored local writes: every change below a local root acts through a pinned directory, never a pathname.

Threat model (T-ANCHORWRITE, decisions 699-701; docs/anchored-writes-inventory.md, note N232): a concurrent
unprivileged actor may swap a directory on the route to a write for a link, junction or other reparse point
between a path check and the act. A path-based helper that checks `root/a/b` and then opens `root/a/b/x` writes
wherever `a` points at the time of the open. Here the route is walked one component at a time from the volume
root, every directory is opened without following a link and refused if it is one, and the act uses the handle
of the last directory with a single-component name. The boundary is the pinned directory object (decision 699.1):

- Windows: each directory of the chain (volume root to the acting directory) stays open, with traverse access and
  without delete sharing, for the life of the pin. A later rename or delete of any of them fails with a sharing
  violation; a pre-existing delete-capable handle makes the pin itself fail (native tests,
  tests/storage/test_anchored.py). Children are opened with `NtCreateFile` relative to the parent handle and
  `FILE_OPEN_REPARSE_POINT`, then refused if they carry the reparse attribute. Only local disk volumes whose
  filesystem the profile lists are accepted (`ntfs` is the one Windows name; remote devices are refused).
- Linux: `os.open(name, O_DIRECTORY | O_NOFOLLOW, dir_fd=parent)` per component; the acting descriptor pins the
  directory inode. An ancestor may still be renamed elsewhere on the same filesystem by an actor allowed to write
  there; a write then lands in the moved directory, never in an object that was outside the pinned tree. Only the
  filesystems the profile lists (`storage.posix.filesystems`, decision 713) are accepted, by statfs magic.

Every refusal is `AnchorRefused`; a missing platform primitive is a refusal, never a fallback to pathnames
(decision 699.3). Roots and ancestors that are links or reparse points are refused (decision 699.2); an absolute
root the user chose stays allowed (decision 366). Object stores are out of scope (decision 699.4).
"""

from __future__ import annotations

import os
import stat
import sys
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from types import TracebackType
from typing import BinaryIO, Literal

from ..components import component_problem
from ..profile.enums import POSIX_FILESYSTEMS
from .errors import StorageError

EntryKind = Literal["file", "dir", "link", "other"]

# Profile filesystem name (`storage.posix.filesystems`, POSIX_FILESYSTEMS) -> native identity: protocol-bound.
# Windows: the name `GetVolumeInformationByHandleW` reports. Linux: the statfs `f_type` magics of
# include/uapi/linux/magic.h (note N232). A name without an entry for this platform accepts nothing here; which
# names are accepted is the profile's choice (decision 713).
WINDOWS_VOLUME_NAMES: Mapping[str, str] = {"ntfs": "NTFS"}
LINUX_STATFS_MAGICS: Mapping[str, tuple[int, ...]] = {
    "ext4": (0xEF53,),  # EXT2/EXT3/EXT4_SUPER_MAGIC share one value
    "tmpfs": (0x01021994,),  # TMPFS_MAGIC
    "xfs": (0x58465342,),  # XFS_SUPER_MAGIC
    "btrfs": (0x9123683E,),  # BTRFS_SUPER_MAGIC
    "nfs": (0x6969,),  # NFS_SUPER_MAGIC
    "smb": (0xFF534D42, 0xFE534D42),  # CIFS_SUPER_MAGIC, SMB2_SUPER_MAGIC
    "overlayfs": (0x794C7630,),  # OVERLAYFS_SUPER_MAGIC
}


def _accepted_names(filesystems: Collection[str]) -> frozenset[str]:
    names = frozenset(filesystems)
    unknown = sorted(names - set(POSIX_FILESYSTEMS))
    if not names or unknown:
        raise AnchorRefused(
            f"accepted filesystems {sorted(names)!r} must be a non-empty set of {', '.join(POSIX_FILESYSTEMS)}"
        )
    return names


class AnchorRefused(StorageError):
    """The write is refused because its boundary cannot be enforced: a link or reparse point on the route, a
    platform or filesystem whose semantics are not proven, or a name that is not one plain component."""


def _key_component(name: str) -> str:
    problem = component_problem(name, what="anchored name")
    if problem is not None:
        raise AnchorRefused(problem)
    return name


def _root_components(root: Path) -> tuple[str, list[str]]:
    """(anchor, components) of an absolute root, normalized lexically (no link is resolved: links are refused
    while walking). Windows accepts a drive-letter path only (UNC and device paths: decision 699.5)."""
    text = os.path.abspath(os.fspath(root))
    separators: tuple[str, ...]
    if os.name == "nt":
        if text.startswith("\\\\?\\") and len(text) >= 7 and text[5] == ":" and text[6] == "\\":
            text = text[4:]
        drive, rest = os.path.splitdrive(text)
        if len(drive) != 2 or drive[1] != ":" or not drive[0].isascii() or not drive[0].isalpha():
            raise AnchorRefused(
                f"root {os.fspath(root)!r} is not on a local drive letter; network (UNC) and device paths are "
                "refused until their semantics are proven (decision 699.5)"
            )
        anchor, separators = drive + "\\", ("\\", "/")
    else:
        anchor, rest, separators = "/", text, ("/",)
    for sep in separators[1:]:
        rest = rest.replace(sep, separators[0])
    parts = [p for p in rest.split(separators[0]) if p]
    for part in parts:
        if part in (".", "..") or "\x00" in part or (os.name == "nt" and ":" in part):
            raise AnchorRefused(f"root {os.fspath(root)!r} has the component {part!r}, not one plain name")
    return anchor, parts


class AnchoredDir:
    """A pinned directory. All methods take single-component names; every handle is closed by `close` (also on
    garbage collection, so an abandoned writer cannot keep a chain pinned for ever)."""

    def __enter__(self) -> AnchoredDir:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, value: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:  # noqa: BLE001 - interpreter shutdown: nothing to report to
            pass

    def close(self) -> None:
        raise NotImplementedError

    def create_file(self, name: str) -> BinaryIO:
        """Create `name` exclusively (an existing entry, a link included, fails with FileExistsError) and return
        the owned binary writer; closing it closes the handle."""
        raise NotImplementedError

    def kind(self, name: str) -> EntryKind | None:
        """What `name` is, without following it; None when absent."""
        raise NotImplementedError

    def unlink(self, name: str, *, missing_ok: bool = False) -> None:
        """Remove the entry `name` itself (a link is removed, never its target); a directory is refused."""
        raise NotImplementedError

    def rmdir(self, name: str) -> None:
        """Remove the empty directory `name`; a link or reparse point is refused."""
        raise NotImplementedError

    def rename(self, name: str, destination: AnchoredDir, new_name: str, *, replace: bool) -> None:
        """Move the non-directory entry `name` to `new_name` in `destination` (pinned independently).
        `replace=True` atomically replaces an existing file; `replace=False` is the no-replace publication and
        fails with FileExistsError when `new_name` exists. Different volumes fail (no copy fallback)."""
        raise NotImplementedError

    def fsync(self) -> None:
        """Persist this directory's entries (Linux); Windows has no directory fsync (documented no-op)."""
        raise NotImplementedError


if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    # Windows protocol constants (winnt.h / ntifs.h / ntstatus.h): protocol-bound.
    _SYNCHRONIZE = 0x00100000
    _DELETE = 0x00010000
    _FILE_TRAVERSE = 0x0020
    _FILE_READ_ATTRIBUTES = 0x0080
    _FILE_GENERIC_WRITE = 0x00120116
    _SHARE_READ_WRITE = 0x1 | 0x2
    _SHARE_ALL = 0x1 | 0x2 | 0x4
    _FILE_OPEN = 1
    _FILE_CREATE = 2
    _FILE_OPEN_IF = 3
    _FILE_DIRECTORY_FILE = 0x0001
    _FILE_SYNCHRONOUS_IO_NONALERT = 0x0020
    _FILE_NON_DIRECTORY_FILE = 0x0040
    _FILE_OPEN_REPARSE_POINT = 0x00200000
    _OBJ_CASE_INSENSITIVE = 0x40
    _FILE_ATTRIBUTE_DIRECTORY = 0x10
    _FILE_ATTRIBUTE_NORMAL = 0x80
    _FILE_ATTRIBUTE_REPARSE_POINT = 0x400
    _FILE_CREATED = 2
    _FILE_DISPOSITION_INFORMATION = 13
    _FILE_RENAME_INFORMATION = 10
    _FILE_FS_DEVICE_INFORMATION = 4
    _FILE_DEVICE_DISK = 0x7
    _FILE_REMOTE_DEVICE = 0x10
    _OPEN_EXISTING = 3
    _FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    _FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    _INVALID_HANDLE = ctypes.c_void_p(-1).value
    # Statuses meaning "this information class or flag is not implemented here": a refusal (decision 699.3).
    _UNSUPPORTED_STATUSES = frozenset({0xC0000003, 0xC00000BB, 0xC000000D, 0xC0000002})
    # The pinned chain: traverse access is a data access for the sharing check, so the missing delete sharing
    # blocks a later rename or delete of the directory (native test); it needs no list permission.
    _PIN_ACCESS = _FILE_TRAVERSE | _FILE_READ_ATTRIBUTES | _SYNCHRONIZE

    class _UnicodeString(ctypes.Structure):
        _fields_ = [
            ("Length", wintypes.USHORT),
            ("MaximumLength", wintypes.USHORT),
            ("Buffer", ctypes.c_void_p),
        ]

    class _ObjectAttributes(ctypes.Structure):
        _fields_ = [
            ("Length", wintypes.ULONG),
            ("RootDirectory", wintypes.HANDLE),
            ("ObjectName", ctypes.POINTER(_UnicodeString)),
            ("Attributes", wintypes.ULONG),
            ("SecurityDescriptor", ctypes.c_void_p),
            ("SecurityQualityOfService", ctypes.c_void_p),
        ]

    class _IoStatusBlock(ctypes.Structure):
        _fields_ = [("Status", ctypes.c_void_p), ("Information", ctypes.c_size_t)]

    class _FsDeviceInformation(ctypes.Structure):
        _fields_ = [("DeviceType", wintypes.ULONG), ("Characteristics", wintypes.ULONG)]

    _ntdll = ctypes.WinDLL("ntdll")
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _NtCreateFile = _ntdll.NtCreateFile
    _NtCreateFile.argtypes = [
        ctypes.POINTER(wintypes.HANDLE),
        wintypes.ULONG,
        ctypes.POINTER(_ObjectAttributes),
        ctypes.POINTER(_IoStatusBlock),
        ctypes.c_void_p,
        wintypes.ULONG,
        wintypes.ULONG,
        wintypes.ULONG,
        wintypes.ULONG,
        ctypes.c_void_p,
        wintypes.ULONG,
    ]
    _NtCreateFile.restype = ctypes.c_long
    _NtSetInformationFile = _ntdll.NtSetInformationFile
    _NtSetInformationFile.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_IoStatusBlock),
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.c_int,
    ]
    _NtSetInformationFile.restype = ctypes.c_long
    _NtQueryVolumeInformationFile = _ntdll.NtQueryVolumeInformationFile
    _NtQueryVolumeInformationFile.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_IoStatusBlock),
        ctypes.c_void_p,
        wintypes.ULONG,
        ctypes.c_int,
    ]
    _NtQueryVolumeInformationFile.restype = ctypes.c_long
    _RtlNtStatusToDosError = _ntdll.RtlNtStatusToDosError
    _RtlNtStatusToDosError.argtypes = [wintypes.ULONG]
    _RtlNtStatusToDosError.restype = wintypes.ULONG
    _CreateFileW = _kernel32.CreateFileW
    _CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _CreateFileW.restype = ctypes.c_void_p
    _CloseHandle = _kernel32.CloseHandle
    _CloseHandle.argtypes = [wintypes.HANDLE]
    _CloseHandle.restype = wintypes.BOOL
    _GetFileInformationByHandle = _kernel32.GetFileInformationByHandle
    _GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    _GetFileInformationByHandle.restype = wintypes.BOOL
    _GetVolumeInformationByHandleW = _kernel32.GetVolumeInformationByHandleW
    _GetVolumeInformationByHandleW.argtypes = [
        wintypes.HANDLE,
        wintypes.LPWSTR,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.LPWSTR,
        wintypes.DWORD,
    ]
    _GetVolumeInformationByHandleW.restype = wintypes.BOOL

    def _status_error(status: int, name: str) -> OSError:
        code = int(_RtlNtStatusToDosError(status & 0xFFFFFFFF))
        error = ctypes.WinError(code)  # an OSError subclass chosen from the Windows error code
        error.filename = name
        return error

    def _nt_open(
        parent: int, name: str, access: int, share: int, disposition: int, options: int
    ) -> tuple[int, int]:
        """(handle, IO information) of `name` opened relative to `parent`; raises the mapped OSError."""
        encoded = name.encode("utf-16-le")
        buffer = ctypes.create_string_buffer(encoded, len(encoded) + 2)
        text = _UnicodeString(len(encoded), len(encoded) + 2, ctypes.cast(buffer, ctypes.c_void_p))
        attributes = _ObjectAttributes(
            ctypes.sizeof(_ObjectAttributes), parent, ctypes.pointer(text), _OBJ_CASE_INSENSITIVE, None, None
        )
        io = _IoStatusBlock()
        handle = wintypes.HANDLE()
        status = _NtCreateFile(
            ctypes.byref(handle),
            access,
            ctypes.byref(attributes),
            ctypes.byref(io),
            None,
            _FILE_ATTRIBUTE_NORMAL,
            share,
            disposition,
            options | _FILE_SYNCHRONOUS_IO_NONALERT | _FILE_OPEN_REPARSE_POINT,
            None,
            0,
        )
        if status < 0:
            raise _status_error(status, name)
        assert handle.value is not None
        return handle.value, int(io.Information)

    def _close(handle: int) -> None:
        if not _CloseHandle(handle):
            raise ctypes.WinError(ctypes.get_last_error())

    def _attributes(handle: int, name: str) -> int:
        info = (wintypes.DWORD * 13)()  # BY_HANDLE_FILE_INFORMATION: 13 DWORDs, attributes first
        if not _GetFileInformationByHandle(handle, ctypes.byref(info)):
            error = ctypes.WinError(ctypes.get_last_error())
            error.filename = name
            raise error
        return int(info[0])

    def _set_information(
        handle: int, data: ctypes.Array[ctypes.c_char], information_class: int, name: str
    ) -> None:
        io = _IoStatusBlock()
        status = _NtSetInformationFile(handle, ctypes.byref(io), data, len(data), information_class)
        if status < 0:
            if (status & 0xFFFFFFFF) in _UNSUPPORTED_STATUSES:
                raise AnchorRefused(
                    f"the filesystem does not implement information class {information_class} for {name!r} "
                    f"(status 0x{status & 0xFFFFFFFF:08X}); refused rather than weakened (decision 699.3)"
                )
            raise _status_error(status, name)

    def _check_volume(handle: int, where: str, accepted: frozenset[str]) -> None:
        io = _IoStatusBlock()
        device = _FsDeviceInformation()
        status = _NtQueryVolumeInformationFile(
            handle, ctypes.byref(io), ctypes.byref(device), ctypes.sizeof(device), _FILE_FS_DEVICE_INFORMATION
        )
        if status < 0:
            raise _status_error(status, where)
        if device.DeviceType != _FILE_DEVICE_DISK or device.Characteristics & _FILE_REMOTE_DEVICE:
            raise AnchorRefused(f"{where!r} is not on a local disk volume; refused (decision 699.5)")
        fs_name = ctypes.create_unicode_buffer(64)
        if not _GetVolumeInformationByHandleW(handle, None, 0, None, None, None, fs_name, len(fs_name)):
            raise ctypes.WinError(ctypes.get_last_error())
        if fs_name.value not in {WINDOWS_VOLUME_NAMES[n] for n in accepted if n in WINDOWS_VOLUME_NAMES}:
            raise AnchorRefused(
                f"{where!r} is on a {fs_name.value!r} volume; storage.posix.filesystems accepts "
                f"{', '.join(sorted(accepted))} (decision 713)"
            )

    class _WindowsDir(AnchoredDir):
        def __init__(self, chain: list[int], where: str) -> None:
            self._chain = chain
            self.where = where

        @property
        def _handle(self) -> int:
            if not self._chain:
                raise StorageError(f"anchored directory {self.where!r} is closed")
            return self._chain[-1]

        def close(self) -> None:
            chain, self._chain = getattr(self, "_chain", []), []
            for handle in reversed(chain):
                _close(handle)

        def create_file(self, name: str) -> BinaryIO:
            handle, _ = _nt_open(
                self._handle,
                _key_component(name),
                _FILE_GENERIC_WRITE,
                _SHARE_READ_WRITE,
                _FILE_CREATE,
                _FILE_NON_DIRECTORY_FILE,
            )
            try:
                fd = msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY | os.O_NOINHERIT)
            except BaseException:
                _close(handle)
                raise
            try:
                return open(fd, "wb")  # owns fd, and through it the handle
            except BaseException:
                os.close(fd)  # closes the handle too (open_osfhandle transferred it)
                raise

        def kind(self, name: str) -> EntryKind | None:
            try:
                handle, _ = _nt_open(
                    self._handle,
                    _key_component(name),
                    _FILE_READ_ATTRIBUTES | _SYNCHRONIZE,
                    _SHARE_ALL,
                    _FILE_OPEN,
                    0,
                )
            except (FileNotFoundError, NotADirectoryError):
                return None
            try:
                found = _attributes(handle, name)
            finally:
                _close(handle)
            if found & _FILE_ATTRIBUTE_REPARSE_POINT:
                return "link"
            return "dir" if found & _FILE_ATTRIBUTE_DIRECTORY else "file"

        def _open_for_delete(self, name: str, options: int) -> int:
            handle, _ = _nt_open(
                self._handle,
                _key_component(name),
                _DELETE | _FILE_READ_ATTRIBUTES | _SYNCHRONIZE,
                _SHARE_ALL,
                _FILE_OPEN,
                options,
            )
            return handle

        def _dispose(self, handle: int, name: str) -> None:
            # Classic delete-on-close (FILE_DISPOSITION_INFORMATION, BOOLEAN DeleteFile), the semantics the
            # path-based layer met through os.unlink here (local_path handles the delete-pending name it leaves).
            flags = ctypes.create_string_buffer(b"\x01\x00\x00\x00", 4)
            _set_information(handle, flags, _FILE_DISPOSITION_INFORMATION, name)

        def unlink(self, name: str, *, missing_ok: bool = False) -> None:
            try:
                handle = self._open_for_delete(name, _FILE_NON_DIRECTORY_FILE)
            except FileNotFoundError:
                if missing_ok:
                    return
                raise
            try:
                self._dispose(handle, name)
            finally:
                _close(handle)

        def rmdir(self, name: str) -> None:
            handle = self._open_for_delete(name, _FILE_DIRECTORY_FILE)
            try:
                if _attributes(handle, name) & _FILE_ATTRIBUTE_REPARSE_POINT:
                    raise AnchorRefused(f"{name!r} in {self.where!r} is a reparse point, not a directory")
                self._dispose(handle, name)
            finally:
                _close(handle)

        def rename(self, name: str, destination: AnchoredDir, new_name: str, *, replace: bool) -> None:
            if not isinstance(destination, _WindowsDir):
                raise AnchorRefused(
                    "the destination of an anchored rename is not an anchored Windows directory"
                )
            target = _key_component(new_name).encode("utf-16-le")
            handle, _ = _nt_open(
                self._handle,
                _key_component(name),
                _DELETE | _SYNCHRONIZE,
                _SHARE_ALL,
                _FILE_OPEN,
                _FILE_NON_DIRECTORY_FILE,
            )
            try:
                # Classic rename semantics, as `os.replace` (MoveFileExW) has: replacing a file another handle
                # holds open fails with a sharing error (retried by the caller). POSIX semantics would move the
                # open file to \$Extend\$Deleted, where a concurrent reader's path check sees it outside the root.
                pointer = ctypes.sizeof(ctypes.c_void_p)
                # FILE_RENAME_INFORMATION: BOOLEAN ReplaceIfExists (padded to the pointer), HANDLE RootDirectory,
                # ULONG FileNameLength, WCHAR FileName[]
                layout = (
                    (1 if replace else 0).to_bytes(4, "little").ljust(pointer, b"\0")
                    + destination._handle.to_bytes(pointer, "little")
                    + len(target).to_bytes(4, "little")
                    + target
                    + b"\0\0"
                )
                data = ctypes.create_string_buffer(layout, len(layout))
                _set_information(handle, data, _FILE_RENAME_INFORMATION, name)
            finally:
                _close(handle)

        def fsync(self) -> None:
            _fsync_dir(self._handle, self.where)

    def _fsync_dir(handle: int, where: str) -> None:
        """Windows offers no directory fsync (documented in storage/posix.py): the call sites mirror Linux."""
        return None

    def _pin(root: Path, parts: Sequence[str], create: bool, accepted: frozenset[str]) -> AnchoredDir:
        anchor, root_parts = _root_components(root)
        handle = _CreateFileW(
            anchor,
            _PIN_ACCESS,
            _SHARE_ALL,
            None,
            _OPEN_EXISTING,
            _FILE_FLAG_BACKUP_SEMANTICS | _FILE_FLAG_OPEN_REPARSE_POINT,
            None,
        )
        if handle is None or handle == _INVALID_HANDLE:
            error = ctypes.WinError(ctypes.get_last_error())
            error.filename = anchor
            raise error
        chain = [int(handle)]
        where = anchor
        try:
            _check_volume(chain[0], anchor, accepted)
            for part in [*root_parts, *parts]:
                parent_where, where = where, os.path.join(where, part)
                child, outcome = _nt_open(
                    chain[-1],
                    part,
                    _PIN_ACCESS,
                    _SHARE_READ_WRITE,
                    _FILE_OPEN_IF if create else _FILE_OPEN,
                    _FILE_DIRECTORY_FILE,
                )
                chain.append(child)
                if _attributes(child, where) & _FILE_ATTRIBUTE_REPARSE_POINT:
                    raise AnchorRefused(
                        f"{where!r} is a link or reparse point; writable roots and the directories below them "
                        "must be plain directories (decision 699.2: move the data to a plain directory)"
                    )
                if outcome == _FILE_CREATED:
                    _fsync_dir(chain[-2], parent_where)
            return _WindowsDir(chain, where)
        except BaseException:
            for opened in reversed(chain):
                _close(opened)
            raise

    PlatformDir: type[AnchoredDir] = _WindowsDir

else:
    import ctypes
    import errno

    _DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    _NEEDED_DIR_FD = (os.open, os.mkdir, os.unlink, os.rmdir, os.rename, os.link, os.stat)

    def _supported() -> bool:
        return sys.platform.startswith("linux") and all(fn in os.supports_dir_fd for fn in _NEEDED_DIR_FD)

    def _filesystem_type(fd: int, where: str) -> int:
        libc = ctypes.CDLL(None, use_errno=True)
        fstatfs = libc.fstatfs
        fstatfs.argtypes = [ctypes.c_int, ctypes.c_void_p]
        fstatfs.restype = ctypes.c_int
        buffer = ctypes.create_string_buffer(512)  # struct statfs is 120 bytes on 64-bit glibc; f_type first
        if fstatfs(fd, buffer) != 0:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code), where)
        return ctypes.c_long.from_buffer(buffer).value & 0xFFFFFFFF

    def _check_filesystem(fd: int, where: str, accepted: frozenset[str]) -> None:
        magic = _filesystem_type(fd, where)
        if not any(magic in LINUX_STATFS_MAGICS.get(name, ()) for name in accepted):
            raise AnchorRefused(
                f"{where!r} is on a filesystem with statfs type 0x{magic:X}; storage.posix.filesystems accepts "
                f"{', '.join(sorted(accepted))} (decision 713)"
            )

    def _refuse_link(error: OSError, parent: int, name: str, where: str) -> None:
        # A trailing symlink opened with O_NOFOLLOW gives ELOOP; with O_DIRECTORY the kernel may report ENOTDIR
        # first, so that case asks the entry itself (no follow, relative to the pinned parent).
        is_link = error.errno == errno.ELOOP
        if error.errno == errno.ENOTDIR:
            try:
                is_link = stat.S_ISLNK(os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode)
            except OSError:
                is_link = False
        if is_link:
            raise AnchorRefused(
                f"{where!r} is a symbolic link; writable roots and the directories below them must be plain "
                "directories (decision 699.2: move the data to a plain directory)"
            ) from None

    class _PosixDir(AnchoredDir):
        def __init__(self, fd: int, where: str) -> None:
            self._fd: int | None = fd
            self.where = where

        @property
        def _dir(self) -> int:
            if self._fd is None:
                raise StorageError(f"anchored directory {self.where!r} is closed")
            return self._fd

        def close(self) -> None:
            fd, self._fd = getattr(self, "_fd", None), None
            if fd is not None:
                os.close(fd)

        def create_file(self, name: str) -> BinaryIO:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
            fd = os.open(_key_component(name), flags, 0o666, dir_fd=self._dir)
            try:
                return open(fd, "wb")
            except BaseException:
                os.close(fd)
                raise

        def kind(self, name: str) -> EntryKind | None:
            try:
                st = os.stat(_key_component(name), dir_fd=self._dir, follow_symlinks=False)
            except (FileNotFoundError, NotADirectoryError):
                return None
            if stat.S_ISLNK(st.st_mode):
                return "link"
            if stat.S_ISDIR(st.st_mode):
                return "dir"
            return "file" if stat.S_ISREG(st.st_mode) else "other"

        def unlink(self, name: str, *, missing_ok: bool = False) -> None:
            try:
                os.unlink(_key_component(name), dir_fd=self._dir)  # unlink(2) never removes a directory
            except FileNotFoundError:
                if not missing_ok:
                    raise

        def rmdir(self, name: str) -> None:
            if self.kind(name) == "link":
                raise AnchorRefused(f"{name!r} in {self.where!r} is a symbolic link, not a directory")
            os.rmdir(_key_component(name), dir_fd=self._dir)  # rmdir(2) on a link fails with ENOTDIR

        def rename(self, name: str, destination: AnchoredDir, new_name: str, *, replace: bool) -> None:
            if not isinstance(destination, _PosixDir):
                raise AnchorRefused("the destination of an anchored rename is not an anchored directory")
            _key_component(name)
            _key_component(new_name)
            if self.kind(name) == "dir":
                raise IsADirectoryError(errno.EISDIR, "an anchored rename moves files only", name)
            if replace:
                os.rename(name, new_name, src_dir_fd=self._dir, dst_dir_fd=destination._dir)
                return
            # linkat(2) never replaces an existing name: the no-replace publication (renameat2 NOREPLACE is not
            # exposed by Python's os module).
            os.link(name, new_name, src_dir_fd=self._dir, dst_dir_fd=destination._dir, follow_symlinks=False)
            os.unlink(name, dir_fd=self._dir)

        def fsync(self) -> None:
            _fsync_dir(self._dir, self.where)

    def _fsync_dir(fd: int, where: str) -> None:
        os.fsync(fd)

    PlatformDir: type[AnchoredDir] = _PosixDir

    def _pin(root: Path, parts: Sequence[str], create: bool, accepted: frozenset[str]) -> AnchoredDir:
        if not _supported():
            raise AnchorRefused(
                f"this platform ({sys.platform}) lacks the dir_fd primitives anchored writes need; refused "
                "(decision 699.5)"
            )
        anchor, root_parts = _root_components(root)
        fd = os.open(anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        where = anchor
        try:
            for part in [*root_parts, *parts]:
                where = os.path.join(where, part)
                made = False
                try:
                    child = os.open(part, _DIR_FLAGS, dir_fd=fd)
                except FileNotFoundError:
                    if not create:
                        raise
                    # never create on a filesystem the profile does not accept
                    _check_filesystem(fd, os.path.dirname(where), accepted)
                    try:
                        os.mkdir(part, 0o777, dir_fd=fd)
                    except FileExistsError:
                        pass  # another writer won the race: its entry still needs the sync below
                    made = True
                    try:
                        child = os.open(part, _DIR_FLAGS, dir_fd=fd)
                    except OSError as error:
                        _refuse_link(error, fd, part, where)
                        raise
                except OSError as error:
                    _refuse_link(error, fd, part, where)
                    raise
                if made:
                    try:
                        _fsync_dir(fd, os.path.dirname(where))
                    except BaseException:
                        os.close(child)
                        raise
                os.close(fd)
                fd = child
            _check_filesystem(fd, where, accepted)
            return _PosixDir(fd, where)
        except BaseException:
            os.close(fd)
            raise


def pin(
    root: Path, parts: Sequence[str] = (), *, create: bool = False, filesystems: Collection[str]
) -> AnchoredDir:
    """Pin the directory `root/parts...`: every component from the volume root on is opened without following a
    link and refused if it is one. `create` makes missing directories (each new entry is synced into its parent
    on Linux). `parts` must be plain key components; the root may be any absolute local path (decision 366).
    `filesystems` are the profile's `storage.posix.filesystems` names; a root on any other filesystem is refused."""
    accepted = _accepted_names(filesystems)
    names = [_key_component(part) for part in parts]
    return _pin(Path(root), names, create, accepted)
