"""The clusters phase: a pure function of the stored pairs and the fitted thresholds (R-002).

Edge kinds. A pair is `near` when BOTH signals pass (hash distance at most `phash_hamming_max` and centred cosine at
least `sscd_cosine_min`), `possible` when exactly one passes; a pair with neither passes is not an edge. Only `near`
edges merge, by union-find (`unionfind.py`); a `possible` edge is stored and never merged (R-001, R-003).

Chaining guard. A component with more distinct `content_id` nodes than `max_cluster_size` is suspect (the paper behind
N001 saw one of 824,599 items). The member nearest to the component's centroid is its approximate medoid, found in
O(M d); members with cosine to it below `medoid_cosine_min` are split off as singletons; the kept members are
re-clustered over the `near` edges among them only, and a part that is still over the cap is dissolved into singletons.
Nothing is deleted: every node keeps a cluster (R-001), and the table says which guard touched it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray

from .corpus import Corpus
from .search import _duplicate_canonicals, _path_ranks
from .unionfind import UnionFind

I64 = NDArray[np.int64]
F32 = NDArray[np.float32]

G_NONE, G_KEPT, G_SPLIT, G_DISSOLVED = 0, 1, 2, 3


@dataclass
class Thresholds:
    phash_hamming_max: int
    sscd_cosine_min: float
    max_cluster_size: int
    medoid_cosine_min: float
    # T-CROP (decision 213): the fitted crop band; None while the option is off (then no crop edge exists)
    crop_sscd_cosine_min: float | None = None
    crop_semantic_cosine_min: float | None = None


@dataclass
class ClusterResult:
    labels: I64  # cluster label of every node: the smallest node of its cluster
    guard: NDArray[np.int8]
    stats: dict[str, int] = field(default_factory=dict)


def signal_masks(
    dist: NDArray[Any], cos: NDArray[Any], phash_hamming_max: int, sscd_cosine_min: float
) -> tuple[NDArray[np.bool_], NDArray[np.bool_]]:
    """(hash passes, cosine passes) of every stored pair against one pair of bounds. The one definition of "a signal
    passes", shared by S4 (the near bounds), S5 (the possible-duplicate band) and the fit of both (`fit/dedup.py`)."""
    hash_ok = dist <= phash_hamming_max
    with np.errstate(invalid="ignore"):
        emb_ok = cos >= sscd_cosine_min  # NaN (no usable descriptor) compares False
    return hash_ok, emb_ok


def edge_masks(
    dist: NDArray[np.int16], cos: F32, t: Thresholds
) -> tuple[NDArray[np.bool_], NDArray[np.bool_]]:
    """(near, possible) masks over the stored pairs."""
    hash_ok, emb_ok = signal_masks(dist, cos, t.phash_hamming_max, t.sscd_cosine_min)
    return hash_ok & emb_ok, hash_ok ^ emb_ok


def crop_mask(
    cos: NDArray[Any],
    sem: NDArray[Any] | None,
    near: NDArray[np.bool_],
    sscd_min: float | None,
    sem_min: float | None,
) -> NDArray[np.bool_]:
    """The crop edges (T-CROP, decision 213): a pair that is not `near` whose SSCD cosine AND main-model embedding
    cosine both reach the fitted band, whatever its pHash distance (a crop breaks the pHash). Two signals must agree
    (R-001): one signal alone is never an edge. NaN (a side has no descriptor or no embedding) compares False. The one
    definition, shared by S4 and the fit (`fit/dedup.py`); with no band or no semantic cosine there is no crop edge."""
    if sem is None or sscd_min is None or sem_min is None:
        return np.zeros(len(cos), dtype=np.bool_)
    with np.errstate(invalid="ignore"):
        both: NDArray[np.bool_] = (cos >= sscd_min) & (sem >= sem_min)
    return both & ~near


def cluster(
    corpus: Corpus, a: I64, b: I64, near: NDArray[np.bool_], t: Thresholds, block_rows: int
) -> ClusterResult:
    na, nb = a[near], b[near]
    uf = UnionFind(corpus.n)
    uf.union_batch(na, nb)
    return cluster_from_labels(corpus, uf.labels(), na, nb, t, block_rows)


def cluster_from_labels(
    corpus: Corpus, labels: I64, na: I64, nb: I64, t: Thresholds, block_rows: int
) -> ClusterResult:
    """The guard over components that are already merged: `labels` is the union-find of the `near` edges (the stage
    unions them block by block as it reads the pairs) and `na`, `nb` are those edges, needed to re-cluster the kept
    members of a suspect component."""
    n = corpus.n
    sizes = np.bincount(labels, minlength=n)
    over_nodes = np.flatnonzero(sizes[labels] > t.max_cluster_size)
    guard = np.zeros(n, dtype=np.int8)
    stats = {"oversize_components": 0, "split_off": 0, "dissolved": 0, "kept_after_guard": 0}
    if over_nodes.size == 0:
        return ClusterResult(labels, guard, stats)

    final = labels.copy()
    final[over_nodes] = over_nodes  # until proven otherwise every member of a suspect component stands alone
    order = np.argsort(labels[over_nodes], kind="stable")
    grouped = over_nodes[order]
    roots, starts = np.unique(labels[grouped], return_index=True)
    stats["oversize_components"] = len(roots)
    kept = np.zeros(n, dtype=bool)
    for lo, hi in zip(starts, [*starts[1:], len(grouped)], strict=True):
        members = grouped[lo:hi]
        medoid_vec = _approximate_medoid(corpus, members, block_rows)
        cos_to_medoid = cosine_to(corpus, members, medoid_vec, block_rows)
        kept[members[cos_to_medoid >= t.medoid_cosine_min]] = True
    guard[over_nodes] = G_SPLIT
    inside = kept[na] & kept[nb]
    sub = UnionFind(n)
    sub.union_batch(na[inside], nb[inside])
    sub_labels = sub.labels()
    kept_nodes = np.flatnonzero(kept)
    sub_sizes = np.bincount(sub_labels[kept_nodes], minlength=n)
    size = sub_sizes[sub_labels[kept_nodes]]
    # a kept node alone after the split (its bridges went) stands alone and stays `split_off`
    guard[kept_nodes[size > t.max_cluster_size]] = G_DISSOLVED
    merged = kept_nodes[(size > 1) & (size <= t.max_cluster_size)]
    guard[merged] = G_KEPT
    final[merged] = sub_labels[merged]
    stats["split_off"] = int((guard[over_nodes] == G_SPLIT).sum())
    stats["dissolved"] = int((guard[over_nodes] == G_DISSOLVED).sum())
    stats["kept_after_guard"] = int((guard[over_nodes] == G_KEPT).sum())
    return ClusterResult(final, guard, stats)


def _approximate_medoid(corpus: Corpus, members: I64, block_rows: int) -> F32:
    """The descriptor of the member nearest the component's centroid (O(M d), never all pairs inside the component)."""
    paths = corpus.raw.min_path if corpus.raw.min_path is not None else corpus.raw.first_path

    def key(node: int) -> tuple[str, str]:
        return paths[int(node)], corpus.content_ids[int(node)]

    total = np.zeros(corpus.vectors.shape[1], dtype=np.float64)
    for lo in range(0, len(members), block_rows):
        total += corpus.centered(members[lo : lo + block_rows]).astype(np.float64).sum(axis=0)
    norm = float(np.linalg.norm(total))
    if norm == 0.0:  # no centroid direction: the smallest path stands in
        first: F32 = corpus.centered(np.array([min(members, key=key)], dtype=np.int64))[0]
        return first
    centroid = (total / norm).astype(np.float32)
    duplicate = _duplicate_canonicals(corpus, members, block_rows, _path_ranks(corpus))
    canonical_scores: dict[int, float] = {}
    for lo in range(0, len(members), block_rows):
        part = members[lo : lo + block_rows]
        if any(duplicate.get(int(n)) == int(n) for n in part):
            scores = corpus.centered(part) @ centroid
            canonical_scores.update(
                {int(n): float(scores[j]) for j, n in enumerate(part) if duplicate.get(int(n)) == int(n)}
            )
    best, best_cos = members[0], -np.inf
    for lo in range(0, len(members), block_rows):
        part = members[lo : lo + block_rows]
        cos = corpus.centered(part) @ centroid
        for j, node in enumerate(part):
            if int(node) in duplicate:
                cos[j] = canonical_scores[duplicate[int(node)]]
        high = cos.max()
        i = min(np.flatnonzero(cos == high), key=lambda index: key(int(part[index])))
        if cos[i] > best_cos or (cos[i] == best_cos and key(part[i]) < key(best)):
            best, best_cos = part[i], float(cos[i])
    medoid: F32 = corpus.centered(np.array([best], dtype=np.int64))[0]
    return medoid


def cosine_to(corpus: Corpus, members: I64, vector: F32, block_rows: int) -> F32:
    out = np.empty(len(members), dtype=np.float32)
    for lo in range(0, len(members), block_rows):
        out[lo : lo + block_rows] = corpus.centered(members[lo : lo + block_rows]) @ vector
    return out


def cluster_ids(content_ids: list[str], labels: I64) -> list[str]:
    """`cluster_id` of every node: the smallest `content_id` (by text) of its cluster, stable under any input order."""
    order = np.array(sorted(range(len(content_ids)), key=content_ids.__getitem__), dtype=np.int64)
    present, first = np.unique(labels[order], return_index=True)
    smallest = dict(zip(present.tolist(), order[first].tolist(), strict=True))
    return [content_ids[smallest[int(label)]] for label in labels]
