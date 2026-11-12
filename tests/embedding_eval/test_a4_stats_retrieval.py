"""T-020a: intervals, the paired group bootstrap, and the retrieval ranks (synthetic vectors, numpy only)."""

from __future__ import annotations

from statistics import NormalDist

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.embedding_eval import (
    concept_scores,
    hits,
    interval,
    keyword_ranks,
    paired_group_bootstrap,
    ranks_of,
)


def test_wilson_matches_the_textbook_value() -> None:
    lo, hi = interval(8, 10, "wilson", 0.95)  # hand value: centre 0.7167, half-width 0.2266 (z = 1.95996)
    assert lo == pytest.approx(0.4902, abs=2e-4) and hi == pytest.approx(0.9433, abs=2e-4)


def test_wilson_is_exact_at_the_boundary_counts() -> None:
    z2 = NormalDist().inv_cdf(0.975) ** 2
    lo0, hi0 = interval(0, 40, "wilson", 0.95)
    assert lo0 == pytest.approx(0.0, abs=1e-12) and hi0 == pytest.approx(
        z2 / (40 + z2), abs=1e-12
    )  # k = 0: closed form, lower bound clipped
    lo_n, hi_n = interval(40, 40, "wilson", 0.95)
    assert hi_n == pytest.approx(1.0, abs=1e-12) and lo_n == pytest.approx(40 / (40 + z2), abs=1e-12)  # k = n


def test_the_normal_method_differs_from_wilson_and_confidence_widens_it() -> None:
    assert interval(8, 10, "normal", 0.95) != interval(8, 10, "wilson", 0.95)
    narrow, wide = interval(50, 100, "wilson", 0.8), interval(50, 100, "wilson", 0.99)
    assert wide[0] < narrow[0] and wide[1] > narrow[1]
    assert interval(0, 0, "wilson", 0.95) == (0.0, 1.0)


@pytest.mark.parametrize(
    ("k", "n", "method", "confidence"),
    [
        (1, 2, "bogus", 0.95),
        (1, 2, "wilson", 1.0),
        (1, 2, "wilson", 0.0),
        (3, 2, "wilson", 0.95),
        (-1, 2, "wilson", 0.95),
    ],
)
def test_an_invalid_interval_request_is_refused(k: int, n: int, method: str, confidence: float) -> None:
    with pytest.raises(ValueError):
        interval(k, n, method, confidence)


@given(
    st.integers(1, 400).flatmap(lambda n: st.tuples(st.integers(0, n), st.just(n))),
    st.sampled_from(["wilson", "normal"]),
)
def test_property_an_interval_is_ordered_inside_the_unit_range_and_holds_the_rate(
    kn: tuple[int, int], method: str
) -> None:
    k, n = kn
    lo, hi = interval(k, n, method, 0.95)
    assert 0.0 <= lo <= hi <= 1.0
    assert lo <= k / n + 1e-12 and k / n - 1e-12 <= hi


def _units(n_groups: int, per_group: int) -> list[str]:
    return [f"g{g}" for g in range(n_groups) for _ in range(per_group)]


def test_the_bootstrap_of_two_equal_models_includes_zero_and_a_clear_gap_excludes_it() -> None:
    groups = _units(20, 5)
    rng = np.random.default_rng(1)
    a = (rng.random(100) < 0.5).astype(float)
    same = paired_group_bootstrap(a, a, groups, resamples=500, seed=3, confidence=0.95)
    assert same == (0.0, 0.0, 0.0)
    b = np.zeros(100)
    d, lo, hi = paired_group_bootstrap(np.ones(100), b, groups, resamples=500, seed=3, confidence=0.95)
    assert (d, lo, hi) == (1.0, 1.0, 1.0)
    noisy = (rng.random(100) < 0.5).astype(float)
    d, lo, hi = paired_group_bootstrap(a, noisy, groups, resamples=500, seed=3, confidence=0.95)
    assert lo < 0 < hi


def test_the_bootstrap_is_seeded_and_the_seed_changes_the_draw() -> None:
    groups = _units(12, 3)
    rng = np.random.default_rng(2)
    a, b = (rng.random(36) < 0.6).astype(float), (rng.random(36) < 0.4).astype(float)
    first = paired_group_bootstrap(a, b, groups, resamples=300, seed=7, confidence=0.9)
    assert first == paired_group_bootstrap(a, b, groups, resamples=300, seed=7, confidence=0.9)
    assert first[1:] != paired_group_bootstrap(a, b, groups, resamples=300, seed=8, confidence=0.9)[1:]
    assert first[0] == pytest.approx(float((a - b).mean()))


@pytest.mark.parametrize("bad", [dict(resamples=0), dict(confidence=1.5)])
def test_a_bad_bootstrap_request_is_refused(bad: dict[str, float]) -> None:
    args: dict[str, float] = {"resamples": 10, "seed": 0, "confidence": 0.95, **bad}
    with pytest.raises(ValueError):
        paired_group_bootstrap([1.0, 0.0], [0.0, 0.0], ["a", "b"], **args)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        paired_group_bootstrap([1.0], [0.0, 1.0], ["a"], resamples=5, seed=0, confidence=0.9)


def test_ranks_count_strictly_higher_scores() -> None:
    scores = np.array([[0.1, 0.9, 0.5], [0.4, 0.4, 0.2]])
    assert ranks_of(scores, np.array([2, 0])).tolist() == [2, 1]  # a tie does not push the item down
    with pytest.raises(ValueError):
        ranks_of(scores, np.array([0]))


def test_keyword_ranks_find_the_own_keyword_among_orthogonal_texts() -> None:
    kw = np.eye(4, dtype=np.float32)
    images = np.array([[1, 0.1, 0, 0], [0.2, 1, 0, 0], [0, 0.5, 0.6, 0]], dtype=np.float32)
    assert keyword_ranks(images, kw, np.array([0, 1, 1])).tolist() == [1, 1, 2]
    with pytest.raises(ValueError):
        keyword_ranks(np.zeros((1, 4), np.float32), kw, np.array([0]))


def test_concept_scores_pool_by_max_or_by_the_renormalised_mean() -> None:
    per_kind = {
        "name": np.array([[1.0, 0.0], [0.0, 1.0]]),
        "name_and_description": np.array([[0.0, 1.0], [0.0, 1.0]]),
    }
    img = np.array([[1.0, 0.0]])
    assert concept_scores(img, per_kind, ["name"], "max").tolist() == [[1.0, 0.0]]
    both_max = concept_scores(img, per_kind, ["name", "name_and_description"], "max")
    assert both_max.tolist() == [[1.0, 0.0]]
    both_mean = concept_scores(img, per_kind, ["name", "name_and_description"], "mean")
    assert both_mean[0, 0] == pytest.approx(2**-0.5) and both_mean[0, 1] == pytest.approx(0.0)
    assert concept_scores(img, per_kind, ["name_and_description"], "max").tolist() == [[0.0, 0.0]]
    for bad in (("median", ["name"]), ("max", ["missing"]), ("max", [])):
        with pytest.raises(ValueError):
            concept_scores(img, per_kind, bad[1], bad[0])


def test_hits_marks_ranks_within_k() -> None:
    assert hits(np.array([1, 2, 5]), 2).tolist() == [1.0, 1.0, 0.0]
    with pytest.raises(ValueError):
        hits(np.array([1]), 0)
