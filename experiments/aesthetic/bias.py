"""Descriptive group breakdown; no inferred or model-generated demographic labels."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Sequence
from typing import TypeVar

from .metrics import Metrics, RankMetrics, evaluate, rank_metrics

_T = TypeVar("_T")


def _grouped(
    human: Sequence[float],
    predicted: Sequence[float],
    groups: Sequence[str],
    score: Callable[[Sequence[float], Sequence[float]], _T],
) -> dict[str, _T | None]:
    if len(human) != len(predicted) or len(human) != len(groups) or not human:
        raise ValueError("scores and groups must have equal nonzero lengths")
    # Validate even singleton rows and refuse non-finite inputs and cutoffs.
    if len(human) == 1:
        score([human[0], human[0]], [predicted[0], predicted[0]])
    else:
        score(human, predicted)
    partitions: dict[str, tuple[list[float], list[float]]] = defaultdict(lambda: ([], []))
    for truth, value, group in zip(human, predicted, groups, strict=True):
        if not isinstance(group, str) or not group:
            raise ValueError("group must be a nonempty string")
        actual, scores = partitions[group]
        actual.append(truth)
        scores.append(value)
    return {
        name: score(actual, scores) if len(actual) >= 2 else None
        for name, (actual, scores) in partitions.items()
    }


def group_metrics(
    human: Sequence[float],
    predicted: Sequence[float],
    groups: Sequence[str],
    *,
    human_low_cut: float,
    flag_cut: float,
) -> dict[str, Metrics | None]:
    """Report each supplied theme or attribute; singletons have undefined metrics."""
    return _grouped(
        human, predicted, groups, lambda x, y: evaluate(x, y, human_low_cut=human_low_cut, flag_cut=flag_cut)
    )


def group_rank_metrics(
    human: Sequence[float], predicted: Sequence[float], groups: Sequence[str]
) -> dict[str, RankMetrics | None]:
    """The cut-free breakdown for rank-only evaluation."""
    return _grouped(human, predicted, groups, rank_metrics)
