"""The decode pass over every configured source: stream the listing, cut shards, run shards concurrently through one
decode pool, resume at the first unfinished shard. Stops every thread and worker process on every path."""

from __future__ import annotations

import hashlib
import json
import os
import queue
import threading
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from curation.storage import Storage

from . import thumbs
from .index import IndexEntry, sweep_index, write_index
from .listing import ShardPlan, list_source, plan_shards
from .opencv_guard import load_opencv, opencv_pixel_limit
from .pool import DecodeBackend, DecodePool
from .settings import DecodeSettings, ensure_decoders_available
from .shard import ShardReport, ShardRunner

CODE_VERSION = (
    "decode.v1"  # bump when a feature definition, row rule or tar layout changes: it enters the stage hash
)
QUEUE_POLL_S = 0.2  # safety-bound: how often a waiting thread rechecks the stop flag


@dataclass(slots=True)
class PassReport:
    stage_hash: str
    shards: list[ShardReport] = field(default_factory=list)
    indexes: dict[str, bool] = field(
        default_factory=dict
    )  # source id -> True when the pass index was (re)written
    index_notes: dict[str, str] = field(
        default_factory=dict
    )  # source id -> outcome of the index shard's sweep

    @property
    def skipped(self) -> int:
        return sum(1 for s in self.shards if s.skipped)

    @property
    def statuses(self) -> Counter[str]:
        total: Counter[str] = Counter()
        for s in self.shards:
            total.update(s.statuses)
        return total


def library_versions(settings: DecodeSettings) -> dict[str, str]:
    """Versions that can change a result: they enter the stage hash and the shard's `decode_meta.json`."""
    import numpy
    import PIL
    import pillow_heif
    import pyarrow
    from PIL import features as pil_features

    out = {
        "pillow": PIL.__version__,
        "libjpeg": str(pil_features.version("jpg")),
        "zlib": str(pil_features.version("zlib")),
        "lcms2": str(pil_features.version("littlecms2")),
        "numpy": numpy.__version__,
        "pyarrow": pyarrow.__version__,
        "pillow_heif": pillow_heif.__version__,
        "libheif": pillow_heif.libheif_version(),
    }
    if "opencv" in settings.decode_fallbacks:
        # the parent never decodes: `enforce=False`, but if it is the importer the pixel guard is still set
        cv2 = load_opencv(opencv_pixel_limit(settings.max_image_pixels), enforce=False)
        out["opencv"] = cv2.__version__
    return out


def meta_document(settings: DecodeSettings) -> dict[str, Any]:
    return {
        "code_version": CODE_VERSION,
        "libraries": library_versions(settings),
        "thumbnail_encoder": {
            **thumbs.JPEG_PARAMS,
            "resample": settings.thumb_resample,
            "subsampling": settings.thumb_jpeg_subsampling,
        },
        "phash": {
            "bits": settings.phash_bits,
            "dct": "type-II, integer cosine table 2**16",
            "median": "AC block",
        },
    }


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def stage_hash_of(settings: DecodeSettings) -> str:
    """`hash(values of the keys the stage reads, library versions, code version)` of docs/execution.md#stage-hash."""
    body = canonical({"stage": "decode", "keys": settings.hash_view(), "meta": meta_document(settings)})
    return "sha256:" + hashlib.sha256(body).hexdigest()


def resolve_root(store: Storage, root: str) -> str:
    """A relative input root is relative to the project root, never to the working directory (contracts)."""
    if "://" in root or os.path.isabs(root):
        return root
    return str(store.project_root / root)


def run_decode_pass(
    store: Storage, settings: DecodeSettings, *, pool: DecodeBackend | None = None
) -> PassReport:
    """Run S0 + S1 over every source. `pool` is for tests (a labelled double); by default a `DecodePool` of
    `runtime.cpu_workers` processes is started and always stopped."""
    ensure_decoders_available(settings)
    stage_hash = stage_hash_of(settings)
    report = PassReport(stage_hash)
    views = {spec.id: store.input_view(resolve_root(store, spec.root)) for spec in settings.sources}
    own_pool = pool is None
    active: DecodeBackend | None = pool
    try:  # a failure while the pool or the runner is built must still stop the workers already started
        if active is None:
            active = DecodePool(settings)
        meta = canonical(meta_document(settings))
        runner = ShardRunner(
            store,
            settings,
            active,
            views,
            stage_hash,
            meta,
            window=store.settings.read.parallel_reads + settings.cpu_workers,
        )
    except BaseException:
        if own_pool and active is not None:
            active.close()
        raise
    consumers_n = store.settings.read.prefetch_shards
    plans: queue.Queue[ShardPlan | None] = queue.Queue(maxsize=max(1, consumers_n))
    stop = threading.Event()
    errors: list[BaseException] = []
    lock = threading.Lock()

    def fail(exc: BaseException) -> None:
        with lock:
            errors.append(exc)
        stop.set()

    def produce(source_id: str, spec_index: int) -> None:
        try:
            spec = settings.sources[spec_index]
            entries = list_source(views[spec.id], spec, settings)
            for plan in plan_shards(source_id, entries, settings.shard_size):
                while not stop.is_set():
                    try:
                        plans.put(plan, timeout=QUEUE_POLL_S)
                        break
                    except queue.Full:
                        continue
                if stop.is_set():
                    return
        except BaseException as exc:  # noqa: BLE001
            fail(exc)

    def consume() -> None:
        while not stop.is_set():
            try:
                plan = plans.get(timeout=QUEUE_POLL_S)
            except queue.Empty:
                continue
            if plan is None:
                return
            try:
                shard_report = runner.run(plan)
            except BaseException as exc:  # noqa: BLE001
                fail(exc)
                return
            with lock:
                report.shards.append(shard_report)

    producers = [
        threading.Thread(target=produce, args=(spec.id, n), name=f"decode-list-{n}", daemon=True)
        for n, spec in enumerate(settings.sources)
    ]
    consumers = [
        threading.Thread(target=consume, name=f"decode-shard-{n}", daemon=True) for n in range(consumers_n)
    ]
    try:
        for t in (*consumers, *producers):
            t.start()
        for t in producers:
            join_interruptible(t, stop)
        for _ in consumers:  # one end marker per consumer, after every plan
            while not stop.is_set():
                try:
                    plans.put(None, timeout=QUEUE_POLL_S)
                    break
                except queue.Full:
                    continue
        for t in consumers:
            join_interruptible(t, stop)
        if not errors and not stop.is_set():  # every shard of every source has committed
            _write_indexes(store, settings, stage_hash, report)
    finally:
        stop.set()
        if own_pool and active is not None:
            active.close()  # first: pending decodes fail, so a thread waiting on one wakes up and exits
        for t in (*producers, *consumers):
            t.join()
    if errors:
        raise errors[0]
    report.shards.sort(key=lambda s: (s.source_id, s.position))
    return report


def _write_indexes(store: Storage, settings: DecodeSettings, stage_hash: str, report: PassReport) -> None:
    """One pass index per source (see `index.py`), written once all shards of the pass have committed. After each
    write attempt, whatever its outcome, the index shard's own leftovers are swept."""
    by_source: dict[str, list[IndexEntry]] = {spec.id: [] for spec in settings.sources}
    for r in report.shards:
        if r.attempt_id is None:
            raise RuntimeError(f"shard {r.shard_id} finished without a committed attempt id")
        by_source[r.source_id].append(
            IndexEntry(r.source_id, r.position, r.shard_id, r.files, r.input_digest, r.attempt_id)
        )
    for source_id, entries in by_source.items():
        try:
            report.indexes[source_id] = write_index(store, stage_hash, source_id, entries)
        finally:
            report.index_notes[source_id] = sweep_index(store, source_id)


def join_interruptible(thread: threading.Thread, stop: threading.Event) -> None:
    """Join a thread but give up waiting when `stop` is set (the caller's `finally` joins them all)."""
    while thread.is_alive() and not stop.is_set():
        thread.join(timeout=QUEUE_POLL_S)
