"""The comparison of a calibrated VLM probability with a PRESENT cut fitted on calibrated values (T-KWFIX, decision 545).

A precision cut is one of the calibrated values the fit saw (`fit/cal_cuts.precision_cut`), so a row the fit counted AT the
cut must count there in S7 and S8 too. The fit computes a map with its own arithmetic (`fit/calibration.py`, tanh form of
the logistic) and the reader with its own (`vlm/stage_calibration.Entry.apply`, exp form), which may round apart by an ulp.

Absent cuts (`decision.vlm_*absent_p_max`) keep the exact `<=`: a rounding miss there only keeps an image (the R-001
direction), and a tolerance would add removals. Pure; no import from the VLM client package, so the S8 policy can use it.
"""

from __future__ import annotations

# safety-bound: float rounding between two arithmetics of one map, not a threshold (calibrated levels differ by far more,
# at least 1 / rows); the same value and meaning as `fit/result.py` EPS
CUT_TOLERANCE = 1e-9


def at_or_above(p: float, cut: float) -> bool:
    """A calibrated probability at or above a fitted present cut (`vlm.keyword_verification.p_min`, `decision.vlm_*present*`)."""
    return p >= cut - CUT_TOLERANCE
