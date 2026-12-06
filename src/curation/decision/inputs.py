"""What S8 reads of the earlier stages (decision 92: committed state on the shared storage is the only input).

`DecisionInputs` is the seam: `StorageDecisionInputs` follows the decode-pass index, the `flags` and `dedup_rep` stages,
the S6 routing index, the S7 chunks of `vlm_calls`, the S3 concepts and the concept tree, and the imported agent
verdicts. Anything stale or missing is refused (R-031) or reported `not_run` with its reason; a labelled in-memory
provider feeds the stage from plain tables in a test. S8 reads tables only: it never decodes an image or calls a model."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from functools import partial
from typing import Any, Protocol, cast

import pyarrow as pa

from curation.concepts import ConceptsSettings, ConceptsStale, open_chain
from curation.concepts.discover import GENERATED
from curation.concepts.errors import ConceptsError
from curation.concepts.inputs import read_listed_table
from curation.concepts.reader import read_concepts
from curation.concepts.tree.relations import Decision
from curation.decode import IndexStale
from curation.decode.index import index_digest, read_index
from curation.decode.shard import STAGE as DECODE_STAGE
from curation.flags.errors import FlagsError
from curation.flags.tables import ALL_SHARD as S5_ALL_SHARD
from curation.flags.tables import FLAGS_FILE as S5_FLAGS_FILE
from curation.flags.tables import FLAGS_STAGE as S5_FLAGS_STAGE
from curation.flags.tables import REP_FILE as S5_REP_FILE
from curation.flags.tables import REP_STAGE as S5_REP_STAGE
from curation.flags.tables import rep_shard_id
from curation.router import RouterError, RouterInputError, RouterPopulationError, RoutingReader
from curation.router.run import RoutingProbe
from curation.storage import ShardState, Storage, shard_id_for
from curation.vlm.chunk_sets import (
    ROUTING_PART,
    chunk_extent_digest,
    chunk_extent_shard,
    chunk_set_status,
    chunk_shard_id,
    unknown_chunk_set_message,
)
from curation.vlm.errors import VlmConfigError
from curation.vlm.stage import build_queue
from curation.vlm.stage_calibration import CalibrationError, VlmBinding
from curation.vlm.stage_settings import TOP_CANDIDATE, CalibrationProbes
from curation.vlm.stage_tables import CALLS_FILE
from curation.vlm.stage_tables import STAGE as VLM_STAGE

from .errors import DecisionInputError, DecisionNotRun, DecisionPopulationError
from .tables import occurrence

# protocol-bound: stages and files of the earlier stages (contracts/README.md)
FLAGS_STAGE, FLAGS_FILE, REP_STAGE, REP_FILE, ALL = (
    S5_FLAGS_STAGE,
    S5_FLAGS_FILE,
    S5_REP_STAGE,
    S5_REP_FILE,
    S5_ALL_SHARD,
)  # the writer's own names (`flags/tables.py`)
REVIEWS_STAGE, REVIEWS_FILE = "agent_reviews", "agent_reviews.parquet"

Pair = tuple[int, int]


@dataclass(frozen=True, slots=True)
class ShardRef:
    """One decode shard: S8 decides it as one shard of its own."""

    source_id: str
    shard_id: str
    attempt_id: str  # of the decode shard the index lists


@dataclass(slots=True)
class ShardData:
    files: list[dict[str, Any]]  # `files` rows
    features: dict[str, dict[str, Any]]  # content_id -> `features` row


@dataclass(frozen=True, slots=True)
class SourceRelations:
    """The effective concept relations of one folder-mode source (the tree's merged view) and a digest of what they came from."""

    decisions: Mapping[Pair, Decision]
    n_concepts: int
    digest: str


class DecisionInputs(Protocol):
    def global_digest(self) -> str:
        """Hash of the committed attempts every table below is read from, except the decode shards (cheap)."""
        ...

    def shards(self) -> list[ShardRef]: ...

    def shard(self, ref: ShardRef) -> ShardData: ...

    def worker_shard_reader(
        self,
    ) -> Callable[[], AbstractContextManager[Callable[[ShardRef], ShardData]]]: ...

    def flags(self) -> pa.Table:
        """`flags` (content_id, flag, filter, level, action, signal_value)."""
        ...

    def clusters(self) -> pa.Table:
        """`clusters_rep` (occurrence_id, content_id, cluster_id, is_rep, rep_occurrence_id)."""
        ...

    def routing(self) -> list[pa.Table]: ...

    def vlm_rows(self) -> list[dict[str, Any]]:
        """Every `vlm_calls` row of the committed chunks, in chunk order (the binding to the queue is done by the caller)."""
        ...

    def require_chunk_set(self) -> None:
        """Raise `DecisionNotRun` when the configured chunk set cannot be a set S7 wrote (T-VLMFITP3). Called only when the
        rebuilt queue is not empty: an empty queue needs no S7 answer, so any name is harmless then."""
        ...

    def concept_keywords(self) -> dict[tuple[str, int], tuple[str, ...]]: ...

    def generated_concepts(self) -> frozenset[tuple[str, int]]:
        """The concepts whose S3 row has `keywords_source: generated` (T-CTXGEN, VLM-written keyword text)."""
        ...

    def concept_folders(self) -> dict[tuple[str, int], tuple[str, str | None]]:
        """(source_id, ordinal) -> (folder, description), for the review batches."""
        ...

    def relations(self) -> Mapping[str, SourceRelations] | None:
        """None when no concept tree provider exists: no tag constraint (decision 136), reported as a warning."""
        ...

    def verdicts(self) -> list[dict[str, Any]]:
        """The imported `agent_reviews` rows (empty before the first import)."""
        ...


def digest_parts(*parts: str) -> str:
    h = hashlib.sha256()
    for part in parts:
        raw = part.encode("utf-8", errors="surrogatepass")
        h.update(len(raw).to_bytes(8, "big"))
        h.update(raw)
    return "sha256:" + h.hexdigest()


def _file(state: ShardState, name: str) -> str | None:
    return next((f.key for f in state.files if f.key.rpartition("/")[2] == name), None)


def _need_file(state: ShardState, name: str, what: str) -> str:
    key = _file(state, name)
    if key is None:
        raise DecisionInputError(f"{what} lists no {name}")
    return key


def _read_shard(store: Storage, ref: ShardRef) -> ShardData:
    state = store.read_state(DECODE_STAGE, ref.shard_id)
    if state is None or state.attempt_id != ref.attempt_id:
        raise DecisionInputError(
            f"source {ref.source_id!r}: shard {ref.shard_id} is not the attempt the index lists; run the decode pass first"
        )
    files = store.read_table(state, _need_file(state, "files.parquet", f"shard {ref.shard_id}"))
    feats = store.read_table(state, _need_file(state, "features.parquet", f"shard {ref.shard_id}"))
    return ShardData(files.to_pylist(), {r["content_id"]: r for r in feats.to_pylist()})


@contextmanager
def _shard_reader(
    reader: Callable[[], AbstractContextManager[Storage]],
) -> Iterator[Callable[[ShardRef], ShardData]]:
    with reader() as store:
        yield partial(_read_shard, store)


class _QueueSettings:
    """The four values `build_queue` reads of the S7 settings, taken from the S8 settings (S7's pure function is imported,
    never copied: the queue S8 rebuilds is the one S7 asked)."""

    def __init__(self, max_calls: int, scorer: str, keyword: str, keyword_auto_accept: bool) -> None:
        self.max_calls_per_cluster = max_calls
        self.keyword_auto_accept = keyword_auto_accept
        # S8 rebuilds only the routed queue: a calibration collection's probe requests (T-VLMKINDS) are never a decision input
        self.probes = CalibrationProbes(0, 0.0, 0.0, TOP_CANDIDATE)
        # T-KWHOLD: and every kind (a kind filter is collection-only, `stage_settings.request_kinds_of`)
        self.kinds_filtered = False
        self.vlm = type("_Vlm", (), {"roles": {"scorer": _Role(scorer), "keyword_scorer": _Role(keyword)}})()


class _Role:
    def __init__(self, prompt_id: str) -> None:
        self.prompt_id = prompt_id


def rebuild_queue(
    max_calls: int,
    scorer_prompt: str,
    keyword_prompt: str,
    keyword_auto_accept: bool,
    tables: list[pa.Table],
) -> list[Any]:
    """The S7 request queue of the current routing (a pure function of it and four profile values)."""
    return build_queue(
        cast(Any, _QueueSettings(max_calls, scorer_prompt, keyword_prompt, keyword_auto_accept)), tables
    )


class ReplayDecisionInputs(DecisionInputs, Protocol):
    def lease(self) -> AbstractContextManager[None]:
        """Keep the backing reads in custody until every replay worker has returned."""
        ...


class StorageDecisionInputs:
    """The real reader. `relations(source_id)` is the composition root's provider of the tree's effective relations (None
    when it has none); `concepts` is the S3 settings built from the same profile."""

    def __init__(
        self,
        store: Storage,
        source_ids: Sequence[str],
        concepts: ConceptsSettings,
        relations: Callable[[str], SourceRelations] | None = None,
        *,
        chunk_set: str | None,
        rep_stage_hash: str,
        lazy: Callable[[], tuple[ShardState, ShardState]] | None = None,
        eager: Callable[[], tuple[ShardState, ShardState]] | None = None,
        check_routing: bool = False,
        routing: Callable[[RoutingReader], Callable[[], tuple[list[pa.Table], str]]] | None = None,
        routing_probe: RoutingProbe | None = None,
        vlm_binding: VlmBinding | None = None,
        vlm_stage_hash: Callable[[], str] | None = None,
    ) -> None:
        """`rep_stage_hash` is the stage hash S5 commits the representative table under for THIS profile (`rep_hash`,
        `flags/run.py`); the table is data-root wide, so it is read only when its state carries that hash (R-031).
        `lazy` (`gpu_pass.schedule.mode: lazy` only, T-030 Part 3): returns the (election, `flags`) states when the
        whole lazy chain is current, or raises; the two tables are then read only from those attempts. `routing`
        (required with `lazy`): wraps this reader's `RoutingReader` into the current-routing reader S7 uses
        (`router.run.CurrentRoutingReader`), so S8 and every consumer of its digest refuse a routing older than
        the election. `routing_probe` (`router.run.probe_identity_of` of the profile, None while its probe is off): the
        router index must record these probe settings and the current probe calibrator file (T-032; eager and lazy)."""
        if (lazy is None) != (routing is None):
            raise DecisionInputError(
                "the lazy chain check and the current-routing reader are given together (lazy) or not at all (eager)"
            )
        self.store, self.source_ids, self.concepts = store, tuple(source_ids), concepts
        self._lazy = lazy
        self._eager = eager
        self._check_routing = check_routing
        self.chunk_set = chunk_set  # `vlm.stage.chunk_set`: required (no default), None is the unnamed layout
        # T-VLMCAL F4: the profile's S7 binding (`cli/compose.decision_inputs` always gives it); None only in unit doubles
        self.vlm_binding = vlm_binding
        # fix round 1 (F1/G1): the S7 stage hash of this profile, computed on the first chunk read (an empty queue builds
        # no S7 settings); `cli/compose.decision_inputs` always gives it, None only in unit doubles
        self._vlm_stage_hash = vlm_stage_hash
        self._s7_hash: str | None = None
        self.rep_stage_hash = rep_stage_hash
        self._relations = relations
        # one reader per run: the first read of the router index is checked and pinned, later reads must be that attempt
        reader = RoutingReader(store, self.source_ids, routing_probe)
        self._routing: Callable[[], tuple[list[pa.Table], str]] = (
            reader if routing is None else routing(reader)
        )
        self._rep_pinned: ShardState | None = None
        self._chains: dict[str, Any] = {}
        self._index: dict[str, list[Any]] = {}
        self._rel_cache: dict[str, SourceRelations] | None = None

    # ---- freshness -------------------------------------------------------------------------------------------
    def _entries(self, source_id: str) -> list[Any]:
        if source_id not in self._index:
            try:
                self._index[source_id] = read_index(self.store, source_id)
            except (LookupError, IndexStale) as exc:
                raise DecisionNotRun(f"source {source_id!r}: {exc}; run the decode pass first") from exc
        return self._index[source_id]

    def _state(self, stage: str, shard: str, what: str) -> ShardState:
        state = self.store.read_state(stage, shard_id_for(stage, shard))  # the id the writing stage used
        if state is None:
            raise DecisionNotRun(f"the {what} stage has not committed")
        if stage == FLAGS_STAGE:
            self._lazy_check(state, 1, "`flags`")
            self._eager_check(state, 0, "`flags`")
        return state

    def _eager_check(self, state: ShardState, which: int, what: str) -> None:
        if self._eager is None:
            return
        try:
            current = self._eager()[which]
        except FlagsError as exc:
            raise DecisionNotRun(str(exc)) from exc
        if current.attempt_id != state.attempt_id:
            raise DecisionInputError(f"the {what} table changed while it was checked; run the stage again")

    def _lazy_check(self, state: ShardState, which: int, what: str) -> None:
        """Lazy schedule: the committed state must be the one the freshness chain finds current now (election: 0,
        `flags`: 1), so a `flags` table made from an older election is never decided on. Nothing under eager."""
        if self._lazy is None:
            return
        try:
            current = self._lazy()[which]
        except FlagsError as exc:
            raise DecisionNotRun(str(exc)) from exc
        if current.attempt_id != state.attempt_id:
            raise DecisionInputError(
                f"the {what} table changed while it was checked (attempt {current.attempt_id} is current, "
                f"{state.attempt_id} was read); run the stage again"
            )

    def _rep_state(self) -> ShardState:
        """The representative state of this run: the first call reads the committed state, refuses it unless it was built
        for this profile and PINS it; later calls re-read and accept only that attempt (as `StorageInputs._rep_state` of
        S6), so the digest and `clusters()` come from the one checked attempt."""
        state = self.store.read_state(REP_STAGE, rep_shard_id())
        if state is None:
            raise DecisionNotRun("the `dedup_rep` (the representatives) stage has not committed")
        self._eager_check(state, 1, "representative")
        pinned = self._rep_pinned
        if pinned is not None and state.attempt_id == pinned.attempt_id:
            return pinned
        if state.stage_hash != self.rep_stage_hash:
            raise DecisionPopulationError(self._population_message(state))
        if pinned is not None:
            raise DecisionInputError(
                f"the representative table changed during this run (attempt {pinned.attempt_id} was read first, "
                f"{state.attempt_id} is committed now); run the stage again"
            )
        self._lazy_check(state, 0, "representative")
        self._rep_pinned = state
        return state

    def _population_message(self, state: ShardState) -> str:
        """The profile's sources and the table's (clusters per source), so the operator sees which side differs; the
        refusal itself rests on the recorded stage hash."""
        table = read_listed_table(self.store, state, REP_FILE, ["occurrence_id", "cluster_id"])
        clusters: dict[str, set[str]] = {}
        for occ, cid in zip(table["occurrence_id"].to_pylist(), table["cluster_id"].to_pylist(), strict=True):
            clusters.setdefault(occ["source_id"], set()).add(cid)
        found = ", ".join(f"{sid} ({len(c)} clusters)" for sid, c in sorted(clusters.items())) or "none"
        profile = sorted(self.source_ids)
        cause = (
            "the sources match, so the S5 representative order, library versions or code version differ"
            if sorted(clusters) == profile
            else "it was written for other sources"
        )
        return (
            f"the representative table (stage {REP_STAGE!r}) was not built for this profile: {cause}; "
            f"profile sources: {', '.join(profile)}; sources in the table: {found}. "
            "Run S5 again for this profile (`python -m curation score`, which resumes finished stages), then decide again"
        )

    def _chain(self, source_id: str) -> Any:
        if source_id not in self._chains:
            try:
                self._chains[source_id] = open_chain(self.store, self.concepts, source_id)
            except (ConceptsStale, ConceptsError) as exc:
                raise DecisionNotRun(f"S3 is not current for source {source_id!r}: {exc}") from exc
        return self._chains[source_id]

    def _folder_sources(self) -> list[str]:
        return [s.id for s in self.concepts.sources]

    def _s7_stage_hash(self) -> str | None:
        if self._vlm_stage_hash is None:
            return None
        if self._s7_hash is None:
            try:
                self._s7_hash = self._vlm_stage_hash()
            except (VlmConfigError, CalibrationError) as exc:
                raise DecisionInputError(
                    f"the S7 settings of this profile cannot be built to check its committed chunks ({exc}); fix the "
                    "profile, run `route`, then decide"
                ) from exc
        return self._s7_hash

    def _chunk_states(self) -> list[ShardState]:
        """Chunk 0, 1, ... of the configured chunk set until a state is missing (a budget stop leaves the later chunks
        absent). Another set's chunks are never read. Fix round 1 (F1/G1, F6): only the chunks below the extent the
        latest S7 run committed, each under the stage hash the profile's S7 settings give now."""
        out: list[ShardState] = []
        expected = None if self.vlm_binding is None else self.vlm_binding.hash_parts()
        want = self._s7_stage_hash()
        extent = None
        if want is not None:
            extent = self.store.read_state(VLM_STAGE, chunk_extent_shard(self.chunk_set))
            if extent is None:
                if self.store.read_state(VLM_STAGE, chunk_shard_id(self.chunk_set, 0)) is None:
                    return out  # S7 never committed in this set: nothing to bind (an empty queue needs no answer)
                raise DecisionInputError(
                    f"the S7 chunks of chunk set {self.chunk_set!r} carry no extent record (written before T-VLMCAL fix "
                    "round 1), so the chunks of the latest run cannot be told from older ones: run `route` again (stored "
                    "answers are reused, no request is sent for them), then decide"
                )
            if extent.stage_hash != want:
                raise DecisionInputError(
                    f"the latest S7 run of chunk set {self.chunk_set!r} was committed under stage hash "
                    f"{extent.stage_hash}, but this profile's S7 settings give {want} (a prompt, backend, image "
                    "preparation, calibration group, file or use changed since): its probabilities are not this "
                    "profile's. Run `route` again (stored answers are reused; only a request never answered is sent), "
                    "then decide"
                )
            if self._check_routing and (extent.parts() or {}).get(ROUTING_PART) != digest_parts(
                self._read_routing()[1]
            ):
                raise DecisionInputError(
                    "S7 routing differs from the current routing; run `route` again "
                    "(stored answers are reused, no request is sent for them), then decide"
                )
        while True:
            if extent is not None and extent.input_digest == chunk_extent_digest(len(out)):
                return out  # the latest run's queue ends here; a chunk past it is an earlier, longer run's
            shard = chunk_shard_id(self.chunk_set, len(out))
            state = self.store.read_state(VLM_STAGE, shard)
            if state is None:
                return out
            parts = state.parts() or {}
            if extent is not None:
                routing = (extent.parts() or {}).get(ROUTING_PART)
                if routing is None or parts.get(ROUTING_PART) != routing:
                    raise DecisionInputError(
                        "S7 routing identity is missing or differs; run `route` again "
                        "(stored answers are reused, no request is sent for them), then decide"
                    )
            if expected is not None and {k: parts.get(k) for k in expected} != expected:
                # T-VLMCAL F4: S8 binds rows by call and content id, so a chunk of another calibration (a collection run,
                # another fit) would be consumed as if it were this profile's; refuse it instead
                raise DecisionInputError(
                    f"S7 chunk {shard!r} was written with calibration {parts.get('calibration') or 'unrecorded'} "
                    f"(use digest {parts.get('calibration_use') or 'unrecorded'}); the profile binds "
                    f"{expected['calibration']} under 'adjudicate': run `route` again (stored answers are reused, no "
                    "request is sent), then decide"
                )
            if want is not None and state.stage_hash != want:
                raise DecisionInputError(
                    f"S7 chunk {shard!r} (index {len(out)}) was committed under stage hash {state.stage_hash}, this "
                    f"profile's S7 settings give {want}: the latest run stopped before rebuilding it (for example on the "
                    "call budget). Run `route` again to finish it (stored answers are reused; raise vlm.budget_calls if the "
                    "budget stopped it), then decide"
                )
            out.append(state)

    def lease(self) -> AbstractContextManager[None]:
        return self.store.lease()

    def global_digest(self) -> str:
        parts = ["decisions.inputs.v1"]
        for sid in self.source_ids:
            parts += [sid, index_digest(self._entries(sid))]
        parts.append(self._state(FLAGS_STAGE, ALL, "`flags`").attempt_id)
        parts.append(self._rep_state().attempt_id)
        parts.append(self._read_routing()[1])
        parts += [s.attempt_id for s in self._chunk_states()]
        for sid in self._folder_sources():
            chain = self._chain(sid)
            parts += [sid, chain.concepts.attempt_id]
        rel = self.relations()
        parts.append("no relations" if rel is None else "relations")
        for sid in sorted(rel or {}):
            parts += [sid, (rel or {})[sid].digest]
        reviews = self.store.read_state(REVIEWS_STAGE, shard_id_for(REVIEWS_STAGE, ALL))
        parts.append("no verdicts" if reviews is None else reviews.attempt_id)
        return digest_parts(*parts)

    # ---- decode shards ---------------------------------------------------------------------------------------
    def shards(self) -> list[ShardRef]:
        return [
            ShardRef(e.source_id, e.shard_id, e.attempt_id)
            for sid in self.source_ids
            for e in self._entries(sid)
        ]

    def shard(self, ref: ShardRef) -> ShardData:
        return _read_shard(self.store, ref)

    def worker_shard_reader(self) -> Callable[[], AbstractContextManager[Callable[[ShardRef], ShardData]]]:
        return partial(_shard_reader, self.store.worker_reader())

    # ---- tables ----------------------------------------------------------------------------------------------
    def flags(self) -> pa.Table:
        state = self._state(FLAGS_STAGE, ALL, "`flags`")
        return read_listed_table(self.store, state, FLAGS_FILE)

    def clusters(self) -> pa.Table:
        state = self._rep_state()
        table = read_listed_table(self.store, state, REP_FILE)
        for col in ("occurrence_id", "content_id", "cluster_id", "is_rep", "rep_occurrence_id"):
            if col not in table.column_names:
                raise DecisionInputError(f"{REP_FILE} lacks the column {col!r} of its contract")
        return table

    def _read_routing(self) -> tuple[list[pa.Table], str]:
        """The checked and pinned router index (`RoutingReader`; under lazy bound to the current routing). A population
        refusal is a failure of the step, never a `not_run`: the router did run, for another population. Under lazy
        the currency check also loads the S6 calibrators: one it cannot load (`RouterError`) leaves S8 `not_run`."""
        try:
            return self._routing()
        except RouterPopulationError as exc:
            raise DecisionPopulationError(str(exc)) from exc
        except RouterInputError as exc:
            raise DecisionNotRun(str(exc)) from exc
        except RouterError as exc:
            if self._lazy is None:
                raise
            raise DecisionNotRun(f"the routing cannot be checked against the current inputs: {exc}") from exc

    def routing(self) -> list[pa.Table]:
        return self._read_routing()[0]

    def require_chunk_set(self) -> None:
        """A named set needs its marker or chunk 0 (a set written before markers existed has chunk 0). The unnamed layout
        is exempt: every existing data root has it and no marker. A reader never decides this alone: `_chunk_states` stays a
        pure reader so the currency check and the export keep working."""
        if self.chunk_set is None:
            return
        marker, chunk0 = chunk_set_status(self.store, VLM_STAGE, self.chunk_set)
        if not (marker or chunk0):
            raise DecisionNotRun(unknown_chunk_set_message(self.chunk_set))

    def vlm_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for state in self._chunk_states():
            rows.extend(
                self.store.read_table(state, _need_file(state, CALLS_FILE, "a vlm_calls chunk")).to_pylist()
            )
        return rows

    def _concept_rows(self) -> dict[tuple[str, int], dict[str, Any]]:
        out: dict[tuple[str, int], dict[str, Any]] = {}
        for sid in self._folder_sources():
            t = read_concepts(self.store, self._chain(sid)).to_pylist()
            for r in t:
                out[(sid, int(r["concept_ordinal"]))] = r
        return out

    def concept_keywords(self) -> dict[tuple[str, int], tuple[str, ...]]:
        return {k: tuple(r["keywords"]) for k, r in self._concept_rows().items()}

    def generated_concepts(self) -> frozenset[tuple[str, int]]:
        return frozenset(k for k, r in self._concept_rows().items() if r["keywords_source"] == GENERATED)

    def concept_folders(self) -> dict[tuple[str, int], tuple[str, str | None]]:
        return {k: (r["folder"], r.get("description")) for k, r in self._concept_rows().items()}

    def relations(self) -> Mapping[str, SourceRelations] | None:
        if self._relations is None:
            return None
        if self._rel_cache is None:
            self._rel_cache = {sid: self._relations(sid) for sid in self._folder_sources()}
        return self._rel_cache

    def verdicts(self) -> list[dict[str, Any]]:
        state = self.store.read_state(REVIEWS_STAGE, shard_id_for(REVIEWS_STAGE, ALL))
        if state is None:
            return []
        table = self.store.read_table(state, _need_file(state, REVIEWS_FILE, "agent_reviews"))
        if "content_id" not in table.column_names:
            raise DecisionInputError(
                f"{REVIEWS_FILE} has no `content_id` column (written before verdicts were bound to content): "
                "delete the `agent_reviews` shard and import the verdict files again"
            )
        return list(table.to_pylist())


def occurrence_key(occ: Mapping[str, str]) -> tuple[str, str]:
    return (occ["source_id"], occ["relative_path"])


__all__ = [
    "DecisionInputs",
    "ShardData",
    "ShardRef",
    "SourceRelations",
    "StorageDecisionInputs",
    "digest_parts",
    "occurrence",
    "occurrence_key",
    "rebuild_queue",
]
