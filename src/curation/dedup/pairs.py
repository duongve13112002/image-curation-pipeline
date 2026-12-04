"""The pairs phase: for one block of query nodes, every candidate pair inside the search envelope with BOTH raw signals.

Two channels find candidates: multi-index hashing (the `dedup.candidate_search.hash_k` nearest hashes of each query
within `dedup.near_dup.start.phash_hamming_max`; the search inside the radius is exact, a query with more neighbours
than `hash_k` is counted as `hash_saturated`, `mih.py`) and the nearest-neighbour search (the `k` most similar descriptors at or above
`dedup.near_dup.start.sscd_cosine_min`, `search.py`). Each pair then gets the signal its channel did not measure, so a
pair found by one channel still carries the other's value: the thresholds of experiment A7 are applied later, on stored
values (R-002), and a pair that one signal alone supports can be stored as `possible` and never merged.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from .corpus import OK, Corpus
from .mih import MultiIndexHash, hamming
from .search import NO_NODE, Searcher, make_exact_searcher
from .settings import DedupSettings
from .tables import VIA_EMBEDDING, VIA_HASH

I64 = NDArray[np.int64]
F32 = NDArray[np.float32]


@dataclass
class PairBlock:
    a: I64  # a < b
    b: I64
    phash_dist: NDArray[np.int16]
    cos: F32  # NaN where a side has no usable descriptor
    via: NDArray[np.int8]
    meta: dict[str, int]
    sem_cos: F32 | None = (
        None  # T-CROP: cosine of the main-model embeddings (NaN: a side has none); None while off
    )


def pair_cosine(corpus: Corpus, a: I64, b: I64, chunk: int) -> F32:
    """Cosine of centred descriptors for each pair (float32); NaN when either side has no usable descriptor."""
    out = np.full(len(a), np.nan, dtype=np.float32)
    ok = (corpus.status[a] == OK) & (corpus.status[b] == OK)
    where = np.flatnonzero(ok)
    for lo in range(0, len(where), chunk):
        idx = where[lo : lo + chunk]
        out[idx] = (corpus.centered(a[idx]) * corpus.centered(b[idx])).sum(axis=1)
    return out


def compute_block(
    corpus: Corpus,
    nodes: I64,
    mih: MultiIndexHash,
    searcher: Searcher | None,
    settings: DedupSettings,
) -> PairBlock:
    budget = settings.block_rows * settings.block_rows  # the working-set unit of one block
    # Both directions: a per-query cap must see every neighbour of the query, so a pair is reached from each end and
    # stored once as (min, max). A query with more than `hash_k` neighbours keeps its nearest `hash_k` (ties: smaller
    # occurrence-path rank); a dropped pair is still stored when the embedding top-k holds it (its Hamming distance is computed below).
    qa, qb, _, hash_saturated = mih.query_capped(
        nodes, settings.start_phash_hamming_max, budget=budget, cap=settings.hash_k
    )
    ha, hb = np.minimum(qa, qb), np.maximum(qa, qb)
    ea = np.zeros(0, dtype=np.int64)
    eb = np.zeros(0, dtype=np.int64)
    queries = nodes[corpus.status[nodes] == OK]
    saturated = 0
    if searcher is not None and len(queries):
        scores, neigh = searcher.search(queries, settings.k + 1)
        rows = np.repeat(queries[:, None], neigh.shape[1], axis=1)
        hit = (neigh != NO_NODE) & (neigh != rows) & (scores >= settings.start_sscd_cosine_min)
        saturated = int(
            (hit.sum(axis=1) >= settings.k).sum()
        )  # k neighbours all inside the envelope: some may be missed
        ea, eb = np.minimum(rows[hit], neigh[hit]), np.maximum(rows[hit], neigh[hit])
    if ha.size + ea.size == 0:
        empty = np.zeros(0, dtype=np.int64)
        return PairBlock(
            empty,
            empty,
            np.zeros(0, dtype=np.int16),
            np.zeros(0, dtype=np.float32),
            np.zeros(0, dtype=np.int8),
            {
                "queries": int(len(queries)),
                "hash_queries": int(len(nodes)),
                "saturated": saturated,
                "hash_saturated": hash_saturated,
                "hash_pairs": 0,
                "embedding_pairs": 0,
                "pairs": 0,
            },
            sem_cos=np.zeros(0, dtype=np.float32) if settings.crop_enabled else None,
        )
    key = np.column_stack((np.concatenate((ha, ea)), np.concatenate((hb, eb))))
    via = np.concatenate(
        [np.full(len(ha), VIA_HASH, dtype=np.int8), np.full(len(ea), VIA_EMBEDDING, dtype=np.int8)]
    )
    unique, inverse = np.unique(key, axis=0, return_inverse=True)
    merged = np.zeros(len(unique), dtype=np.int8)
    np.bitwise_or.at(merged, inverse, via)
    a, b = unique[:, 0], unique[:, 1]
    return PairBlock(
        a,
        b,
        hamming(corpus.phash[a], corpus.phash[b]).astype(np.int16),
        pair_cosine(corpus, a, b, settings.block_rows),
        merged,
        {
            "queries": int(len(queries)),
            "hash_queries": int(len(nodes)),
            "saturated": saturated,
            "hash_saturated": hash_saturated,
            "hash_pairs": int(len(ha)),
            "embedding_pairs": int(len(ea)),
            "pairs": int(len(a)),
        },
        sem_cos=corpus.semantic_cosine(a, b, settings.block_rows) if settings.crop_enabled else None,
    )


def recall_probe(
    corpus: Corpus, space: I64, approximate: Searcher, settings: DedupSettings
) -> tuple[I64, I64, I64]:
    """Re-run `recall_probe.queries` seeded queries through the exact engine and count how many of their true
    neighbours at or above the envelope cosine the approximate engine also returned: (query, true, found) arrays. The
    exact work is queries x space, a sample, never all pairs."""
    rng = np.random.default_rng(settings.recall_seed)
    count = min(settings.recall_queries, len(space))
    queries = np.sort(rng.choice(space, size=count, replace=False)).astype(np.int64)
    exact = make_exact_searcher(corpus, space, settings)
    k = settings.k + 1
    s_true, n_true = exact.search(queries, k)
    s_apx, n_apx = approximate.search(queries, k)
    truth = np.zeros(count, dtype=np.int64)
    found = np.zeros(count, dtype=np.int64)
    for i, q in enumerate(queries):
        want = {
            int(n)
            for n, s in zip(n_true[i], s_true[i], strict=True)
            if n != NO_NODE and n != q and s >= settings.start_sscd_cosine_min
        }
        got = {int(n) for n in n_apx[i] if n != NO_NODE}
        truth[i], found[i] = len(want), len(want & got)
    return queries, truth, found
