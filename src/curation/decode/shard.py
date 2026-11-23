"""One shard of the decode pass: read, decode, tables, thumbnails, commit.

Decision 92: one writer per shard through the storage layer, the state file written last, nothing process-local that
decides a result. Reads run on the storage read pool and decodes on the decode pool, both ahead of the emitter by a
bounded window. The emitter walks the shard in listing order, so rows, thumbnails and tar offsets are the same on every
run. A `content_id` seen again inside the shard is decoded once (a shared future) and its later occurrences copy the
facts; across shards every shard decodes its own copy (identical rows, S4 owns exact duplicates).
"""

from __future__ import annotations

import threading
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Any

from curation.storage import ReadOnlyView, ShardState, StageAdoption, Storage, StorageError
from curation.storage.completion import Completion, StopClock
from curation.timing import Meter, timing_doc

from . import tables, thumbs
from .analyse import Analysis, unknown_facts
from .index import mark_open
from .listing import Entry, ShardPlan, view_key
from .pool import DecodeBackend
from .reading import READ_FAILED, ReadResult, read_and_hash
from .settings import DecodeSettings

STAGE = "decode"  # the stage name in `registry/state/<stage>/<shard>.json`; S0 and S1 are one pass
UNPROCESSED = "unprocessed"
# `files.problem` codes of an `unprocessed` row that another try may decide (protocol-bound: codes this stage writes).
# `over_byte_cap`, `key_refused` and `decoder_exception` are never a reason to redo: the same input gives them again.
REDO_PROBLEMS = (READ_FAILED, "worker_crash", "decode_timeout")
META_FILE = "decode_meta.json"
THUMB_PREFIX = "thumbs"


@dataclass(slots=True)
class ShardReport:
    shard_id: str
    source_id: str
    files: int
    skipped: bool = False
    statuses: Counter[str] = field(default_factory=Counter)
    attempt_id: str | None = None
    resume_reason: str = ""
    sweep_note: str = ""
    # T-030: the shard's timing, kept in memory; the pass writes it at its end (None: skipped)
    timing: dict[str, Any] | None = None
    thumbnails: int = 0
    position: int = 0  # order of the shard in its source's listing
    input_digest: str = ""
    adopted: bool = False  # skipped because a config-only stale shard was kept (T-ADOPTSTALE)
    place: str = "image"  # `listing.IMAGE_ENTRY` or `REFERENCE_ENTRY`: the pass index that lists the shard


class ShardRunner:
    def __init__(
        self,
        store: Storage,
        settings: DecodeSettings,
        pool: DecodeBackend,
        views: dict[str, ReadOnlyView],
        stage_hash: str,
        meta_json: bytes,
        *,
        window: int,
        stop_clock: StopClock | None = None,
        adoption: StageAdoption | None = None,
        hash_parts: dict[str, str] | None = None,
    ) -> None:
        self._store = store
        self._settings = settings
        self._adoption = adoption  # None unless `decode` is listed in `runtime.adopt_stale_config`
        self._hash_parts = (
            hash_parts  # always written (storage_state.v2), so a later adoption can classify the shard
        )
        self._pool = pool
        self._clock = stop_clock or StopClock(settings.teardown_timeout_s)
        self._views = views
        self._stage_hash = stage_hash
        self._meta = meta_json
        self._window = max(1, window)
        self._chunk = store.settings.read.range_read_mb * 1024 * 1024

    def _holds_undecided_rows(self, state: ShardState) -> bool:
        """True when the committed `files` table has an `unprocessed` row whose `problem` is one of `REDO_PROBLEMS`
        (a read, a worker or a deadline that may succeed on another try). A table that cannot be read counts as
        undecided too: the shard is redone rather than trusted."""
        try:
            key = next(f.key for f in state.files if f.key.rpartition("/")[2] == "files.parquet")
            with self._store.open_parquet(state, key) as pf:
                table = pf.read(columns=["status", "problem"])
        except (StopIteration, StorageError, OSError, ValueError):
            return True
        problems = {
            p
            for s, p in zip(table["status"].to_pylist(), table["problem"].to_pylist(), strict=True)
            if s == UNPROCESSED
        }
        return not problems.isdisjoint(REDO_PROBLEMS)

    def run(self, plan: ShardPlan) -> ShardReport:
        # No stage-side retry: the layer retries a read that Windows refuses while a state file is replaced
        # (`PosixBackend.read`, docs/note/N126), and a `stat` of such a file was never seen to fail.
        verdict = self._store.resume_check(
            STAGE, plan.shard_id, self._stage_hash, plan.digest, self._adoption
        )
        report = ShardReport(
            plan.shard_id,
            plan.source_id,
            len(plan.entries),
            resume_reason=verdict.reason,
            position=plan.position,
            input_digest=plan.digest,
            place=plan.place,
        )
        if verdict.done and verdict.state is not None:
            if self._settings.redo_undecided_shards and self._holds_undecided_rows(verdict.state):
                report.resume_reason = "redo_undecided"  # redone through the normal commit below
            else:
                report.skipped = True
                report.adopted = verdict.adopted
                report.attempt_id = verdict.state.attempt_id
                return report
        # This shard will be written: a committed pass index of the source stops being true now, so it becomes the "open"
        # marker before any change commits (index.py); a no-change rerun never gets here and leaves the index alone.
        mark_open(self._store, self._stage_hash, plan.source_id, plan.place)
        entries = plan.entries
        n = len(entries)
        view = self._views[view_key(plan.source_id, plan.place)]  # an info-tree shard reads the info tree
        shared: dict[str, Completion[Analysis]] = {}
        lock = threading.Lock()

        meter = Meter()  # T-030: evidence only, a timing file after the commit (never in decode_meta.json)
        started = meter.now()

        def read_task(entry: Entry) -> tuple[ReadResult, Completion[Analysis] | None]:
            with meter.span("read_s"):
                res = read_and_hash(view, entry, self._settings, self._chunk)
            if res.data is None or res.content_id is None:
                return res, None
            with lock:
                fut = shared.get(res.content_id)
                first = fut is None
                if fut is None:
                    fut = Completion(f"decode {res.content_id}", self._clock)
                    shared[res.content_id] = fut
            if first:
                try:
                    self._pool.submit(res.data).add_done_callback(fut.receive)
                except BaseException as exc:
                    fut.fail(exc)
            return replace(res, data=None), fut  # the buffer now lives only in the decode task

        reads: list[Completion[tuple[ReadResult, Completion[Analysis] | None]] | None] = [None] * n
        submitted = 0
        files_rows: list[tables.FilesRow] = []
        features_rows: list[tables.FeaturesRow] = []
        emitted: set[str] = set()
        try:
            with self._store.shard_writer(
                STAGE, plan.shard_id, self._stage_hash, plan.digest, self._hash_parts
            ) as writer:
                with thumbs.TarShardWriter(writer.open, THUMB_PREFIX, self._store.shard_target_bytes) as tar:
                    for i, entry in enumerate(entries):
                        while submitted < min(n, i + self._window):
                            reads[submitted] = self._store.read_ahead(
                                f"decode read {plan.shard_id}/{submitted}",
                                partial(read_task, entries[submitted]),
                                self._clock,
                            )
                            submitted += 1
                        pending = reads[i]
                        assert pending is not None
                        with meter.span("read_wait_s"):
                            res, fut = pending.value()
                        reads[i] = None
                        if fut is None:
                            analysis = None
                            facts = unknown_facts(UNPROCESSED, res.problem or "read_failed")
                        else:
                            with meter.span("decode_wait_s"):
                                analysis = fut.value()
                            facts = analysis.facts
                        files_rows.append(
                            tables.FilesRow(
                                plan.source_id,
                                entry.relative_path,
                                res.content_id,
                                res.size,
                                facts,
                                res.mime,
                                res.magic,
                            )
                        )
                        cid = res.content_id
                        if (
                            analysis is not None
                            and cid is not None
                            and analysis.features is not None
                            and analysis.thumbnail is not None
                            and cid not in emitted
                            and facts.width is not None
                            and facts.height is not None
                            and res.size is not None
                        ):
                            member = cid.split(":", 1)[1] + ".jpg"
                            with meter.span("write_s"):
                                tar_name, offset = tar.add(member, analysis.thumbnail)
                            features_rows.append(
                                tables.FeaturesRow(
                                    cid,
                                    analysis.features,
                                    res.size,
                                    facts.width,
                                    facts.height,
                                    self._settings.min_side_px,
                                    f"{plan.shard_id}/{tar_name}",
                                    offset,
                                )
                            )
                            emitted.add(cid)
                            slim: Completion[Analysis] = Completion("decoded duplicate", self._clock)
                            slim.publish(Analysis(analysis.facts, None, None, analysis.decode_calls))
                            with lock:  # later duplicates need the facts only; free the thumbnail bytes now
                                shared[cid] = slim
                with meter.span("write_s"):
                    writer.write_parquet("files.parquet", tables.files_table(files_rows))
                    writer.write_parquet("features.parquet", tables.features_table(features_rows))
                    writer.write_bytes(META_FILE, self._meta)
        except BaseException:
            for pending_read in reads:
                if pending_read is not None:
                    pending_read.discard()
            raise
        report.statuses.update(r.facts.status for r in files_rows)
        report.thumbnails = len(features_rows)
        report.attempt_id = writer.result.attempt_id
        # T-030: evidence only, kept in the report; `run_decode_pass` writes every shard's timing once, at its end
        # (the tar finish and the commit are inside `wall_s`, outside `write_s`). Decode runs in the decode pool (threads or processes): its time is not summed here, the
        # consumer's wait for it is `decode_wait_s`.
        phases = {p: meter.get(p) for p in ("read_s", "read_wait_s", "decode_wait_s", "write_s")}
        report.timing = timing_doc(meter.now() - started, n, {**phases, "decode_s": None})
        report.sweep_note = "skipped=coordinator housekeeping"
        return report


def read_thumbnail(store: Storage, thumb_shard: str, thumb_offset: int) -> tuple[str, bytes]:
    """Read one thumbnail back from the committed shard by the two `features` columns: the state file names the
    tar file, one ranged read gets the member header and the data (no scan of the archive)."""
    shard_id, _, tar_name = thumb_shard.partition("/")
    state = store.read_state(STAGE, shard_id)
    if state is None:
        raise LookupError(f"shard {shard_id} has no committed state")
    key = next((f.key for f in state.files if f.key.rpartition("/")[2] == tar_name), None)
    if key is None:
        raise LookupError(f"shard {shard_id} lists no file {tar_name!r}")
    with store.open_listed(state, key) as fh:

        def read_range(offset: int, length: int) -> bytes:
            fh.seek(offset)
            return fh.read(length)

        return thumbs.read_member(read_range, thumb_offset)
