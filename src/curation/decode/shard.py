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
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass, field, replace
from typing import TypeVar

from curation.storage import ReadOnlyView, ShardState, Storage, StorageError

from . import tables, thumbs
from .analyse import Analysis, unknown_facts
from .listing import Entry, ShardPlan
from .pool import DecodeBackend
from .reading import READ_FAILED, ReadResult, read_and_hash
from .retry import retry_permission_error
from .settings import DecodeSettings

STAGE = "decode"  # the stage name in `registry/state/<stage>/<shard>.json`; S0 and S1 are one pass
T = TypeVar("T")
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
    thumbnails: int = 0
    position: int = 0  # order of the shard in its source's listing
    input_digest: str = ""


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
    ) -> None:
        self._store = store
        self._settings = settings
        self._pool = pool
        self._views = views
        self._stage_hash = stage_hash
        self._meta = meta_json
        self._window = max(1, window)
        self._chunk = store.settings.read.range_read_mb * 1024 * 1024
        posix = store.settings.posix
        self._wait = posix.replace_retries_backoff_s if posix is not None else 0.0

    def _transient(self, fn: Callable[[], T]) -> T:
        """Retry a state-file read that Windows refuses (`PermissionError`) while another writer replaces the file,
        up to `runtime.retry_limit` times, waiting `storage.posix.replace_retries.backoff_s` between tries. The layer
        does not retry its reads (follow-up: docs/storage-backends.md, `PosixBackend.read`)."""
        return retry_permission_error(fn, retries=self._settings.retry_limit, wait_s=self._wait)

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
        verdict = self._transient(
            lambda: self._store.resume_check(STAGE, plan.shard_id, self._stage_hash, plan.digest)
        )
        report = ShardReport(
            plan.shard_id,
            plan.source_id,
            len(plan.entries),
            resume_reason=verdict.reason,
            position=plan.position,
            input_digest=plan.digest,
        )
        if verdict.done and verdict.state is not None:
            if self._settings.redo_undecided_shards and self._transient(
                lambda: self._holds_undecided_rows(verdict.state)  # type: ignore[arg-type]
            ):
                report.resume_reason = "redo_undecided"  # redone through the normal commit below
            else:
                report.skipped = True
                report.attempt_id = verdict.state.attempt_id
                return report
        entries = plan.entries
        n = len(entries)
        view = self._views[plan.source_id]
        shared: dict[str, Future[Analysis]] = {}
        lock = threading.Lock()

        def read_task(entry: Entry) -> tuple[ReadResult, Future[Analysis] | None]:
            res = read_and_hash(view, entry, self._settings, self._chunk)
            if res.data is None or res.content_id is None:
                return res, None
            with lock:  # first reader of a content_id in this shard submits the one decode
                fut = shared.get(res.content_id)
                if fut is None:
                    fut = self._pool.submit(res.data)
                    shared[res.content_id] = fut
            return replace(res, data=None), fut  # the buffer now lives only in the decode task

        reads: list[Future[tuple[ReadResult, Future[Analysis] | None]] | None] = [None] * n
        submitted = 0
        files_rows: list[tables.FilesRow] = []
        features_rows: list[tables.FeaturesRow] = []
        emitted: set[str] = set()
        try:
            with self._store.shard_writer(STAGE, plan.shard_id, self._stage_hash, plan.digest) as writer:
                with thumbs.TarShardWriter(writer.open, THUMB_PREFIX, self._store.shard_target_bytes) as tar:
                    for i, entry in enumerate(entries):
                        while submitted < min(n, i + self._window):
                            reads[submitted] = self._store.read_pool.submit(read_task, entries[submitted])
                            submitted += 1
                        pending = reads[i]
                        assert pending is not None
                        res, fut = pending.result()
                        reads[i] = None
                        if fut is None:
                            analysis = None
                            facts = unknown_facts(UNPROCESSED, res.problem or "read_failed")
                        else:
                            analysis = fut.result()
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
                            slim: Future[Analysis] = Future()
                            slim.set_result(Analysis(analysis.facts, None, None, analysis.decode_calls))
                            with lock:  # later duplicates need the facts only; free the thumbnail bytes now
                                shared[cid] = slim
                writer.write_parquet("files.parquet", tables.files_table(files_rows))
                writer.write_parquet("features.parquet", tables.features_table(features_rows))
                writer.write_bytes(META_FILE, self._meta)
        except BaseException:
            for pending_read in reads:
                if pending_read is not None:
                    pending_read.cancel()
            raise
        report.statuses.update(r.facts.status for r in files_rows)
        report.thumbnails = len(features_rows)
        report.attempt_id = writer.result.attempt_id
        try:  # housekeeping after the commit: a failure here is reported, never allowed to fail a committed shard
            sweep = self._transient(lambda: self._store.sweep_orphans(STAGE, plan.shard_id))
            report.sweep_note = (
                f"deleted={sweep.deleted} kept_young={sweep.kept_young} skipped={sweep.skipped_reason}"
            )
        except (OSError, StorageError) as exc:
            report.sweep_note = f"sweep failed: {exc!r}"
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
