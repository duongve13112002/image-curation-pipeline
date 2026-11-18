import math

import pytest

from experiments.aesthetic.bias import group_metrics


def test_breakdown_and_singletons() -> None:
    result = group_metrics([1, 2, 3], [1, 2, 7], ["a", "a", "b"], human_low_cut=1, flag_cut=1)
    assert result["a"] is not None
    assert result["a"].spearman == pytest.approx(1)
    assert result["b"] is None


@pytest.mark.parametrize(
    ("human", "predicted", "groups", "cut"),
    [([1], [1], [""], 0), ([1], [math.nan], ["a"], 0), ([1], [1], ["a"], math.inf), ([1], [], ["a"], 0)],
)
def test_invalid_breakdown(human: list[float], predicted: list[float], groups: list[str], cut: float) -> None:
    with pytest.raises(ValueError):
        group_metrics(human, predicted, groups, human_low_cut=cut, flag_cut=0)
