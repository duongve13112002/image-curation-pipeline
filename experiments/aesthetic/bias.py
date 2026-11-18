"""Descriptive group breakdown; no inferred or model-generated demographic labels."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from .metrics import Metrics, evaluate


def group_metrics(
    human: Sequence[float],
    predicted: Sequence[float],
    groups: Sequence[str],
    *,
    human_low_cut: float,
    flag_cut: float,
) -> dict[str, Metrics | None]:
    """Report each supplied theme or attribute; singletons have undefined metrics."""
    if len(human) != len(predicted) or len(human) != len(groups) or not human:
        raise ValueError("scores and groups must have equal nonzero lengths")
    # Validate even singleton rows and refuse non-finite inputs and cutoffs.
    if len(human) == 1:
        evaluate(
            [human[0], human[0]], [predicted[0], predicted[0]], human_low_cut=human_low_cut, flag_cut=flag_cut
        )
    else:
        evaluate(human, predicted, human_low_cut=human_low_cut, flag_cut=flag_cut)
    partitions: dict[str, tuple[list[float], list[float]]] = defaultdict(lambda: ([], []))
    for truth, score, group in zip(human, predicted, groups, strict=True):
        if not isinstance(group, str) or not group:
            raise ValueError("group must be a nonempty string")
        actual, scores = partitions[group]
        actual.append(truth)
        scores.append(score)
    return {
        name: evaluate(actual, scores, human_low_cut=human_low_cut, flag_cut=flag_cut)
        if len(actual) >= 2
        else None
        for name, (actual, scores) in partitions.items()
    }
