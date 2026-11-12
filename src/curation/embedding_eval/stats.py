"""Intervals of the A4 bake-off: a binomial interval per model and a paired bootstrap of the difference of two models.

Both read their method, confidence, resample count and seed from the profile (`ground_truth.intervals`,
`embedding.bakeoff.bootstrap`); nothing is typed here. Pure numpy and the standard library (no torch)."""

from __future__ import annotations

from collections.abc import Sequence
from statistics import NormalDist

import numpy as np

INTERVAL_METHODS = ("wilson", "normal")  # protocol-bound: the methods `ground_truth.intervals.method` names


def interval(k: int, n: int, method: str, confidence: float) -> tuple[float, float]:
    """Two-sided binomial interval of k successes in n trials, clipped to [0, 1]; (0, 1) for n = 0 (no evidence)."""
    if method not in INTERVAL_METHODS:
        raise ValueError(f"interval method must be one of {list(INTERVAL_METHODS)}, got {method!r}")
    if not 0 < confidence < 1:
        raise ValueError(f"confidence must be in (0, 1), got {confidence!r}")
    if n < 0 or not 0 <= k <= n:
        raise ValueError(f"need 0 <= k <= n, got k={k}, n={n}")
    if n == 0:
        return 0.0, 1.0
    z = NormalDist().inv_cdf(0.5 + confidence / 2)
    p = k / n
    if method == "normal":
        half = z * (p * (1 - p) / n) ** 0.5
        return max(0.0, p - half), min(1.0, p + half)
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * (p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5 / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def paired_group_bootstrap(
    a: Sequence[float] | np.ndarray,
    b: Sequence[float] | np.ndarray,
    groups: Sequence[str],
    *,
    resamples: int,
    seed: int,
    confidence: float,
) -> tuple[float, float, float]:
    """Mean of `a - b` over the units, with a percentile interval from resampling whole groups with replacement (units
    of one group, for example the folders of one keyword component, are not independent). `a` and `b` are the per-unit
    outcomes of the two models on the SAME units, in the same order. Returns (difference, low, high)."""
    if not (len(a) == len(b) == len(groups)):
        raise ValueError("a, b and groups must have one entry per unit")
    if len(a) == 0:
        raise ValueError("no units to compare")
    if resamples < 1 or not 0 < confidence < 1:
        raise ValueError("resamples must be >= 1 and confidence in (0, 1)")
    diff = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    names = sorted(set(groups))
    index = {g: i for i, g in enumerate(names)}
    sums = np.zeros(len(names))
    counts = np.zeros(len(names))
    for d, g in zip(diff, groups, strict=True):
        sums[index[g]] += d
        counts[index[g]] += 1
    draws = np.random.default_rng(seed).integers(0, len(names), size=(resamples, len(names)))
    means = sums[draws].sum(axis=1) / counts[draws].sum(axis=1)
    tail = (1 - confidence) / 2 * 100
    low, high = np.percentile(means, [tail, 100 - tail])
    return float(diff.mean()), float(low), float(high)


def group_interval(
    a: Sequence[float] | np.ndarray, groups: Sequence[str], *, resamples: int, seed: int, confidence: float
) -> tuple[float, float]:
    """Percentile interval of the mean of `a` from resampling whole groups with replacement (T-020b, review F7 of
    T-020a): the per-arm counterpart of the paired bootstrap, the same draws as a difference against zeros."""
    _, low, high = paired_group_bootstrap(
        a, np.zeros(len(a)), groups, resamples=resamples, seed=seed, confidence=confidence
    )
    return low, high
