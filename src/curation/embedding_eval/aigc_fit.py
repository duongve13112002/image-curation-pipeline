"""Fit a frozen-vector probe and evaluate a development-selected operating point."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from curation.fit.calibration import fit_logistic, predict_logistic
from curation.fit.intervals import interval

from .aigc_offline import wilson_outcome


def select_cut(
    scores: np.ndarray, labels: np.ndarray, budget: float, confidence: float, maximum: float
) -> float | None:
    """Choose the lowest development cut meeting the empirical budget and Wilson bound."""
    candidates = np.r_[np.unique(scores), np.nextafter(np.max(scores), np.inf)]
    negatives = scores[~labels]
    feasible = [
        float(cut)
        for cut in candidates
        if (count := int(np.count_nonzero(negatives >= cut))) / len(negatives) <= budget
        and interval(count, len(negatives), "wilson", confidence)[1] <= maximum
    ]
    return min(feasible) if feasible else None


def fit_evaluate(
    train_x: Any,
    train_y: Any,
    dev_x: Any,
    dev_y: Any,
    real_x: Any,
    heldout_x: Any,
    *,
    l2: float,
    max_iter: int,
    tolerance: float,
    dev_fpr_budget: float,
    confidence: float,
    max_fpr: float,
    min_recall: float,
) -> dict[str, Any]:
    """Train on train, pick a threshold on dev and measure only on separately provided test sets."""
    if isinstance(dev_fpr_budget, bool) or not isinstance(dev_fpr_budget, (int, float)):
        raise ValueError("dev FPR budget must be a number")
    if not math.isfinite(dev_fpr_budget) or not 0 <= dev_fpr_budget <= 1:
        raise ValueError("dev FPR budget must be finite and in [0, 1]")
    if not math.isfinite(max_fpr) or not 0 <= dev_fpr_budget <= max_fpr <= 1 or max_fpr == 0:
        raise ValueError("max_fpr must be positive and dev FPR budget must not exceed max_fpr")
    train = np.asarray(train_x, dtype=np.float64)
    dev = np.asarray(dev_x, dtype=np.float64)
    real = np.asarray(real_x, dtype=np.float64)
    heldout = np.asarray(heldout_x, dtype=np.float64)
    y_train = np.asarray(train_y)
    y_dev = np.asarray(dev_y)
    if train.ndim != 2 or train.shape[1] == 0:
        raise ValueError("training vectors must be a nonempty matrix")
    width = train.shape[1]
    for matrix in (train, dev, real, heldout):
        if matrix.ndim != 2 or matrix.shape[1] != width or not np.isfinite(matrix).all():
            raise ValueError("vectors must be finite matrices with one common width")
    if y_train.dtype != bool or y_train.shape != (len(train),):
        raise ValueError("training labels must be boolean and match vectors")
    if y_dev.dtype != bool or y_dev.shape != (len(dev),):
        raise ValueError("development labels must be boolean and match vectors")
    if not y_dev.any() or y_dev.all():
        return {"passed": False, "status": "inconclusive", "reason": "development data needs both classes"}
    if not len(real) or not len(heldout):
        raise ValueError("both held-out test populations are required")
    if not math.isfinite(l2) or not math.isfinite(tolerance):
        raise ValueError("fit settings must be finite")
    model = fit_logistic(train, y_train, l2=l2, max_iter=max_iter, tolerance=tolerance)
    scores = predict_logistic(model, dev)
    threshold = select_cut(scores, y_dev, dev_fpr_budget, confidence, max_fpr)
    if threshold is None:
        return {
            "passed": False,
            "status": "inconclusive",
            "reason": "development sample cannot satisfy the Wilson FPR bound",
        }
    false_positives = int(np.count_nonzero(predict_logistic(model, real) >= threshold))
    true_positives = int(np.count_nonzero(predict_logistic(model, heldout) >= threshold))
    return {
        "threshold": threshold,
        "status": "evaluated",
        "coefficients": model.coef,
        "intercept": model.intercept,
        "iterations": model.iterations,
        "false_positives": false_positives,
        "real_count": len(real),
        "true_positives": true_positives,
        "positive_count": len(heldout),
        **wilson_outcome(
            false_positives,
            len(real),
            true_positives,
            len(heldout),
            confidence=confidence,
            max_fpr=max_fpr,
            min_recall=min_recall,
        ),
    }
