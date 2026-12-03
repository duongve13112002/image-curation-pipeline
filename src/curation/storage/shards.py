"""Shard results: commit protocol, resume check, verification and the orphan sweep.

Commit protocol (contracts/README.md): data files first, each under `shards/.../<attempt_id>/`, then the stage
state file `registry/state/<stage>/<shard>.json` last, as one atomic write. A reader and the resume check trust
only the files the state file lists, with the size and sha256 recorded there.

Two writers of one shard (decision 92) never share a key, because each attempt has its own random directory; the
state file is a single-key atomic replace or PUT, so the final state is exactly one writer's complete list.
Which writer wins is not defined (the later write). Orphans of the loser or of a killed attempt are never read
and are removed by `sweep_orphans`; correctness never depends on the sweep. No lock, no lock file and no
in-process state decides any of this.
"""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from collections.abc import Iterator, Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any

from ..teardown import is_interrupt
from .adopt import ADOPT, ADOPTED_REASON, StageAdoption, classify
from .base import AtomicWriter, ObjectInfo, WriteResult, write_bytes
from .errors import CommitError, ObjectNotFound, ReadOnlyError, StateFileError, StorageError
from .keys import (
    ATTEMPT_ID,
    REGISTRY,
    SHARDS,
    check_case_collisions,
    join_key,
    validate_component,
    validate_key,
)
from .state import MAX_STATE_BYTES, FileEntry, ShardState, check_hash_parts, dumps, parse_state, state_key

if TYPE_CHECKING:
    from .layer import Storage


def shard_dir(stage: str, shard: str, spread: str) -> str:
    """Directory of a shard's attempts. `shard_id` puts the shard id first so object keys spread over prefixes
    (docs/storage-backends.md principle 7); `none` groups by stage."""
    validate_component(stage, what="stage name")
    validate_component(shard, what="shard id")
    if spread == "shard_id":
        return f"{SHARDS}/{shard}/{stage}"
    if spread == "none":
        return f"{SHARDS}/{stage}/{shard}"
    raise StorageError(f"unknown key_prefix_spread {spread!r}")


class ShardWriter:
    """Writes the files of one shard attempt and commits them.

    Use `with store.shard_writer(...) as w:` and call `w.write_bytes`, `w.write_parquet`, `w.write_arrow` or
    `w.open`; leaving the block normally commits, an exception discards this attempt's files (best effort).
    A kill discards nothing, and needs nothing discarded: the state file is not written.
    """

    def __init__(
        self,
        store: Storage,
        stage: str,
        shard: str,
        stage_hash: str,
        input_digest: str,
        hash_parts: Mapping[str, str] | None = None,
    ) -> None:
        self._store = store
        self.stage, self.shard = stage, shard
        self.stage_hash, self.input_digest = stage_hash, input_digest
        # validated at once: a malformed component fails before any file is written, not at the commit
        self.hash_parts = None if hash_parts is None else check_hash_parts(dict(hash_parts))
        self.attempt_id = uuid.uuid4().hex
        self._dir = f"{shard_dir(stage, shard, store.settings.write.key_prefix_spread)}/{self.attempt_id}"
        self._results: dict[str, WriteResult] = {}
        self._last_landed: float | None = None  # monotonic time of the newest landed file of this attempt
        self.state: ShardState | None = None
        self._custody: ExitStack | None = None
        self._submitted = False

    def _begin(self) -> None:
        if self._submitted or self.state is not None:
            raise CommitError("attempt already submitted its state")
        self._store.authority.check()
        if self._custody is None:
            with ExitStack() as stack:
                stack.enter_context(self._store.lease())
                stack.enter_context(
                    self._store.authority.claim("prepare", state_key(self.stage, self.shard), self.attempt_id)
                )
                self._custody = stack.pop_all()

    def _end(self) -> None:
        if self._custody is not None:
            self._custody.close()
            self._custody = None

    @property
    def result(self) -> ShardState:
        """The committed state; raises when `commit()` has not run."""
        if self.state is None:
            raise CommitError("the shard is not committed yet")
        return self.state

    def key_of(self, name: str) -> str:
        return join_key(self._dir, name)

    @contextmanager
    def open(self, name: str) -> Iterator[AtomicWriter]:
        """A sink for one data file; committed when the block ends normally."""
        key = self.key_of(name)
        if self._store.read_only:
            raise ReadOnlyError("write", key, self._store.backend.name)
        self._begin()
        writer = self._store.backend.open_writer(key)
        try:
            yield writer
            result = writer.commit()
        except Exception:
            writer.abort()
            raise
        self._results[key] = result
        self._note_landing()

    def _note_landing(self) -> None:
        """Record the gap since the previous landing of this attempt (and, after the state write, since the last
        file): the sweep needs `orphan_min_age_s` above the longest such gap, so the run record shows it."""
        now = time.monotonic()
        if self._last_landed is not None:
            self._store.counters.maximum("commit.max_gap_ms", round((now - self._last_landed) * 1000))
        self._last_landed = now

    def write_bytes(self, name: str, data: bytes) -> None:
        with self.open(name) as writer:
            writer.write(data)

    def write_parquet(self, name: str, table: Any, **options: Any) -> None:
        from .tables import write_parquet

        with self.open(name) as writer:
            write_parquet(writer, table, **options)

    def write_arrow(self, name: str, table: Any) -> None:
        from .tables import write_arrow

        with self.open(name) as writer:
            write_arrow(writer, table)

    def commit(self) -> ShardState:
        """Exclude a competing manifest or sweep throughout the landed checks and final publication."""
        try:
            self._store.require(self._store.commit_capability)
            self._begin()
            with self._store.authority.claim(
                "publish",
                state_key(self.stage, self.shard),
                self.attempt_id,
                confirmed=self._publication_settled,
            ):
                state = self._publish()
        finally:
            self._end()
        self.state = state
        return state

    def _publication_settled(self) -> bool:
        if not self._submitted:
            return True
        try:
            current = read_state(self._store, self.stage, self.shard)
        except (StorageError, OSError):
            return False
        return current is not None and current.attempt_id == self.attempt_id

    def _publish(self) -> ShardState:
        store = self._store
        results = dict(self._results)
        try:
            check_case_collisions(results)
        except StorageError as exc:
            raise CommitError(str(exc)) from None

        def landed(item: tuple[str, WriteResult]) -> str | None:
            key, result = item
            info = store.backend.stat(key)
            if info is None:
                return f"{key} is missing (swept or never written)"
            if info.size != result.size:
                return f"{key} has {info.size} bytes, {result.size} were written"
            return None

        problems = [p for p in store.write_pool.map(landed, sorted(results.items())) if p]
        if problems:
            raise CommitError("shard not committed; nothing became visible: " + "; ".join(problems[:5]))
        state = ShardState(
            stage=self.stage,
            shard=self.shard,
            stage_hash=self.stage_hash,
            input_digest=self.input_digest,
            attempt_id=self.attempt_id,
            created_at=datetime.now(UTC).isoformat(),
            files=tuple(FileEntry(k, r.size, r.sha256) for k, r in sorted(results.items())),
            hash_parts=self.hash_parts,
        )
        target = state_key(self.stage, self.shard)
        with store.backend.open_writer(target) as writer:
            # F-068: the backend re-verifies this issuer's claims at the last step before the state is visible
            writer.precondition = partial(store.authority.verify, target)
            writer.write(dumps(state))  # the commit point: one atomic replace or PUT
            store.authority.check()
            self._submitted = True
            writer.commit()
        self._note_landing()  # the gap between the last file and the state write counts too
        store.counters.inc("shards.committed")
        return state

    def abort(self) -> None:
        """Delete the files this attempt wrote (best effort; the sweep removes what remains)."""
        if self._submitted:
            return  # an issued manifest may already reference every file in this attempt
        try:
            self._discard_unpublished()
        finally:
            self._end()

    def _discard_unpublished(self) -> None:
        for key in list(self._results):
            try:
                self._store.backend.delete(key)
            except Exception:
                self._store.counters.inc("shards.abort_delete_failed")
        self._results.clear()

    def __enter__(self) -> ShardWriter:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        try:
            if exc_type is None:
                self.commit()
            # Ranked by the real MRO (`is_interrupt`), never an overridable `__class__` (T-FAILCONV S7); the first
            # check only narrows the type: a raised exception's real type always is a `BaseException`.
            elif isinstance(exc, BaseException) and not is_interrupt(exc):
                self.abort()
        finally:
            self._end()


# ---- reading state and resuming -------------------------------------------------------------------------
def read_state(store: Storage, stage: str, shard: str) -> ShardState | None:
    """The shard's state, or None when no state file exists. A malformed file raises `StateFileError`."""
    key = state_key(stage, shard)
    info = store.backend.stat(key)
    if info is None:
        return None
    if info.size > MAX_STATE_BYTES:  # refused before the object is read into memory
        raise StateFileError(f"the state file is larger than {MAX_STATE_BYTES} bytes")
    try:
        data = store.backend.read(key)
    except ObjectNotFound:
        return None
    state = parse_state(data)
    if (state.stage, state.shard) != (stage, shard):
        raise StateFileError(f"state file of {stage}/{shard} describes {state.stage}/{state.shard}")
    return state


@dataclass(frozen=True, slots=True)
class ResumeVerdict:
    done: bool
    reason: str  # a stable code, for example "done", "no_state_file", "stage_hash_mismatch"
    state: ShardState | None = None
    adopted: bool = False  # done, but under another config hash (`StageAdoption`): the state is not rewritten


def resume_check(
    store: Storage,
    stage: str,
    shard: str,
    stage_hash: str,
    input_digest: str,
    adopt: StageAdoption | None = None,
) -> ResumeVerdict:
    """Done or not done, from the state file and one size check per listed file. A same-size corruption is
    not detected here: `verify_shard` is the call that re-hashes. `adopt` is given only for a stage the profile
    lists in `runtime.adopt_stale_config`: a shard that differs from the current result in the `config` component
    alone is then done too (`adopted`); without it the check is exactly what it always was."""
    if not store.settings.resume:
        return ResumeVerdict(False, "resume_disabled")
    try:
        state = read_state(store, stage, shard)
    except StateFileError as exc:
        return ResumeVerdict(False, f"invalid_state_file: {exc}")
    if state is None:
        return ResumeVerdict(False, "no_state_file")
    adopted = False
    if state.stage_hash != stage_hash:
        if adopt is None:
            return ResumeVerdict(False, "stage_hash_mismatch", state)
        verdict = classify(state, stage_hash, input_digest, adopt)
        if verdict.kind != ADOPT:
            return ResumeVerdict(False, verdict.reason, state)
        adopted = True
    elif state.input_digest != input_digest:
        return ResumeVerdict(False, "input_digest_mismatch", state)

    def check(entry: FileEntry) -> str | None:
        info = store.backend.stat(entry.key)
        if info is None:
            return f"file_missing: {entry.key}"
        if info.size != entry.size:
            return f"size_mismatch: {entry.key}"
        return None

    problems = [p for p in store.read_pool.map(check, state.files) if p]
    if problems:
        return ResumeVerdict(False, problems[0], state)
    if adopted:
        return ResumeVerdict(True, ADOPTED_REASON, state, adopted=True)
    return ResumeVerdict(True, "done", state)


@dataclass(frozen=True, slots=True)
class VerifyReport:
    ok: bool
    problems: tuple[str, ...]


def verify_shard(store: Storage, state: ShardState) -> VerifyReport:
    """Re-read every listed file and compare size and sha256 (on demand: audits, `fit`, before a copy of the
    shard leaves the store; the resume check does not do this)."""
    block = store.settings.read.range_read_mb * 1024 * 1024

    def check(entry: FileEntry) -> str | None:
        h, total, offset = hashlib.sha256(), 0, 0
        while True:
            try:
                chunk = store.backend.read_range(entry.key, offset, block)
            except ObjectNotFound:
                return f"file_missing: {entry.key}"
            if not chunk:
                break
            h.update(chunk)
            offset += len(chunk)
            total += len(chunk)
        if total != entry.size:
            return f"size_mismatch: {entry.key} has {total}, state lists {entry.size}"
        if h.hexdigest() != entry.sha256:
            return f"checksum_mismatch: {entry.key}"
        return None

    problems = tuple(p for p in store.read_pool.map(check, state.files) if p)
    return VerifyReport(not problems, problems)


# ---- orphans ---------------------------------------------------------------------------------------------
CLOCK_DIR = f"{REGISTRY}/clock"


def store_time(store: Storage) -> float:
    """Now on the store's own clock: the modification time of a marker that is written and read back.

    Ages in the sweep compare store times with store times, so a machine whose clock runs ahead or behind
    cannot make a young attempt look old (the local clock is never compared with a store time)."""
    key = f"{CLOCK_DIR}/{uuid.uuid4().hex}"
    write_bytes(store.backend, key, b"")
    try:
        info = store.backend.stat(key)
        if info is None:
            raise StorageError("the store clock marker vanished right after it was written")
        return info.modified
    finally:
        try:
            store.backend.delete(key)
        except Exception:
            store.counters.inc("sweep.clock_marker_delete_failed")


@dataclass(slots=True)
class SweepReport:
    deleted: list[str] = field(default_factory=list)
    kept_young: int = 0
    skipped_reason: str = ""


def sweep_orphans(store: Storage, stage: str, shard: str) -> SweepReport:
    """Delete files of attempts that the state file does not name, once they are old enough on every count.

    An attempt is removed only when all of these hold, on the store's clock (`store_time`):
    - the state file does not name it, read again immediately before this attempt's removal;
    - the attempt is not progressing: its newest file is at least `storage.write.orphan_min_age_s` old (an
      attempt is aged as a whole, never file by file);
    - the previous result is not still readable: the state file itself, whose write is the moment every other
      attempt was superseded, is at least that old (a reader that started from the old state may still read it).
    `orphan_min_age_s` must therefore exceed the longest gap between two files landing in one attempt (and
    between the last file and the commit) and the longest read of a result (docs/storage-backends.md).

    Deletes only below the layer's own names: files under `<shard dir>/<32 hex attempt id>/` and
    `registry/state/<stage>/<shard>.json.<32 hex>.tmp` temporaries. A foreign file beside the attempt
    directories is left alone, links are never followed (the backend does not list them), nothing outside the
    data root is reachable, and an unreadable state file stops the sweep.
    """
    report = SweepReport()
    try:
        state = read_state(store, stage, shard)
    except StateFileError as exc:
        report.skipped_reason = f"invalid_state_file: {exc}"
        return report
    base = shard_dir(stage, shard, store.settings.write.key_prefix_spread)
    min_age = store.settings.write.orphan_min_age_s
    now = store.store_time()  # a method so that a test can move the store clock
    attempts: dict[str, list[ObjectInfo]] = {}
    for page in store.backend.list_pages(base):
        for info in page.items:
            rel = info.key[len(base) + 1 :].split("/")
            if len(rel) < 2 or not ATTEMPT_ID.fullmatch(rel[0]):
                continue  # not below an attempt directory: not ours
            attempts.setdefault(rel[0], []).append(info)
    emptied: set[str] = set()
    for attempt, infos in sorted(attempts.items()):
        if state is not None and attempt == state.attempt_id:
            continue  # the committed result
        if now - max(i.modified for i in infos) < min_age:
            report.kept_young += len(infos)  # still progressing, or just finished
            continue
        try:
            current = read_state(store, stage, shard)  # again, right before the removal
        except StateFileError as exc:
            report.skipped_reason = f"invalid_state_file: {exc}"
            break
        if current is not None:
            if current.attempt_id == attempt:
                continue  # committed while this sweep was running
            written = store.backend.stat(state_key(stage, shard))
            if written is None or now - written.modified < min_age:
                report.kept_young += len(infos)  # superseded a moment ago: a reader may still hold it
                continue
        for info in infos:
            store.backend.delete(info.key)
            report.deleted.append(info.key)
            rel = info.key[len(base) + 1 :].split("/")
            for depth in range(1, len(rel)):  # the attempt directory and every sub-directory above the file
                emptied.add("/".join([base, *rel[:depth]]))
    _remove_empty(store, emptied)
    for page in store.backend.list_pages(CLOCK_DIR):  # markers of a process that died inside `store_time`
        for info in page.items:
            if now - info.modified >= min_age:
                store.backend.delete(info.key)
                store.counters.inc("sweep.clock_markers_removed")
    temp = re.compile(rf"{re.escape(shard)}\.json\.[0-9a-f]{{32}}\.tmp")
    state_dir = f"{REGISTRY}/state/{stage}"
    for page in store.backend.list_pages(state_dir):
        for info in page.items:
            name = info.key[len(state_dir) + 1 :]
            if "/" not in name and temp.fullmatch(name):
                if now - info.modified >= min_age:
                    store.backend.delete(info.key)
                    report.deleted.append(info.key)
                else:
                    report.kept_young += 1
    store.counters.inc("sweep.deleted", len(report.deleted))
    return report


def _remove_empty(store: Storage, directories: set[str]) -> None:
    for directory in sorted(directories, key=lambda d: d.count("/"), reverse=True):  # deepest first
        validate_key(directory)
        store.backend.remove_empty_dir(directory)  # a no-op on an object store
