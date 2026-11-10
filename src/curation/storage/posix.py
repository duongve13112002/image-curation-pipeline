"""The `posix` backend: a directory tree on a local disk, NFS or a PVC mount.

Every write goes to a temporary name in the destination directory, is flushed and fsynced, then atomically
replaced onto its final name (`os.replace`). On Windows `os.replace` fails with `PermissionError` while another
handle without delete sharing is open on either name; the layer never holds a state or data file open after
reading it, and retries the replace a bounded number of times (`storage.posix.replace_retries`).

Durability: file contents and, on Linux, the directory entry are fsynced. Windows has no directory fsync and
NFS gives only close-to-open consistency (N091); neither is promised more than the platform gives.
"""

from __future__ import annotations

import os
import stat
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

from .base import AtomicWriter, ObjectInfo, Page
from .errors import ObjectNotFound, StorageError
from .keys import local_path, validate_key
from .pool import Counters, RetryPolicy, call_with_retries
from .settings import PosixSettings

# The listing page mirrors the 1,000 keys of one S3 page (N059) so that both backends page alike.
LIST_PAGE_KEYS = 1000
TEMP_SUFFIX_CHARS = len(".") + 32 + len(".tmp")  # ".<32 hex>.tmp"
# Buffer of the local copy: a read size with no effect on behaviour (any size copies the same bytes).
COPY_CHUNK_BYTES = 1024 * 1024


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
    def __init__(
        self,
        key: str,
        final: Path,
        policy: RetryPolicy,
        counters: Counters,
        on_write: Callable[[int], None] | None,
        retry_permission: bool | None = None,
    ) -> None:
        super().__init__(key)
        self._retry_permission = retry_permission
        self._final = final
        self._policy = policy
        self._counters = counters
        make_dirs_durable(final.parent)
        self._tmp = final.with_name(temp_name(final.name))
        self._file = open(self._tmp, "xb")  # exclusive: a temporary name is never shared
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
            replace_with_retries(
                self._tmp, self._final, self._policy, self._counters, retry_permission=self._retry_permission
            )
        except BaseException:
            self._discard()
            raise
        fsync_dir(self._final.parent)

    def _abort(self) -> None:
        self._discard()

    def _discard(self) -> None:
        try:
            self._file.close()
        finally:
            try:
                os.unlink(self._tmp)
            except FileNotFoundError:
                pass


class PosixBackend:
    name = "posix"

    def __init__(
        self,
        root: Path,
        settings: PosixSettings,
        counters: Counters,
        sleep: Callable[[float], None] = time.sleep,
        retry_permission: bool | None = None,
    ) -> None:
        """`retry_permission`: None retries the replace on PermissionError on Windows only; True or False
        forces it (tests)."""
        self.root = root
        self.counters = counters
        self._retry_permission = retry_permission
        self._policy = RetryPolicy(settings.replace_retries_max, settings.replace_retries_backoff_s, sleep)

    def _path(self, key: str, reserve: int = 0) -> Path:
        return local_path(self.root, key, reserve=reserve)

    def read(self, key: str) -> bytes:
        try:
            with open(self._path(key), "rb") as f:
                return f.read()
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
            raise ObjectNotFound(f"no object {key!r}") from None

    def read_range(self, key: str, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0:
            raise StorageError("a ranged read needs a non-negative offset and length")
        try:
            with open(self._path(key), "rb") as f:
                f.seek(offset)
                return f.read(length)
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
            raise ObjectNotFound(f"no object {key!r}") from None

    def stat(self, key: str) -> ObjectInfo | None:
        try:
            st = os.stat(self._path(key))
        except (FileNotFoundError, NotADirectoryError):
            return None
        if not stat.S_ISREG(st.st_mode):
            return None
        return ObjectInfo(key, st.st_size, st.st_mtime)

    def list_pages(self, prefix: str) -> Iterator[Page]:
        """Keys under `prefix/` (the whole root for ''), pages of `LIST_PAGE_KEYS`; links are never followed
        or listed."""
        base = self.root if prefix == "" else self._path(prefix)
        batch: list[ObjectInfo] = []

        def walk(directory: Path, key_prefix: str) -> Iterator[ObjectInfo]:
            try:
                entries = sorted(os.scandir(directory), key=lambda e: e.name)
            except (FileNotFoundError, NotADirectoryError):
                return
            for entry in entries:
                key = f"{key_prefix}{entry.name}"
                try:
                    if is_link(entry):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        yield from walk(Path(entry.path), key + "/")
                    elif entry.is_file(follow_symlinks=False):
                        # A temporary file is still open for writing: Windows keeps its directory entry stale until it
                        # closes, so ask the file itself (the sweep ages an attempt by its newest file).
                        st = (
                            os.stat(entry.path)
                            if entry.name.endswith(".tmp")
                            else entry.stat(follow_symlinks=False)
                        )
                        yield ObjectInfo(key, st.st_size, st.st_mtime)
                except FileNotFoundError:  # removed while listing
                    continue

        for info in walk(base, "" if prefix == "" else prefix + "/"):
            batch.append(info)
            if len(batch) == LIST_PAGE_KEYS:
                yield Page(tuple(batch), "more")
                batch = []
        yield Page(tuple(batch), None)

    def delete(self, key: str) -> None:
        path = self._path(key)
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return
        if stat.S_ISDIR(st.st_mode):
            raise StorageError(f"{key!r} is a directory, not an object")
        os.unlink(path)

    def open_writer(self, key: str, on_write: Callable[[int], None] | None = None) -> AtomicWriter:
        validate_key(key)
        return _PosixWriter(
            key,
            self._path(key, reserve=TEMP_SUFFIX_CHARS),
            self._policy,
            self.counters,
            on_write,
            self._retry_permission,
        )

    def copy(self, src: str, dst: str) -> None:
        """A local copy through a temporary name (the posix counterpart of a server-side copy)."""
        with open(self._path(src), "rb") as source, self.open_writer(dst) as writer:
            while chunk := source.read(COPY_CHUNK_BYTES):
                writer.write(chunk)
            writer.commit()

    def remove_empty_dir(self, key: str) -> None:
        """Remove a directory if it is empty (used by the orphan sweep); never a non-empty one, never a link."""
        path = self._path(key)
        try:
            if not is_link(path):
                os.rmdir(path)
        except OSError:
            return

    def close(self) -> None:
        return None
