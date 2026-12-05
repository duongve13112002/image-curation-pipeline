"""The `posix` backend: a directory tree on a mounted filesystem the profile accepts (`storage.posix.filesystems`,
decision 713: a local disk, and NFS, SMB or overlayfs mounts only when the profile lists them).

Every write goes to a temporary name in the destination directory, is flushed and fsynced, then atomically
replaced onto its final name (`os.replace`). On Windows `os.replace` fails with `PermissionError` while another
handle without delete sharing is open on either name; the layer never holds a state or data file open after
reading it, and retries the replace, and a read that meets another writer's replace, a bounded number of times
(`storage.posix.replace_retries`).

Durability: file contents and, on Linux, the directory entry are fsynced. Windows has no directory fsync and
NFS gives only close-to-open consistency (N091); neither is promised more than the platform gives.

Anchored writes (T-ANCHORWRITE): every call that changes the root first checks the key with `local_path`, then
acts through `anchored.pin`, a directory pinned from the volume root with no link followed, using single-component
names. A parent swapped for a link or junction after the check is refused (`AnchorRefused`), never followed. Only
the filesystems `storage.posix.filesystems` lists are writable; any other root is refused. On Windows a pin
that meets another process's delete-capable handle fails with a sharing violation; it is retried like a replace.
Reads stay path-based (they change nothing).
"""

from __future__ import annotations

import os
import stat
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TypeVar

from . import anchored
from .base import AtomicWriter, ObjectInfo, Page
from .errors import ObjectNotFound, ReadOnlyError, StorageError
from .keys import local_path, validate_key
from .pool import Counters, RetryPolicy, call_with_retries
from .settings import PosixSettings

# The listing page mirrors the 1,000 keys of one S3 page (N059) so that both backends page alike.
T = TypeVar("T")
LIST_PAGE_KEYS = 1000
TEMP_SUFFIX_CHARS = len(".") + 32 + len(".tmp")  # ".<32 hex>.tmp"
# Buffer of the local copy: a read size with no effect on behaviour (any size copies the same bytes).
COPY_CHUNK_BYTES = 1024 * 1024


if sys.platform == "win32":
    import _winapi
    import msvcrt

    def _open_snapshot(path: str, flags: int) -> int:
        # FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE. A snapshot
        # reader may finish using its handle after the key is replaced or removed.
        handle = _winapi.CreateFile(path, _winapi.GENERIC_READ, 7, 0, _winapi.OPEN_EXISTING, 0, 0)
        try:
            return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except BaseException:
            _winapi.CloseHandle(handle)
            raise


def is_link(path: Path | os.DirEntry[str]) -> bool:
    """A symbolic link or, on Windows, any reparse point (junctions included). Links are never followed."""
    try:
        st = os.lstat(path.path if isinstance(path, os.DirEntry) else path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def temp_name(final_name: str) -> str:
    return f"{final_name}.{uuid.uuid4().hex}.tmp"


def fsync_dir(directory: Path) -> None:
    """Persist a directory entry on POSIX; Windows offers no directory fsync (documented)."""
    if os.name == "nt":
        return
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def make_dirs_durable(directory: Path) -> None:
    """Create `directory` and every missing parent, and sync each new entry into its parent (Linux), so that a
    state file that survives a power loss is not stranded in a directory whose entry did not. On Windows there is
    no directory sync (documented); the Linux branch is proven by the next CI run."""
    missing: list[Path] = []
    current = directory
    while not current.exists() and current.parent != current:
        missing.append(current)
        current = current.parent
    for created in reversed(missing):
        try:
            created.mkdir()
        except FileExistsError:
            pass  # another process created it first; its entry still needs the sync below
        fsync_dir(created.parent)


def replace_with_retries(
    src: Path, dst: Path, policy: RetryPolicy, counters: Counters, *, retry_permission: bool | None = None
) -> None:
    """`os.replace` with a bounded retry of the Windows sharing violation (PermissionError)."""
    retry = (os.name == "nt") if retry_permission is None else retry_permission

    def attempt() -> None:
        os.replace(src, dst)

    call_with_retries(
        attempt, policy, counters, "posix.replace", lambda e: retry and isinstance(e, PermissionError)
    )


class _PosixWriter(AtomicWriter):
    """Writes a temporary file in the pinned destination directory and replaces it onto `name` there; the pin is
    held from the exclusive create to the replace and closed on every outcome."""

    def __init__(
        self,
        key: str,
        directory: anchored.AnchoredDir,
        name: str,
        policy: RetryPolicy,
        counters: Counters,
        on_write: Callable[[int], None] | None,
        retry_permission: bool | None = None,
    ) -> None:
        super().__init__(key)
        self._retry_permission = retry_permission
        self._dir = directory
        self._name = name
        self._policy = policy
        self._counters = counters
        self._tmp = temp_name(name)
        try:
            self._file = directory.create_file(self._tmp)  # exclusive: a temporary name is never shared
        except BaseException:
            directory.close()
            raise
        self._on_write = on_write

    def _sink(self, data: memoryview) -> None:
        if self._on_write is not None:
            self._on_write(len(data))
        self._file.write(data)

    def _commit(self) -> None:
        try:
            self._file.flush()
            os.fsync(self._file.fileno())
            self._file.close()
            self._verify()  # the narrowest window the platform allows: the next call is the replace
            retry = (os.name == "nt") if self._retry_permission is None else self._retry_permission
            call_with_retries(
                lambda: self._dir.rename(self._tmp, self._dir, self._name, replace=True),
                self._policy,
                self._counters,
                "posix.replace",
                lambda e: retry and isinstance(e, PermissionError),
            )
        except BaseException:
            self._discard()
            raise
        try:
            self._dir.fsync()
        finally:
            self._dir.close()

    def _abort(self) -> None:
        self._discard()

    def _discard(self) -> None:
        try:
            self._file.close()
        finally:
            try:
                self._dir.unlink(self._tmp, missing_ok=True)
            finally:
                self._dir.close()


class PosixBackend:
    name = "posix"

    def __init__(
        self,
        root: Path,
        settings: PosixSettings,
        counters: Counters,
        sleep: Callable[[float], None] = time.sleep,
        retry_permission: bool | None = None,
        key_check: Callable[[str], str] | None = None,
        *,
        read_only: bool = False,
    ) -> None:
        """`retry_permission`: None retries the replace and the reads on PermissionError on Windows only; True
        or False forces it (tests; an input root passes False because the layer never replaces its files).
        `key_check` is the key rule of a read-only input root (`validate_input_key_posix`); it applies to
        `read`, `read_range`, `stat` and the listing prefix only. Writes, deletes and copies always use the strict
        `validate_key`. `read_only` (`Storage.open_read_only`): every call that changes the root (`open_writer`,
        `delete`, `copy`, `remove_empty_dir`) raises `ReadOnlyError` before it resolves a path; it is fixed for the
        life of the backend, so no caller of the layer can reach a writable one."""
        self.root = root
        self.read_only = read_only
        self.counters = counters
        self._retry_permission = retry_permission
        self._read_check: Callable[[str], str] = key_check or validate_key
        self._policy = RetryPolicy(settings.replace_retries_max, settings.replace_retries_backoff_s, sleep)
        self._filesystems = settings.filesystems

    def _path(self, key: str, reserve: int = 0) -> Path:
        return local_path(self.root, key, reserve=reserve)

    def _read_path(self, key: str) -> Path:
        return local_path(self.root, key, check=self._read_check)

    def _pin_parent(self, key: str, *, create: bool) -> tuple[anchored.AnchoredDir, str]:
        """(pinned parent directory, leaf name) of a key already checked by `local_path`. A sharing violation of
        the pin (Windows: another handle with delete access) is retried as `posix.anchor`."""
        *parents, name = key.split("/")
        return (
            self._retrying(
                "anchor",
                lambda: anchored.pin(self.root, parents, create=create, filesystems=self._filesystems),
            ),
            name,
        )

    def _retrying(self, name: str, fn: Callable[[], T]) -> T:
        """Retry a PermissionError (a Windows sharing violation while another writer's `os.replace` swaps the
        file) with the profile's `storage.posix.replace_retries`, bounded and counted as `posix.<name>.retries`."""
        retry = (os.name == "nt") if self._retry_permission is None else self._retry_permission
        return call_with_retries(
            fn,
            self._policy,
            self.counters,
            f"posix.{name}",
            lambda e: retry and isinstance(e, PermissionError),
        )

    def read(self, key: str) -> bytes:
        def attempt() -> bytes:
            path = local_path(self.root, key, check=self._read_check, existing=True)
            if sys.platform == "win32":
                opener = _open_snapshot
            else:
                opener = None
            with open(path, "rb", opener=opener) as f:
                return f.read()

        try:
            return self._retrying("read", attempt)
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
            raise ObjectNotFound(f"no object {key!r}") from None

    def read_range(self, key: str, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0:
            raise StorageError("a ranged read needs a non-negative offset and length")
        path = self._read_path(key)

        def attempt() -> bytes:
            with open(path, "rb") as f:
                f.seek(offset)
                return f.read(length)

        try:
            return self._retrying("read_range", attempt)
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
            raise ObjectNotFound(f"no object {key!r}") from None

    def stat(self, key: str) -> ObjectInfo | None:
        try:
            st = os.stat(self._read_path(key))
        except (FileNotFoundError, NotADirectoryError):
            return None
        if not stat.S_ISREG(st.st_mode):
            return None
        return ObjectInfo(key, st.st_size, st.st_mtime)

    @staticmethod
    def _level(directory: Path, key_prefix: str) -> list[tuple[bytes, os.DirEntry[str], bool, str]]:
        """The entries of one directory in key order: (sort bytes, entry, is_directory, key). A directory sorts as
        `name/` and a file as `name`, in the bytes an object store compares (`os.fsencode` restores the raw bytes
        of a name that is not valid UTF-8), so the walk below yields the full-key order of a listing. Links and
        entries that are neither file nor directory are left out. Memory: the walk keeps one such list per directory
        on the path from the root to the directory being read, so it is bounded by the sum of the entry counts
        along one root-to-leaf path (not by the widest single directory, and not by the whole tree)."""
        try:
            with os.scandir(directory) as it:
                found = list(it)
        except (FileNotFoundError, NotADirectoryError):
            return []
        level: list[tuple[bytes, os.DirEntry[str], bool, str]] = []
        for entry in found:
            try:
                if is_link(entry):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    is_dir = True
                elif entry.is_file(follow_symlinks=False):
                    is_dir = False
                else:
                    continue
            except FileNotFoundError:  # removed while listing
                continue
            level.append(
                (
                    os.fsencode(entry.name + "/" if is_dir else entry.name),
                    entry,
                    is_dir,
                    key_prefix + entry.name,
                )
            )
        level.sort(key=lambda item: item[0])
        return level

    @staticmethod
    def _info(entry: os.DirEntry[str], key: str) -> ObjectInfo | None:
        try:
            # A temporary file is still open for writing: Windows keeps its directory entry stale until it
            # closes, so ask the file itself (the sweep ages an attempt by its newest file).
            st = os.stat(entry.path) if entry.name.endswith(".tmp") else entry.stat(follow_symlinks=False)
        except FileNotFoundError:  # removed while listing
            return None
        return ObjectInfo(key, st.st_size, st.st_mtime)

    def _stream(self, prefix: str, shallow: bool) -> Iterator[ObjectInfo | str]:
        """Objects (and, for a shallow listing, sub-folder prefixes) in full-key order. The walk keeps an explicit
        stack, so a very deep tree cannot exhaust the interpreter's recursion limit."""
        base = self.root if prefix == "" else self._read_path(prefix)
        top = "" if prefix == "" else prefix + "/"
        stack = [iter(self._level(base, top))]
        while stack:
            try:
                _, entry, is_dir, key = next(stack[-1])
            except StopIteration:
                stack.pop()
                continue
            if is_dir:
                if shallow:
                    yield key + "/"
                else:
                    stack.append(iter(self._level(Path(entry.path), key + "/")))
                continue
            info = self._info(entry, key)
            if info is not None:
                yield info

    def list_pages(self, prefix: str, *, shallow: bool = False) -> Iterator[Page]:
        """Keys under `prefix/` (the whole root for ''), in full-key order, pages of `LIST_PAGE_KEYS` entries;
        links are never followed or listed. Each directory is read once, so no key repeats; an entry created
        after its directory was read is missed (not a snapshot)."""
        items: list[ObjectInfo] = []
        prefixes: list[str] = []
        for entry in self._stream(prefix, shallow):
            if isinstance(entry, str):
                prefixes.append(entry)
            else:
                items.append(entry)
            if len(items) + len(prefixes) == LIST_PAGE_KEYS:
                yield Page(tuple(items), "more", tuple(prefixes))
                items, prefixes = [], []
        yield Page(tuple(items), None, tuple(prefixes))

    def _writable(self, operation: str, key: str) -> None:
        """The read-only boundary of this backend: the first statement of every call that changes the root."""
        if self.read_only:
            raise ReadOnlyError(operation, key, self.name)

    def retire_record(self, key: str) -> None:
        """Remove a record's public name before NTFS puts its last snapshot into delete-pending state."""
        self._writable("delete", key)
        try:
            local_path(self.root, key, reserve=TEMP_SUFFIX_CHARS, existing=True)
            directory, name = self._pin_parent(key, create=False)
        except (FileNotFoundError, NotADirectoryError):
            return
        with directory:
            kind = directory.kind(name)
            if kind is None:
                return
            if kind == "dir":
                raise StorageError(f"{key!r} is a directory, not a record")
            retired = temp_name(name)  # 128 random bits: a plain rename, as before (no hard link needed)
            try:
                directory.rename(name, directory, retired, replace=True)
            except FileNotFoundError:
                return
            directory.unlink(retired, missing_ok=True)

    def delete(self, key: str) -> None:
        self._writable("delete", key)
        try:
            local_path(self.root, key, existing=True)
            directory, name = self._pin_parent(key, create=False)
        except (FileNotFoundError, NotADirectoryError):
            return
        with directory:
            if directory.kind(name) == "dir":
                raise StorageError(f"{key!r} is a directory, not an object")
            directory.unlink(name, missing_ok=True)

    def _publish_new(self, key: str, data: bytes, temporary: str) -> bool:
        """Write `data` to an exclusive temporary in the pinned parent and publish it under the leaf without
        replacing (False when the leaf exists); the temporary never survives."""
        directory, name = self._pin_parent(key, create=True)
        with directory:
            try:
                with directory.create_file(temporary) as out:
                    out.write(data)
                    out.flush()
                    os.fsync(out.fileno())
                try:
                    directory.rename(temporary, directory, name, replace=False)
                except FileExistsError:
                    return False
            finally:
                directory.unlink(temporary, missing_ok=True)
            directory.fsync()
            return True

    def create_if_absent(self, key: str, data: bytes) -> bool:
        self._writable("create", key)
        self._path(key)
        return self._publish_new(key, data, temp_name(""))

    def open_writer(self, key: str, on_write: Callable[[int], None] | None = None) -> AtomicWriter:
        self._writable("write", key)
        validate_key(key)
        self._path(key, reserve=TEMP_SUFFIX_CHARS)
        directory, name = self._pin_parent(key, create=True)
        return _PosixWriter(
            key,
            directory,
            name,
            self._policy,
            self.counters,
            on_write,
            self._retry_permission,
        )

    def create_exclusive(self, key: str, data: bytes) -> bool:
        """Create `key` only if it does not exist: a fsynced temporary published without replacing (Windows: rename
        with ReplaceIfExists false; Linux: linkat then unlinkat), on the filesystems `storage.posix.filesystems`
        accepts. Returns False when it already exists. This is the one conditional primitive the layer has; the object
        backend has none through its upload path."""
        self._writable("write", key)
        validate_key(key)
        self._path(key, reserve=TEMP_SUFFIX_CHARS)
        return self._publish_new(key, data, temp_name(key.rsplit("/", 1)[-1]))

    def copy(self, src: str, dst: str) -> None:
        """A local copy through a temporary name (the posix counterpart of a server-side copy)."""
        self._writable("copy to", dst)
        with open(self._path(src), "rb") as source, self.open_writer(dst) as writer:
            while chunk := source.read(COPY_CHUNK_BYTES):
                writer.write(chunk)
            writer.commit()

    def remove_empty_dir(self, key: str) -> None:
        """Remove a directory if it is empty (used by the orphan sweep); never a non-empty one, never a link."""
        self._writable("remove", key)
        try:
            self._path(key)
            directory, name = self._pin_parent(key, create=False)
        except OSError:
            return
        with directory:
            try:
                if directory.kind(name) == "dir":
                    directory.rmdir(name)
            except (OSError, anchored.AnchorRefused):
                return  # gone, not empty, or swapped for a link after `kind`: skipped, never followed

    def close(self) -> None:
        return None
