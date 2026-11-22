"""The freshness chain of `gpu_pass.schedule.mode: lazy` (T-030 Part 3, decision 425).

A lazy run commits five things in order, each bound to the one before it:

* L0 the early S2 shards (`gpu_pass`, the early slots over every content);
* L1-L2 S4 (`dedup_center`, `dedup_pairs`, `dedup_clusters`), reported by the caller's `s4` callable;
* L3 the election (`dedup_rep`), made from the early flags only;
* L4 the late S2 shards (`gpu_pass_late`, the deferred heads on the representatives' contents);
* L5 `flags`, made from the early and the late scores.

`validate` reads each state once, pins it in a `Snapshot` and refuses unless every link up to the one asked for is
current. A link is current under the predicate its own runner resumes on (the same hash function, the same digest
recipe), so a reader never accepts what the writer would redo. Writers and readers call `validate` again after their
reads and compare the attempts (`Snapshot.same_attempts`): a state replaced in between is a refusal, nothing is
committed. Eager mode never calls this module."""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from curation.decode import IndexStale
from curation.decode.index import index_digest, read_index
from curation.dedup.errors import DedupError
from curation.gpu_pass.errors import GpuPassError, GpuPassStale
from curation.gpu_pass.passes import early_spec, late_spec
from curation.gpu_pass.plan import LATE_STAGE, ShardJob, plan_jobs, plan_late_jobs
from curation.gpu_pass.reader import _committed
from curation.gpu_pass.settings import DETECTOR_SIGNALS, GpuPassSettings
from curation.gpu_pass.tables import SCORES_FILE
from curation.profile.enums import SCHEDULE_LAZY
from curation.storage import ShardState, Storage, StorageError, shard_id_for

from .errors import FlagsInputError
from .inputs import StorageFlagInputs, _file, _pooled, _put, inputs_digest
from .settings import FlagsSettings
from .tables import ALL_SHARD, FLAGS_STAGE, REP_FILE, REP_STAGE, rep_shard_id

# the links, in commit order; `validate(..., through)` checks every link up to and including `through`
L0, L2, L3, L4, L5 = 0, 2, 3, 4, 5
# protocol-bound: what a refusal calls each link, and the `score` step that makes it current (`cli/compose.py`)
LINK_NAMES = {
    L0: "L0 the early S2 shards (gpu_pass)",
    L2: "L1-L2 S4 (dedup_center, dedup_pairs, dedup_clusters)",
    L3: "L3 the election (dedup_rep)",
    L4: "L4 the late S2 shards (gpu_pass_late)",
    L5: "L5 flags",
}
LINK_STEPS = {
    L0: "S2 gpu_pass",
    L2: "S4 dedup",
    L3: "S5 election",
    L4: "S2 gpu_pass_late",
    L5: "S5 flags",
}
ELECTION_TAG = "dedup_rep.input.lazy.v1"  # protocol-bound: digest tag of the lazy election's input
FLAGS_TAG = "flags.input.lazy.v1"  # protocol-bound: digest tag of the lazy `flags` input

S4Check = Callable[[], ShardState]  # the pinned `dedup_clusters` state when S4 is current, else an error
Pin = tuple[ShardJob, ShardState]


class ChainStale(FlagsInputError):
    """A link of the lazy chain is missing or was made from other inputs or another profile. `link` is the first
    stale one; the text names it and the step of `python -m curation score` that makes it current."""

    def __init__(self, link: int, why: str) -> None:
        super().__init__(
            f"lazy schedule: {LINK_NAMES[link]} is not current: {why}; run `python -m curation score` again "
            f"(step {LINK_STEPS[link]!r})"
        )
        self.link = link
        self.why = why


@dataclass(frozen=True)
class SourcePin:
    source_id: str
    decode_digest: str  # the digest of the source's decode index
    early: tuple[Pin, ...]  # the image jobs of the source and their committed early states


@dataclass(frozen=True)
class Snapshot:
    """The states one `validate` call read and found current. Fields past the validated link are None."""

    sources: tuple[SourcePin, ...]
    clusters: ShardState
    early_digest: str
    election: ShardState | None = None
    wanted: tuple[str, ...] | None = None  # the contents the late pass scores (sorted)
    late: tuple[Pin, ...] | None = None
    flags: ShardState | None = None

    def attempts(self) -> tuple[str, ...]:
        """Every attempt and decode digest this snapshot rests on, in a fixed order."""
        out: list[str] = []
        for s in self.sources:
            out += [s.source_id, s.decode_digest, *[state.attempt_id for _, state in s.early]]
        out.append(self.clusters.attempt_id)
        out.append("" if self.election is None else self.election.attempt_id)
        out += [] if self.late is None else [state.attempt_id for _, state in self.late]
        out.append("" if self.flags is None else self.flags.attempt_id)
        return tuple(out)

    def same_attempts(self, other: Snapshot) -> bool:
        return self.attempts() == other.attempts()


def late_signals(gpu: GpuPassSettings) -> frozenset[str]:
    """The `scores.signal` values the late slots write: a slot's name, or the detector's signals."""
    out: set[str] = set()
    for slot in gpu.late:
        out |= set(DETECTOR_SIGNALS.values()) if slot.detector is not None else {slot.slot}
    return frozenset(out)


def _digest(*parts: str) -> str:
    h = hashlib.sha256()
    for part in parts:
        _put(h, part)
    return "sha256:" + h.hexdigest()


def election_digest(early_digest: str) -> str:
    """The input digest of the lazy election: the early inputs (decode index, early S2 states, S4 clusters)."""
    return _digest(ELECTION_TAG, early_digest)


def flags_digest(snapshot: Snapshot) -> str:
    """The input digest of the lazy `flags`: the early inputs, the election and every late shard state."""
    if snapshot.election is None or snapshot.late is None:
        raise FlagsInputError("the lazy `flags` digest needs a snapshot validated through the late shards")
    parts = [FLAGS_TAG, snapshot.early_digest, snapshot.election.attempt_id]
    for job, state in snapshot.late:
        parts += [job.shard_id, job.input_digest, state.attempt_id, state.stage_hash]
    return _digest(*parts)


def wanted_of(store: Storage, settings: FlagsSettings, election: ShardState) -> tuple[str, ...]:
    """The contents the late pass scores: the content of every elected representative, sorted. Empty when the
    profile defers no slot (every late shard is then an empty parent commit)."""
    if not settings.gpu_pass.late:
        return ()
    key = _file(election, REP_FILE)
    if key is None:
        raise ChainStale(L3, f"the committed election lists no {REP_FILE}")
    try:
        table = store.read_table(election, key).select(["content_id", "is_rep"])
    except (StorageError, KeyError, OSError) as exc:
        raise ChainStale(L3, f"{REP_FILE} could not be read: {exc}") from exc
    cids, reps = table.column("content_id").to_pylist(), table.column("is_rep").to_pylist()
    return tuple(sorted({c for c, r in zip(cids, reps, strict=True) if r and c is not None}))


def early_pins(store: Storage, gpu: GpuPassSettings, source_ids: Sequence[str]) -> tuple[SourcePin, ...]:
    """Link L0 alone: every planned early shard of every source, pinned, when each one is committed under the early
    hash of this profile and for the stored decode inputs (the predicate the early pass resumes on). Reads the decode
    index and state files only."""
    if gpu.schedule_mode != SCHEDULE_LAZY:
        raise FlagsInputError("the freshness chain exists only under gpu_pass.schedule.mode: lazy")
    spec = early_spec(gpu)
    sources: list[SourcePin] = []
    for source in source_ids:
        try:
            jobs = plan_jobs(store, gpu, [source])
            pins = tuple((job, _committed(store, job, spec.stage_hash, source, spec.adopt)) for job in jobs)
            decode = index_digest(read_index(store, source))
        except (GpuPassStale, GpuPassError, IndexStale, LookupError) as exc:
            raise ChainStale(L0, f"source {source!r}: {exc}") from exc
        sources.append(SourcePin(source, decode, pins))
    return tuple(sources)


def validate(store: Storage, settings: FlagsSettings, s4: S4Check, through: int) -> Snapshot:
    """Pin every state of the chain up to link `through` (L2 to L5; L0 alone is `early_pins`) and refuse (`ChainStale`,
    naming the first stale link) unless each one is current for this profile and the stored inputs. Reads state files
    and, from L4 on, the election table and the decode features (to plan the late jobs); writes nothing."""
    from .run import flags_hash, rep_hash  # the writers' own hash functions; `run` imports this module

    gpu = settings.gpu_pass
    if through not in LINK_NAMES or through == L0:
        raise ValueError(f"unknown chain link {through!r}")
    sources = early_pins(store, gpu, settings.source_ids)
    try:
        clusters = s4()
    except (DedupError, GpuPassError, IndexStale, LookupError, StorageError) as exc:
        raise ChainStale(L2, str(exc)) from exc
    early_digest = inputs_digest(
        [
            (
                s.source_id,
                s.decode_digest,
                [(j.shard_id, j.input_digest, st.attempt_id, st.stage_hash) for j, st in s.early],
            )
            for s in sources
        ],
        clusters.attempt_id,
    )
    snapshot = Snapshot(sources, clusters, early_digest)
    if through == L2:
        return snapshot
    election = store.read_state(REP_STAGE, rep_shard_id())
    if election is None:
        raise ChainStale(L3, "no election is committed")
    if election.stage_hash != rep_hash(settings):
        raise ChainStale(L3, "the committed election was made under another profile or code version")
    if election.input_digest != election_digest(early_digest):
        raise ChainStale(L3, "the committed election was made from other early shards or other S4 clusters")
    wanted = wanted_of(store, settings, election)
    snapshot = dataclasses.replace(snapshot, election=election, wanted=wanted)
    if through == L3:
        return snapshot
    late = late_spec(gpu)
    try:
        late_jobs = plan_late_jobs(store, gpu, wanted)
    except (GpuPassError, IndexStale, LookupError) as exc:
        raise ChainStale(L0, str(exc)) from exc
    late_pins: list[Pin] = []
    for job in late_jobs:
        state = store.read_state(LATE_STAGE, job.shard_id)
        if state is None:
            raise ChainStale(L4, f"shard {job.shard_id} has no late state")
        if state.stage_hash != late.stage_hash:
            raise ChainStale(
                L4, f"shard {job.shard_id} was made by another late model, profile or code version"
            )
        if state.input_digest != job.input_digest:
            raise ChainStale(L4, f"shard {job.shard_id} was made for other representatives or thumbnails")
        late_pins.append((job, state))
    snapshot = dataclasses.replace(snapshot, late=tuple(late_pins))
    if through == L4:
        return snapshot
    flags = store.read_state(FLAGS_STAGE, shard_id_for(FLAGS_STAGE, ALL_SHARD))
    if flags is None:
        raise ChainStale(L5, "no `flags` table is committed")
    if flags.stage_hash != flags_hash(settings):
        raise ChainStale(L5, "the committed `flags` table was made under another profile or code version")
    if flags.input_digest != flags_digest(snapshot):
        raise ChainStale(L5, "the committed `flags` table was made from another election or other shards")
    return dataclasses.replace(snapshot, flags=flags)


def late_wanted(store: Storage, settings: FlagsSettings, s4: S4Check) -> tuple[str, ...]:
    """What the late pass must score: validates the chain through the election (L3) and returns the contents of the
    elected representatives. The caller hands them to `gpu_pass.run.run_late_pass` (which never imports this stage)."""
    wanted = validate(store, settings, s4, L3).wanted
    assert wanted is not None
    return wanted


class Hooks:
    """The chain as the later stages see it (S6, S7, S8, review export): one object per run of a lazy profile, built
    by the composition root, so every reader refuses on the same rule."""

    def __init__(self, store: Storage, settings: FlagsSettings, s4: S4Check) -> None:
        self.store, self.settings, self.s4 = store, settings, s4

    def election(self) -> ShardState:
        """The committed election, only when L0 to L3 are current (S6, S7)."""
        state = validate(self.store, self.settings, self.s4, L3).election
        assert state is not None
        return state

    def decided(self) -> tuple[ShardState, ShardState]:
        """The committed (election, `flags`) states, only when the whole chain is current (S8, review export)."""
        snapshot = validate(self.store, self.settings, self.s4, L5)
        assert snapshot.election is not None and snapshot.flags is not None
        return snapshot.election, snapshot.flags


class PinnedInputs(StorageFlagInputs):
    """The S5 tables of one `Snapshot`: the digest, the clusters and the score tables come from the pinned states,
    never from a second read of the registry. `with_late` adds the late score tables (the `flags` stage)."""

    def __init__(
        self, store: Storage, settings: FlagsSettings, snapshot: Snapshot, *, with_late: bool = False
    ) -> None:
        super().__init__(store, settings)
        if with_late and snapshot.late is None:
            raise FlagsInputError("the late scores need a snapshot validated through the late shards")
        self.snapshot, self.with_late = snapshot, with_late
        self._late_signals = late_signals(settings.gpu_pass)

    def digest(self) -> str:
        return self.snapshot.early_digest

    def clusters_state(self) -> ShardState | None:
        return self.snapshot.clusters

    def _read_scores(self, pin: Pin, late: bool) -> Any:
        job, state = pin
        key = _file(state, SCORES_FILE)
        if key is None:
            raise FlagsInputError(f"shard {job.shard_id} lists no {SCORES_FILE}")
        try:
            table = self.store.read_table(state, key)
        except (StorageError, OSError) as exc:
            raise FlagsInputError(
                f"shard {job.shard_id}: the pinned attempt could not be read ({exc}); run the stage again"
            ) from exc
        found = set(table.column("signal").unique().to_pylist())
        # one signal lives in exactly one pass: a table of the wrong pass holding it would be read twice or as if
        # it covered every content
        wrong = found - self._late_signals if late else found & self._late_signals
        if wrong:
            where = "late" if late else "early"
            raise FlagsInputError(
                f"shard {job.shard_id}: the {where} scores hold signal(s) {sorted(wrong)} of the other pass; "
                "run S2 again under this profile"
            )
        return table

    def _score_tables(self, source: str) -> list[Any]:
        early = next(s.early for s in self.snapshot.sources if s.source_id == source)
        tables = _pooled(self.settings.workers, lambda pin: self._read_scores(pin, False), early)
        if self.with_late:
            assert self.snapshot.late is not None
            late = [pin for pin in self.snapshot.late if pin[0].source_id == source]
            tables += _pooled(self.settings.workers, lambda pin: self._read_scores(pin, True), late)
        return tables
