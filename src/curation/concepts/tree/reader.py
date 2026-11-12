"""Read the committed tables of the concept tree, refusing anything that is not the current result.

`locate` finds the S3 shards the tree reads (concept text and concepts); `open_tree` also finds the pair shard and every
pair block and raises `ConceptsStale` at the first one that is missing or was written for other inputs, as
`open_chain` does for S3. The merged view that later stages use is `effective_relations`."""

from __future__ import annotations

from dataclasses import dataclass

import pyarrow as pa

from curation.storage import ShardState, Storage

from ..discover import SourceInput
from ..errors import ConceptsInputError, ConceptsStale
from ..inputs import committed, read_listed_table
from ..run import Prepared, concepts_plan, prepare_source, text_plan
from ..tables import FILE_CONCEPTS, STAGE_CONCEPTS, STAGE_TEXT
from .merge import merge_decisions
from .pairs import PAIRS_SCHEMA
from .plan import (
    ConceptInfo,
    TreeInputs,
    block_digest,
    block_shard_id,
    blocks_of,
    concept_infos,
    inputs_digest,
    pairs_digest,
    pairs_shard_id,
    pairs_stage_hash,
    relations_stage_hash,
    verdicts_shard_id,
    verdicts_stage_hash,
)
from .relations import (
    CALLS_SCHEMA,
    FILE_CALLS,
    FILE_PAIRS,
    FILE_RELATIONS,
    FILE_VERDICTS,
    RELATIONS_SCHEMA,
    STAGE_PAIRS,
    STAGE_RELATIONS,
    STAGE_VERDICTS,
    VERDICTS_SCHEMA,
    Decision,
)


@dataclass(frozen=True)
class TreeSource:
    """What the tree reads of one source: the committed S3 text and concepts shards and the concepts' text."""

    prep: Prepared
    text: ShardState
    concepts: ShardState
    infos: tuple[ConceptInfo, ...]
    digest: str  # `inputs_digest` of the infos

    @property
    def source_id(self) -> str:
        return self.prep.source.id

    @property
    def n_concepts(self) -> int:
        return len(self.infos)


def locate(store: Storage, inputs: TreeInputs, source: SourceInput) -> TreeSource:
    prep = prepare_source(store, inputs.settings, source)
    try:
        t_shard, t_digest = text_plan(prep)
        text = committed(store, STAGE_TEXT, t_shard, prep.hashes.text, t_digest)
        c_shard, c_digest = concepts_plan(prep, text.attempt_id)
        concepts = committed(store, STAGE_CONCEPTS, c_shard, prep.hashes.concepts, c_digest)
    except ConceptsStale as exc:
        raise ConceptsInputError(
            f"S3 is not current for source {source.id!r} ({exc}); run the concepts stage first"
        ) from exc
    table = read_listed_table(
        store, concepts, FILE_CONCEPTS, ["concept_ordinal", "folder", "keywords", "description"]
    )
    infos = tuple(concept_infos(table))
    return TreeSource(prep, text, concepts, infos, inputs_digest(infos))


@dataclass(frozen=True)
class TreeChain:
    src: TreeSource
    pairs: ShardState
    blocks: tuple[ShardState, ...]  # in block order
    n_pairs: int


def pairs_state(store: Storage, inputs: TreeInputs, src: TreeSource) -> ShardState:
    return committed(
        store,
        STAGE_PAIRS,
        pairs_shard_id(src.source_id),
        pairs_stage_hash(inputs.settings, inputs.tree, src.n_concepts),
        pairs_digest(src.text.attempt_id, src.digest),
    )


def open_tree(store: Storage, inputs: TreeInputs, source_id: str) -> TreeChain:
    """The current committed pair shard and every pair block of one source, or `ConceptsStale`."""
    source = next((s for s in inputs.settings.sources if s.id == source_id), None)
    if source is None:
        raise ConceptsInputError(f"source {source_id!r} is not a folder-mode source of the profile")
    src = locate(store, inputs, source)
    pairs = pairs_state(store, inputs, src)
    n_pairs = _rows(store, pairs, FILE_PAIRS)
    hash_ = relations_stage_hash(inputs)
    states = tuple(
        committed(
            store,
            STAGE_RELATIONS,
            block_shard_id(src.source_id, lo, hi),
            hash_,
            block_digest(pairs.attempt_id, src.digest, lo, hi),
        )
        for lo, hi in blocks_of(n_pairs, inputs.tree.pair_block)
    )
    return TreeChain(src, pairs, states, n_pairs)


def _rows(store: Storage, state: ShardState, name: str) -> int:
    from ..inputs import file_key

    with store.open_parquet(state, file_key(state, name)) as pf:
        return int(pf.metadata.num_rows)


def read_pairs(store: Storage, chain: TreeChain) -> pa.Table:
    return read_listed_table(store, chain.pairs, FILE_PAIRS).cast(PAIRS_SCHEMA)


def _concat(parts: list[pa.Table], schema: pa.Schema) -> pa.Table:
    return pa.concat_tables(parts).cast(schema) if parts else schema.empty_table()


def read_relations(store: Storage, chain: TreeChain) -> pa.Table:
    """`concept_relations` of every block (model rows), in pair order."""
    return _concat([read_listed_table(store, s, FILE_RELATIONS) for s in chain.blocks], RELATIONS_SCHEMA)


def read_calls(store: Storage, chain: TreeChain) -> pa.Table:
    """`concept_relation_calls`: one row per pair, with the status of its call."""
    return _concat([read_listed_table(store, s, FILE_CALLS) for s in chain.blocks], CALLS_SCHEMA)


def read_verdicts_checked(store: Storage, inputs: TreeInputs, src: TreeSource) -> tuple[pa.Table, int]:
    """(the current verdicts, the number of held verdict rows that are stale). Verdicts imported for other concept text
    or under another allowed set are never applied to the current pairs: they read as no verdicts, and their count is
    returned so the caller can say so. `import_verdicts` replaces the stale shard (an edit never strands the stage)."""
    state = store.read_state(STAGE_VERDICTS, verdicts_shard_id(src.source_id))
    if state is None:
        return VERDICTS_SCHEMA.empty_table(), 0
    table = read_listed_table(store, state, FILE_VERDICTS)
    if state.stage_hash != verdicts_stage_hash(inputs):
        return VERDICTS_SCHEMA.empty_table(), table.num_rows
    table = table.cast(VERDICTS_SCHEMA)
    if any(d != src.digest for d in set(table["inputs_digest"].to_pylist())):
        return VERDICTS_SCHEMA.empty_table(), table.num_rows
    return table, 0


def read_verdicts(store: Storage, inputs: TreeInputs, src: TreeSource) -> pa.Table:
    """The accumulated `concept_relation_verdicts` of the source: empty when none was imported, and also empty when the
    held ones are stale (`read_verdicts_checked` tells how many)."""
    return read_verdicts_checked(store, inputs, src)[0]


def effective_relations(
    store: Storage, inputs: TreeInputs, chain: TreeChain
) -> dict[tuple[int, int], Decision]:
    """pair (a, b), a < b -> the effective decision: the model row, then agent verdicts, then user verdicts."""
    verdicts = read_verdicts(store, inputs, chain.src)
    return merge_decisions(read_relations(store, chain), [verdicts])
