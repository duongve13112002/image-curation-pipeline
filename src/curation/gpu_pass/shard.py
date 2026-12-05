"""One shard of the GPU pass: read the decode shard's thumbnails once, run every model group over them, commit.

Decision 92: one writer per shard through the storage layer, the state file written last, nothing process-local that
decides a result. The thumbnails of the decode shard are read from each tar through ONE seekable handle (members in
offset order) and kept as JPEG bytes. One group streams prepared chunks; multiple groups share a bounded prepared
shard, admitted before loading models. Scores only (R-002): no decision is taken here."""

from __future__ import annotations

import io
import queue
import tarfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from PIL import Image

from curation import cancel, teardown
from curation.decode import STAGE as DECODE_STAGE
from curation.decode import IndexStale
from curation.decode.thumbs import read_member
from curation.storage import ShardState, Storage, StorageError
from curation.timing import Meter, meta_bytes, timing_doc

from . import tables
from .adapters import ModelAdapter
from .adopt import adoption_of, hash_parts
from .errors import GpuPassError, ModelContractError, VramBudgetExceeded
from .host import ModelHost
from .passes import EARLY_SAFE_POINT, PassSpec
from .plan import STAGE, ShardJob
from .preprocess import decode_thumbnail, multiple_of_size, prepare
from .settings import DETECTOR_SIGNALS, EMBEDDING_ADAPTERS, GpuPassSettings, ModelSpec, SlotSpec
from .stagehash import CODE_VERSION

QUEUE_POLL_S = 0.2  # safety-bound: how often a waiting thread rechecks the stop flag
MIB = 1024**2  # protocol-bound: MiB to bytes
RGB_CHANNELS = 3  # protocol-bound: decoded RGB thumbnails
PREP_FLOAT_WORKSPACE = 4  # safety-bound: simultaneous conversion/normalisation/layout temporaries
_PILLOW_LIMIT_LOCK = threading.RLock()


@contextmanager
def _pillow_limit(max_pixels: int) -> Iterator[None]:
    # Pillow exposes its bomb threshold only as a module global; serialize S2 opens and restore it.
    with _PILLOW_LIMIT_LOCK:
        previous = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = max_pixels
        try:
            yield
        finally:
            Image.MAX_IMAGE_PIXELS = previous


@dataclass
class ShardResult:
    shard_id: str
    source_id: str
    position: int
    skipped: bool = False
    resume_reason: str = ""
    attempt_id: str | None = None
    statuses: Counter[str] = field(default_factory=Counter)
    peak_vram_mb: float | None = None
    sweep_note: str = ""
    # T-030: the shard's timing, kept in memory; the pass parent writes it at the end of the pass (None: skipped)
    timing: dict[str, Any] | None = None
    worker_id: int = -1
    process_loads: int = 0  # adapters the worker process had loaded when the shard finished
    adopted: bool = False  # skipped because a config-only stale shard was kept (T-ADOPTSTALE)


@dataclass(frozen=True)
class ThumbRef:
    content_id: str
    data: bytes | None
    problem: str | None


def read_thumbnails(store: Storage, job: ShardJob) -> list[ThumbRef]:
    """The thumbnail bytes of every `features` row of the decode shard, in row order, read once per tar file. A
    member that cannot be parsed (corrupt header, wrong name) is an unreadable thumbnail, kept as a row; a storage
    failure raises (the shard is retried)."""
    dstate = store.read_state(DECODE_STAGE, job.shard_id)
    if dstate is None or dstate.attempt_id != job.decode_attempt_id:
        raise IndexStale(
            f"decode shard {job.shard_id} is not the attempt {job.decode_attempt_id} the index lists"
        )
    key = _file_key(dstate, "features.parquet")
    with store.open_parquet(dstate, key) as pf:
        table = pf.read(columns=["content_id", "thumb_shard", "thumb_offset"])
    cids: list[str] = table["content_id"].to_pylist()
    shards: list[str] = table["thumb_shard"].to_pylist()
    offsets: list[int] = table["thumb_offset"].to_pylist()
    if job.content_ids is not None:
        # a reference job (T-REFINFO B3): only the selected contents of the reference shard, in row order
        wanted = set(job.content_ids)
        keep = [r for r, c in enumerate(cids) if c in wanted]
        missing = wanted - {cids[r] for r in keep}
        if missing:
            raise StorageError(
                f"reference job {job.shard_id}: {len(missing)} selected content(s) have no features row, "
                f"e.g. {sorted(missing)[0]}"
            )
        cids, shards, offsets = [cids[r] for r in keep], [shards[r] for r in keep], [offsets[r] for r in keep]
    by_tar: dict[str, list[int]] = {}
    for row, (shard_ref, _) in enumerate(zip(shards, offsets, strict=True)):
        owner, _, tar_name = shard_ref.partition("/")
        if owner != job.shard_id or not tar_name:
            raise StorageError(
                f"features row {row} names thumb_shard {shard_ref!r}, not a file of {job.shard_id}"
            )
        by_tar.setdefault(tar_name, []).append(row)
    found: dict[int, ThumbRef] = {}
    for tar_name, rows in by_tar.items():
        with store.open_listed(dstate, _file_key(dstate, tar_name)) as fh:

            def read_range(offset: int, length: int, handle: Any = fh) -> bytes:
                handle.seek(offset)
                return bytes(handle.read(length))

            for row in sorted(rows, key=lambda r: offsets[r]):
                cid = cids[row]
                try:
                    name, data = read_member(read_range, offsets[row])
                    if name != cid.split(":", 1)[-1] + ".jpg":
                        raise ValueError(f"member {name!r} is not the thumbnail of {cid}")
                    found[row] = ThumbRef(cid, data, None)
                except (ValueError, tarfile.TarError) as exc:
                    found[row] = ThumbRef(cid, None, f"member_unreadable: {exc.__class__.__name__}")
    return [found[r] for r in range(len(cids))]


def _file_key(state: ShardState, name: str) -> str:
    for f in state.files:
        if f.key.rpartition("/")[2] == name:
            return f.key
    raise StorageError(f"shard {state.shard} lists no file {name!r}")


def _thumbnail_too_large(data: bytes, max_pixels: int) -> bool:
    try:
        with _pillow_limit(max_pixels), Image.open(io.BytesIO(data)) as image:
            return image.width * image.height > max_pixels
    except Image.DecompressionBombError:
        return True
    except (OSError, ValueError):
        return False  # normal decoding records unreadable data


@dataclass
class Chunk:
    ids: list[str]
    inputs: dict[
        str, list[np.ndarray | None]
    ]  # model id -> one array per image (None: the thumbnail did not decode)


def prepared_buffer_bytes(
    items: Sequence[tuple[str, bytes]], models: Sequence[ModelSpec], threads: int, max_pixels: int
) -> int:
    """Header-only upper bound of retained float32 inputs plus concurrent preparation workspace.

    Python/allocator metadata, compressed bytes, model batches and output tables are outside this buffer budget.
    Use the largest geometry per model times row count, including rows whose payload later fails to decode.
    """
    largest = {m.model_id: 0 for m in models}
    workspace = 0
    for _, data in items:
        try:
            with _pillow_limit(max_pixels), Image.open(io.BytesIO(data)) as image:
                width, height = image.size
        except (OSError, ValueError, Image.DecompressionBombError):
            continue  # the ordinary prefetcher records this row as unreadable
        for model in models:
            spec = model.input
            if spec.resize in ("squash", "pad"):
                assert spec.size is not None
                w = h = spec.size
            elif spec.resize == "short_side":
                assert spec.size is not None
                scale = spec.size / min(width, height)
                w, h = max(1, round(width * scale)), max(1, round(height * scale))
            elif spec.resize == "multiple_of":
                w, h = multiple_of_size(width, height, spec)
            else:
                w, h = width, height
            size = RGB_CHANNELS * w * h * np.dtype(np.float32).itemsize
            largest[model.model_id] = max(largest[model.model_id], size)
            # RGB decode/convert may coexist; pad/resize and float temporaries fit within the float allowance.
            source_float_bytes = RGB_CHANNELS * width * height * np.dtype(np.float32).itemsize
            workspace = max(workspace, 2 * source_float_bytes + PREP_FLOAT_WORKSPACE * size)
    return len(items) * sum(largest.values()) + min(threads, len(items)) * workspace


def cached_chunks(prepared: Chunk, group: Sequence[ModelSpec], size: int) -> Iterator[Chunk]:
    """Recreate each group's original chunk cuts without copying array payloads."""
    for start in range(0, len(prepared.ids), size):
        yield Chunk(
            prepared.ids[start : start + size],
            {m.model_id: prepared.inputs[m.model_id][start : start + size] for m in group},
        )


class Prefetcher:
    """Decodes and preprocesses chunks on a thread pool, up to `depth` chunks ahead of the consumer. Used as a context
    manager: leaving it (any way) stops the producer thread and the pool."""

    def __init__(
        self,
        items: Sequence[tuple[str, bytes]],
        models: Sequence[ModelSpec],
        chunk: int,
        threads: int,
        depth: int,
        meter: Meter | None = None,
        *,
        teardown_s: float,
        max_pixels: int,
    ) -> None:
        self._teardown_s = teardown_s  # runtime.teardown_timeout_s: bounds the producer join (T-HANG G4)
        self._max_pixels = max_pixels
        self._meter = (
            meter  # T-030: decode_s (thread-summed) and decode_wait_s (consumer blocked); evidence only
        )
        self._items = items
        self._models = models
        self._chunk = chunk
        self._threads = threads
        self._out: queue.Queue[tuple[str, Any]] = queue.Queue(maxsize=max(1, depth))
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._produce, name="gpu-pass-prefetch", daemon=True)

    def _prep(self, item: tuple[str, bytes]) -> dict[str, np.ndarray] | None:
        if self._meter is None:
            return self._prep_one(item)
        with self._meter.span("decode_s"):
            return self._prep_one(item)

    def _prep_one(self, item: tuple[str, bytes]) -> dict[str, np.ndarray] | None:
        try:
            with _pillow_limit(self._max_pixels):
                opened = Image.open(io.BytesIO(item[1]))
            with opened:
                img = decode_thumbnail(opened)
        except (OSError, ValueError, Image.DecompressionBombError):
            return None
        return {m.model_id: prepare(img, m.input) for m in self._models}

    def _put(self, message: tuple[str, Any]) -> bool:
        while not self._stop.is_set():
            try:
                self._out.put(message, timeout=QUEUE_POLL_S)
                return True
            except queue.Full:
                continue
        return False

    def _produce(self) -> None:
        try:
            with ThreadPoolExecutor(max_workers=self._threads, thread_name_prefix="gpu-pass-decode") as pool:
                for start in range(0, len(self._items), self._chunk):
                    part = self._items[start : start + self._chunk]
                    prepared = list(pool.map(self._prep, part))
                    chunk = Chunk(
                        [p[0] for p in part],
                        {
                            m.model_id: [None if r is None else r[m.model_id] for r in prepared]
                            for m in self._models
                        },
                    )
                    if not self._put(("chunk", chunk)):
                        return
            self._put(("end", None))
        except BaseException as exc:  # noqa: BLE001 - handed to the consumer
            self._put(("error", exc))

    def __enter__(self) -> Prefetcher:
        self._thread.start()
        return self

    def __exit__(self, kind: object, value: BaseException | None, tb: object) -> None:
        self._stop.set()
        # the producer may sit in one chunk read or decode; a stop polls only between chunks
        teardown.exit_settled(
            value,
            lambda: teardown.join_bounded(self._thread, self._teardown_s, "gpu_pass", "prefetch producer"),
        )

    def __iter__(self) -> Iterator[Chunk]:
        while True:
            waited = self._meter.now() if self._meter is not None else 0.0
            try:
                kind, payload = self._out.get(timeout=QUEUE_POLL_S)
            except queue.Empty:
                if self._meter is not None:
                    self._meter.add("decode_wait_s", self._meter.now() - waited)
                if not self._thread.is_alive() and self._out.empty():
                    raise RuntimeError("the prefetch thread ended without a result") from None
                continue
            if self._meter is not None:
                self._meter.add("decode_wait_s", self._meter.now() - waited)
            if kind == "end":
                return
            if kind == "error":
                raise payload
            yield payload


def is_cpu_head(spec: ModelSpec) -> bool:
    """A model that runs on the ONNX CPU provider (`models.<id>.onnx.provider: cpu`): it holds no device, so it
    can run beside the other models of its group (T-S2OVERLAP, decision 717)."""
    return spec.onnx is not None and spec.onnx.provider == "cpu"


@dataclass
class HeadRows:
    """What one CPU-head task hands back: the rows of its images and its own forward counters (evidence only)."""

    rows: np.ndarray
    stats: dict[str, Any]


class CpuHeads:
    """The CPU-provider heads of one group, run on a bounded executor while the main thread runs the other models.

    At most one task per head is in flight: a head's adapter is never entered by two threads, and a head's next batch
    waits for its previous one, so its inputs stay at most one chunk behind. A task only reads its own model's
    prepared arrays (a fresh list; `prepare` makes one array per model, so no other thread holds them) and returns
    rows; the main thread alone applies them to `outputs`, `labels` and the stats, in submit order per head. A task
    that failed raises in the main thread when its head is settled, so the shard fails as on the serial path.
    Leaving the block on an ordinary failure lets the queued tasks run and waits for every task, bounded by
    `runtime.teardown_timeout_s` (`teardown.close_deadline`), like the prefetch producer; then the failure the serial
    order would have met first is raised (a task submitted before it that failed, or whose rows fail the checks), so
    a fatal head error is never replaced by a later retryable one. A stop or interrupt cancels the queued tasks.
    A task still running at the cutoff names its head in `unsettled`: its adapter is still in use, so the owner must
    neither run nor unload it again; the worker retires instead (`worker.py`)."""

    def __init__(self, workers: int, teardown_s: float, unsettled: set[str] | None = None) -> None:
        self._workers = workers
        self._teardown_s = teardown_s
        self._pool: ThreadPoolExecutor | None = None
        # model id -> (submit number, future, apply); dict order is submit order (a resubmit pops first)
        self._pending: dict[str, tuple[int, Future[HeadRows], Callable[[HeadRows], None]]] = {}
        self._submitted = 0
        self._failed_at: int | None = None  # submit number of the task whose failure `settle` raised
        self.unsettled = unsettled if unsettled is not None else set()

    def submit(self, model_id: str, work: Callable[[], HeadRows], apply: Callable[[HeadRows], None]) -> None:
        self.settle(model_id)  # this head's previous batch first: one task per head
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=self._workers, thread_name_prefix="gpu-pass-cpu-head")
        future = self._pool.submit(work)
        future.add_done_callback(teardown.wake)
        self._submitted += 1
        self._pending[model_id] = (self._submitted, future, apply)

    def settle(self, model_id: str | None = None) -> None:
        """Wait for one head's task (or every pending one, in submit order) and apply its rows. The wait ends at
        completion or, once a stop is recorded, at its teardown cutoff (decision 523)."""
        for key in [model_id] if model_id is not None else list(self._pending):
            entry = self._pending.pop(key, None)
            if entry is None:
                continue
            number, future, apply = entry
            try:
                teardown.await_settled(
                    "gpu_pass", "cpu head batch", future.done, lambda: cancel.stop_cutoff(self._teardown_s)
                )
            except BaseException:
                self._pending[key] = entry  # still running: the close waits for it
                raise
            try:
                apply(future.result(timeout=0))
            except BaseException:
                self._failed_at = number  # only tasks submitted before it ran before it on the serial path
                raise

    def __enter__(self) -> CpuHeads:
        return self

    def __exit__(self, kind: object, value: BaseException | None, tb: object) -> None:
        pending = list(self._pending.items())
        self._pending.clear()
        if self._pool is None:
            return
        ordinary = value is not None and not teardown.is_interrupt(value)
        self._pool.shutdown(wait=False, cancel_futures=not ordinary)
        entered = time.monotonic()
        try:
            teardown.exit_settled(
                value,
                lambda: teardown.await_settled(
                    "gpu_pass",
                    "running cpu head batches",
                    lambda: all(f.done() for _, (_, f, _) in pending),
                    lambda: teardown.close_deadline(self._teardown_s, entered),
                ),
            )
        finally:
            self.unsettled.update(key for key, (_, future, _) in pending if not future.done())
        if not ordinary or self.unsettled:
            return  # an unsettled task's outcome is unknown: the worker retires, which is fatal anyway
        for _, (number, future, apply) in pending:
            if self._failed_at is not None and number > self._failed_at:
                break  # submitted after the failure in flight: the serial path never ran it
            if future.cancelled():
                continue
            # raised inside `__exit__`, so the failure in flight becomes its `__context__` (kept for diagnosis)
            apply(future.result(timeout=0))


class ShardProcessor:
    def __init__(
        self,
        store: Storage,
        settings: GpuPassSettings,
        stage_hash: str,
        host: ModelHost,
        groups: Sequence[Sequence[ModelSpec]],
        device_label: str,
        spec: PassSpec | None = None,
    ) -> None:
        # one record names the stage, hash, parts, adoption and slot view (`gpu_pass/passes.py`); without one this is
        # the early pass of `settings` under the given hash, as before the parameter existed. Built once per worker:
        # parts and adoption re-read the installed library versions, and neither changes during the pass
        self._spec = (
            spec
            if spec is not None
            else PassSpec(
                STAGE, stage_hash, hash_parts(settings), adoption_of(settings), settings, EARLY_SAFE_POINT
            )
        )
        self._store = store
        self._settings = self._spec.settings
        self._hash = self._spec.stage_hash
        self._host = host
        self._groups = groups
        self._device_label = device_label
        self._adopt = self._spec.adopt
        self._parts = self._spec.parts
        # CPU heads whose task still ran at a teardown cutoff (`CpuHeads.unsettled`): their adapters are in use, so
        # the worker runs no further shard and retires without unloading them (`worker.py`; R1-1, T-S2OVERLAP)
        self.unsettled_heads: set[str] = set()

    def run(self, job: ShardJob) -> ShardResult:
        stage = self._spec.stage
        if self._spec.selected_only and job.content_ids is None:
            # the late pass scores named contents only: a whole-shard job is refused before any read
            raise GpuPassError(f"shard {job.shard_id}: a whole-shard job cannot run in the {stage} pass")
        verdict = self._store.resume_check(stage, job.shard_id, self._hash, job.input_digest, self._adopt)
        result = ShardResult(job.shard_id, job.source_id, job.position, resume_reason=verdict.reason)
        if verdict.done and verdict.state is not None:
            result.skipped = True
            result.adopted = verdict.adopted
            result.attempt_id = verdict.state.attempt_id
            return result
        self._host.reset_job_peak()
        meter = Meter()
        started = meter.now()
        models: dict[str, dict[str, Any]] = {}
        with meter.span("read_s"):
            refs = read_thumbnails(self._store, job)
        status: dict[str, tuple[str, str | None]] = {}
        order: list[str] = []
        readable: list[tuple[str, bytes]] = []
        for ref in refs:
            order.append(ref.content_id)
            if ref.data is None:
                status[ref.content_id] = (tables.STATUS_UNREADABLE, ref.problem)
            else:
                if _thumbnail_too_large(ref.data, self._settings.max_image_pixels):
                    status[ref.content_id] = (tables.STATUS_UNREADABLE, "thumbnail_oversize")
                    continue
                status[ref.content_id] = (tables.STATUS_OK, None)
                readable.append((ref.content_id, ref.data))
        outputs: dict[str, dict[str, np.ndarray]] = {s.slot: {} for s in self._settings.slots}
        labels: dict[str, tuple[str, ...]] = {}
        prepared = self._shared_inputs(job, readable) if len(self._groups) > 1 else None
        group_peaks: list[float] = []
        for group_index, group in enumerate(self._groups):
            adapters = self._host.use(group)
            for spec in group:
                models[spec.model_id] = self._model_entry(
                    spec, self._host.last_load_s.get(spec.model_id, 0.0)
                )
            self._run_group(
                group,
                adapters,
                readable,
                status,
                outputs,
                labels,
                prepared,
                meter,
                models,
                populate_shared=prepared is not None and group_index == 0,
            )
            for (
                spec
            ) in group:  # the process peak when this model's group ended (max_memory_reserved is per device)
                models[spec.model_id]["peak_vram_mb"] = adapters[spec.model_id].peak_vram_mb()
            group_peak = self._host.peak_vram_mb()
            if group_peak is not None:
                group_peaks.append(group_peak)
            if self._host.last_load_peak_mb is not None:
                group_peaks.append(self._host.last_load_peak_mb)
        del prepared
        peak = max(group_peaks) if group_peaks else None
        if self._settings.compute == "gpu" and peak is not None:
            budget_mb = self._settings.vram_budget_gb * 1024
            if peak > budget_mb:
                raise VramBudgetExceeded(
                    f"shard {job.shard_id}: peak {peak:.0f} MiB is above runtime.vram_budget_gb "
                    f"({budget_mb:.0f} MiB); correct the models' vram_gb"
                )
        result.peak_vram_mb = peak
        with meter.span("write_s"):
            files = self._build_tables(order, status, outputs, labels)
        with self._store.shard_writer(
            stage, job.shard_id, self._hash, job.input_digest, self._parts
        ) as writer:
            with meter.span("write_s"):
                for name, table in files.items():
                    writer.write_parquet(name, table)
                writer.write_bytes(tables.META_FILE, self._meta(order, status, peak))
            commit_started = meter.now()
        meter.add("write_s", meter.now() - commit_started)  # the state commit (leaving the block)
        result.attempt_id = writer.result.attempt_id
        result.statuses.update(s for s, _ in status.values())
        # T-030: evidence only, sent with the result; the parent writes every shard's timing once, at the pass's end
        phases = {p: meter.get(p) for p in ("read_s", "decode_s", "decode_wait_s", "write_s")}
        result.timing = timing_doc(meter.now() - started, len(order), phases, models)
        result.sweep_note = "skipped=coordinator housekeeping"
        return result

    def _shared_inputs(self, job: ShardJob, readable: list[tuple[str, bytes]]) -> Chunk:
        models = self._settings.models()
        needed = prepared_buffer_bytes(
            readable, models, self._settings.decode_threads, self._settings.max_image_pixels
        )
        budget = self._settings.prepared_buffer_mb * MIB
        if needed > budget:
            raise GpuPassError(
                f"shard {job.shard_id}: prepared buffer needs {needed / MIB:.6f} MiB; "
                f"gpu_pass.prepared_buffer_mb configured {self._settings.prepared_buffer_mb} MiB; "
                "reduce the decode shard size or increase the buffer before running"
            )
        return Chunk([], {m.model_id: [] for m in models})

    @contextmanager
    def _populate_shared(
        self,
        readable: list[tuple[str, bytes]],
        group: Sequence[ModelSpec],
        prepared: Chunk,
        chunk_size: int,
        meter: Meter | None,
    ) -> Iterator[Iterator[Chunk]]:
        models = self._settings.models()
        with Prefetcher(
            readable,
            models,
            max(m.batch_size for m in models),
            self._settings.decode_threads,
            self._settings.prefetch_batches,
            meter,
            teardown_s=self._settings.teardown_timeout_s,
            max_pixels=self._settings.max_image_pixels,
        ) as chunks:

            def fill() -> Iterator[Chunk]:
                start = 0
                for chunk in chunks:
                    prepared.ids.extend(chunk.ids)
                    for model in models:
                        prepared.inputs[model.model_id].extend(chunk.inputs[model.model_id])
                    while len(prepared.ids) - start >= chunk_size:
                        end = start + chunk_size
                        yield Chunk(
                            prepared.ids[start:end],
                            {model.model_id: prepared.inputs[model.model_id][start:end] for model in group},
                        )
                        start = end
                if start < len(prepared.ids):
                    yield Chunk(
                        prepared.ids[start:],
                        {model.model_id: prepared.inputs[model.model_id][start:] for model in group},
                    )

            yield fill()

    # ---- one model group over the shard ---------------------------------------------------------------
    def _run_group(
        self,
        group: Sequence[ModelSpec],
        adapters: dict[str, ModelAdapter],
        readable: list[tuple[str, bytes]],
        status: dict[str, tuple[str, str | None]],
        outputs: dict[str, dict[str, np.ndarray]],
        labels: dict[str, tuple[str, ...]],
        prepared: Chunk | None = None,
        meter: Meter | None = None,
        models: dict[str, dict[str, Any]] | None = None,
        *,
        populate_shared: bool = False,
    ) -> None:
        if not readable:
            return
        slots_of: dict[str, list[SlotSpec]] = {}
        for slot in self._settings.slots:
            slots_of.setdefault(slot.model.model_id, []).append(slot)
        chunk_size = max(m.batch_size for m in group)
        gates: dict[
            str, float
        ] = {}  # model id -> the nsfw_level an image needs before the detector runs on it
        for spec in group:
            for slot in slots_of.get(spec.model_id, ()):
                if slot.detector is not None:
                    _check_detector_classes(slot, adapters[spec.model_id])
                    if slot.detector.min_nsfw_level is not None:
                        gates[spec.model_id] = slot.detector.min_nsfw_level
        with (
            Prefetcher(
                readable,
                group,
                chunk_size,
                self._settings.decode_threads,
                self._settings.prefetch_batches,
                meter,
                teardown_s=self._settings.teardown_timeout_s,
                max_pixels=self._settings.max_image_pixels,
            )
            if prepared is None
            else self._populate_shared(readable, group, prepared, chunk_size, meter)
            if populate_shared
            else nullcontext(cached_chunks(prepared, group, chunk_size))
        ) as chunks:
            # T-S2OVERLAP (decision 717): `gpu_pass.cpu_head_workers` 0 keeps every model on this thread, in order
            heads = (
                {s.model_id for s in group if is_cpu_head(s)} if self._settings.cpu_head_workers else set()
            )
            workers = min(self._settings.cpu_head_workers, len(heads)) or 1
            with CpuHeads(workers, self._settings.teardown_timeout_s, self.unsettled_heads) as cpu:
                for chunk in chunks:
                    for spec in group:
                        arrays = chunk.inputs[spec.model_id]
                        ok = [i for i, a in enumerate(arrays) if a is not None]
                        for i, a in enumerate(arrays):
                            if a is None:
                                status[chunk.ids[i]] = (tables.STATUS_UNREADABLE, "thumbnail_not_decodable")
                        if not ok:
                            continue
                        cut = gates.get(spec.model_id)
                        if cut is not None:
                            # the gate reads rows of earlier slots (the classifier ran before the detector, slot
                            # order): every pending head is applied first, so it sees what the serial order saw
                            cpu.settle()
                            ok = [i for i in ok if _gate_passes(outputs["nsfw_level"].get(chunk.ids[i]), cut)]
                            if not ok:
                                continue
                        adapter = adapters[spec.model_id]
                        stats = None if models is None else models[spec.model_id]
                        images: list[np.ndarray] = [arrays[i] for i in ok]  # type: ignore[misc]
                        ids = [chunk.ids[i] for i in ok]
                        slots = slots_of.get(spec.model_id, [])
                        if spec.model_id in heads:
                            cpu.submit(
                                spec.model_id,
                                _head_task(spec, adapter, images),
                                _head_apply(spec, adapter, ids, slots, outputs, labels, stats),
                            )
                            continue
                        rows = self._run_batches(spec, adapter, images, stats)
                        _apply_rows(spec, adapter, ids, slots, rows, outputs, labels)
                cpu.settle()  # the group ends with every head's rows applied

    @staticmethod
    def _run_batches(
        spec: ModelSpec, adapter: ModelAdapter, arrays: list[np.ndarray], stats: dict[str, Any] | None = None
    ) -> np.ndarray:
        """`stats` (T-030, evidence only) gets `forward_s`, `batches` and `items`. Every adapter returns host memory
        (`.cpu().numpy()` or onnxruntime's numpy outputs), so the clock pair covers the device work without a sync."""
        parts = []
        for i in range(0, len(arrays), spec.batch_size):
            batch = arrays[i : i + spec.batch_size]
            start = time.perf_counter()
            parts.append(np.asarray(adapter.run(batch), dtype=np.float32))
            if stats is not None:
                stats["forward_s"] += time.perf_counter() - start
                stats["batches"] += 1
                stats["items"] += len(batch)
        return np.concatenate(parts, axis=0)

    def _model_entry(self, spec: ModelSpec, load_s: float) -> dict[str, Any]:
        return {
            "slots": [s.slot for s in self._settings.slots if s.model.model_id == spec.model_id],
            "load_s": load_s,
            "forward_s": 0.0,
            "batches": 0,
            "items": 0,
            "peak_vram_mb": None,
        }

    # ---- tables -----------------------------------------------------------------------------------------
    def _build_tables(
        self,
        order: list[str],
        status: dict[str, tuple[str, str | None]],
        outputs: dict[str, dict[str, np.ndarray]],
        labels: dict[str, tuple[str, ...]],
    ) -> dict[str, Any]:
        files: dict[str, Any] = {}
        ok_ids = {c for c in order if status[c][0] == tables.STATUS_OK}  # before any slot marks a bad output
        score_rows: list[tables.ScoreRow] = []
        for slot in self._settings.slots:
            spec = slot.model
            got = outputs[slot.slot]
            ids = [c for c in order if c in got and c in ok_ids]
            if slot.slot in ("main_embedding", "copy_descriptor"):
                assert spec.output_dim is not None
                raw = np.stack([got[c] for c in ids]) if ids else np.zeros((0, spec.output_dim), np.float32)
                normal, good = tables.l2_normalise(raw)
                for c, ok in zip(ids, good, strict=True):
                    if not ok and status[c][0] == tables.STATUS_OK:
                        status[c] = (tables.STATUS_BAD_OUTPUT, f"{slot.slot}: non-finite or zero vector")
                keep = [c for c, ok in zip(ids, good, strict=True) if ok]
                name = tables.EMBEDDING_FILE if slot.slot == "main_embedding" else tables.DESCRIPTOR_FILE
                files[name] = tables.vector_table(
                    keep, normal[good], spec.output_dim, spec.model_ref, self._hash
                )
            else:
                for c in ids:
                    made = _score_rows(slot, got[c], labels.get(slot.slot), c)
                    if made is None:
                        if status[c][0] == tables.STATUS_OK:
                            status[c] = (tables.STATUS_BAD_OUTPUT, f"{slot.slot}: non-finite output")
                    else:
                        score_rows.extend(made)
        files[tables.SCORES_FILE] = tables.scores_table(score_rows, self._hash)
        files[tables.INDEX_FILE] = tables.index_table([(c, *status[c]) for c in order])
        return files

    def _meta(
        self,
        order: list[str],
        status: dict[str, tuple[str, str | None]],
        peak: float | None,
    ) -> bytes:
        return shard_meta(
            self._spec, self._device_label, len(order), Counter(s for s, _ in status.values()), peak
        )


def shard_meta(
    spec: PassSpec, device: str | None, images: int, statuses: Counter[str], peak: float | None
) -> bytes:
    """The meta file of one shard of a pass. `device` is None for a shard the parent committed with no model work."""
    doc = {
        "code_version": spec.code_version if spec.code_version is not None else CODE_VERSION,
        "device": device,
        "images": images,
        "statuses": dict(statuses),
        "peak_vram_mb": peak,
        "slots": {
            s.slot: {
                "model": s.model.model_id,
                "model_ref": s.model.model_ref,
                "precision": s.model.precision,
            }
            for s in spec.settings.slots
        },
    }
    return meta_bytes(doc)


def commit_empty(store: Storage, spec: PassSpec, job: ShardJob) -> str:
    """Commit a shard of a selecting pass whose job names no content: empty scores and index tables and the meta,
    written by the parent, so no worker starts and no model loads for it. Returns the attempt id."""
    if job.content_ids != ():
        raise GpuPassError(
            f"shard {job.shard_id}: only a job with an empty content list is committed without a model"
        )
    with store.shard_writer(
        spec.stage, job.shard_id, spec.stage_hash, job.input_digest, spec.parts
    ) as writer:
        writer.write_parquet(tables.SCORES_FILE, tables.scores_table([], spec.stage_hash))
        writer.write_parquet(tables.INDEX_FILE, tables.index_table([]))
        writer.write_bytes(tables.META_FILE, shard_meta(spec, None, 0, Counter(), None))
    return str(writer.result.attempt_id)


def _apply_rows(
    spec: ModelSpec,
    adapter: ModelAdapter,
    ids: list[str],
    slots: Sequence[SlotSpec],
    rows: np.ndarray,
    outputs: dict[str, dict[str, np.ndarray]],
    labels: dict[str, tuple[str, ...]],
) -> None:
    """Check one model's rows for a batch of images and file them under each of its slots (main thread only)."""
    for slot in slots:
        _check_output(slot, spec, adapter, rows, len(ids))
        if adapter.labels is not None:
            labels[slot.slot] = tuple(adapter.labels)
        for k, cid in enumerate(ids):
            outputs[slot.slot][cid] = rows[k]


def _head_task(spec: ModelSpec, adapter: ModelAdapter, images: list[np.ndarray]) -> Callable[[], HeadRows]:
    """The executor side of a CPU head: its batches over its own images, counters in a dict of its own."""

    def work() -> HeadRows:
        stats: dict[str, Any] = {"forward_s": 0.0, "batches": 0, "items": 0}
        return HeadRows(ShardProcessor._run_batches(spec, adapter, images, stats), stats)

    return work


def _head_apply(
    spec: ModelSpec,
    adapter: ModelAdapter,
    ids: list[str],
    slots: Sequence[SlotSpec],
    outputs: dict[str, dict[str, np.ndarray]],
    labels: dict[str, tuple[str, ...]],
    stats: dict[str, Any] | None,
) -> Callable[[HeadRows], None]:
    """The main-thread side of a CPU head: the same checks and filing as the serial path, then the counters."""

    def apply(got: HeadRows) -> None:
        _apply_rows(spec, adapter, ids, slots, got.rows, outputs, labels)
        if stats is not None:
            for key, value in got.stats.items():
                stats[key] += value

    return apply


def _check_output(slot: SlotSpec, spec: ModelSpec, adapter: ModelAdapter, rows: np.ndarray, n: int) -> None:
    where = f"slot {slot.slot} (models.{spec.model_id})"
    if rows.shape[0] != n:
        raise ModelContractError(f"{where}: the model returned {rows.shape[0]} rows for {n} images")
    if spec.adapter in EMBEDDING_ADAPTERS:
        if rows.ndim != 2 or rows.shape[1] != spec.output_dim:
            raise ModelContractError(
                f"{where}: vector shape {rows.shape[1:]} differs from output_dim {spec.output_dim}"
            )
    elif spec.adapter == "pyiqa_metric":
        if rows.ndim != 1:
            raise ModelContractError(f"{where}: expected one number per image, got shape {rows.shape}")
    else:
        labels = adapter.labels
        if labels is None or rows.ndim != 2 or rows.shape[1] != len(labels):
            raise ModelContractError(f"{where}: class probabilities do not match the model's labels")
        if slot.slot == "watermark_p" and slot.positive_label not in labels:
            raise ModelContractError(
                f"{where}: gpu_pass.heads.watermark_p.positive_label {slot.positive_label!r} is not one of {list(labels)}"
            )


def nsfw_level_value(probs: np.ndarray) -> float:
    """The probability-weighted level of the NSFW classifier: the label's position in the model's own order times its
    probability, summed. One formula for the score row and for the gate of the detector."""
    return float(sum(i * float(p) for i, p in enumerate(probs)))


def _check_detector_classes(slot: SlotSpec, adapter: ModelAdapter) -> None:
    """The profile maps every class of the artifact and names no other: the artifact's own list is the truth."""
    assert slot.detector is not None
    labels = adapter.labels
    if labels is None:
        raise ModelContractError(f"slot {slot.slot}: the detector reported no class names")
    mapped = set(slot.detector.level_of())
    missing, unknown = sorted(set(labels) - mapped), sorted(mapped - set(labels))
    if missing or unknown:
        raise ModelContractError(
            f"gpu_pass.heads.{slot.slot}.class_levels must name exactly the classes of models.{slot.model.model_id}: "
            f"not mapped {missing[:5]}, not in the file {unknown[:5]}"
        )


def _gate_passes(nsfw_row: np.ndarray | None, cut: float) -> bool:
    """Whether the detector runs on an image under `run_on.mode: nsfw_level_at_least`. An image with no usable
    classifier score runs it: doubt never skips a check (R-001)."""
    if nsfw_row is None or not np.isfinite(nsfw_row).all():
        return True
    return nsfw_level_value(nsfw_row) >= cut


def _score_rows(
    slot: SlotSpec, row: np.ndarray, labels: tuple[str, ...] | None, content_id: str
) -> list[tables.ScoreRow] | None:
    """The score rows of one image and slot: two for the detector (one per level that has a class), one otherwise."""
    if slot.detector is None:
        single = _score_row(slot, row, labels, content_id)
        return None if single is None else [single]
    if not np.isfinite(row).all():
        return None
    assert labels is not None
    level_of = slot.detector.level_of()
    best = {name: float(v) for name, v in zip(labels, row, strict=True)}
    ref = slot.model.model_ref
    rows: list[tables.ScoreRow] = []
    for level, signal in DETECTOR_SIGNALS.items():
        values = [v for name, v in best.items() if level_of[name] == level]
        if values:  # the whole class vector rides with the explicit row, for the fit (T-022) and for audits
            extra = {"classes": best} if level == "explicit" else None
            rows.append(tables.ScoreRow(content_id, signal, ref, max(values), extra))
    return rows


def _score_row(
    slot: SlotSpec, row: np.ndarray, labels: tuple[str, ...] | None, content_id: str
) -> tables.ScoreRow | None:
    if not np.isfinite(row).all():
        return None
    ref = slot.model.model_ref
    if slot.slot == "iqa":
        return tables.ScoreRow(content_id, "iqa", ref, float(row), {"metric": slot.model.metric})
    assert labels is not None
    if (
        slot.slot == "text_area_ratio"
    ):  # one fraction per image, the adapter's single column (already in [0, 1])
        return tables.ScoreRow(content_id, "text_area_ratio", ref, float(row[0]), None)
    probs = [float(p) for p in row]
    if slot.slot == "watermark_p":
        return tables.ScoreRow(
            content_id, "watermark_p", ref, probs[labels.index(slot.positive_label or "")], None
        )
    # nsfw_level: the probability-weighted level, the level being the label's position in the model's own order
    return tables.ScoreRow(
        content_id, "nsfw_level", ref, nsfw_level_value(row), {"labels": list(labels), "p": probs}
    )
