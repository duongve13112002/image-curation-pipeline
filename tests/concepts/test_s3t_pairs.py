"""Canonical concept pairs from neighbour lists: one row per unordered pair with a < b, ranks from each side, the exact
cosine, and the orientation rule (the inversion of `child`)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_s3t_neighbors import unit

from curation.concepts.tree import invert, oriented
from curation.concepts.tree.neighbors import NO_NODE, exact_neighbors
from curation.concepts.tree.pairs import canonical_pairs
from curation.concepts.tree.relations import INVERSE
from s3t_helpers import RELATIONS


def test_sparse_large_concept_pairs_do_not_pack_ordinals(monkeypatch: pytest.MonkeyPatch) -> None:
    class SparseIds:
        shape = (5_000_000_000, 1)

        def reshape(self, unused: int) -> Any:
            return np.array([2_000_000_001, 2_000_000_000], dtype=np.int64)

    class SparseVectors:
        def __getitem__(self, indexes: Any) -> Any:
            return np.ones((len(indexes), 1), dtype=np.float32)

    original_arange = np.arange
    monkeypatch.setattr(
        np,
        "arange",
        lambda *a, **kw: (
            np.array([2_000_000_000, 2_000_000_001]) if a[0] == 5_000_000_000 else original_arange(*a, **kw)
        ),
    )
    monkeypatch.setattr(np, "tile", lambda *a: np.array([1, 1], dtype=np.int32))
    result = canonical_pairs(SparseVectors(), SparseIds(), "test", 10).to_pydict()  # type: ignore[arg-type]
    assert result["a"] == [2_000_000_000]
    assert result["b"] == [2_000_000_001]
    assert result["rank_a"] == [1] and result["rank_b"] == [1]


def test_a_pair_found_from_both_sides_is_one_row_with_both_ranks() -> None:
    v = unit(np.random.default_rng(1), 4)
    ids = np.asarray([[1, 2], [0, NO_NODE], [3, 0], [NO_NODE, NO_NODE]], np.int64)
    t = canonical_pairs(v, ids, "h", 2)
    rows = {(r["a"], r["b"]): r for r in t.to_pylist()}
    assert list(rows) == sorted(rows) == [(0, 1), (0, 2), (2, 3)]  # a < b, unique, ordered
    assert (rows[(0, 1)]["rank_a"], rows[(0, 1)]["rank_b"]) == (1, 1)  # 0 found 1 first, 1 found 0 first
    assert (rows[(0, 2)]["rank_a"], rows[(0, 2)]["rank_b"]) == (2, 2)  # 0 ranked 2 second; 2 ranked 0 second
    assert (rows[(2, 3)]["rank_a"], rows[(2, 3)]["rank_b"]) == (1, None)  # 3 found nobody
    for (a, b), r in rows.items():
        assert r["cosine"] == pytest.approx(float(v[a] @ v[b]), abs=1e-6)  # exact, recomputed
        assert r["stage_hash"] == "h"


def test_a_rank_is_recorded_for_the_side_that_found_the_pair_only() -> None:
    v = unit(np.random.default_rng(2), 3)
    t = canonical_pairs(v, np.asarray([[NO_NODE], [0], [NO_NODE]], np.int64), "h", 1)
    assert t.to_pylist()[0]["rank_a"] is None and t.to_pylist()[0]["rank_b"] == 1  # 1 (the higher) found 0


@given(n=st.integers(2, 20), k=st.integers(1, 6), seed=st.integers(0, 1000), chunk=st.integers(1, 9))
def test_the_pairs_are_exactly_the_unordered_neighbour_relations_whatever_the_chunk(
    n: int, k: int, seed: int, chunk: int
) -> None:
    v = unit(np.random.default_rng(seed), n)
    k = min(k, n - 1)
    _, ids = exact_neighbors(v, k, 4)
    t = canonical_pairs(v, ids, "h", chunk)
    got = list(zip(t["a"].to_pylist(), t["b"].to_pylist(), strict=True))
    want = sorted({(min(i, j), max(i, j)) for i in range(n) for j in ids[i].tolist() if j != NO_NODE})
    assert got == want and len(got) <= n * k
    assert t.equals(canonical_pairs(v, ids, "h", 10_000))  # the chunk size is a memory bound only


def test_no_neighbours_gives_an_empty_table_with_the_schema() -> None:
    t = canonical_pairs(unit(np.random.default_rng(3), 1), np.zeros((1, 0), np.int64), "h", 4)
    assert t.num_rows == 0 and t.column_names == ["a", "b", "cosine", "rank_a", "rank_b", "stage_hash"]


def test_child_of_a_to_b_is_parent_of_b_to_a_and_the_rest_are_symmetric() -> None:
    assert invert("child") == "parent" and invert("parent") == "child"
    for relation in ("same", "sibling", "related", "unrelated"):
        assert invert(relation) == relation
    assert set(INVERSE) == set(RELATIONS) and all(invert(invert(r)) == r for r in RELATIONS)
    assert oriented(2, 5, "child", 2, 5) == "child" and oriented(2, 5, "child", 5, 2) == "parent"
    assert oriented(2, 5, "same", 5, 2) == "same"
    with pytest.raises(KeyError):
        oriented(2, 5, "child", 2, 6)
