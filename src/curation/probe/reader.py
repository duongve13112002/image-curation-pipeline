"""S6's reader of the probe (T-032): per folder-mode source, the out-of-fold logit of every (content, own concept) pair,
read only when the plan and every block are committed for the current inputs and settings (`ProbeStale` otherwise:
rerun `score`). Memory: one entry per scored pair of the source (about 100 bytes each), read once per source."""

from __future__ import annotations

import threading
from collections.abc import Mapping
from types import MappingProxyType

from curation.concepts.inputs import read_listed_table
from curation.concepts.settings import ConceptsSettings
from curation.dedup import current_clusters
from curation.dedup.settings import DedupSettings
from curation.storage import Storage

from .errors import ProbeStale
from .run import source_inputs
from .settings import ProbeSettings
from .stage import SourceInputs, block_digest, blocks_of
from .tables import FILE_SCORES, STAGE_BLOCK, STAGE_PLAN, block_shard_id, digest_of, plan_shard_id, stage_hash

RERUN = "run `python -m curation score` (it resumes finished stages), then route again"


class ProbeScores:
    """The probe evidence S6 reads (`StorageInputs.probe`). `digest(source_id)` is an input digest part of that
    source's routing shards; `logits(source_id)` the pairs."""

    def __init__(
        self, store: Storage, concepts: ConceptsSettings, probe: ProbeSettings, dedup: DedupSettings
    ) -> None:
        self._store, self._concepts, self._probe, self._dedup = store, concepts, probe, dedup
        self.stage_hash = stage_hash(concepts.main.identity(), probe.stage_view())
        self._clusters: str | None = None
        self._states: dict[str, list[tuple[str, str]]] = {}
        self._logits: dict[str, Mapping[tuple[str, int], float | None]] = {}
        self._lock = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}

    def _src(self, source_id: str) -> SourceInputs:
        if self._clusters is None:
            with self._lock:
                if self._clusters is None:
                    self._clusters = current_clusters(self._store, self._dedup).attempt_id
        return source_inputs(self._store, self._concepts, source_id, self._clusters)

    def _blocks(self, source_id: str) -> list[tuple[str, str]]:
        """(shard, attempt) of the plan and every block, each checked against the current hash and digest."""
        if source_id in self._states:
            return self._states[source_id]
        src = self._src(source_id)
        pshard = plan_shard_id(source_id)
        plan = self._store.read_state(STAGE_PLAN, pshard)
        if plan is None or plan.stage_hash != self.stage_hash or plan.input_digest != src.plan_digest():
            raise ProbeStale(f"the probe plan of source {source_id!r} is not current; {RERUN}")
        out = [(pshard, plan.attempt_id)]
        for lo, hi in blocks_of(src.ordinals, self._probe.concept_block):
            shard = block_shard_id(source_id, lo, hi)
            state = self._store.read_state(STAGE_BLOCK, shard)
            if (
                state is None
                or state.stage_hash != self.stage_hash
                or state.input_digest != block_digest(plan.attempt_id, src.ordinals, lo, hi)
            ):
                raise ProbeStale(f"probe block {lo}-{hi} of source {source_id!r} is not current; {RERUN}")
            out.append((shard, state.attempt_id))
        self._states[source_id] = out
        return out

    def digest(self, source_id: str) -> str:
        return digest_of("probe", self.stage_hash, *(a for _, a in self._blocks(source_id)))

    def logits(self, source_id: str) -> Mapping[tuple[str, int], float | None]:
        """The pairs of the source, read from its blocks once per reader (RV2-5): every routing shard of the source,
        on any S6 worker thread, shares the one read-only mapping instead of reading every block again."""
        with self._lock:  # one lock per source, so two sources still read their blocks at the same time
            lock = self._locks.setdefault(source_id, threading.Lock())
        with lock:
            pairs = self._logits.get(source_id)
            if pairs is None:
                pairs = self._logits[source_id] = MappingProxyType(self._read_logits(source_id))
            return pairs

    def _read_logits(self, source_id: str) -> dict[tuple[str, int], float | None]:
        out: dict[tuple[str, int], float | None] = {}
        for shard, attempt in self._blocks(source_id)[1:]:
            state = self._store.read_state(STAGE_BLOCK, shard)
            if state is None or state.attempt_id != attempt:
                raise ProbeStale(f"probe block {shard} changed while S6 read it; {RERUN}")
            t = read_listed_table(self._store, state, FILE_SCORES, ["concept_ordinal", "content_id", "logit"])
            cols = (t["concept_ordinal"].to_pylist(), t["content_id"].to_pylist(), t["logit"].to_pylist())
            for o, c, v in zip(*cols, strict=True):
                out[(c, int(o))] = None if v is None else float(v)
        return out
