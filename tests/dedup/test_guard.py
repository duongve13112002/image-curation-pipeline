"""Edge kinds and the chaining guard, tested on `clusters.cluster` with a controlled mean (zero, so the centred
descriptors are the raw unit vectors and the geometry of the test is the geometry of the assertion)."""

from __future__ import annotations

import math

import numpy as np
from hypothesis import given
from hypothesis import strategies as st

from curation.dedup.clusters import (
    G_DISSOLVED,
    G_KEPT,
    G_NONE,
    G_SPLIT,
    Thresholds,
    cluster,
    cluster_ids,
    edge_masks,
)
from curation.dedup.corpus import Corpus
from dd_helpers import DIM, code, make_raw


def arc_corpus(angles_deg: list[float]) -> Corpus:
    items = []
    for i, deg in enumerate(angles_deg):
        v = np.zeros(DIM, dtype=np.float32)
        v[0], v[1] = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        items.append((f"sha256:{i:02d}", code(i), v, 1))
    corpus = Corpus(make_raw(items))
    corpus.apply_mean(np.zeros(DIM), 4)
    return corpus


def chain_edges(n: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    a, b = np.arange(n - 1, dtype=np.int64), np.arange(1, n, dtype=np.int64)
    return a, b, np.ones(n - 1, dtype=bool)


def t(cap: int, medoid: float) -> Thresholds:
    return Thresholds(
        phash_hamming_max=4, sscd_cosine_min=0.95, max_cluster_size=cap, medoid_cosine_min=medoid
    )


def test_a_chain_over_the_cap_loses_its_far_ends_and_keeps_the_middle() -> None:
    corpus = arc_corpus([0, 10, 20, 30, 40])  # neighbours cos 0.985, ends cos 0.766
    a, b, near = chain_edges(5)
    result = cluster(corpus, a, b, near, t(cap=3, medoid=0.96), 4)  # to the medoid (node 2): 0.985 and 0.94
    assert result.guard.tolist() == [G_SPLIT, G_KEPT, G_KEPT, G_KEPT, G_SPLIT]
    assert result.labels.tolist() == [0, 1, 1, 1, 4]
    assert result.stats["oversize_components"] == 1 and result.stats["split_off"] == 2


def test_a_part_still_over_the_cap_is_dissolved_into_singletons() -> None:
    corpus = arc_corpus([0, 10, 20, 30, 40])
    a, b, near = chain_edges(5)
    result = cluster(
        corpus, a, b, near, t(cap=3, medoid=0.9), 4
    )  # nobody is far enough: the part stays at 5 > 3
    assert result.guard.tolist() == [G_DISSOLVED] * 5
    assert result.labels.tolist() == [0, 1, 2, 3, 4]  # nothing is deleted: every node has its own cluster


def test_the_medoid_bound_is_inclusive() -> None:
    corpus = arc_corpus([-40, 0, 40])  # the medoid is the middle node; both ends are 40 degrees away from it
    a, b, near = chain_edges(3)
    medoid = corpus.centered(np.array([1], dtype=np.int64))[0]
    ends = corpus.centered(np.array([0, 2], dtype=np.int64)) @ medoid
    bound = float(ends.min())  # a cosine exactly equal to the bound is kept
    result = cluster(corpus, a, b, near, t(cap=2, medoid=bound), 4)
    assert (
        result.guard.tolist() == [G_DISSOLVED] * 3
    )  # all three kept, 3 > 2: dissolved (one split off would give G_SPLIT)


def test_a_component_within_the_cap_is_not_touched() -> None:
    corpus = arc_corpus([0, 10, 20, 30, 40])
    a, b, near = chain_edges(5)
    result = cluster(corpus, a, b, near, t(cap=5, medoid=0.99), 4)
    assert result.guard.tolist() == [G_NONE] * 5 and result.labels.tolist() == [0] * 5


def test_only_the_oversize_component_is_guarded() -> None:
    corpus = arc_corpus([0, 10, 20, 30, 40, 90, 95])
    a, b = np.array([0, 1, 2, 3, 5], dtype=np.int64), np.array([1, 2, 3, 4, 6], dtype=np.int64)
    result = cluster(corpus, a, b, np.ones(5, dtype=bool), t(cap=3, medoid=0.96), 4)
    assert result.guard[5:].tolist() == [G_NONE, G_NONE] and result.labels[5:].tolist() == [5, 5]
    assert result.guard[:5].tolist() == [G_SPLIT, G_KEPT, G_KEPT, G_KEPT, G_SPLIT]


def test_the_edge_kinds_follow_both_signals_and_a_missing_descriptor_is_not_an_embedding_pass() -> None:
    dist = np.array([2, 2, 9, 9, 2], dtype=np.int16)
    cos = np.array([0.99, 0.5, 0.99, 0.5, np.nan], dtype=np.float32)
    near, possible = edge_masks(dist, cos, t(cap=3, medoid=0.5))
    assert near.tolist() == [True, False, False, False, False]
    assert possible.tolist() == [False, True, True, False, True]  # the NaN pair: hash only


def test_the_thresholds_are_inclusive() -> None:
    near, _ = edge_masks(
        np.array([4], dtype=np.int16), np.array([0.95], dtype=np.float32), t(cap=3, medoid=0.5)
    )
    assert near.tolist() == [True]


def test_cluster_ids_are_the_smallest_content_id_of_the_cluster() -> None:
    ids = ["sha256:c", "sha256:a", "sha256:b", "sha256:d"]
    labels = np.array([0, 1, 0, 3], dtype=np.int64)
    assert cluster_ids(ids, labels) == ["sha256:b", "sha256:a", "sha256:b", "sha256:d"]
    assert cluster_ids(ids[::-1], labels[::-1]) == ["sha256:d", "sha256:b", "sha256:a", "sha256:b"]


@st.composite
def graphs(draw: st.DrawFn) -> tuple[int, list[tuple[int, int]], int, float, int]:
    n = draw(st.integers(2, 14))
    edges = draw(st.lists(st.tuples(st.integers(0, n - 1), st.integers(0, n - 1)), max_size=30))
    return (
        n,
        [(a, b) for a, b in edges if a != b],
        draw(st.integers(2, 6)),
        draw(st.floats(-1, 1)),
        draw(st.integers(0, 99)),
    )


@given(graphs())
def test_every_node_keeps_a_cluster_within_the_cap_and_the_guard_never_merges_apart_what_was_apart(
    case: tuple[int, list[tuple[int, int]], int, float, int],
) -> None:
    n, edges, cap, medoid, seed = case
    rng = np.random.default_rng(seed)
    items = [(f"sha256:{i:02d}", code(i), rng.standard_normal(DIM).astype(np.float32), 1) for i in range(n)]
    corpus = Corpus(make_raw([(c, h, v / np.linalg.norm(v), o) for c, h, v, o in items]))
    corpus.apply_mean(np.zeros(DIM), 4)
    a = np.array([e[0] for e in edges], dtype=np.int64)
    b = np.array([e[1] for e in edges], dtype=np.int64)
    result = cluster(corpus, a, b, np.ones(len(edges), dtype=bool), t(cap, medoid), 4)
    sizes = np.bincount(result.labels, minlength=n)
    assert len(result.labels) == n  # every node keeps a cluster: nothing is deleted
    # a cluster is never larger than the cap, whatever the guard did (a component within the cap is the cap at most)
    assert (sizes <= cap).all()
    # clustering never joins nodes the plain components keep apart
    from curation.dedup.unionfind import UnionFind

    plain = UnionFind(n)
    plain.union_batch(a, b)
    plain_labels = plain.labels()
    for x in range(n):
        assert plain_labels[x] == plain_labels[result.labels[x]]
