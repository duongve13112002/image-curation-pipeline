"""Neighbour search of the concept tree: exact and blocked against a brute-force oracle (the oracle is test code and may
hold the whole C x C matrix; the code under test never does), the tie rule, the approximate engine, the switch and the
refusals."""

from __future__ import annotations

import sys
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.concepts import ConceptsConfigError
from curation.concepts.tree.neighbors import (
    NO_NODE,
    approximate_neighbors,
    effective_k,
    engine_name,
    exact_neighbors,
    find_neighbors,
)
from s3t_helpers import tree_settings


def unit(rng: np.random.Generator, n: int, d: int = 8) -> np.ndarray:
    v = rng.normal(size=(n, d))
    return np.asarray(v / np.linalg.norm(v, axis=1, keepdims=True), dtype=np.float32)


def oracle(v: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    """The k nearest other rows by score descending, then ordinal ascending (a full C x C matrix, test only)."""
    n = len(v)
    wide = v.astype(np.float64)

    def score(i: int, j: int) -> float:  # one dot product per pair: equal vectors give equal scores
        return float(np.dot(wide[i], wide[j]))

    ids = np.full((n, k), NO_NODE, np.int64)
    scores = np.full((n, k), -np.inf, np.float32)
    for i in range(n):
        order = sorted((j for j in range(n) if j != i), key=lambda j: (-score(i, j), j))[:k]
        ids[i, : len(order)] = order
        scores[i, : len(order)] = [score(i, j) for j in order]
    return scores, ids


@given(
    n=st.integers(2, 24),
    k=st.integers(0, 26),
    block=st.integers(1, 30),
    seed=st.integers(0, 10_000),
    levels=st.sampled_from(
        [0, 2, 3]
    ),  # 0: random vectors; 2 or 3: few distinct vectors, so many equal scores
)
def test_exact_blocked_search_equals_the_oracle_for_any_block_width_including_ties(
    n: int, k: int, block: int, seed: int, levels: int
) -> None:
    rng = np.random.default_rng(seed)
    v = unit(rng, n) if levels == 0 else unit(rng, levels)[rng.integers(0, levels, n)]
    k = effective_k(n, k)
    want_s, want_i = oracle(v, k)
    got_s, got_i = exact_neighbors(v, k, block)
    assert got_i.tolist() == want_i.tolist()  # ties go to the lower ordinal, whatever the blocks
    np.testing.assert_allclose(got_s, want_s, atol=1e-6)


def test_a_concept_is_never_its_own_neighbour_and_identical_texts_rank_first_by_ordinal() -> None:
    twin = unit(np.random.default_rng(1), 1)
    v = np.concatenate(
        [twin, twin, twin, unit(np.random.default_rng(2), 3)]
    )  # concepts 0, 1, 2 are identical
    s, i = exact_neighbors(v, 3, 2)
    assert i[0].tolist()[:2] == [1, 2] and i[1].tolist()[:2] == [0, 2] and i[2].tolist()[:2] == [0, 1]
    assert all(row_id != row for row, ids in enumerate(i.tolist()) for row_id in ids)
    assert np.allclose(s[:3, :2], 1.0, atol=1e-6)


def test_the_blocked_search_never_forms_more_than_one_block_of_rows_and_columns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[int, ...]] = []
    real = np.lexsort

    def spy(keys: Any, *a: Any, **kw: Any) -> Any:
        seen.append(tuple(np.shape(keys[0])))
        return real(keys, *a, **kw)

    monkeypatch.setattr(np, "lexsort", spy)
    n, k, block = 40, 3, 4
    exact_neighbors(unit(np.random.default_rng(3), n), k, block)
    assert seen and max(rows for rows, _ in seen) <= block  # at most `block` query rows at a time
    assert max(cols for _, cols in seen) <= k + block  # a running top-k plus one block of columns, never C


def test_fewer_concepts_than_neighbours_shrinks_to_the_other_concepts() -> None:
    s = tree_settings(neighbors=50)
    v = unit(np.random.default_rng(4), 5)
    scores, ids, engine = find_neighbors(v, s)
    assert ids.shape == (5, 4) and engine.startswith("faiss:")
    assert all(sorted(row) == sorted(set(range(5)) - {i}) for i, row in enumerate(ids.tolist()))
    one = find_neighbors(v[:1], s)
    assert one[1].shape == (1, 0)


def test_the_engine_is_chosen_by_the_concept_count_against_the_profile_switch() -> None:
    s = tree_settings(**{"search.exact_below_concepts": 6, "search.index.factory": "IVF2,Flat"})
    v = unit(np.random.default_rng(5), 12)
    assert ":route=bounded:" in find_neighbors(v[:5], s)[2]
    assert find_neighbors(v[:6], s)[2].startswith("faiss:IVF2,Flat")
    assert engine_name(s, 6) != engine_name(s, 5)


def test_the_engine_name_carries_every_value_that_changes_the_candidates() -> None:
    base = tree_settings(**{"search.exact_below_concepts": 0})
    names = {
        engine_name(base, 9),
        engine_name(tree_settings(**{"search.exact_below_concepts": 0, "search.index.nprobe": 1}), 9),
        engine_name(tree_settings(**{"search.exact_below_concepts": 0, "search.index.train_rows": 3}), 9),
        engine_name(
            tree_settings(**{"search.exact_below_concepts": 0, "search.index.factory": "IVF4,Flat"}), 9
        ),
    }
    assert len(names) == 4
    # block_rows is a resource bound: it never changes a result, so it is no part of the name
    assert engine_name(base, 9) == engine_name(
        tree_settings(**{"search.exact_below_concepts": 0, "search.block_rows": 9}), 9
    )


def test_the_approximate_engine_rescored_exactly_matches_the_exact_one_when_it_probes_every_list() -> None:
    pytest.importorskip("faiss")
    v = unit(np.random.default_rng(6), 30)
    s = tree_settings(**{"search.exact_below_concepts": 0, "search.index.nprobe": 2, "search.block_rows": 7})
    want_s, want_i = exact_neighbors(v, 4, 5)
    got_s, got_i = approximate_neighbors(
        v, 4, s.search
    )  # nprobe equals the IVF2 list count: nothing is missed
    assert got_i.tolist() == want_i.tolist()
    np.testing.assert_allclose(got_s, want_s, atol=1e-6)  # the scores are recomputed exactly


def test_a_missing_faiss_package_is_refused_instead_of_comparing_all_pairs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "faiss", None)  # an import of it raises ImportError
    s = tree_settings(**{"search.exact_below_concepts": 0})
    with pytest.raises(
        ConceptsConfigError,
        match=r"concepts.tree.search.method is faiss.*refuses instead of comparing all pairs",
    ):
        find_neighbors(unit(np.random.default_rng(7), 10), s)


def test_an_index_that_cannot_be_trained_or_has_no_nprobe_is_refused_naming_the_key() -> None:
    pytest.importorskip("faiss")
    v = unit(np.random.default_rng(8), 6)
    many = tree_settings(**{"search.exact_below_concepts": 0, "search.index.factory": "IVF64,Flat"})
    with pytest.raises(
        ConceptsConfigError, match="concepts.tree.search.index.factory 'IVF64,Flat' cannot be trained"
    ):
        find_neighbors(v, many)
    flat = tree_settings(**{"search.exact_below_concepts": 0, "search.index.factory": "Flat"})
    with pytest.raises(ConceptsConfigError, match="has no nprobe parameter"):
        find_neighbors(v, flat)
