"""`Storage`: the one object a stage uses for durable data (see docs/storage-backends.md, section Interface).

A stage never branches on the backend name and never touches `boto3`, `os.replace` or a scratch path. The
backend and every limit come from the profile (`storage.*`, `runtime.resume`); a capability the backend lacks
stops the caller with its name and the backend, and nothing falls back.
"""

from __future__ import annotations

import _thread
import hashlib
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from concurrent.futures import Future
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import IO, Any, TypeVar

from .. import cancel, fspath
from ..profile.paths import looks_absolute, resolve_location
from ..teardown import copy_diagnostic, detached_describe, rank, trusted_failure
from . import probe as probe_mod
from .adopt import StageAdoption
from .authority import CustodyRegistry, WriteAuthority
from .base import AtomicWriter, ObjectInfo, Page, RangeReader, StorageBackend, write_bytes
from .completion import Completion, StopClock
from .errors import NotListedError, ReadOnlyError, StorageConfigError, StorageError, StorageKeyError
from .keys import (
    OWNED_ROOTS,
    is_owned_key,
    local_path,
    parse_location,
    validate_component,
    validate_input_key_object,
    validate_input_key_posix,
    validate_key,
    validate_prefix,
)
from .object_store import ObjectBackend, build_client
from .pool import BoundedPool, Counters, Ticket, Unsettled, converted_failure
from .posix import PosixBackend
from .probe import CapabilityRecord
from .scratch import ScratchCache, entry_name, mark_progress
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
from .state import FileEntry, ShardState, state_key

T = TypeVar("T")
R = TypeVar("R")
S = TypeVar("S")


@dataclass(slots=True)
class _Load:
    """One prefetch load: its pool ticket (admission, latched queue expiry, take) and its seal (publication) time,
    monotonic; written under `cancel.publications`. Its window is `storage.map_timeout_s` from the take, fixed."""

    ticket: Ticket
    sealed: float | None = None


def _resolve_dir(project_root: Path, text: str, what: str) -> Path:
    """A configured directory: relative paths must stay inside the project root after links are resolved;
    an absolute path may point anywhere (decision 56)."""
    path = Path(text)
    root = fspath.resolve(project_root)
    if path.is_absolute():
        return fspath.resolve(path)
    resolved = fspath.resolve(root / path)
    if not fspath.is_under(resolved, root):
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
    return fspath.is_nested(a, b)


class ReadOnlyView:
    """A read-only handle on an input root: it has no write, delete or copy call at all (decision 56).

    The key rule is the input rule of its backend (`keys.validate_input_key_*`): containment (no absolute key,
    no `.` or `..` component, no link leaving the root) and what the platform can open, not the portability
    rules of the data root. Every key `list_pages` yields can be given to `read` unless the platform refuses it."""

    def __init__(self, backend: StorageBackend, block_bytes: int) -> None:
        self._backend = backend
        self._block = block_bytes

    def read(self, key: str) -> bytes:
        return self._backend.read(key)

    def read_range(self, key: str, offset: int, length: int) -> bytes:
        return self._backend.read_range(key, offset, length)

    def stat(self, key: str) -> ObjectInfo | None:
        return self._backend.stat(key)

    def list_pages(self, prefix: str = "", *, shallow: bool = False) -> Iterator[Page]:
        """Pages in full-key order; `shallow` lists one folder level (`Page.prefixes` holds the sub-folders)."""
        return self._backend.list_pages(
            prefix[:-1] if len(prefix) > 1 and prefix.endswith("/") else prefix, shallow=shallow
        )

    def open_reader(self, key: str) -> RangeReader:
        info = self._backend.stat(key)
        if info is None:
            raise StorageError(f"no object {key!r} in the input root")
        return RangeReader(lambda off, n: self._backend.read_range(key, off, n), info.size, self._block)


def scratch_directory(project_root: Path, settings: StorageSettings) -> Path:
    return _resolve_dir(project_root, settings.scratch.path, "storage.scratch.path")


@contextmanager
def _worker_reader(settings: StorageSettings, project_root: Path, session: str | None) -> Iterator[Storage]:
    reader = Storage.open_read_only(settings, project_root, read_session=session)
    try:
        yield reader
    finally:
        reader.close()


class Storage:
    def __init__(
        self,
        settings: StorageSettings,
        backend: StorageBackend,
        scratch: ScratchCache,
        counters: Counters,
        record: CapabilityRecord,
        project_root: Path,
        authority: WriteAuthority | None = None,
        *,
        read_only: bool = False,
        read_session: str | None = None,
    ) -> None:
        self.settings = settings
        self._authority = authority
        if read_only:
            registry = CustodyRegistry(
                backend,
                read_session or uuid.uuid4().hex,
                project_root,
                scratch_directory(project_root, settings),
                lease=settings.claim_lease_s,
            )
            registry.admit(reclaim=False)
        elif self._authority is None:
            self._authority = WriteAuthority(
                backend,
                uuid.uuid4().hex,
                project_root,
                scratch.root,
                settings.map_timeout_s,
                lease=settings.claim_lease_s,
            )
        writer_gate = self._authority.gate if self._authority is not None else None
        self.backend = backend
        self.scratch = scratch
        self.counters = counters
        self.capabilities = record
        # absolute from here on, also for a direct construction
        self.project_root = fspath.resolve(Path(project_root))
        self.record_error: str | None = None  # set when the run record could not be stored at open
        self.process_id = ""  # random per Storage object; names this process's probe prefix and record
        # the run that opened the layer (T-030): stamped into evidence-only timing meta files, never into a hash
        self.run_id: str | None = None
        self.read_pool = BoundedPool(
            settings.read.parallel_reads,
            "storage-read",
            map_timeout_s=settings.map_timeout_s,
            teardown_timeout_s=settings.teardown_timeout_s,
            writer_gate=writer_gate,
        )
        self.write_pool = BoundedPool(
            settings.write.parallel_writes,
            "storage-write",
            map_timeout_s=settings.map_timeout_s,
            teardown_timeout_s=settings.teardown_timeout_s,
            writer_gate=writer_gate,
        )
        self._close_deadline: float | None = None
        self._leases = 0
        self._close_done = threading.Event()
        self._close_error: BaseException | None = None

    @property
    def authority(self) -> WriteAuthority:
        if self._authority is None:
            raise StorageError("read-only storage has no writer authority")
        return self._authority

    def _abandon(self) -> None:
        if self._authority is not None:
            self._authority.abandon()

    # ---- construction ----------------------------------------------------------------------------------
    @classmethod
    def open(
        cls,
        settings: StorageSettings,
        project_root: Path,
        run_id: str,
        *,
        sleep: Callable[[float], None] = time.sleep,
        worker_session: str | None = None,
        worker_fence: str | None = None,
    ) -> Storage:
        """Build the backend the profile selects, probe it, store the probe record and return the layer."""
        validate_component(run_id, what="run id")
        project_root = fspath.resolve(
            Path(project_root)
        )  # once: a relative root never meets a later cwd change
        counters = Counters()
        scratch, backend = cls._backend(settings, project_root, counters, sleep, read_only=False)
        process_id = uuid.uuid4().hex  # processes of one run never share a probe prefix or a record
        try:
            authority = WriteAuthority(
                backend,
                worker_session or process_id,
                project_root,
                scratch.root,
                settings.map_timeout_s,
                worker_fence,
                lease=settings.claim_lease_s,
            )
            authority.admit()
            authority.register_worker()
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
            if "authority" in locals():
                authority.close()
            backend.close()  # the client (and its pools) must not outlive a failed open
            raise
        layer = cls(settings, backend, scratch, counters, record, project_root, authority)
        layer.record_error = record_error
        layer.process_id = process_id
        layer.run_id = run_id
        return layer

    @classmethod
    def open_read_only(
        cls,
        settings: StorageSettings,
        project_root: Path,
        *,
        sleep: Callable[[float], None] = time.sleep,
        read_session: str | None = None,
    ) -> Storage:
        """The layer over an EXISTING data root for a reader that must leave it untouched (the B2 comparison of two
        finished runs): no probe object and no run record are written under the root, and a missing posix root is
        refused, never created. The layer holds a read-only backend and no other (`read_only=True`, fixed at
        construction), so every call that would change the root is refused with `ReadOnlyError` before it resolves a
        path or sends a request: `open_writer`, `delete`, `remove_empty_dir`, the files and the state of a
        `shard_writer`, `sweep_orphans`, `store_time` (it writes a marker) and the run record of `close(run_id)`.
        No commit capability is recorded either (`CapabilityError` on `require`). Close it with `close()`. The
        scratch directory, which is never inside the data root, is still used by cached reads."""
        project_root = fspath.resolve(Path(project_root))
        counters = Counters()
        scratch, backend = cls._backend(settings, project_root, counters, sleep, read_only=True)
        capabilities: dict[str, probe_mod.Capability] = {}
        if settings.backend == "object":
            # A probe needs a written object. Ranged reads are what `open_listed` gates on; an endpoint that
            # ignores the Range header fails the first such read with `StorageError` (`ObjectBackend.read_range`)
            # instead of this record, and nothing is written on that path either.
            capabilities["range_get"] = probe_mod.Capability(
                probe_mod.SUPPORTED, "not probed: a read-only layer writes no probe object"
            )
        record = CapabilityRecord(settings.backend, "", capabilities, "")
        try:
            return cls(
                settings,
                backend,
                scratch,
                counters,
                record,
                project_root,
                read_only=True,
                read_session=read_session,
            )
        except BaseException:
            backend.close()
            raise

    @staticmethod
    def _backend(
        settings: StorageSettings,
        project_root: Path,
        counters: Counters,
        sleep: Callable[[float], None],
        *,
        read_only: bool,
    ) -> tuple[ScratchCache, StorageBackend]:
        """The scratch cache and the backend the profile selects. A run (`read_only` False) makes a missing posix
        data root. A read-only layer gets a backend that refuses every mutation itself and creates nothing: a missing
        root is a configuration error."""
        scratch_root = scratch_directory(project_root, settings)
        scratch = ScratchCache(scratch_root, settings.scratch, counters, sleep=sleep)
        try:
            loc = parse_location(settings.data_root)
        except StorageKeyError as exc:
            raise StorageConfigError(f"storage.data_root: {exc}") from None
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
            if not read_only:
                root.mkdir(parents=True, exist_ok=True)
            elif not root.is_dir():
                raise StorageConfigError(
                    f"storage.data_root {settings.data_root!r} is not an existing directory"
                )
            return scratch, PosixBackend(root, settings.posix, counters, sleep, read_only=read_only)
        if loc.kind != "uri" or settings.object is None:
            raise StorageConfigError(
                f"storage.backend 'object' needs s3://bucket/prefix, not {settings.data_root!r}"
            )
        width = max(settings.read.parallel_reads, settings.write.parallel_writes)
        client = build_client(settings.object, project_root, pool_connections=width)
        return scratch, ObjectBackend(
            client, loc.bucket, loc.prefix, settings.object, counters, scratch, sleep, read_only=read_only
        )

    @property
    def read_only(self) -> bool:
        """True for a layer of `open_read_only`: its backend refuses every call that changes the data root."""
        return bool(getattr(self.backend, "read_only", False))

    def worker_reader(self) -> Callable[[], AbstractContextManager[Storage]]:
        """Describe a spawned reader while the caller retains the backing store lease."""
        session = self._authority.session if self._authority is not None else None
        return partial(_worker_reader, self.settings, self.project_root, session)

    def start_close(self, run_id: str | None = None) -> None:
        """Fence admission and start the private closer, which retains custody while leases exist."""
        with cancel.publications:
            if self._close_deadline is None:
                now = time.monotonic()
                # an observation wait (T-GPUSTART fix round 1, W13): from the observation epoch after a bounded settle
                origin = cancel.observe_origin()
                self._close_deadline = min(now, origin or now) + self.settings.teardown_timeout_s
                if self._authority is not None:
                    self._authority.fenced = True
                for pool in (self.read_pool, self.write_pool):
                    pool.fence(self._close_deadline)
                _thread.start_new_thread(self._finish_close, (run_id,))

    def close(self, run_id: str | None = None) -> None:
        """Start closure once and wait for its outcome within the storage teardown budget."""
        self.start_close(run_id)
        with cancel.publications:
            assert self._close_deadline is not None
            while not self._close_done.is_set():
                if not cancel.wait_due(cancel.publications, self._close_deadline):
                    self._abandon()
                    if self._close_error is None:
                        self._close_error = Unsettled(
                            f"unsettled storage close at cutoff {self._close_deadline}"
                        )
                    break
            if self._close_error is not None:
                raise copy_diagnostic(self._close_error)  # a repeated close never shares the sealed instance

    @contextmanager
    def lease(self) -> Iterator[None]:
        with cancel.publications:
            if self._close_deadline is not None:
                raise StorageError("storage close has fenced new borrowers")
            self._leases += 1
        try:
            yield
        finally:
            with cancel.publications:
                self._leases -= 1
                cancel.publications.notify_all()

    def _release_backend(self) -> None:
        with cancel.publications:
            while self._leases:
                cancel.publications.wait()
        if self._authority is not None:
            self._authority.close()
        self.backend.close()

    def _finish_close(self, run_id: str | None) -> None:
        errors: list[BaseException] = []
        steps: list[Callable[[], None]] = []
        if (
            run_id is not None
            and self._close_deadline is not None
            and time.monotonic() < self._close_deadline
        ):
            steps.append(partial(self._write_record, run_id))
        for pool in (self.read_pool, self.write_pool):
            steps.extend((pool.close, pool.wait_released))
        steps.append(self._release_backend)
        failure: BaseException | None = None
        try:
            for step in steps:
                try:
                    step()
                except BaseException as exc:
                    errors.append(exc)
            if errors:
                # a trusted failure of the classified rank first (RR4-2): a ranking or projection that fails
                # can never turn a failed close into a success; a successful projection replaces it
                failure = trusted_failure(errors, "closing the storage layer failed")
                try:  # normalized on the disposable closer, after ranking (RR3-2): custody keeps a detached copy
                    failure = copy_diagnostic(rank(errors, what="closing the storage layer failed"))
                except BaseException:  # noqa: BLE001, S110 - received code failed to rank: the trusted failure stands
                    pass
        finally:
            with cancel.publications:
                if self._close_error is None:
                    self._close_error = failure
                self._close_done.set()
                cancel.publications.notify_all()

    def _write_record(self, run_id: str) -> None:
        write_bytes(
            self.backend,
            probe_mod.record_key(run_id, self.process_id),
            self.capabilities.to_json(self.counters.snapshot()),
        )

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
    def shard_writer(
        self,
        stage: str,
        shard: str,
        stage_hash: str,
        input_digest: str,
        hash_parts: Mapping[str, str] | None = None,
    ) -> ShardWriter:
        """`hash_parts` (named component hashes of `stage_hash`, T-ADOPTSTALE) is given by a stage that can have
        its shards kept when only its config changes; the state is then `storage_state.v2`."""
        return ShardWriter(self, stage, shard, stage_hash, input_digest, hash_parts)

    def read_state(self, stage: str, shard: str) -> ShardState | None:
        return read_state(self, stage, shard)

    def resume_check(
        self,
        stage: str,
        shard: str,
        stage_hash: str,
        input_digest: str,
        adopt: StageAdoption | None = None,
    ) -> ResumeVerdict:
        return resume_check(self, stage, shard, stage_hash, input_digest, adopt)

    def verify_shard(self, state: ShardState) -> VerifyReport:
        return verify_shard(self, state)

    def sweep_orphans(self, stage: str, shard: str) -> SweepReport:
        if self.read_only:
            raise ReadOnlyError("write", state_key(stage, shard), self.backend.name)
        with self.lease(), self.authority.claim("sweep", state_key(stage, shard), uuid.uuid4().hex):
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
                mark_progress(part)  # the checksum pass is progress too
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
        """The table of an Arrow IPC file; Parquet needs `read_table` or `open_parquet`."""
        from .tables import read_arrow

        with self.open_listed(state, key) as handle:
            return read_arrow(handle)

    def read_table(self, state: ShardState, key: str) -> Any:
        """The whole table of a listed Parquet file or Arrow IPC file, whichever the layer wrote (decided by the
        file's magic bytes). Any other content, or a body that does not decode, raises `StorageError` naming the
        key and the format."""
        from .tables import read_table

        with self.open_listed(state, key) as handle:
            return read_table(handle, name=f"key {key!r}")

    def prefetch(self, items: Sequence[T], load: Callable[[T], R]) -> Generator[R, None, None]:
        """Transfer results in order. Only the producing lane releases values the caller never received."""
        # `storage.map_timeout_s` bounds each unit, never the whole stream (decision 468): one source step from its own
        # call, one load from its own start (a fixed deadline), a load still queued in the shared read pool from its
        # own admission (renewed by an actual worker start or end there only while it is still live; an expired queue
        # is latched and the load never runs), and the producer between units from that phase's start. A load sealed
        # inside its window stops its deadline; handing it to the consumer is the producer's own phase (review F7).
        # Every producer phase is checked in the section that replaces it or publishes its head, never before a
        # wait (review F14). A
        # load or step sealed after its own cutoff is refused whenever it is observed (the producer closes a refused
        # value). Consumer think time is no unit. The consumer and release waits also end at the first
        # recorded stop plus `runtime.teardown_timeout_s` (T-HANG); the release keeps an earlier consume cutoff.
        window = self.settings.map_timeout_s
        teardown = self.settings.teardown_timeout_s
        depth = self.settings.read.prefetch_shards
        ready: deque[R] = deque()
        loads: deque[_Load] = deque()  # submitted loads the producer has not taken yet, in submission order
        stopped = False
        ended = False
        error: BaseException | None = None
        release_errors: list[BaseException] = []
        stepping: float | None = None  # end of the producer's current source step
        between: float | None = time.monotonic()  # start of the producer's phase outside a step or load wait
        room = False  # the producer waits for the consumer to take a value
        awaiting: float | None = None  # start of the producer's wait for the head load's future
        gave_up: float | None = None  # the cutoff the consumer observed, if any

        def timed(item: T, unit: _Load) -> R:
            # The pool's take refused an expired queue (review F8) and fixed this load's deadline; an entry at or
            # after it never loads (SD2): unsealed, so the producer refuses it as late.
            with cancel.publications:
                end = self.read_pool.queue_due(unit.ticket)
                if time.monotonic() >= end:
                    raise Unsettled(f"prefetch load entered after its cutoff {end}")
            try:
                return load(item)
            finally:
                with cancel.publications:
                    unit.sealed = time.monotonic()
                    cancel.publications.notify_all()  # an in-window seal stops this load's deadline (review F7)

        def late(unit: _Load) -> bool:  # the caller holds `cancel.publications`
            started = unit.ticket.started
            return started is None or unit.sealed is None or unit.sealed > started + window

        def leave(now: float) -> None:  # the caller holds `cancel.publications`
            # The producer leaves its phase outside a step or load wait at `now`. The check sits in the section that
            # would replace the phase's cutoff, so a stall between sections never erases an expired one (review F14).
            if between is not None and now >= between + window:
                raise Unsettled(f"prefetch producer phase overran its cutoff {between + window}")

        def overran(unit: _Load, now: float) -> bool:  # the caller holds `cancel.publications`
            # The head as the producer takes it at `now`: late in its own window, or sealed in it but taken after the
            # handoff cutoff `due()` gave the consumer, `max(awaiting, sealed) + window` (the F14 class)
            if late(unit) or unit.sealed is None:  # `late` is False only for a sealed load
                return True
            return awaiting is not None and now >= max(awaiting, unit.sealed) + window

        def step(call: Callable[[], S]) -> S:
            nonlocal stepping, between
            with cancel.publications:
                now = time.monotonic()
                leave(now)
                end = stepping = now + window
                between = None
                cancel.publications.notify_all()
            try:
                return call()
            finally:
                with cancel.publications:
                    stepping, between = None, time.monotonic()
                    if between > end:  # a terminal `StopIteration` or an error included (review F3)
                        raise Unsettled(f"prefetch source step overran its cutoff {end}")

        def due(begun: float) -> float:  # the caller holds `cancel.publications`; `begun`: this wait's start
            bounds = [d for d in (stepping, None if between is None else between + window) if d is not None]
            if loads:
                head = loads[0]
                # its own ticket: queued (renewed by a start or end in the pool only while live), latched, or taken
                # (running, or sealed after its window: fixed); sealed in its window: the producer's handoff phase
                if head.ticket.started is None or head.sealed is None or late(head):
                    bounds.append(self.read_pool.queue_due(head.ticket))
                elif awaiting is not None:
                    bounds.append(max(awaiting, head.sealed) + window)
            stop_cap = cancel.observe_cutoff(teardown)  # W11b: an observation wait
            if stop_cap is not None:
                bounds.append(stop_cap)
            return min(bounds, default=begun + window)  # no unit in force: the wait itself is one

        def produce() -> None:
            nonlocal ended, error, between, room, awaiting
            pending: deque[Future[R]] = deque()
            orphans: list[R] = []
            try:
                with self.lease():
                    try:
                        source = step(lambda: iter(items))
                        exhausted = False
                        while not stopped:
                            while not exhausted and not stopped and len(pending) + len(ready) < depth:
                                try:
                                    item = step(lambda: next(source))
                                except StopIteration:
                                    exhausted = True
                                else:
                                    # One registration section (decision 498, review F12, SD1): no load after a
                                    # stop or the consumer's give-up, none from an expired producer phase or past
                                    # the stop cutoff; the admission enters the queue and `loads` together.
                                    with cancel.publications:
                                        if stopped or gave_up is not None:
                                            break
                                        now = time.monotonic()
                                        leave(now)
                                        stop_cap = cancel.observe_cutoff(teardown)
                                        if stop_cap is not None and now >= stop_cap:
                                            raise Unsettled(
                                                f"prefetch admission closed at the stop cutoff {stop_cap}"
                                            )
                                        unit = _Load(Ticket("prefetch load"))
                                        pending.append(self.read_pool.enqueue(unit.ticket, timed, item, unit))
                                        loads.append(unit)
                            if pending:
                                with cancel.publications:
                                    # the head load's own state bounds this wait: queued, running, or the
                                    # handoff phase from now once it is sealed in its window
                                    now = time.monotonic()
                                    leave(now)
                                    between, awaiting = None, now
                                try:
                                    result = pending.popleft().result()
                                except BaseException as exc:
                                    with cancel.publications:
                                        now = time.monotonic()
                                        refused = overran(loads.popleft(), now)
                                        between, awaiting = now, None
                                        if refused:
                                            raise Unsettled("prefetch load failed after its cutoff") from exc
                                    raise
                                with cancel.publications:
                                    now = time.monotonic()
                                    refused = overran(loads.popleft(), now)
                                    between, awaiting = now, None
                                    if refused:
                                        orphans.append(result)  # refused: the producer owns and closes it
                                        raise Unsettled("prefetch load ended after its cutoff")
                                    ready.append(result)
                                    cancel.publications.notify_all()
                                del result
                            elif exhausted:
                                break
                            else:
                                with cancel.publications:
                                    leave(time.monotonic())
                                    between, room = None, True
                                    while not stopped and len(ready) >= depth:
                                        cancel.publications.wait()
                                    room = False
                                    if between is None:
                                        between = time.monotonic()
                    except BaseException as exc:
                        # Cancel first: no queued load starts while the diagnostic converts (review F20 QA, W12).
                        for future in pending:
                            future.cancel()
                        error = converted_failure(exc)  # total (F22): the source failure is never replaced
                    finally:
                        for future in pending:
                            future.cancel()
                        for future in pending:
                            if not future.cancelled():
                                try:
                                    orphans.append(future.result())
                                except BaseException:
                                    continue  # an undelivered failed load owns no value
                        with cancel.publications:
                            while ready and not stopped:
                                cancel.publications.notify_all()
                                cancel.publications.wait()
                            orphans.extend(ready)
                            ready.clear()
                        for orphan in orphans:
                            try:
                                close = getattr(orphan, "close", None)
                                if callable(close):
                                    close()
                            except BaseException as exc:
                                release_errors.append(converted_failure(exc))  # total: every orphan is closed
            except BaseException as exc:
                error = converted_failure(exc)
            finally:
                with cancel.publications:
                    ended = True
                    cancel.publications.notify_all()

        _thread.start_new_thread(produce, ())
        try:
            while True:
                with cancel.publications:
                    begun = time.monotonic()
                    while not ready and not ended:
                        cutoff = due(begun)
                        if not cancel.wait_due(cancel.publications, cutoff):
                            gave_up, stopped = (
                                cutoff,
                                True,
                            )  # one section: the producer admits nothing after it
                            self._abandon()
                            raise Unsettled(f"unsettled prefetch at cutoff {cutoff}")
                    if not ready:
                        return
                    result = ready.popleft()
                    # The first take of a room wait ends it: the producer's next phase starts now. A later take in the
                    # same wait never restarts that phase, so it never erases a binding cutoff (review F18).
                    if room and between is None:
                        between = time.monotonic()
                    cancel.publications.notify_all()
                yield result
        finally:
            with cancel.publications:
                stopped = True
                cancel.publications.notify_all()
                # An early exit gives the producer the teardown from the first stop (or now, if earlier); after a
                # consume cutoff it keeps that earlier cutoff, so a stuck producer is abandoned at once (review F5).
                cutoff = time.monotonic() + teardown
                if gave_up is not None:
                    cutoff = min(cutoff, gave_up)
                while not ended:
                    stop_cap = cancel.observe_cutoff(teardown)
                    if stop_cap is not None:  # read on every wake: a later stop only moves it earlier
                        cutoff = min(cutoff, stop_cap)
                    if not cancel.wait_due(cancel.publications, cutoff):
                        self._abandon()
                        raise Unsettled(f"unsettled prefetch release at cutoff {cutoff}")
            failures = ([error] if error is not None else []) + release_errors
            if failures:
                raise rank(  # an owner (class b): ranked and described from records only
                    [copy_diagnostic(f) for f in failures],
                    what="releasing prefetched values failed",
                    describe_error=detached_describe,
                )

    # ---- input roots -----------------------------------------------------------------------------------
    def input_view(self, location: str, *, what: str = "input root") -> ReadOnlyView:
        """A read-only view of an input root on the configured backend kind. It offers no write call.

        The one place an input root becomes a path: a relative root is joined to the project root (never to the
        working directory, so every stage reads the same folder), an absolute root is used as written, and a posix
        root must be an existing directory (a wrong root is refused here, not read as an empty folder). `what` names
        the profile key in the messages."""
        loc = parse_location(location, prefix_check=validate_input_key_object)
        block = self.settings.read.range_read_mb * 1024 * 1024
        backend: StorageBackend
        if self.settings.backend == "posix":
            if loc.kind != "path" or self.settings.posix is None:
                raise StorageConfigError(
                    f"{what} {location!r} must be a filesystem path for the posix backend"
                )
            if looks_absolute(location) and not Path(location).is_absolute():
                raise StorageConfigError(
                    f"{what} {location!r} is an absolute path of another operating system "
                    "(or a drive-less rooted path)"
                )
            root = resolve_location(self.project_root, location)
            if not root.is_dir():
                raise StorageConfigError(
                    f"{what} {location!r} is not an existing directory (a relative root is read against the "
                    f"project root {fspath.resolve(self.project_root)})"
                )
            backend = PosixBackend(
                root,
                self.settings.posix,
                self.counters,
                retry_permission=False,  # the layer never replaces an input file: a permission error is real
                key_check=validate_input_key_posix,
                read_only=True,
            )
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
                self.backend.client,
                loc.bucket,
                loc.prefix,
                self.settings.object,
                self.counters,
                self.scratch,
                key_check=validate_input_key_object,
                read_only=True,
            )
        return ReadOnlyView(backend, block)

    def read_ahead(self, name: str, action: Callable[[], R], clock: StopClock) -> Completion[R]:
        pool, ticket = self.read_pool, Ticket(name)

        def leased() -> R:
            with self.lease():
                # The record's entry check ran before the lease wait: the fixed take deadline is checked again here,
                # the last point before the action (review F15); a refusal is sealed by `Completion.run` as a failure.
                with cancel.publications:
                    end, now = pool.queue_due(ticket), time.monotonic()
                    if now >= end:
                        raise Unsettled(f"unsettled {name}: action entered at {now}, after its cutoff {end}")
                return action()

        def ended(future: Future[None]) -> None:
            if future.cancelled():
                record.discard()
                return
            with (
                cancel.publications
            ):  # the ticket, never `future.exception()`: a done future, read without a wait
                expired = ticket.expired
            if expired is not None:  # refused at its take: the action never ran
                record.refuse(expired)

        # One registration section (SD3): the record exists exactly when its unit is in the queue.
        with cancel.publications:
            record: Completion[R] = Completion(
                name, clock, self.settings.map_timeout_s, partial(pool.queue_due, ticket)
            )
            future = pool.enqueue(ticket, record.run, leased)
        future.add_done_callback(ended)
        return record

    def map_reads(
        self, fn: Callable[[T], R], items: Sequence[T], *, preserve: tuple[type[Exception], ...] = ()
    ) -> list[R]:
        return self.read_pool.map(fn, items, preserve=preserve)

    def map_writes(self, fn: Callable[[T], R], items: Sequence[T]) -> list[R]:
        return self.write_pool.map(fn, items)

    # ---- listing, stat and delete for stage code ---------------------------------------------------------------
    def list_pages(self, prefix: str = "", *, shallow: bool = False) -> Iterator[Page]:
        """Pages of the keys under `prefix/` of the data root ('' is the whole root), in full-key order (the UTF-8
        bytes of the keys, on every backend). `shallow` lists one folder level: objects in `Page.items`, sub-folder
        prefixes in `Page.prefixes`; list each prefix to split a listing. A listing is not a snapshot: an entry
        created after its folder was read is missed, a removed one is skipped, none repeats."""
        prefix = prefix[:-1] if len(prefix) > 1 and prefix.endswith("/") else prefix
        return self.backend.list_pages(validate_prefix(prefix), shallow=shallow)

    def stat(self, key: str) -> ObjectInfo | None:
        """Size and modification time of a key, or None when it does not exist."""
        return self.backend.stat(validate_key(key))

    def _not_owned(self, key: str, what: str) -> None:
        """Refuse a key that reaches `registry` or `shards`: by name in any case spelling (`is_owned_key`), and on
        the posix backend by where it resolves, so a link or junction inside the data root cannot alias them."""
        owned = is_owned_key(key)
        if not owned and isinstance(self.backend, PosixBackend):
            root = self.backend.root
            target = fspath.resolve(root.joinpath(*key.split("/")))
            owned = any(fspath.is_under(target, fspath.resolve(root / name)) for name in sorted(OWNED_ROOTS))
        if owned:
            hint = (
                "committed results are written by shard_writer and removed only by sweep_orphans"
                if what == "write"
                else "committed results are removed only by sweep_orphans"
            )
            raise StorageKeyError(
                f"cannot {what} {key!r}: it names or resolves into a folder that belongs to the storage layer "
                f"({hint})"
            )

    def delete(self, key: str) -> None:
        """Delete one object (a missing key is not an error). Keys under the layer's own top-level names
        (`registry`, `shards`) are refused in every case spelling, and on the posix backend every key that resolves
        into them: state files and shard attempts are the layer's. Stricter than needed on a case-sensitive file
        system or an object store, where `Registry/x` is a different path."""
        validate_key(key)
        self._not_owned(key, "delete")
        self.backend.delete(key)

    def remove_empty_dir(self, key: str) -> None:
        """Remove a directory left empty (posix); a no-op on an object store. Never removes a non-empty one."""
        validate_key(key)
        self._not_owned(key, "remove")
        self.backend.remove_empty_dir(key)

    def local_root(self) -> Path | None:
        """The data root as a local directory on the posix backend, None on an object store."""
        return self.backend.root if isinstance(self.backend, PosixBackend) else None

    def open_writer(self, key: str) -> AtomicWriter:
        """A sink outside any shard (for example a run-level table). Prefer `shard_writer` for stage results. Keys
        under the layer's own top-level names (`registry`, `shards`) are refused exactly as `delete` refuses them
        (every case spelling, and on posix every key that resolves into them): a caller can neither overwrite a state
        file nor a shard file. The layer's own writers use `shard_writer` and the backend directly."""
        validate_key(key)
        self._not_owned(key, "write")
        return self.backend.open_writer(key)

    def stat_path(self, key: str) -> Path:
        """The local file of a key on the posix backend (for tests and tools); object stores have none."""
        if not isinstance(self.backend, PosixBackend):
            raise StorageError("only the posix backend maps keys to local files")
        return local_path(self.backend.root, key)
