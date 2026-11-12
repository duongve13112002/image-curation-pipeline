"""Retrieval ranks of the A4 bake-off from stored vectors (no model, no GPU): an image against the distinct keyword
texts, and an image against the concepts under a query form (which query kinds, how they are pooled)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

POOLINGS = (
    "max",
    "mean",
)  # protocol-bound: the same two forms as `embedding.query_pooling` (contracts/README.md S3)


def _unit(v: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(v, axis=-1, keepdims=True)
    if np.any(norms == 0):
        raise ValueError("a zero vector cannot be ranked")
    out: np.ndarray = v / norms
    return out


def ranks_of(scores: np.ndarray, own: np.ndarray) -> np.ndarray:
    """1-based rank of column `own[i]` in row i of `scores` (1 + the number of columns with a strictly higher score)."""
    if scores.ndim != 2 or own.shape != (scores.shape[0],):
        raise ValueError("scores must be (n, m) and own one column per row")
    own_scores = scores[np.arange(scores.shape[0]), own]
    ranks: np.ndarray = 1 + (scores > own_scores[:, None]).sum(axis=1)
    return ranks


def keyword_ranks(
    images: np.ndarray,
    keyword_vectors: np.ndarray,
    own_keyword: np.ndarray,
    excluded: Sequence[Sequence[int]] | None = None,
) -> np.ndarray:
    """Rank of the keyword that belongs to each (image, keyword) unit among every distinct keyword text. `images` holds
    one row per unit; `own_keyword` the row of `keyword_vectors` of that unit's keyword. `excluded[i]` (T-020b) lists
    keyword rows that do not compete for unit i (the image's other gold keywords); the own row is never excluded."""
    scores = _unit(images.astype(np.float32)) @ _unit(keyword_vectors.astype(np.float32)).T
    if excluded is not None:
        if len(excluded) != scores.shape[0]:
            raise ValueError("excluded must hold one list per unit")
        for i, cols in enumerate(excluded):
            drop = [c for c in cols if c != own_keyword[i]]
            if drop:
                scores[i, drop] = -np.inf
    return ranks_of(scores, own_keyword)


def concept_scores(
    images: np.ndarray, per_kind: Mapping[str, np.ndarray], kinds: Sequence[str], pooling: str
) -> np.ndarray:
    """(n, concepts) scores under one query form. `per_kind[kind]` is `(concepts, dim)`. `max`: the best score over the
    kinds; `mean`: the score against the re-normalised mean of the unit vectors (as S3 pools, contracts/README.md)."""
    if pooling not in POOLINGS:
        raise ValueError(f"pooling must be one of {list(POOLINGS)}, got {pooling!r}")
    if not kinds or any(k not in per_kind for k in kinds):
        raise ValueError(f"query kinds {list(kinds)} are not all present in {sorted(per_kind)}")
    img = _unit(images.astype(np.float32))
    stack = np.stack([_unit(per_kind[k].astype(np.float32)) for k in kinds])  # (kinds, concepts, dim)
    if pooling == "max":
        scored: np.ndarray = np.max(np.einsum("nd,kcd->knc", img, stack), axis=0)
        return scored
    pooled = _unit(stack.mean(axis=0))
    out: np.ndarray = img @ pooled.T
    return out


def hits(ranks: np.ndarray, k: int) -> np.ndarray:
    """1.0 where the own item is within the top k, else 0.0 (float, so it feeds the paired bootstrap directly)."""
    if k < 1:
        raise ValueError("k must be >= 1")
    out: np.ndarray = (ranks <= k).astype(np.float64)
    return out
