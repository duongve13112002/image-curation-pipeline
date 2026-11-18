from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from experiments.aesthetic.metrics import evaluate, mean_cost_per_image


@settings(derandomize=True, deadline=None)
@given(st.lists(st.integers(-1000, 1000), min_size=2, max_size=30, unique=True))
def test_identity_and_reverse_ranks(values: list[int]) -> None:
    identity = evaluate(values, values, human_low_cut=0, flag_cut=0)
    reverse = evaluate(values, [-x for x in values], human_low_cut=0, flag_cut=0)
    assert identity.spearman == pytest.approx(1)
    assert identity.pairwise_agreement == 1
    assert reverse.spearman == pytest.approx(-1)
    assert reverse.pairwise_agreement == 0


@settings(derandomize=True, deadline=None)
@given(st.lists(st.integers(-20, 20), min_size=2, max_size=30))
def test_pairwise_symmetric_and_tie_handling(values: list[int]) -> None:
    result = evaluate(values, values, human_low_cut=0, flag_cut=0)
    expected = sum(a != b for i, a in enumerate(values) for b in values[i + 1 :])
    assert result.comparable_pairs == expected
    assert result.pairwise_agreement == (1 if expected else None)


@settings(derandomize=True, deadline=None)
@given(st.lists(st.tuples(st.integers(-5, 5), st.integers(-5, 5)), min_size=2, max_size=20))
def test_pairwise_matches_enumeration(pairs: list[tuple[int, int]]) -> None:
    result = evaluate([p[0] for p in pairs], [p[1] for p in pairs], human_low_cut=0, flag_cut=0)
    comparable = [
        (a, b) for i, a in enumerate(pairs) for b in pairs[i + 1 :] if a[0] != b[0] and a[1] != b[1]
    ]
    concordant = sum((a[0] < b[0]) == (a[1] < b[1]) for a, b in comparable)
    assert result.comparable_pairs == len(comparable)
    assert result.pairwise_agreement == (concordant / len(comparable) if comparable else None)


def test_cutoffs_and_undefined_values() -> None:
    result = evaluate([1, 2, 3], [3, 2, 1], human_low_cut=2, flag_cut=2)
    assert result.low_flag_precision == 0.5
    assert result.low_flag_recall == 0.5
    assert evaluate([1, 1], [2, 2], human_low_cut=0, flag_cut=0).spearman is None
    assert mean_cost_per_image(12, 4) == 3
    cases: list[tuple[list[float], list[float], float]] = [
        ([1], [1], 0),
        ([1, 2], [1], 0),
        ([1, math.nan], [1, 2], 0),
        ([1, 2], [1, 2], math.inf),
    ]
    for human, predicted, cutoff in cases:
        with pytest.raises(ValueError):
            evaluate(human, predicted, human_low_cut=cutoff, flag_cut=0)
