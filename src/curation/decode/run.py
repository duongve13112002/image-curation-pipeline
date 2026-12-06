"""The decode pass over every configured source: stream the listing, cut shards, run shards concurrently through one
decode pool, resume at the first unfinished shard. Stops every thread and worker process on every path."""

from __future__ import annotations

import hashlib
import json
import queue
import threading
from collections import Counter
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from curation import cancel
from curation.profile.paths import resolve_location
from curation.storage import ReadOnlyView, StageAdoption, Storage, StorageError, adopt_preflight
from curation.storage.adopt import AdoptRefused
from curation.storage.completion import StopClock
from curation.storage.errors import StorageConfigError, StorageKeyError
from curation.storage.pool import converted_failure, detached_failure, reserved_failure, same_record
from curation.teardown import (
    Body,
    Teardown,
    add_note,
    attach,
    detached_describe,
    observe_preflight,
    safe_point,
    wait_ended,
)
from curation.timing import record_pass

from . import thumbs
from .adopt import adoption_of, hash_parts
from .index import SWEEP_FAILED, IndexEntry, sweep_index, write_index
from .listing import (
    IMAGE_ENTRY,
    INFO_REFERENCE_ENTRY,
    REFERENCE_ENTRY,
    NestedSkips,
    ShardPlan,
    list_source,
    plan_shards,
    view_key,
)
from .opencv_guard import load_opencv, opencv_pixel_limit
from .pool import DecodeBackend, DecodePool, PoolError
from .settings import (
    DecodeConfigError,
    DecodeSettings,
    SourceSpec,
    check_info_roots,
    check_source_roots,
    ensure_decoders_available,
)
from .shard import STAGE, ShardReport, ShardRunner

CODE_VERSION = (
    "decode.v3"  # bump when a feature definition, row rule or tar layout changes: it enters the stage hash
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
    # counts of a listed stage (`current`, `kept_stale`, `no_parts`, `redo`; `ran_new` is added at the end of the
    # pass); empty when `decode` is not listed in `runtime.adopt_stale_config`
    adopted: dict[str, int] = field(default_factory=dict)
    # source id -> files below a subfolder of a reference folder: listed nowhere (decisions 273, 274), warned
    nested_references: dict[str, int] = field(default_factory=dict)
    nested_examples: dict[str, tuple[str, ...]] = field(default_factory=dict)  # the first few of those paths
    # the same two maps for the reference index of each folder-mode source (`indexes` stays the image index only)
    reference_indexes: dict[str, bool] = field(default_factory=dict)
    reference_index_notes: dict[str, str] = field(default_factory=dict)
    # the same two maps for the info-tree reference index (T-REFINFO B2), and per source the info-tree keys that are
    # neither a concept text file nor a file directly in a reference folder: listed nowhere, counted and warned
    info_indexes: dict[str, bool] = field(default_factory=dict)
    info_index_notes: dict[str, str] = field(default_factory=dict)
    info_other: dict[str, int] = field(default_factory=dict)
    info_other_examples: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # T-030 timing of the shards this pass committed: one file written at the end of the pass, or why it was not
    timing_key: str = ""
    timing_note: str = ""
    # errors of this pass that are not the one it raised (`curation.teardown`): a teardown step that failed under
    # another error, the pass's own error when a later interrupt outranked it
    secondary: list[str] = field(default_factory=list)

    @property
    def index_problems(self) -> dict[str, str]:
        """The index sweeps that failed, by `<source>` (image index) or `<source>/reference`; routine sweep outcomes
        (`deleted=0 ...`) are not problems and stay out."""
        out = {sid: n for sid, n in self.index_notes.items() if n.startswith(SWEEP_FAILED)}
        out.update(
            {
                f"{sid}/{REFERENCE_ENTRY}": n
                for sid, n in self.reference_index_notes.items()
                if n.startswith(SWEEP_FAILED)
            }
        )
        out.update(
            {
                f"{sid}/{INFO_REFERENCE_ENTRY}": n
                for sid, n in self.info_index_notes.items()
                if n.startswith(SWEEP_FAILED)
            }
        )
        return out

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


def _root_identity(store: Storage, spec: SourceSpec, place: str) -> str:
    location = spec.info_root if place == INFO_REFERENCE_ENTRY else spec.root
    assert location is not None
    return (
        str(resolve_location(store.project_root, location)) if store.settings.backend == "posix" else location
    )


def _preflight(
    store: Storage, settings: DecodeSettings
) -> tuple[PassReport, dict[str, ReadOnlyView], StageAdoption | None, dict[str, tuple[str, ...]]]:
    ensure_decoders_available(settings)
    stage_hash = stage_hash_of(settings)
    report = PassReport(stage_hash)
    # T-ROOTOVERLAP (decision 284): no two sources may share files; the same function as the profile rule
    check_source_roots(store.project_root, [(s.id, s.root) for s in settings.sources])
    # T-REFINFO B2: no info tree may overlap any source root, another info tree or the data root (links resolved now),
    # checked before any view is built
    check_info_roots(
        store.project_root,
        store.settings.data_root,
        [(s.id, s.root, s.info_root) for s in settings.sources],
    )
    # `input_view` resolves a relative root against the project root and refuses a root that is not a directory
    views = {
        spec.id: store.input_view(spec.root, what=f"input.sources[{spec.id}].root")
        for spec in settings.sources
    }
    for spec in settings.sources:  # the info tree is read through its own read-only view
        if spec.info_root is not None and spec.mode == "folder":
            views[view_key(spec.id, INFO_REFERENCE_ENTRY)] = store.input_view(
                spec.info_root, what=f"input.sources[{spec.id}].info_root"
            )
    # T-ADOPTSTALE: a listed stage refuses, before any pool or write, when a committed shard of the same listing was made
    # under another identity (a format key, library or code version); the listing is read twice, bounded memory
    adoption = adoption_of(settings, meta_document(settings))
    places = places_of(settings)
    if adoption is not None and store.settings.resume:
        items: list[tuple[str, str]] = []
        for spec in settings.sources:
            for place in places[spec.id]:
                entries = list_source(views[view_key(spec.id, place)], spec, settings, place)
                items += [
                    (p.shard_id, p.digest)
                    for p in plan_shards(
                        spec.id, entries, settings.shard_size, place, _root_identity(store, spec, place)
                    )
                ]
        summary = adopt_preflight(store, STAGE, items, stage_hash, adoption)
        report.adopted = {**summary.as_dict()}
    return report, views, adoption, places


def run_decode_pass(
    store: Storage, settings: DecodeSettings, *, pool: DecodeBackend | None = None
) -> PassReport:
    """Run S0 + S1 over every source. `pool` is for tests (a labelled double); by default a `DecodePool` of
    `runtime.cpu_workers` processes is started and always stopped."""
    try:
        return _run_pass(store, settings, pool=pool)
    except BaseException as exc:
        failure = BaseException.with_traceback(exc, None)  # the descriptor, never a received override (C4)
    finally:
        del store, settings, pool
    try:
        raise failure
    finally:
        del failure


_PRESERVED = (PoolError, DecodeConfigError, StorageConfigError, StorageKeyError, AdoptRefused)


def _decode_failure(exc: BaseException) -> BaseException:
    # total (decision 523): `observe_preflight` calls it unguarded, and a raise would leave the preflight unsealed
    return converted_failure(exc, _PRESERVED)


def _run_pass(store: Storage, settings: DecodeSettings, *, pool: DecodeBackend | None) -> PassReport:
    def preflight() -> tuple[
        PassReport, dict[str, ReadOnlyView], StageAdoption | None, dict[str, tuple[str, ...]]
    ]:
        with store.lease():
            return _preflight(store, settings)

    report, views, adoption, places = observe_preflight(
        STAGE, "decode preflight reads", settings.teardown_timeout_s, preflight, project_error=_decode_failure
    )
    stage_hash = report.stage_hash
    stop_clock = StopClock(settings.teardown_timeout_s)
    own_pool = pool is None
    active: DecodeBackend | None = pool
    try:  # a failure while the pool or the runner is built must still stop the workers already started
        if active is None:
            active = DecodePool(settings, scratch=store.scratch.root)
        meta_doc = observe_preflight(
            STAGE,
            "decode metadata",
            settings.teardown_timeout_s,
            partial(meta_document, settings),
            project_error=_decode_failure,
        )
        meta = canonical(meta_doc)
        runner = ShardRunner(
            store,
            settings,
            active,
            views,
            stage_hash,
            meta,
            window=store.settings.read.parallel_reads + settings.cpu_workers,
            stop_clock=stop_clock,
            adoption=adoption,
            hash_parts=hash_parts(settings, meta_doc),
        )
    except BaseException:
        if own_pool and active is not None:
            active.close()
        raise
    consumers_n = store.settings.read.prefetch_shards
    plans: queue.Queue[ShardPlan | None] = queue.Queue(maxsize=max(1, consumers_n))
    stop = threading.Event()
    errors: list[BaseException] = []
    primary: BaseException | None = None
    lock = threading.Lock()

    resolved = threading.Event()  # set under `lock` once teardown took the errors: a late projection drops

    def fail(exc: BaseException) -> None:
        # The slot is reserved before the stop, so an error the stop induces in another thread lists after its cause.
        # The reservation runs no code of the received classes and is the only authority for the slot's rank,
        # terminal identity, exit code and type (`reserved_failure`, T-CIFIX6 RV1, RV3, RV4). The projection renders
        # the exception (`str` runs received `__str__`), which may block, so it
        # runs after the stop, inside the bounded teardown, and only enriches the text: it replaces the reservation
        # when it is the same record kind, else it, or whatever it raised, is a note on this slot, never a new slot.
        try:
            with lock:
                slot = len(errors)
                reserved = reserved_failure(exc, _PRESERVED)
                errors.append(reserved)
        finally:
            stop_clock.stop()
            stop.set()
        try:
            # the rendering conversion itself: this handler guards it and notes its failure (T-CIFIX6)
            projected: BaseException | None = detached_failure(exc, _PRESERVED)
            note = ""
        except BaseException as failed:  # noqa: BLE001 - a rendering failure is a diagnostic of this slot
            projected, note = None, f"projection failed: {detached_describe(failed)}"
        if projected is not None and not same_record(projected, reserved):
            note = f"projection disagreed: {detached_describe(projected)}"
            projected = None
        with lock:
            if resolved.is_set():
                return
            if projected is not None:
                # the reservation's chain evidence stays; a note the projection already carries (an exit's payload note
                # is built by both) is not added again
                carried = set(getattr(projected, "__notes__", ()))
                for text in getattr(reserved, "__notes__", ()):
                    if text not in carried:
                        add_note(projected, text)
                errors[slot] = projected
            else:
                add_note(reserved, note)

    def produce(source_id: str, spec_index: int, place: str) -> None:
        try:
            spec = settings.sources[spec_index]
            nested = NestedSkips()
            entries = list_source(views[view_key(spec.id, place)], spec, settings, place, nested)
            for plan in plan_shards(
                source_id, entries, settings.shard_size, place, _root_identity(store, spec, place)
            ):
                while not stop.is_set():
                    try:
                        plans.put(plan, timeout=QUEUE_POLL_S)
                        break
                    except queue.Full:
                        continue
                if stop.is_set():
                    return
            if place == IMAGE_ENTRY and nested.count:  # both listings meet them: counted once
                with lock:
                    report.nested_references[source_id] = nested.count
                    report.nested_examples[source_id] = tuple(nested.examples)
            if place == INFO_REFERENCE_ENTRY and nested.count:  # the info tree's other keys
                with lock:
                    report.info_other[source_id] = nested.count
                    report.info_other_examples[source_id] = tuple(nested.examples)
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
                if not stop.is_set():
                    report.shards.append(shard_report)

    # every thread body has its completion record (`teardown.Body`) before the first start
    def leased_produce(source_id: str, spec_index: int, place: str) -> None:
        try:
            with store.lease():
                produce(source_id, spec_index, place)
        except BaseException as exc:
            fail(exc)

    producers = [
        Body(f"decode-list-{n}-{place}", partial(leased_produce, spec.id, n, place))
        for n, spec in enumerate(settings.sources)
        for place in places[spec.id]
    ]

    def leased_consume() -> None:
        try:
            with store.lease():
                consume()
        except BaseException as exc:
            fail(exc)

    consumers = [Body(f"decode-shard-{n}", leased_consume) for n in range(consumers_n)]
    try:
        for body in (*consumers, *producers):
            body.start_disposable()
        poll_s = min(QUEUE_POLL_S, settings.teardown_timeout_s)
        _pace(producers, stop, poll_s)
        for _ in consumers:  # one end marker per consumer, after every plan
            while not stop.is_set():
                safe_point(SAFE_POINT)
                try:
                    plans.put_nowait(None)
                    break
                except queue.Full:  # a consumer frees a slot; a stop wakes this wait at once
                    with cancel.publications:
                        if not cancel.requested():
                            cancel.wait_due(cancel.publications, None, heartbeat=poll_s)
        _pace(consumers, stop, poll_s)
        if not errors and not stop.is_set():  # every shard of every source has committed
            _write_indexes(store, places, stage_hash, report)
    except BaseException as exc:
        primary = exc
        raise
    finally:
        stop.set()
        deadline = stop_clock.stop()

        def close_pool() -> None:
            # first: pending decodes fail, so a thread waiting on one wakes up and exits. One close: it confirms by
            # records (the manager's body ended, every started worker has an exit code) or raises naming what is
            # unresolved (`decode pool unresolved`), which fails the pass
            if own_pool and active is not None:
                active.close()

        def wait_threads() -> None:
            # every producer and consumer, to its recorded end: they publish shards on the caller's store. No join
            # and no deadline: a thread cannot be killed, and the store is closed only after this pass returned
            if not wait_ended((*producers, *consumers), poll_s=QUEUE_POLL_S, deadline=deadline):
                store.authority.abandon()
                raise PoolError("unsettled decode producers or shard writers at teardown cutoff")

        def write_timing() -> None:
            # T-030: the pass's only timing write, optional and last, only once no thread can publish a shard (every
            # record settled); `record_pass` turns every `Exception` into the note
            if not all(body.settled for body in (*producers, *consumers)):
                report.timing_note = "timing not recorded: a decode thread was not seen to end"
                return
            report.timing_key, report.timing_note = record_pass(
                store, STAGE, ((s.shard_id, s.attempt_id, s.timing) for s in report.shards)
            )

        # One teardown sequence (`curation.teardown`): required steps in order, the optional write last
        seq = Teardown(primary, report.secondary)
        try:
            seq.run(
                [
                    ("close the decode pool", close_pool),
                    ("wait for the decode threads", wait_threads),
                    ("pass timing", write_timing),
                ]
            )
            with lock:
                resolved.set()
                collected = list(errors)
            failure = seq.resolve(collected)  # an error of a producer or consumer keeps its place (D3)
        except BaseException as raw:
            attach(raw, report)  # an interrupt between two steps: the later steps still ran
            raise
        if failure is not None:
            attach(failure, report)
            if failure is not primary:
                raise failure
    report.shards.sort(key=lambda s: (s.source_id, s.place, s.position))
    if adoption is not None:
        report.adopted["ran_new"] = sum(1 for s in report.shards if not s.skipped)
    return report


def places_of(settings: DecodeSettings) -> dict[str, tuple[str, ...]]:
    """The listings of each source: the image listing always; the reference listing for a folder-mode source while
    `input.folder_mode.reference_folder.enabled` (its index is written even when empty, so S3 can tell "no reference"
    from "decode pass not run"); the info-tree listing for a folder-mode source with an `info_root` (T-REFINFO B2;
    written even when empty or when the reference folder is disabled, so its other files are always counted)."""
    out: dict[str, tuple[str, ...]] = {}
    for spec in settings.sources:
        places = [IMAGE_ENTRY]
        if spec.mode == "folder" and settings.reference.enabled:
            places.append(REFERENCE_ENTRY)
        if spec.mode == "folder" and spec.info_root is not None:
            places.append(INFO_REFERENCE_ENTRY)
        out[spec.id] = tuple(places)
    return out


def _write_indexes(
    store: Storage, places: dict[str, tuple[str, ...]], stage_hash: str, report: PassReport
) -> None:
    """One pass index per source and listing (see `index.py`), written once all shards of the pass have committed.
    After each write attempt, whatever its outcome, the index shard's own leftovers are swept. The image index reports
    into `indexes` and `index_notes`, the reference index into `reference_indexes` and `reference_index_notes`."""
    by_place: dict[tuple[str, str], list[IndexEntry]] = {
        (sid, place): [] for sid, kinds in places.items() for place in kinds
    }
    for r in report.shards:
        if r.attempt_id is None:
            raise RuntimeError(f"shard {r.shard_id} finished without a committed attempt id")
        by_place[(r.source_id, r.place)].append(
            IndexEntry(r.source_id, r.position, r.shard_id, r.files, r.input_digest, r.attempt_id)
        )

    def sweep_shard(shard_id: str) -> str:
        with store.lease():
            try:
                swept = store.sweep_orphans(STAGE, shard_id)
            except (OSError, StorageError) as exc:
                return f"sweep failed: {exc!r}"
            return f"deleted={swept.deleted} kept_young={swept.kept_young} skipped={swept.skipped_reason}"

    def publish_index(key: tuple[str, str]) -> tuple[bool, str]:
        source_id, place = key
        with store.lease():
            try:
                written = write_index(store, stage_hash, source_id, by_place[key], place)
            finally:
                note = sweep_index(store, source_id, place)
        return written, note

    # Each sweep or source/listing index owns its write deadline. Only the coordinator updates the report, after
    # both maps settle, so a timed-out worker cannot mutate a report after the pass returns.
    fresh = [r for r in report.shards if not r.skipped]
    sweep_notes = store.map_writes(sweep_shard, [r.shard_id for r in fresh])
    keys = list(by_place)
    results = store.map_writes(publish_index, keys)
    for r, note in zip(fresh, sweep_notes, strict=True):
        r.sweep_note = note
    for (source_id, place), (was_written, note) in zip(keys, results, strict=True):
        written, notes = {
            IMAGE_ENTRY: (report.indexes, report.index_notes),
            REFERENCE_ENTRY: (report.reference_indexes, report.reference_index_notes),
            INFO_REFERENCE_ENTRY: (report.info_indexes, report.info_index_notes),
        }[place]
        written[source_id] = was_written
        notes[source_id] = note


SAFE_POINT = "S0/S1 decode"  # protocol-bound: the stage named by a cooperative stop


def _pace(bodies: list[Body], stop: threading.Event, poll_s: float = QUEUE_POLL_S) -> None:
    """The coordinator's pacing wait and its safe point: poll the completion records until every body is settled or
    `stop` is set (the caller's `finally` then waits for them all). A recorded stop raises `Cancelled` here; `stop`
    is then set, producers stop at their `plans.put` poll and consumers at their `plans.get` poll (a shard
    boundary). The wait only observes: nothing is decided from a join or from `is_alive()`."""
    while not stop.is_set():
        safe_point(SAFE_POINT)
        with cancel.publications:  # a stop and every body end notify it; `poll_s` is the heartbeat for `stop`
            if all(body.settled for body in bodies):
                return
            if not cancel.requested():
                cancel.wait_due(cancel.publications, None, heartbeat=poll_s)
