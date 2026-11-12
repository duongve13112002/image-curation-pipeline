"""The nearest concepts of every concept by text embedding, never all pairs (R-032) and never a C x C matrix.

Below `concepts.tree.search.exact_below_concepts` the search is exact and blocked: one block of query rows against one
block of concept rows at a time, with a running top-K per row (a block holds `block_rows` squared floats). At or above
it the approximate FAISS index proposes the candidates and their scores are recomputed exactly; when the package is
absent the stage refuses instead of comparing all pairs.

Ties: the exact engine breaks equal scores by the lower concept ordinal (a full lexicographic order, no partial sort),
so a rerun gives the same neighbours. That is a requirement here and not a nicety: folders with the same keywords have
identical text vectors. S4's `_merge_topk` is not used for this reason (it breaks ties with `argpartition`) and
because `curation.dedup.search` imports `Corpus` and `DedupSettings` at module level."""

from __future__ import annotations

from typing import Any

import numpy as np
from numpy.typing import NDArray

from ..errors import ConceptsConfigError
from .settings import SearchSettings, TreeSettings

F32 = NDArray[np.float32]
I64 = NDArray[np.int64]
NO_NODE = -1  # protocol-bound: the padding id of a row that has fewer than k neighbours


def effective_k(n_concepts: int, neighbors: int) -> int:
    """Neighbours asked per concept: never more than the other concepts there are."""
    return max(0, min(neighbors, n_concepts - 1))


def _rank(scores: F32, ids: I64, k: int) -> tuple[F32, I64]:
    """The `k` best of every row in the order (score descending, id ascending); -inf entries are padding."""
    order = np.lexsort((ids, -scores), axis=-1)[:, :k]
    return np.take_along_axis(scores, order, axis=1), np.take_along_axis(ids, order, axis=1)


def _pad(scores: F32, ids: I64, k: int) -> tuple[F32, I64]:
    if scores.shape[1] < k:
        extra = k - scores.shape[1]
        scores = np.pad(scores, ((0, 0), (0, extra)), constant_values=-np.inf)
        ids = np.pad(ids, ((0, 0), (0, extra)), constant_values=NO_NODE)
    ids = np.where(np.isneginf(scores), NO_NODE, ids)
    return scores.astype(np.float32), ids.astype(np.int64)


def exact_neighbors(vectors: F32, k: int, block_rows: int) -> tuple[F32, I64]:
    """(scores, ids) of shape (C, k): the k nearest other concepts of every concept, best first."""
    n = int(vectors.shape[0])
    out_s = np.full((n, k), -np.inf, dtype=np.float32)
    out_i = np.full((n, k), NO_NODE, dtype=np.int64)
    if k == 0:
        return out_s, out_i
    # Scores are float64 products rounded to float32. Identical vectors (folders with the same keywords) must score
    # exactly alike or the tie rule breaks, and a float32 matrix product may differ in the last bit between two equal
    # rows or between two block shapes; a float64 product differs by about 1e-16, which the rounding to float32 hides
    # (it can show only for a value within 1e-16 of a float32 rounding boundary).
    for q0 in range(0, n, block_rows):
        q1 = min(q0 + block_rows, n)
        queries = vectors[q0:q1].astype(np.float64)
        best_s = np.zeros((q1 - q0, 0), dtype=np.float32)
        best_i = np.zeros((q1 - q0, 0), dtype=np.int64)
        for c0 in range(0, n, block_rows):
            c1 = min(c0 + block_rows, n)
            scores = (queries @ vectors[c0:c1].astype(np.float64).T).astype(np.float32)
            ids = np.broadcast_to(np.arange(c0, c1, dtype=np.int64), scores.shape)
            own = np.arange(q0, q1)[:, None] == ids
            scores = np.where(own, -np.inf, scores).astype(np.float32)  # a concept is not its own neighbour
            best_s, best_i = _rank(
                np.concatenate([best_s, scores], axis=1), np.concatenate([best_i, ids], axis=1), k
            )
        s, i = _pad(best_s, best_i, k)
        out_s[q0:q1], out_i[q0:q1] = s, i
    return out_s, out_i


def _import_faiss() -> Any:
    try:
        import faiss
    except ImportError as exc:
        raise ConceptsConfigError(
            "concepts.tree.search.method is faiss but the package `faiss` is not installed (faiss-cpu in the CPU "
            "profile); the source has at least concepts.tree.search.exact_below_concepts concepts, so the stage "
            "refuses instead of comparing all pairs"
        ) from exc
    return faiss


def approximate_neighbors(vectors: F32, k: int, search: SearchSettings) -> tuple[F32, I64]:
    """The same result shape from a FAISS index over inner product (the vectors are unit length). The index asks for
    k + 1 candidates (a concept finds itself, or an identical one), the candidates are rescored exactly and ordered
    like the exact engine, so only the recall of the candidate set is approximate."""
    n = int(vectors.shape[0])
    out_s = np.full((n, k), -np.inf, dtype=np.float32)
    out_i = np.full((n, k), NO_NODE, dtype=np.int64)
    if k == 0:
        return out_s, out_i
    faiss = _import_faiss()
    dim = int(vectors.shape[1])
    index = faiss.index_factory(dim, search.index_factory, faiss.METRIC_INNER_PRODUCT)
    if not index.is_trained:
        sample = vectors[np.unique(np.linspace(0, n - 1, min(search.train_rows, n)).astype(np.int64))]
        try:
            index.train(np.ascontiguousarray(sample))
        except RuntimeError as exc:
            raise ConceptsConfigError(
                f"concepts.tree.search.index.factory {search.index_factory!r} cannot be trained on {len(sample)} "
                f"concepts (concepts.tree.search.index.train_rows is {search.train_rows}): {exc}"
            ) from exc
    index.add(np.ascontiguousarray(vectors))
    try:
        faiss.ParameterSpace().set_index_parameter(index, "nprobe", search.nprobe)
    except RuntimeError as exc:  # raised for an index with no `nprobe` (Flat, HNSW)
        raise ConceptsConfigError(
            f"concepts.tree.search.index.factory {search.index_factory!r} has no nprobe parameter, so "
            "concepts.tree.search.index.nprobe would be ignored: use an IVF factory"
        ) from exc
    for q0 in range(0, n, search.block_rows):
        q1 = min(q0 + search.block_rows, n)
        _, found = index.search(np.ascontiguousarray(vectors[q0:q1]), min(k + 1, n))
        rows = np.arange(q0, q1)[:, None]
        ids = np.where((found < 0) | (found == rows), NO_NODE, found).astype(np.int64)
        safe = np.maximum(ids, 0)
        scores = np.einsum("qd,qkd->qk", vectors[q0:q1], vectors[safe]).astype(np.float32)  # exact rescoring
        scores = np.where(ids == NO_NODE, -np.inf, scores).astype(np.float32)
        s, i = _pad(*_rank(scores, ids, k), k)
        out_s[q0:q1], out_i[q0:q1] = s, i
    return out_s, out_i


def find_neighbors(vectors: F32, settings: TreeSettings) -> tuple[F32, I64, str]:
    """(scores, ids, engine name). The engine is chosen by the concept count against `exact_below_concepts`."""
    n = int(vectors.shape[0])
    k = effective_k(n, settings.neighbors)
    if settings.approximate(n):
        s, i = approximate_neighbors(vectors, k, settings.search)
        return s, i, engine_name(settings, n)
    s, i = exact_neighbors(vectors, k, settings.search.block_rows)
    return s, i, engine_name(settings, n)


def engine_name(settings: TreeSettings, n_concepts: int) -> str:
    """Names the engine and, for the approximate one, every value that changes its candidates (a stage hash input)."""
    if not settings.approximate(n_concepts):
        return "exact"
    s = settings.search
    return f"{s.method}:{s.index_factory}:nprobe={s.nprobe}:train_rows={s.train_rows}"
