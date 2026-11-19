"""Per-image score comparisons with explicit tie and undefined-value semantics."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import correlation


def _pairs(human: Sequence[float], predicted: Sequence[float]) -> list[tuple[float, float]]:
    if len(human) != len(predicted) or len(human) < 2:
        raise ValueError("scores must have equal lengths of at least two")
    pairs = list(zip(human, predicted, strict=True))
    if not all(math.isfinite(x) and math.isfinite(y) for x, y in pairs):
        raise ValueError("scores must be finite")
    return pairs


def _ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=values.__getitem__)
    ranks = [0.0] * len(values)
    start = 0
    while start < len(order):
        end = start + 1
        while end < len(order) and values[order[end]] == values[order[start]]:
            end += 1
        average_rank = (start + 1 + end) / 2
        for index in order[start:end]:
            ranks[index] = average_rank
        start = end
    return ranks


def _correlation(x: Sequence[float], y: Sequence[float]) -> float | None:
    if len(set(x)) < 2 or len(set(y)) < 2:
        return None
    return correlation(x, y)


def _ordered_pairs(pairs: list[tuple[float, float]]) -> tuple[int, int]:
    """Count concordant and comparable pairs in O(n log n), excluding ties."""
    ordered = sorted(pairs)
    levels = {value: index + 1 for index, value in enumerate(sorted({y for _, y in pairs}))}
    tree = [0] * (len(levels) + 1)

    def prefix(index: int) -> int:
        total = 0
        while index:
            total += tree[index]
            index -= index & -index
        return total

    concordant = comparable = seen = start = 0
    while start < len(ordered):
        end = start + 1
        while end < len(ordered) and ordered[end][0] == ordered[start][0]:
            end += 1
        for _, y in ordered[start:end]:
            index = levels[y]
            lower = prefix(index - 1)
            equal = prefix(index) - lower
            concordant += lower
            comparable += seen - equal
        for _, y in ordered[start:end]:
            index = levels[y]
            while index < len(tree):
                tree[index] += 1
                index += index & -index
        seen += end - start
        start = end
    return concordant, comparable


@dataclass(frozen=True)
class RankMetrics:
    pearson: float | None
    spearman: float | None
    pairwise_agreement: float | None
    comparable_pairs: int


@dataclass(frozen=True)
class Metrics:
    pearson: float | None
    spearman: float | None
    pairwise_agreement: float | None
    comparable_pairs: int
    low_flag_precision: float | None
    low_flag_recall: float | None
    flagged: int
    human_low: int


def _rank_metrics(
    human: Sequence[float], predicted: Sequence[float], pairs: list[tuple[float, float]]
) -> RankMetrics:
    concordant, comparable = _ordered_pairs(pairs)
    return RankMetrics(
        pearson=_correlation(human, predicted),
        spearman=_correlation(_ranks(human), _ranks(predicted)),
        pairwise_agreement=concordant / comparable if comparable else None,
        comparable_pairs=comparable,
    )


def rank_metrics(human: Sequence[float], predicted: Sequence[float]) -> RankMetrics:
    """Cut-free metrics for a scale with no low-quality or flag cut; ties are excluded from pairs."""
    return _rank_metrics(human, predicted, _pairs(human, predicted))


def evaluate(
    human: Sequence[float], predicted: Sequence[float], *, human_low_cut: float, flag_cut: float
) -> Metrics:
    """Exclude ties in either score from pairwise ordering; undefined rates are None."""
    pairs = _pairs(human, predicted)
    if not math.isfinite(human_low_cut) or not math.isfinite(flag_cut):
        raise ValueError("cutoffs must be finite")
    rank = _rank_metrics(human, predicted, pairs)
    flagged = sum(y <= flag_cut for _, y in pairs)
    human_low = sum(x <= human_low_cut for x, _ in pairs)
    true_positive = sum(x <= human_low_cut and y <= flag_cut for x, y in pairs)
    return Metrics(
        pearson=rank.pearson,
        spearman=rank.spearman,
        pairwise_agreement=rank.pairwise_agreement,
        comparable_pairs=rank.comparable_pairs,
        low_flag_precision=true_positive / flagged if flagged else None,
        low_flag_recall=true_positive / human_low if human_low else None,
        flagged=flagged,
        human_low=human_low,
    )


def mean_cost_per_image(elapsed_seconds: float, image_count: int) -> float:
    if not math.isfinite(elapsed_seconds) or elapsed_seconds < 0 or image_count <= 0:
        raise ValueError("elapsed time and image count are invalid")
    return elapsed_seconds / image_count
