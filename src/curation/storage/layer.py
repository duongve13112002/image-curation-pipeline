"""`Storage`: the one object a stage uses for durable data (see docs/storage-backends.md, section Interface).

A stage never branches on the backend name and never touches `boto3`, `os.replace` or a scratch path. The
backend and every limit come from the profile (`storage.*`, `runtime.resume`); a capability the backend lacks
stops the caller with its name and the backend, and nothing falls back.
"""

from __future__ import annotations

import hashlib
import os
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any, TypeVar

from . import probe as probe_mod
from .base import AtomicWriter, ObjectInfo, Page, RangeReader, StorageBackend, write_bytes
from .errors import NotListedError, StorageConfigError, StorageError, StorageKeyError
from .keys import local_path, parse_location, validate_component, validate_key
from .object_store import ObjectBackend, build_client
from .pool import BoundedPool, Counters
from .posix import PosixBackend
from .probe import CapabilityRecord
from .scratch import ScratchCache, entry_name
from .settings import StorageSettings
from .shards import (
    ResumeVerdict,
    ShardWriter,
    SweepReport,
    VerifyReport,
    read_state,
    resume_check,
    store_time,
    sweep_orphans,
    verify_shard,
)
from .state import FileEntry, ShardState

T = TypeVar("T")
R = TypeVar("R")


def _resolve_dir(project_root: Path, text: str, what: str) -> Path:
    """A configured directory: relative paths must stay inside the project root after links are resolved;
    an absolute path may point anywhere (decision 56)."""
    path = Path(text)
    root = project_root.resolve()
    if path.is_absolute():
        return path.resolve(strict=False)
    resolved = (root / path).resolve(strict=False)
    if resolved != root and root not in resolved.parents:
        raise StorageConfigError(
            f"{what} {text!r} resolves (links included) outside the project root; use an absolute path to leave it"
        )
    return resolved


def _tls_mode(settings: Any) -> str:
    """How the object client verifies the server: `disabled`, `ca_bundle` (a file of the profile) or `certifi`
    (botocore's own bundle)."""
    if not settings.tls_verify:
        return "disabled"
    return "certifi" if settings.ca_bundle is None else "ca_bundle"


def _nested(a: Path, b: Path) -> bool:
    na, nb = Path(os.path.normcase(a)), Path(os.path.normcase(b))
    return na == nb or na in nb.parents or nb in na.parents


class ReadOnlyView:
    """A read-only handle on an input root: it has no write, delete or copy call at all (decision 56)."""

    def __init__(self, backend: StorageBackend, block_bytes: int) -> None:
        self._backend = backend
        self._block = block_bytes

    def read(self, key: str) -> bytes:
        return self._backend.read(validate_key(key))

    def read_range(self, key: str, offset: int, length: int) -> bytes:
        return self._backend.read_range(validate_key(key), offset, length)

    def stat(self, key: str) -> ObjectInfo | None:
        return self._backend.stat(validate_key(key))

    def list_pages(self, prefix: str) -> Iterator[Page]:
        return self._backend.list_pages(prefix)

    def open_reader(self, key: str) -> RangeReader:
        info = self._backend.stat(validate_key(key))
        if info is None:
            raise StorageError(f"no object {key!r} in the input root")
        return RangeReader(lambda off, n: self._backend.read_range(key, off, n), info.size, self._block)


class Storage:
    def __init__(
        self,
        settings: StorageSettings,
        backend: StorageBackend,
        scratch: ScratchCache,
        counters: Counters,
        record: CapabilityRecord,
        project_root: Path,
    ) -> None:
        self.settings = settings
        self.backend = backend
        self.scratch = scratch
        self.counters = counters
        self.capabilities = record
        self.project_root = project_root
        self.record_error: str | None = None  # set when the run record could not be stored at open
        self.process_id = ""  # random per Storage object; names this process's probe prefix and record
        self.read_pool = BoundedPool(settings.read.parallel_reads, "storage-read")
        self.write_pool = BoundedPool(settings.write.parallel_writes, "storage-write")

    # ---- construction ----------------------------------------------------------------------------------
    @classmethod
    def open(
        cls,
        settings: StorageSettings,
        project_root: Path,
        run_id: str,
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> Storage:
        """Build the backend the profile selects, probe it, store the probe record and return the layer."""
        validate_component(run_id, what="run id")
        counters = Counters()
        scratch_root = _resolve_dir(project_root, settings.scratch.path, "storage.scratch.path")
        scratch = ScratchCache(scratch_root, settings.scratch, counters, sleep=sleep)
        try:
            loc = parse_location(settings.data_root)
        except StorageKeyError as exc:
            raise StorageConfigError(f"storage.data_root: {exc}") from None
        backend: StorageBackend
        if settings.backend == "posix":
            if loc.kind != "path" or settings.posix is None:
                raise StorageConfigError(
                    f"storage.backend 'posix' needs a filesystem path, not {settings.data_root!r}"
                )
            root = _resolve_dir(project_root, settings.data_root, "storage.data_root")
            if _nested(root, scratch_root):
                raise StorageConfigError(
                    "storage.scratch.path and storage.data_root must not contain one another"
                )
            root.mkdir(parents=True, exist_ok=True)
            backend = PosixBackend(root, settings.posix, counters, sleep)
        else:
            if loc.kind != "uri" or settings.object is None:
                raise StorageConfigError(
                    f"storage.backend 'object' needs s3://bucket/prefix, not {settings.data_root!r}"
                )
            width = max(settings.read.parallel_reads, settings.write.parallel_writes)
            client = build_client(settings.object, project_root, pool_connections=width)
            backend = ObjectBackend(client, loc.bucket, loc.prefix, settings.object, counters, scratch, sleep)
        process_id = uuid.uuid4().hex  # processes of one run never share a probe prefix or a record
        try:
            record = probe_mod.run_probes(backend, settings.object, run_id, process_id)
            record.extra = {"scratch_tier": settings.scratch.tier}
            if settings.object is not None:
                record.extra["tls"] = _tls_mode(settings.object)  # an off switch must be visible in evidence
            needed = "atomic_replace" if settings.backend == "posix" else "read_after_write"
            record_error: str | None = None
            try:
                write_bytes(
                    backend, probe_mod.record_key(run_id, process_id), record.to_json(counters.snapshot())
                )
            except Exception as exc:
                if record.status(needed).status == probe_mod.SUPPORTED:
                    raise  # an unexpected failure of a capability that was found working
                record_error = (
                    f"{type(exc).__name__}: {exc}"  # the probe already says why; commits will stop on it
                )
        except BaseException:
            backend.close()  # the client (and its pools) must not outlive a failed open
            raise
        layer = cls(settings, backend, scratch, counters, record, project_root)
        layer.record_error = record_error
        layer.process_id = process_id
        return layer

    def close(self, run_id: str | None = None) -> None:
        """Store the final run record (capabilities and counters), then stop the pools and the client."""
        try:
            if run_id is not None:
                write_bytes(
                    self.backend,
                    probe_mod.record_key(run_id, self.process_id),
                    self.capabilities.to_json(self.counters.snapshot()),
                )
        finally:
            self.read_pool.close()
            self.write_pool.close()
            self.backend.close()

    @property
    def shard_target_bytes(self) -> int:
        """Target size of one packed shard file (`storage.write.shard_target_mb`); stages pack to it."""
        return self.settings.write.shard_target_mb * 1024 * 1024

    # ---- capabilities ----------------------------------------------------------------------------------
    @property
    def commit_capability(self) -> str:
        """The capability the commit protocol needs: an atomic replace on posix, read-after-write on object."""
        return "atomic_replace" if self.settings.backend == "posix" else "read_after_write"

    def require(self, capability: str) -> None:
        """Stop with `CapabilityError` (naming capability and backend) unless the probe found it supported."""
        self.capabilities.require(capability)

    # ---- shard results ---------------------------------------------------------------------------------
    def shard_writer(self, stage: str, shard: str, stage_hash: str, input_digest: str) -> ShardWriter:
        return ShardWriter(self, stage, shard, stage_hash, input_digest)

    def read_state(self, stage: str, shard: str) -> ShardState | None:
        return read_state(self, stage, shard)

    def resume_check(self, stage: str, shard: str, stage_hash: str, input_digest: str) -> ResumeVerdict:
        return resume_check(self, stage, shard, stage_hash, input_digest)

    def verify_shard(self, state: ShardState) -> VerifyReport:
        return verify_shard(self, state)

    def sweep_orphans(self, stage: str, shard: str) -> SweepReport:
        return sweep_orphans(self, stage, shard)

    def store_time(self) -> float:
        """Now on the store's clock (a marker's modification time); the sweep ages everything with it."""
        return store_time(self)

    # ---- reading listed files --------------------------------------------------------------------------
    def _listed(self, state: ShardState, key: str) -> FileEntry:
        entry = state.entry(key)
        if entry is None:
            raise NotListedError(f"{key!r} is not listed by the state file of {state.stage}/{state.shard}")
        return entry

    def read_listed(self, state: ShardState, key: str) -> bytes:
        """A whole listed file, checked against the size and sha256 of the state file."""
        entry = self._listed(state, key)
        data = self.backend.read(key)
        if len(data) != entry.size or hashlib.sha256(data).hexdigest() != entry.sha256:
            raise StorageError(f"{key!r} does not match the size or checksum in its state file")
        return data

    @contextmanager
    def open_listed(self, state: ShardState, key: str) -> Iterator[IO[bytes]]:
        """A seekable read-only file for a listed key: a verified scratch copy (`storage.read.cache: scratch`)
        or ranged reads with `range_read_mb` read-ahead (`direct`). Close it by leaving the block."""
        entry = self._listed(state, key)
        if self.settings.backend == "object":
            self.require("range_get")
        if self.settings.read.cache == "scratch":
            lease = self.scratch.lease(
                entry_name(key, entry.size, entry.sha256),
                entry.size,
                lambda part: self._download(entry, part),
            )
            try:
                yield lease.file
            finally:
                lease.close()
        else:
            block = self.settings.read.range_read_mb * 1024 * 1024
            reader = RangeReader(lambda off, n: self.backend.read_range(key, off, n), entry.size, block)
            try:
                yield reader  # type: ignore[misc]
            finally:
                reader.close()

    def _download(self, entry: FileEntry, part: Path) -> None:
        block = self.settings.read.range_read_mb * 1024 * 1024
        offsets = list(range(0, entry.size, block))

        def fetch(offset: int) -> None:
            data = self.backend.read_range(entry.key, offset, min(block, entry.size - offset))
            with open(part, "r+b") as f:
                f.seek(offset)
                f.write(data)

        self.read_pool.map(fetch, offsets)
        h = hashlib.sha256()
        with open(part, "rb") as f:
            while chunk := f.read(block):
                h.update(chunk)
        if h.hexdigest() != entry.sha256:
            raise StorageError(
                f"{entry.key!r} downloaded for scratch does not match the checksum in its state file"
            )

    def open_parquet(self, state: ShardState, key: str) -> Any:
        """`with store.open_parquet(state, key) as pf:` gives a `pyarrow.parquet.ParquetFile`."""
        from .tables import open_parquet

        @contextmanager
        def manager() -> Iterator[Any]:
            with self.open_listed(state, key) as handle:
                yield open_parquet(handle)

        return manager()

    def read_arrow(self, state: ShardState, key: str) -> Any:
        from .tables import read_arrow

        with self.open_listed(state, key) as handle:
            return read_arrow(handle)

    def prefetch(self, items: Sequence[T], load: Callable[[T], R]) -> Iterator[R]:
        """Yield `load(item)` in order while keeping `storage.read.prefetch_shards` loads in flight on the read
        pool. The consumer closes what `load` returns (for example a scratch lease)."""
        depth = self.settings.read.prefetch_shards
        pending: deque[Future[R]] = deque()
        source = iter(items)

        def top_up() -> None:
            while len(pending) < depth:
                try:
                    item = next(source)
                except StopIteration:
                    return
                pending.append(self.read_pool.submit(load, item))

        try:
            top_up()
            while pending:
                result = pending.popleft().result()
                top_up()
                yield result
        finally:
            for f in pending:
                f.cancel()

    # ---- input roots -----------------------------------------------------------------------------------
    def input_view(self, location: str) -> ReadOnlyView:
        """A read-only view of an input root on the configured backend kind. It offers no write call."""
        loc = parse_location(location)
        block = self.settings.read.range_read_mb * 1024 * 1024
        backend: StorageBackend
        if self.settings.backend == "posix":
            if loc.kind != "path" or self.settings.posix is None:
                raise StorageConfigError(
                    f"input root {location!r} must be a filesystem path for the posix backend"
                )
            backend = PosixBackend(Path(location).resolve(strict=False), self.settings.posix, self.counters)
        else:
            if (
                loc.kind != "uri"
                or self.settings.object is None
                or not isinstance(self.backend, ObjectBackend)
            ):
                raise StorageConfigError(
                    f"input root {location!r} must be s3://bucket/prefix for the object backend"
                )
            backend = ObjectBackend(
                self.backend.client, loc.bucket, loc.prefix, self.settings.object, self.counters, self.scratch
            )
        return ReadOnlyView(backend, block)

    def map_reads(self, fn: Callable[[T], R], items: Sequence[T]) -> list[R]:
        return self.read_pool.map(fn, items)

    def map_writes(self, fn: Callable[[T], R], items: Sequence[T]) -> list[R]:
        return self.write_pool.map(fn, items)

    def open_writer(self, key: str) -> AtomicWriter:
        """A sink outside any shard (for example a run-level table). Prefer `shard_writer` for stage results."""
        return self.backend.open_writer(validate_key(key))

    def stat_path(self, key: str) -> Path:
        """The local file of a key on the posix backend (for tests and tools); object stores have none."""
        if not isinstance(self.backend, PosixBackend):
            raise StorageError("only the posix backend maps keys to local files")
        return local_path(self.backend.root, key)
