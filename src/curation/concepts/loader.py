"""Load the committed source-level results of S3 (text vectors, concepts, prototypes, statistics) into arrays. Every
shard is checked against the stage hash and input digest the context names, so a worker or a reader never mixes results
of two runs (`ConceptsStale`). The loaded arrays are a cache keyed by the shards' attempt ids, never a result."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pyarrow as pa

from curation.storage import Storage

from .errors import ConceptsStale
from .inputs import committed, file_key, read_listed_table
from .plan import SourceContext, StatsBlock
from .queries import KIND_KEYWORD, keyword_text, text_hash
from .settings import ConceptsSettings
from .tables import (
    FILE_CONCEPT_STATS,
    FILE_CONCEPTS,
    FILE_KEYWORD_STATS,
    FILE_PROTOTYPES,
    FILE_TEXT,
    SPACE_CONCEPT,
    STAGE_CONCEPTS,
    STAGE_STATS,
    STAGE_TEXT,
    vectors_of,
)


@dataclass(frozen=True, slots=True)
class TextData:
    concept_mats: list[
        np.ndarray
    ]  # one (C, d) matrix per query kind (max pooling) or one pooled matrix (mean)
    keyword_mat: np.ndarray  # (W, d), one row per distinct keyword text, in the order of the stored rows
    keyword_hashes: tuple[str, ...]
    attempt_id: str


def pool_mats(by_kind: dict[str, np.ndarray], pooling: str) -> list[np.ndarray]:
    """`max`: the per-kind matrices (the score is the best of them). `mean`: the L2-normalised mean of a concept's
    query vectors, one matrix."""
    if pooling == "max":
        return [by_kind[k] for k in sorted(by_kind)]
    total = np.sum([by_kind[k] for k in sorted(by_kind)], axis=0, dtype=np.float64)
    norm = np.linalg.norm(total, axis=1, keepdims=True)
    norm[norm == 0] = 1.0  # unreachable for unit vectors that do not cancel exactly; keeps the row finite
    return [(total / norm).astype(np.float32)]


def load_text(store: Storage, settings: ConceptsSettings, ctx: SourceContext) -> TextData:
    state = committed(store, STAGE_TEXT, ctx.text[0], ctx.hashes.text, ctx.text[1])
    table = read_listed_table(store, state, FILE_TEXT)
    dim = int(settings.text.output_dim or 0)
    vectors = vectors_of(table["vector"], dim)
    kinds = table["kind"].to_pylist()
    ordinals = table["concept_ordinal"].to_pylist()
    hashes = table["text_hash"].to_pylist()
    by_kind: dict[str, np.ndarray] = {}
    kw_rows: list[int] = []
    for i, (kind, ordinal) in enumerate(zip(kinds, ordinals, strict=True)):
        if kind == KIND_KEYWORD:
            kw_rows.append(i)
            continue
        if kind not in by_kind:
            by_kind[kind] = np.zeros((ctx.n_concepts, dim), np.float32)
        by_kind[kind][ordinal] = vectors[i]
    if len(by_kind) == 0 or any(not np.any(m, axis=1).all() for m in by_kind.values()):
        raise ConceptsStale("concept_text lacks a vector for some concept")
    if len(kw_rows) != ctx.n_keywords:
        raise ConceptsStale(
            f"concept_text holds {len(kw_rows)} keyword texts, the context says {ctx.n_keywords}"
        )
    return TextData(
        pool_mats(by_kind, settings.pooling),
        vectors[kw_rows],
        tuple(hashes[i] for i in kw_rows),
        state.attempt_id,
    )


@dataclass(frozen=True, slots=True)
class ConceptData:
    folders: list[str]  # by ordinal
    keywords: list[list[str]]  # by ordinal, verbatim
    folder_to_ordinal: dict[str, int]
    proto_sums: np.ndarray  # (C, d) float64
    proto_counts: np.ndarray  # (C,) int64
    attempt_id: str


def load_concepts(store: Storage, settings: ConceptsSettings, ctx: SourceContext) -> ConceptData:
    state = committed(store, STAGE_CONCEPTS, ctx.concepts[0], ctx.hashes.concepts, ctx.concepts[1])
    table = read_listed_table(store, state, FILE_CONCEPTS, ["concept_ordinal", "folder", "keywords"])
    order = np.argsort(np.asarray(table["concept_ordinal"].to_pylist(), dtype=np.int64), kind="stable")
    folders_raw: list[str] = table["folder"].to_pylist()
    keywords_raw: list[list[str]] = table["keywords"].to_pylist()
    folders = [folders_raw[i] for i in order]
    keywords = [keywords_raw[i] for i in order]
    if len(folders) != ctx.n_concepts:
        raise ConceptsStale(f"concepts holds {len(folders)} rows, the context says {ctx.n_concepts}")
    protos = read_listed_table(store, state, FILE_PROTOTYPES)
    p_order = np.argsort(np.asarray(protos["concept_ordinal"].to_pylist(), dtype=np.int64), kind="stable")
    dim = int(settings.main.output_dim or 0)
    sums = vectors_of(protos["vector_sum"], dim, np.float64)[p_order]
    counts = np.asarray(protos["n_images"].to_pylist(), dtype=np.int64)[p_order]
    return ConceptData(
        folders, keywords, {f: i for i, f in enumerate(folders)}, sums, counts, state.attempt_id
    )


@dataclass(frozen=True, slots=True)
class StatsData:
    concept_median: np.ndarray
    concept_mad: np.ndarray
    keyword_median: np.ndarray
    keyword_mad: np.ndarray
    attempts: tuple[str, ...]  # the blocks' attempt ids, in block order


def load_stats(store: Storage, ctx: SourceContext) -> StatsData:
    c_med = np.full(ctx.n_concepts, np.nan)
    c_mad = np.full(ctx.n_concepts, np.nan)
    k_med = np.full(ctx.n_keywords, np.nan)
    k_mad = np.full(ctx.n_keywords, np.nan)
    attempts: list[str] = []
    for block in ctx.stats:
        state = committed(store, STAGE_STATS, block.shard_id, ctx.hashes.stats, block.input_digest)
        attempts.append(state.attempt_id)
        _fill(store, state, block, c_med, c_mad, k_med, k_mad)
    if np.isnan(c_med).any() or np.isnan(k_med).any():
        raise ConceptsStale("the statistics blocks do not cover every concept and keyword")
    return StatsData(c_med, c_mad, k_med, k_mad, tuple(attempts))


def _fill(
    store: Storage,
    state: object,
    block: StatsBlock,
    c_med: np.ndarray,
    c_mad: np.ndarray,
    k_med: np.ndarray,
    k_mad: np.ndarray,
) -> None:
    from curation.storage import ShardState

    assert isinstance(state, ShardState)
    name = FILE_CONCEPT_STATS if block.space == SPACE_CONCEPT else FILE_KEYWORD_STATS
    table: pa.Table = store.read_table(state, file_key(state, name))
    med = np.asarray(table["median"].to_pylist(), dtype=np.float64)
    mad = np.asarray(table["mad"].to_pylist(), dtype=np.float64)
    if len(med) != block.hi - block.lo:
        raise ConceptsStale(
            f"stats block {block.shard_id} holds {len(med)} rows, expected {block.hi - block.lo}"
        )
    if block.space == SPACE_CONCEPT:
        ordinals = np.asarray(table["concept_ordinal"].to_pylist(), dtype=np.int64)
        c_med[ordinals] = med
        c_mad[ordinals] = mad
    else:
        k_med[block.lo : block.hi] = med
        k_mad[block.lo : block.hi] = mad


def keyword_index_of(
    settings: ConceptsSettings, text: TextData, keywords: list[list[str]]
) -> list[list[int]]:
    """For every concept, the row of each of its keywords in `text.keyword_mat` (a keyword shared by several folders
    is one row)."""
    row_of = {h: i for i, h in enumerate(text.keyword_hashes)}
    return [[row_of[text_hash(keyword_text(k, settings.query_text))] for k in ks] for ks in keywords]
