"""Confidence intervals of a proportion (`ground_truth.intervals`, docs/stages/G-ground-truth.md, note N149).

`wilson` is the default because the sets are a few hundred items or fewer and the rates sit near 0 and 1: the Wilson
score interval never leaves [0, 1], is not empty at k = 0 or k = n, and keeps its coverage where the normal (Wald)
interval collapses to a point. Closed forms at the edges (z the two-sided normal quantile of `confidence`):

    k = 0:  [0, z^2 / (n + z^2)]        k = n:  [n / (n + z^2), 1]

`normal` is the Wald interval p +- z sqrt(p (1 - p) / n), clamped to [0, 1]; it is zero-width at k = 0 and k = n and is
offered because the profile allows it (a reader of the report sees the width).
"""

from __future__ import annotations

import math
from statistics import NormalDist

from .errors import FitConfigError

METHODS = ("wilson", "normal")


def z_of(confidence: float) -> float:
    """Two-sided standard-normal quantile: the z with P(|Z| <= z) = confidence."""
    if not 0 < confidence < 1:
        raise FitConfigError(f"confidence must be in (0, 1), got {confidence!r}")
    return NormalDist().inv_cdf(0.5 + confidence / 2)


def interval(k: int, n: int, method: str, confidence: float) -> tuple[float, float]:
    """(lower, upper) of the proportion k / n; (0, 1) when n is 0 (no information)."""
    if method not in METHODS:
        raise FitConfigError(f"interval method must be one of {list(METHODS)}, got {method!r}")
    if n < 0 or not 0 <= k <= n:
        raise FitConfigError(f"need 0 <= k <= n, got k={k}, n={n}")
    if n == 0:
        return 0.0, 1.0
    z = z_of(confidence)
    p = k / n
    if method == "normal":
        half = z * math.sqrt(p * (1 - p) / n)
        return max(0.0, p - half), min(1.0, p + half)
    z2 = z * z
    denom = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    lo = 0.0 if k == 0 else max(0.0, centre - half)
    hi = 1.0 if k == n else min(1.0, centre + half)
    return lo, hi
