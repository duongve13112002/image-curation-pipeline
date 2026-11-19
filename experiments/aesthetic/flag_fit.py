"""Recall-first fit of the low-score flag cut (pure rule, no I/O)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

# Protocol-bound: two-sided 95 % normal quantile for the descriptive Wilson interval; never a decision input.
WILSON_Z = 1.96
# Protocol-bound profile sentinel: the cut is read from the digest-bound `fit-flag` report, never typed.
FIT_FROM_TUNE = "fit_from_tune"


class FlagFitRefused(ValueError):
    """The target cannot be met under the declared constraints; the cut is refused, never guessed."""


@dataclass(frozen=True)
class FlagFit:
    cut: float
    rank: int  # k: the number of human-low rows the cut must catch at least
    low_count: int
    scored: int
    flagged: int
    caught_low: int
    recall: float
    precision: float
    flag_rate: float
    tied_at_cut: int  # human-low rows whose score equals the cut (all of them are flagged)
    recall_wilson95: tuple[float, float]


def _share(value: Any, where: str) -> Fraction:
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 1:
        raise ValueError(f"{where} must be a finite number in (0, 1]")
    # The shortest decimal form is the intended value; the binary float 0.9 would round k = 0.9 * 200 up.
    return Fraction(repr(float(value)))


def wilson_interval(successes: int, total: int) -> tuple[float, float]:
    """Descriptive Wilson score interval of a proportion; (0, 1) when nothing was observed."""
    if total < 0 or not 0 <= successes <= total:
        raise ValueError("successes must lie within 0..total")
    if total == 0:
        return (0.0, 1.0)
    z2, p = WILSON_Z**2, successes / total
    centre = (p + z2 / (2 * total)) / (1 + z2 / total)
    half = WILSON_Z * math.sqrt(p * (1 - p) / total + z2 / (4 * total**2)) / (1 + z2 / total)
    return (max(0.0, centre - half), min(1.0, centre + half))


def fit_flag_cut(
    human: Sequence[float],
    predicted: Sequence[float | None],
    *,
    human_low_cut: float,
    target_recall: float,
    max_flag_rate: float,
) -> FlagFit:
    """Smallest cut whose recall of human-low rows reaches the target; flagged means predicted <= cut.

    Refuses (ValueError) on empty or mismatched input, an unscored or non-finite value, no human-low
    row, an out-of-range target or ceiling, and a cut that flags more than `max_flag_rate` of the rows.
    """
    target = _share(target_recall, "target_recall")
    ceiling = _share(max_flag_rate, "max_flag_rate")
    if type(human_low_cut) not in (int, float) or not math.isfinite(human_low_cut):
        raise ValueError("human_low_cut must be finite")
    if len(human) != len(predicted) or not human:
        raise ValueError("human and predicted scores must be nonempty and of equal length")
    if any(value is None for value in predicted):
        raise ValueError("unscored rows cannot be fitted")
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in (*human, *predicted)):  # type: ignore[arg-type]
        raise ValueError("scores must be finite numbers")
    pairs = [(float(x), float(y)) for x, y in zip(human, predicted, strict=True)]  # type: ignore[arg-type]
    low = sorted(y for x, y in pairs if x <= human_low_cut)
    if not low:
        raise ValueError("no human-low row: the recall target is undefined")
    rank = math.ceil(target * len(low))
    cut = low[rank - 1]
    flagged = sum(y <= cut for _, y in pairs)
    caught = sum(y <= cut for y in low)
    flag_rate = Fraction(flagged, len(pairs))
    if flag_rate > ceiling:
        raise FlagFitRefused(
            f"cut {cut} for target recall {target_recall} flags {flagged} of {len(pairs)} rows, "
            f"above max_flag_rate {max_flag_rate}"
        )
    return FlagFit(
        cut=cut,
        rank=rank,
        low_count=len(low),
        scored=len(pairs),
        flagged=flagged,
        caught_low=caught,
        recall=caught / len(low),
        precision=caught / flagged,
        flag_rate=float(flag_rate),
        tied_at_cut=sum(y == cut for y in low),
        recall_wilson95=wilson_interval(caught, len(low)),
    )
