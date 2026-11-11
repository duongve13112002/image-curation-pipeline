"""Union-find: the partition equals the connected components of the edge list, whatever the order and batching of
the edges; the root of a set is its smallest node. The BFS oracle is TEST-ONLY."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.dedup.unionfind import UnionFind


def oracle_labels(n: int, edges: list[tuple[int, int]]) -> list[int]:
    adj: dict[int, list[int]] = {i: [] for i in range(n)}
    for a, b in edges:
        adj[a].append(b)
        adj[b].append(a)
    label = [-1] * n
    for start in range(n):
        if label[start] != -1:
            continue
        label[start] = start  # the smallest node of the component, reached first by the ascending scan
        stack = [start]
        while stack:
            for nxt in adj[stack.pop()]:
                if label[nxt] == -1:
                    label[nxt] = start
                    stack.append(nxt)
    return label


@st.composite
def graphs(draw: st.DrawFn) -> tuple[int, list[tuple[int, int]], list[int], int]:
    n = draw(st.integers(1, 40))
    edges = draw(st.lists(st.tuples(st.integers(0, n - 1), st.integers(0, n - 1)), max_size=80))
    order = draw(st.permutations(range(len(edges))))
    return n, edges, list(order), draw(st.integers(1, 7))


@given(graphs())
def test_labels_equal_the_components_in_any_edge_order_and_batching(
    case: tuple[int, list[tuple[int, int]], list[int], int],
) -> None:
    n, edges, order, batch = case
    uf = UnionFind(n)
    shuffled = [edges[i] for i in order]
    for start in range(0, len(shuffled), batch):
        part = shuffled[start : start + batch]
        uf.union_batch(
            np.array([a for a, _ in part], dtype=np.int64), np.array([b for _, b in part], dtype=np.int64)
        )
    assert uf.labels().tolist() == oracle_labels(n, edges)


@given(graphs())
def test_one_batch_and_many_batches_agree(case: tuple[int, list[tuple[int, int]], list[int], int]) -> None:
    n, edges, _, _ = case
    one = UnionFind(n)
    one.union_batch(
        np.array([a for a, _ in edges], dtype=np.int64), np.array([b for _, b in edges], dtype=np.int64)
    )
    many = UnionFind(n)
    for a, b in edges:
        many.union_batch(np.array([a], dtype=np.int64), np.array([b], dtype=np.int64))
    assert one.labels().tolist() == many.labels().tolist()


def test_a_long_chain_joins_in_one_batch() -> None:
    n = 5000
    uf = UnionFind(n)
    uf.union_batch(np.arange(n - 1, dtype=np.int64), np.arange(1, n, dtype=np.int64))
    assert set(uf.labels().tolist()) == {0}


def test_an_edge_outside_the_nodes_and_a_shape_mismatch_are_refused() -> None:
    uf = UnionFind(3)
    with pytest.raises(ValueError, match="outside"):
        uf.union_batch(np.array([0]), np.array([3]))
    with pytest.raises(ValueError, match="same shape"):
        uf.union_batch(np.array([0, 1]), np.array([2]))


def test_no_edges_keeps_every_node_alone() -> None:
    uf = UnionFind(4)
    uf.union_batch(np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64))
    assert uf.labels().tolist() == [0, 1, 2, 3]
