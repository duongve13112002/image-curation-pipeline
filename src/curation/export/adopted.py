"""Provenance of a mixed corpus (T-ADOPTSTALE, decision 265): which listed stages kept shards made under another config.

A stage listed in `runtime.adopt_stale_config` keeps committed shards whose stage hash differs from the current one (only
their `config` component differs). The manifest then comes from a mix of configurations, and the report must say so, or it
would look like a single-config run. `provenance` counts, per listed stage and from the committed states at S9 time, the
shards whose state hash is not the current hash (`stale`) and those that are (`new`); `collect` reads those states from the
stage's own readers. With no listed stage nothing here runs and the report and digest are those of a run without the key."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from curation.storage import ShardState, Storage

REPORT_KEY = "adopted_stale_config"  # protocol-bound: the report key (contracts/README.md#manifest-s9)


@dataclass(frozen=True, slots=True)
class StageStates:
    """The committed states of the current shards of one listed stage, and the stage hash of the current profile."""

    current_hash: str
    states: tuple[ShardState, ...]


def provenance(listed: Mapping[str, StageStates]) -> dict[str, dict[str, Any]]:
    """Per listed stage: `stale_shards`, `new_shards`, the distinct stale stage hashes (sorted) and the current one."""
    out: dict[str, dict[str, Any]] = {}
    for stage in sorted(listed):
        current = listed[stage]
        stale = [s for s in current.states if s.stage_hash != current.current_hash]
        out[stage] = {
            "stale_shards": len(stale),
            "new_shards": len(current.states) - len(stale),
            "stale_stage_hashes": sorted({s.stage_hash for s in stale}),
            "current_stage_hash": current.current_hash,
        }
    return out


def collect(store: Storage, listed: Sequence[str], decode: Any, concepts: Any) -> dict[str, StageStates]:
    """Read the states of the current shards of every stage in `listed` (`decode` is a `DecodeSettings`, `concepts` a
    `ConceptsSettings`, which carries the S2 settings). A stage that is not current raises its own stale error."""
    from curation.concepts import open_chain
    from curation.concepts.plan import stage_hash
    from curation.concepts.tables import STAGE_SCORES
    from curation.decode import STAGE as DECODE
    from curation.decode import read_index
    from curation.decode.run import stage_hash_of as decode_hash
    from curation.gpu_pass import stage_hash_of as gpu_hash
    from curation.gpu_pass.plan import STAGE as GPU
    from curation.gpu_pass.plan import plan_jobs

    out: dict[str, StageStates] = {}
    for stage in listed:
        states: list[ShardState] = []
        if stage == DECODE:
            for spec in decode.sources:
                for entry in read_index(store, spec.id):
                    states.append(_state(store, DECODE, entry.shard_id))
            out[stage] = StageStates(decode_hash(decode), tuple(states))
        elif stage == GPU:
            for job in plan_jobs(store, concepts.gpu):
                states.append(_state(store, GPU, job.shard_id))
            out[stage] = StageStates(gpu_hash(concepts.gpu), tuple(states))
        elif stage == STAGE_SCORES:
            for source in concepts.sources:
                states += open_chain(store, concepts, source.id).scores
            out[stage] = StageStates(stage_hash(concepts, STAGE_SCORES), tuple(states))
        else:
            raise ValueError(f"{stage!r} is not an adoptable stage")
    return out


def _state(store: Storage, stage: str, shard: str) -> ShardState:
    state = store.read_state(stage, shard)
    if state is None:
        raise LookupError(f"no state of shard {shard} of stage {stage}")
    return state
