"""Read the committed S3 tables of a source, refusing anything that is not the current result.

`open_chain` recomputes what the run computed (S2 shards, discovery, queries, statistics blocks) and finds every shard
again from storage; a missing shard, or one written under another stage hash or for other inputs, raises
`ConceptsStale` (as `GpuPassStale` does for S2), so a run interrupted between two model revisions or two concept-file
versions is never mixed. The check reads the state files and does not use `Storage.resume_check`, which also answers
"not done" when `runtime.resume` is false (a rerun policy) and must not make finished tables unreadable."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pyarrow as pa

from curation.storage import Storage

from .discover import SourceInput
from .errors import ConceptsInputError
from .inputs import ShardRef, file_key, read_listed_table
from .run import Chain, current_chain, prepare_source
from .settings import ConceptsSettings
from .tables import (
    FILE_CONCEPT_STATS,
    FILE_CONCEPTS,
    FILE_HEALTH,
    FILE_KEYWORD_SCORES,
    FILE_KEYWORD_STATS,
    FILE_PROTOTYPES,
    FILE_REPORT,
    FILE_SCORES,
    FILE_TEXT,
    SPACE_CONCEPT,
)


def open_chain(store: Storage, settings: ConceptsSettings, source_id: str) -> Chain:
    """The current committed shards of one folder-mode source, or `ConceptsStale`."""
    source: SourceInput | None = next((s for s in settings.sources if s.id == source_id), None)
    if source is None:
        raise ConceptsInputError(f"source {source_id!r} is not a folder-mode source of the profile")
    return current_chain(store, settings, prepare_source(store, settings, source))


def read_concepts(store: Storage, chain: Chain) -> pa.Table:
    return read_listed_table(store, chain.concepts, FILE_CONCEPTS)


def read_prototypes(store: Storage, chain: Chain) -> pa.Table:
    return read_listed_table(store, chain.concepts, FILE_PROTOTYPES)


def read_concept_text(store: Storage, chain: Chain) -> pa.Table:
    return read_listed_table(store, chain.text, FILE_TEXT)


def read_report(store: Storage, chain: Chain) -> dict[str, Any]:
    key = file_key(chain.concepts, FILE_REPORT)
    with store.open_listed(chain.concepts, key) as handle:
        data = json.loads(handle.read().decode("utf-8"))
    assert isinstance(data, dict)
    return data


def read_concept_stats(store: Storage, chain: Chain) -> pa.Table:
    """`concept_stats` of every block, in ordinal order."""
    parts = [
        read_listed_table(store, state, FILE_CONCEPT_STATS)
        for state, block in zip(chain.stats, chain.ctx.stats, strict=True)
        if block.space == SPACE_CONCEPT
    ]
    return pa.concat_tables(parts) if parts else pa.table({})


def read_keyword_stats(store: Storage, chain: Chain) -> pa.Table:
    parts = [
        read_listed_table(store, state, FILE_KEYWORD_STATS)
        for state, block in zip(chain.stats, chain.ctx.stats, strict=True)
        if block.space != SPACE_CONCEPT
    ]
    return pa.concat_tables(parts) if parts else pa.table({})


def read_concept_scores(store: Storage, chain: Chain) -> Iterator[tuple[ShardRef, pa.Table]]:
    """(S2 shard, `concept_scores` of that shard) in listing order; a content in several shards has a row in each."""
    for ref, state in zip(chain.ctx.refs, chain.scores, strict=True):
        yield ref, read_listed_table(store, state, FILE_SCORES)


def read_keyword_scores(store: Storage, chain: Chain) -> Iterator[tuple[ShardRef, pa.Table]]:
    for ref, state in zip(chain.ctx.refs, chain.scores, strict=True):
        yield ref, read_listed_table(store, state, FILE_KEYWORD_SCORES)


def read_folder_health(store: Storage, chain: Chain) -> pa.Table:
    return read_listed_table(store, chain.health, FILE_HEALTH)
