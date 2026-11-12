"""The cut and share searches of the silver-label fits: closed examples, brute-force properties, S5 equivalence.

The share search must flag exactly what S5's `lowest_fraction` flags at the value it writes: a Hypothesis property compares
the two on random columns with ties (a profile value that S5 reads differently from the fit would be a wrong threshold).
"""

from __future__ import annotations

import math
from fractions import Fraction

import numpy as np
from hypothesis import given
from hypothesis import strategies as st
from soft_helpers import soft_settings

from curation.fit.soft import (
    CutRow,
    at_cut,
    class_sizes,
    cut_curve,
    entry_indices,
    loosest_cut,
    reaches,
    search_cut,
    share_curve,
    share_floor,
    share_for,
)
from curation.flags.filters import lowest_fraction

GRID = [i / 10 for i in range(11)]
points = st.lists(st.tuples(st.sampled_from(GRID), st.booleans()), min_size=1, max_size=40)


def brute_loosest(pts: list[tuple[float, bool]], target: float) -> float | None:
    for cut in sorted({p[0] for p in pts}):
        hit = [p for p in pts if p[0] >= cut]
        if sum(1 for p in hit if p[1]) / len(hit) >= target - 1e-9:
            return cut
    return None


def test_the_curve_counts_images_at_or_above_each_observed_score() -> None:
    pts = [(0.9, True), (0.8, True), (0.8, False), (0.2, False)]
    assert cut_curve(pts) == [CutRow(0.2, 4, 2), CutRow(0.8, 3, 2), CutRow(0.9, 1, 1)]
    assert at_cut(pts, 0.8) == (3, 2) and at_cut(pts, 0.95) == (0, 0)


def test_the_loosest_cut_is_the_lowest_score_that_reaches_the_target() -> None:
    pts = [(0.9, True), (0.8, True), (0.7, False), (0.6, True), (0.1, False)]
    assert loosest_cut(cut_curve(pts), 0.99).cut == 0.8  # type: ignore[union-attr]
    assert loosest_cut(cut_curve(pts), 0.7).cut == 0.6  # type: ignore[union-attr]  # 3 of 4
    assert loosest_cut(cut_curve([(0.5, False)]), 0.5) is None
    assert reaches(9, 10, 0.9) and not reaches(0, 0, 0.5)


@given(points, st.sampled_from([0.5, 0.75, 0.9, 1.0]))
def test_the_loosest_cut_agrees_with_a_brute_force_search(
    pts: list[tuple[float, bool]], target: float
) -> None:
    got = loosest_cut(cut_curve(pts), target)
    assert (None if got is None else got.cut) == brute_loosest(pts, target)


@given(points)
def test_the_curve_is_monotone_and_matches_direct_counts(pts: list[tuple[float, bool]]) -> None:
    rows = cut_curve(pts)
    assert [r.cut for r in rows] == sorted({p[0] for p in pts})
    assert all(a.flagged > b.flagged for a, b in zip(rows, rows[1:], strict=False))
    assert all((r.flagged, r.positives) == at_cut(pts, r.cut) for r in rows)
    assert rows[0].flagged == len(pts) and class_sizes(pts) == (
        rows[0].positives,
        len(pts) - rows[0].positives,
    )


def test_a_cut_is_confirmed_by_the_test_split_with_the_profile_rule() -> None:
    s = soft_settings()
    dev = [(0.9, True)] * 10 + [(0.1, False)] * 10
    ok = search_cut(dev, dev, 0.9, s)
    assert ok.dev is not None and ok.dev.cut == 0.9  # the cut 0.1 flags the 10 negatives too (precision 0.5)
    assert ok.confirmed and ok.curve[0]["dev_flagged"] == 20
    # the test split holds the false positives the dev split did not
    bad = search_cut(dev, [(0.9, True)] * 5 + [(0.9, False)] * 5 + [(0.1, False)] * 10, 0.9, s)
    assert bad.dev is not None and not bad.confirmed
    assert search_cut([(0.5, False)] * 3, dev, 0.9, s).dev is None


# ---- share search -----------------------------------------------------------------------------------------------------
@given(st.integers(2, 60).flatmap(lambda n: st.tuples(st.just(n), st.integers(1, n - 1))))
def test_the_share_written_for_k_floors_back_to_k(case: tuple[int, int]) -> None:
    n, k = case
    share = share_for(k, n)
    assert 0 < share < 1 and share_floor(share, n) == k
    assert share == k / n or share > k / n  # nudged up only, never below the exact fraction
    assert Fraction(share) * n < k + 1


def test_a_share_whose_float_falls_below_the_fraction_is_nudged_up() -> None:
    n = 49  # 1/49 in binary floating point times 49 is just below 1 for some k
    for k in range(1, n):
        assert share_floor(share_for(k, n), n) == k


columns = st.lists(st.sampled_from([0.0, 0.1, 0.2, 0.3, 0.4, 0.5]), min_size=2, max_size=30)


@given(columns, st.data())
def test_the_entry_index_flags_exactly_what_s5_lowest_fraction_flags(
    col_a: list[float], data: st.DataObject
) -> None:
    n = len(col_a)
    col_b = data.draw(st.lists(st.sampled_from([0.0, 0.1, 0.2, 0.3, 0.4, 0.5]), min_size=n, max_size=n))
    k = data.draw(st.integers(1, n - 1))
    entries = entry_indices([col_a, col_b])
    mine = [e <= k for e in entries]
    share = share_for(k, n)
    theirs = lowest_fraction(np.asarray(col_a), share) & lowest_fraction(np.asarray(col_b), share)
    assert mine == theirs.tolist()
    single = [e <= k for e in entry_indices([col_a])]
    assert single == lowest_fraction(np.asarray(col_a), share).tolist()


def test_the_share_curve_counts_unlabelled_images_as_flagged_never_as_negatives() -> None:
    entries = [1, 2, 3, 4, 5, 6]
    labels: list[bool | None] = [True, None, True, False, None, False]
    rows = share_curve(entries, labels)
    assert [(r.k, r.flagged, r.labelled, r.positives) for r in rows] == [
        (1, 1, 1, 1),
        (2, 2, 1, 1),
        (3, 3, 2, 2),
        (4, 4, 3, 2),
        (5, 5, 3, 2),
    ]  # k = 6 = n is vacuous (every image) and is not a candidate


def test_ties_enter_together_and_the_share_floor_is_exact() -> None:
    assert entry_indices([[0.1, 0.1, 0.2, 0.3]]) == [2, 2, 3, 4]
    assert [r.k for r in share_curve([2, 2, 3, 4], [True, True, False, False])] == [2, 3]
    assert share_floor(0.25, 4) == 1 and share_floor(math.nextafter(0.25, 0), 4) == 0
