"""Multi-index hashing returns exactly the pairs within the radius (N134): checked against a brute-force radius search.

The brute-force oracle below is TEST-ONLY (the stage never compares all pairs)."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.dedup.mih import (
    MultiIndexHash,
    chunk_bounds,
    hamming,
    probe_masks,
    substring_radii,
)


def oracle(codes: np.ndarray, radius: int, only_greater: bool) -> set[tuple[int, int, int]]:
    n = len(codes)
    out = set()
    for a in range(n):
        for b in range(n):
            if a == b or (only_greater and b < a):
                continue
            d = int(hamming(codes[a], codes[b]))
            if d <= radius:
                out.add((a, b, d))
    return out


def as_set(result: tuple[np.ndarray, np.ndarray, np.ndarray]) -> set[tuple[int, int, int]]:
    return {(int(a), int(b), int(d)) for a, b, d in zip(*result, strict=True)}


@st.composite
def corpora(draw: st.DrawFn) -> tuple[np.ndarray, int, int, bool, int]:
    nbytes = draw(st.integers(1, 5))
    n = draw(st.integers(1, 40))
    seed = draw(st.integers(0, 2**32 - 1))
    rng = np.random.default_rng(seed)
    base = rng.integers(0, 256, size=(max(1, n // 4), nbytes), dtype=np.uint8)
    codes = base[rng.integers(0, len(base), size=n)].copy()
    flips = rng.integers(0, 4, size=n)  # near-copies of the bases, so that real neighbours exist
    for i in range(n):
        for _ in range(int(flips[i])):
            bit = int(rng.integers(0, nbytes * 8))
            codes[i, bit // 8] ^= np.uint8(1 << (bit % 8))
    m = draw(st.integers(1, min(nbytes * 8, 12)))
    radius = draw(st.integers(0, nbytes * 8))
    return codes, m, radius, draw(st.booleans()), draw(st.integers(1, 50))


@given(corpora())
def test_the_candidates_equal_a_brute_force_radius_search(
    case: tuple[np.ndarray, int, int, bool, int],
) -> None:
    codes, m, radius, only_greater, budget = case
    try:
        index = MultiIndexHash(codes, m)
        got = index.query(np.arange(len(codes)), radius, budget=budget, only_greater=only_greater)
    except ValueError as exc:  # a width above the key size or too many probes: refused, never a wrong answer
        assert "bits" in str(exc) or "probes" in str(exc)
        return
    assert as_set(got) == oracle(codes, radius, only_greater)


@given(corpora())
def test_a_subset_of_queries_returns_exactly_the_pairs_of_those_rows(
    case: tuple[np.ndarray, int, int, bool, int],
) -> None:
    codes, m, radius, _, budget = case
    ids = np.arange(0, len(codes), 2)
    try:
        index = MultiIndexHash(codes, m)
        got = as_set(index.query(ids, radius, budget=budget))
    except ValueError:
        return
    assert got == {t for t in oracle(codes, radius, False) if t[0] in set(ids.tolist())}


def test_the_144_bit_code_with_radius_16_is_exact_for_the_chunk_counts_a_run_would_use() -> None:
    rng = np.random.default_rng(1)
    base = rng.integers(0, 256, size=(30, 18), dtype=np.uint8)
    codes = np.repeat(base, 4, axis=0)
    for i in range(
        len(codes)
    ):  # flip up to 20 random bits of each copy: some pairs end inside, some outside 16
        for bit in rng.integers(0, 144, size=int(rng.integers(0, 11))):
            codes[i, bit // 8] ^= np.uint8(1 << (bit % 8))
    expected = oracle(codes, 16, True)
    assert expected, "the fixture must contain neighbours"
    for m in (5, 7, 12, 17):
        index = MultiIndexHash(codes, m)
        assert as_set(index.query(np.arange(len(codes)), 16, budget=10_000, only_greater=True)) == expected


def flipped(base: np.ndarray, bits: list[int]) -> np.ndarray:
    out = base.copy()
    for bit in bits:
        out[bit // 8] ^= np.uint8(1 << (bit % 8))
    return out


def test_a_pair_whose_only_close_substring_is_the_last_one_probed_at_the_wider_radius_is_found() -> None:
    # 144 bits, 4 chunks of 36, radius 5 = 4*1 + 1: tables 0 and 1 are probed at radius 1, tables 2 and 3 at 0.
    # Per-chunk differences 2, 1, 1, 1: only chunk 1 is within radius 1, so a rule that probes it at radius 0 misses the pair.
    rng = np.random.default_rng(3)
    base = rng.integers(0, 256, size=18, dtype=np.uint8)
    bits = [0, 1, 36, 72, 108]  # chunk starts at 0, 36, 72, 108
    codes = np.stack([base, flipped(base, bits)])
    assert int(hamming(codes[0], codes[1])) == 5
    index = MultiIndexHash(codes, 4)
    assert as_set(index.query(np.arange(2), 5, budget=100)) == {(0, 1, 5), (1, 0, 5)}


def test_random_pairs_at_every_distance_split_over_the_chunks_are_all_found() -> None:
    rng = np.random.default_rng(11)
    for m in (3, 4, 5, 7):
        for radius in range(0, 3 * m + 1):
            base = rng.integers(0, 256, size=(1, 18), dtype=np.uint8)[0]
            pair = [base, flipped(base, rng.choice(144, size=radius, replace=False).tolist())]
            index = MultiIndexHash(np.stack(pair), m)
            assert (0, 1, radius) in as_set(index.query(np.arange(2), radius, budget=100))


def test_radius_zero_and_a_radius_above_the_width_are_handled() -> None:
    codes = np.array([[0b1010], [0b1010], [0b0101]], dtype=np.uint8)
    index = MultiIndexHash(codes, 2)
    assert as_set(index.query(np.arange(3), 0, budget=100)) == {(0, 1, 0), (1, 0, 0)}
    assert len(as_set(index.query(np.arange(3), 8, budget=100))) == 6  # every pair of 3 rows, both ways


def test_proposition_2_radii_follow_the_paper() -> None:
    assert substring_radii(7, 4) == [
        1,
        1,
        1,
        1,
    ]  # r = 7 = 4*1 + 3: a + 1 = 4 tables at radius 1 (the paper's example)
    assert substring_radii(5, 4) == [1, 1, 0, 0]  # r = 5 = 4*1 + 1: two tables at radius 1, two at radius 0
    assert substring_radii(3, 4) == [0, 0, 0, 0]  # r < m: r + 1 = 4 tables at radius 0
    assert substring_radii(1, 4) == [0, 0, -1, -1]  # r + 1 = 2 tables are enough


def test_chunks_cover_the_code_and_a_wide_chunk_is_refused() -> None:
    bounds = chunk_bounds(144, 7)
    assert bounds[0][0] == 0 and bounds[-1][1] == 144
    assert all(hi - lo in (20, 21) for lo, hi in bounds)
    assert all(a[1] == b[0] for a, b in zip(bounds, bounds[1:], strict=False))
    with pytest.raises(ValueError, match="longer than 64"):
        chunk_bounds(144, 2)
    with pytest.raises(ValueError, match="between 1"):
        chunk_bounds(144, 0)


def capped_oracle(codes: np.ndarray, radius: int, cap: int) -> tuple[set[tuple[int, int, int]], int]:
    """TEST-ONLY: each query keeps its `cap` nearest neighbours (distance, then smaller node)."""
    kept: set[tuple[int, int, int]] = set()
    saturated = 0
    for a in range(len(codes)):
        near = sorted((int(hamming(codes[a], codes[b])), b) for b in range(len(codes)) if b != a)
        near = [(d, b) for d, b in near if d <= radius]
        saturated += len(near) > cap
        kept |= {(a, b, d) for d, b in near[:cap]}
    return kept, saturated


@given(corpora(), st.integers(1, 6))
def test_a_capped_query_keeps_the_nearest_neighbours_and_counts_the_saturated_queries(
    case: tuple[np.ndarray, int, int, bool, int], cap: int
) -> None:
    codes, m, radius, _, budget = case
    try:
        index = MultiIndexHash(codes, m)
        a, b, d, saturated = index.query_capped(np.arange(len(codes)), radius, budget=budget, cap=cap)
    except ValueError as exc:
        assert "bits" in str(exc) or "probes" in str(exc)
        return
    expected, expected_saturated = capped_oracle(codes, radius, cap)
    assert as_set((a, b, d)) == expected
    assert saturated == expected_saturated


def test_a_hot_bucket_is_bounded_in_output_and_in_the_expanded_candidates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rng = np.random.default_rng(5)
    hot = np.repeat(rng.integers(0, 256, size=(1, 18), dtype=np.uint8), 300, axis=0)  # 300 identical hashes
    codes = np.concatenate([hot, rng.integers(0, 256, size=(20, 18), dtype=np.uint8)])
    index = MultiIndexHash(codes, 9)
    expanded: list[int] = []
    original = index._expand

    def spy(ids: np.ndarray, lo: np.ndarray, hi: np.ndarray, z: int) -> tuple[np.ndarray, np.ndarray]:
        out = original(ids, lo, hi, z)
        expanded.append(len(out[0]))
        return out

    monkeypatch.setattr(index, "_expand", spy)
    a, b, d, saturated = index.query_capped(np.arange(len(codes)), 16, budget=1000, cap=5)
    assert saturated == 300 and len(a) <= len(codes) * 5
    for q in range(300):  # distance 0 everywhere: the five smallest other nodes
        assert sorted(b[a == q].tolist()) == [x for x in range(6) if x != q][:5]
    assert max(expanded) <= max(1000, len(codes))  # never more than the budget, or one query's own buckets


def test_the_probe_arrays_stay_within_the_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    rng = np.random.default_rng(6)
    codes = rng.integers(0, 256, size=(40, 8), dtype=np.uint8)  # 64 bits, 4 chunks of 16, radius 8 -> r' = 2
    index = MultiIndexHash(codes, 4)
    sizes: list[int] = []
    original = index._ranges

    def spy(z: int, ids: np.ndarray, masks: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        lo, hi = original(z, ids, masks)
        sizes.append(lo.size)
        return lo, hi

    monkeypatch.setattr(index, "_ranges", spy)
    got = index.query(np.arange(40), 8, budget=500)
    assert max(sizes) <= 500 and len(sizes) > 8  # 137 masks a table: 3 queries per slice, never 40 at once
    assert as_set(got) == oracle(codes, 8, False)


def test_probe_masks_are_every_mask_of_at_most_the_radius_once() -> None:
    masks = probe_masks(7, 3)
    expected = sorted(v for v in range(128) if bin(v).count("1") <= 3)
    assert sorted(int(x) for x in masks) == expected and len(set(masks.tolist())) == len(masks)
    assert probe_masks(5, 9).tolist().count(0) == 1 and len(probe_masks(5, 9)) == 32  # radius above the width


def test_probe_masks_count_and_limit() -> None:
    assert len(probe_masks(20, 2)) == 1 + 20 + 190
    assert int(probe_masks(5, 0)[0]) == 0
    with pytest.raises(ValueError, match="raise hash_chunks"):
        probe_masks(60, 8)


def test_only_greater_halves_a_symmetric_answer() -> None:
    rng = np.random.default_rng(3)
    codes = rng.integers(0, 256, size=(50, 4), dtype=np.uint8)
    index = MultiIndexHash(codes, 4)
    both = as_set(index.query(np.arange(50), 12, budget=1000))
    upper = as_set(index.query(np.arange(50), 12, budget=1000, only_greater=True))
    assert upper == {t for t in both if t[1] > t[0]}
    assert len(both) == 2 * len(upper)
