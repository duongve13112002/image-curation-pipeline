from fractions import Fraction
from typing import Any

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from experiments.aesthetic.flag_fit import FlagFitRefused, fit_flag_cut, wilson_interval


def _fit(human: list[float], predicted: list[Any], **kwargs: Any) -> Any:
    options: dict[str, Any] = {"human_low_cut": 5.0, "target_recall": 0.5, "max_flag_rate": 1.0}
    options.update(kwargs)
    return fit_flag_cut(human, predicted, **options)


def test_cut_is_the_rank_k_low_prediction_and_reports_tune_figures() -> None:
    human = [1.0, 2.0, 3.0, 4.0, 9.0, 9.0]  # four low rows, two high
    predicted = [1.0, 2.0, 3.0, 4.0, 2.5, 8.0]
    fit = _fit(human, predicted, target_recall=0.75)
    assert (fit.rank, fit.cut, fit.low_count, fit.caught_low) == (3, 3.0, 4, 3)
    assert fit.flagged == 4 and fit.scored == 6  # the high row with prediction 2.5 is flagged too
    assert (fit.recall, fit.precision, fit.flag_rate) == (0.75, 0.75, 4 / 6)
    assert fit.tied_at_cut == 1


def test_decimal_target_is_not_inflated_by_binary_float_error() -> None:
    # 0.9 * 200 is 180.00000000000000444 in binary floating point: k must still be 180.
    human = [1.0] * 200
    predicted = [float(i) for i in range(200)]
    assert _fit(human, predicted, target_recall=0.9).rank == 180


def test_ties_flag_every_tied_row_and_report_the_overshoot() -> None:
    fit = _fit([1.0] * 4, [2.0, 2.0, 2.0, 3.0], target_recall=0.5)
    assert fit.cut == 2.0 and fit.caught_low == 3 and fit.recall == 0.75 and fit.tied_at_cut == 3


def test_target_one_flags_the_maximum_low_prediction() -> None:
    fit = _fit([1.0, 1.0, 9.0], [1.0, 3.0, 2.0], target_recall=1.0)
    assert fit.cut == 3.0 and fit.recall == 1.0


@pytest.mark.parametrize(
    ("human", "predicted", "kwargs", "message"),
    [
        ([], [], {}, "nonempty"),
        ([1.0], [1.0, 2.0], {}, "equal length"),
        ([9.0, 9.0], [1.0, 2.0], {}, "no human-low"),
        ([1.0], [None], {}, "unscored"),
        ([1.0], [float("nan")], {}, "finite"),
        ([float("inf")], [1.0], {}, "finite"),
        ([1.0], [1.0], {"human_low_cut": float("nan")}, "human_low_cut"),
        ([1.0], [1.0], {"target_recall": 0}, "target_recall"),
        ([1.0], [1.0], {"target_recall": 1.5}, "target_recall"),
        ([1.0], [1.0], {"target_recall": True}, "target_recall"),
        ([1.0], [1.0], {"max_flag_rate": 0}, "max_flag_rate"),
        ([1.0], [1.0], {"max_flag_rate": float("nan")}, "max_flag_rate"),
    ],
)
def test_invalid_input_is_refused(
    human: list[float], predicted: list[Any], kwargs: Any, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        _fit(human, predicted, **kwargs)


def test_flag_rate_ceiling_refuses_instead_of_guessing() -> None:
    human, predicted = [1.0, 9.0, 9.0, 9.0], [5.0, 1.0, 2.0, 3.0]
    with pytest.raises(FlagFitRefused, match="max_flag_rate"):
        _fit(human, predicted, target_recall=1.0, max_flag_rate=0.9)
    assert _fit(human, predicted, target_recall=1.0, max_flag_rate=1.0).flag_rate == 1.0
    # the boundary itself is accepted: 4 of 4 rows is rate 1.0 == ceiling
    assert _fit(human, predicted, target_recall=1.0, max_flag_rate=1).flagged == 4


def test_wilson_interval_bounds() -> None:
    assert wilson_interval(0, 0) == (0.0, 1.0)
    low, high = wilson_interval(90, 100)
    assert 0.82 < low < 0.84 and 0.94 < high < 0.96
    assert wilson_interval(0, 10)[0] == 0.0 and wilson_interval(10, 10)[1] == 1.0
    with pytest.raises(ValueError):
        wilson_interval(11, 10)


_rows = st.lists(
    st.tuples(st.integers(0, 10), st.integers(-20, 20)), min_size=1, max_size=40
)  # integer scores make ties common
_target = st.integers(1, 100).map(lambda n: n / 100)


@settings(derandomize=True, deadline=None, max_examples=200)
@given(_rows, _target)
def test_cut_reaches_target_minimally(rows: list[tuple[int, int]], target: float) -> None:
    human, predicted = [float(x) for x, _ in rows], [float(y) for _, y in rows]
    low = [y for x, y in zip(human, predicted, strict=True) if x <= 5.0]
    assume(low)
    fit = _fit(human, predicted, target_recall=target)
    exact = Fraction(repr(target))
    caught = sum(y <= fit.cut for y in low)
    assert Fraction(caught, len(low)) >= exact  # reaches the target
    assert fit.cut in low  # the cut is an observed low prediction
    smaller = [y for y in low if y < fit.cut]
    assert Fraction(sum(y <= max(smaller) for y in low), len(low)) < exact if smaller else True  # minimal
    assert fit.flagged == sum(y <= fit.cut for y in predicted) and fit.caught_low == caught


@settings(derandomize=True, deadline=None, max_examples=100)
@given(_rows, _target, _target)
def test_cut_is_monotone_in_target_and_permutation_invariant(
    rows: list[tuple[int, int]], first: float, second: float
) -> None:
    human, predicted = [float(x) for x, _ in rows], [float(y) for _, y in rows]
    assume(any(x <= 5.0 for x in human))
    low_target, high_target = sorted((first, second))
    assert (
        _fit(human, predicted, target_recall=low_target).cut
        <= _fit(human, predicted, target_recall=high_target).cut
    )
    assert (
        _fit(human[::-1], predicted[::-1], target_recall=low_target).cut
        == _fit(human, predicted, target_recall=low_target).cut
    )
