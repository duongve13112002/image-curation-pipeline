"""An out-of-range integer in the ground-truth config is refused with the keyed error, never a raw OverflowError."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from curation.ground_truth.config import (
    v_finite,
    v_fraction_closed,
    v_fraction_open,
    v_positive,
)
from curation.ground_truth.errors import GroundTruthConfigError

VALIDATORS = [v_fraction_closed, v_fraction_open, v_positive, v_finite]


@pytest.mark.parametrize("validator", VALIDATORS)
@pytest.mark.parametrize("huge", [10**400, -(10**400)])
def test_huge_int_is_refused_with_the_key(validator: Callable[[Any, str], float], huge: int) -> None:
    with pytest.raises(GroundTruthConfigError, match=r"x\.key"):
        validator(huge, "x.key")


@pytest.mark.parametrize("validator", VALIDATORS)
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), True, "1"])
def test_non_finite_or_non_number_is_still_refused(validator: Callable[[Any, str], float], bad: Any) -> None:
    with pytest.raises(GroundTruthConfigError, match=r"x\.key"):
        validator(bad, "x.key")


def test_normal_int_and_float_pass() -> None:
    assert v_finite(-3, "p") == -3.0
    assert v_finite(2.5, "p") == 2.5
    assert v_positive(1, "p") == 1.0
    assert v_fraction_closed(1, "p") == 1.0
    assert v_fraction_open(0.5, "p") == 0.5
    assert v_finite(10**300, "p") == float(10**300)
