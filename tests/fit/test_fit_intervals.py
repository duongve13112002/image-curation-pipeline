"""Confidence intervals: closed forms at k = 0 and k = n, the score equation, monotonicity, refusals (note N149)."""

from __future__ import annotations

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.fit import FitConfigError, interval, z_of

CONFIDENCES = [0.5, 0.9, 0.95, 0.99]


def test_z_of_95_is_the_textbook_quantile() -> None:
    assert z_of(0.95) == pytest.approx(1.959963984540054, abs=1e-12)
    assert z_of(0.9) == pytest.approx(1.6448536269514722, abs=1e-12)


@pytest.mark.parametrize("confidence", CONFIDENCES)
@pytest.mark.parametrize("n", [1, 5, 30, 300])
def test_wilson_closed_form_at_k_zero(n: int, confidence: float) -> None:
    z2 = z_of(confidence) ** 2
    lo, hi = interval(0, n, "wilson", confidence)
    assert lo == 0.0
    assert hi == pytest.approx(z2 / (n + z2), abs=1e-12)


@pytest.mark.parametrize("confidence", CONFIDENCES)
@pytest.mark.parametrize("n", [1, 5, 30, 300])
def test_wilson_closed_form_at_k_equal_n(n: int, confidence: float) -> None:
    z2 = z_of(confidence) ** 2
    lo, hi = interval(n, n, "wilson", confidence)
    assert hi == 1.0
    assert lo == pytest.approx(n / (n + z2), abs=1e-12)


def test_wilson_known_values_for_the_dev_profile_design_choice() -> None:
    lo, hi = interval(29, 30, "wilson", 0.95)  # the numbers quoted in configs/curation.dev.fitted.yaml
    assert (round(lo, 3), round(hi, 3)) == (0.833, 0.994)
    lo, hi = interval(8, 8, "wilson", 0.95)
    assert round(lo, 3) == 0.676 and hi == 1.0


def test_normal_interval_collapses_at_the_edges_and_matches_the_formula() -> None:
    assert interval(0, 40, "normal", 0.95) == (0.0, 0.0)
    assert interval(40, 40, "normal", 0.95) == (1.0, 1.0)
    z = z_of(0.95)
    lo, hi = interval(20, 40, "normal", 0.95)
    half = z * math.sqrt(0.25 / 40)
    assert lo == pytest.approx(0.5 - half) and hi == pytest.approx(0.5 + half)


def test_no_items_means_no_information() -> None:
    assert interval(0, 0, "wilson", 0.95) == (0.0, 1.0)
    assert interval(0, 0, "normal", 0.95) == (0.0, 1.0)


@given(n=st.integers(1, 400), data=st.data(), confidence=st.sampled_from(CONFIDENCES))
def test_wilson_bounds_solve_the_score_equation(n: int, data: st.DataObject, confidence: float) -> None:
    k = data.draw(st.integers(1, n - 1)) if n > 1 else 1
    z = z_of(confidence)
    lo, hi = interval(k, n, "wilson", confidence)
    p = k / n
    assert 0.0 <= lo <= p <= hi <= 1.0
    for x in (lo, hi) if 0 < k < n else ():
        # Wilson's bounds are the two roots of (p - x)^2 = z^2 x (1 - x) / n
        assert (p - x) ** 2 == pytest.approx(z * z * x * (1 - x) / n, abs=1e-9)


@given(n=st.integers(1, 200), data=st.data())
def test_wilson_interval_shrinks_when_the_sample_doubles(n: int, data: st.DataObject) -> None:
    k = data.draw(st.integers(0, n))
    lo1, hi1 = interval(k, n, "wilson", 0.95)
    lo2, hi2 = interval(2 * k, 2 * n, "wilson", 0.95)
    assert hi2 - lo2 < hi1 - lo1


@pytest.mark.parametrize(
    ("k", "n", "method", "confidence"),
    [(1, 5, "bayes", 0.95), (6, 5, "wilson", 0.95), (-1, 5, "wilson", 0.95), (1, -5, "wilson", 0.95)],
)
def test_bad_arguments_are_refused(k: int, n: int, method: str, confidence: float) -> None:
    with pytest.raises(FitConfigError):
        interval(k, n, method, confidence)


@pytest.mark.parametrize("confidence", [0.0, 1.0, -0.1, 1.5])
def test_confidence_outside_the_open_unit_interval_is_refused(confidence: float) -> None:
    with pytest.raises(FitConfigError):
        z_of(confidence)
