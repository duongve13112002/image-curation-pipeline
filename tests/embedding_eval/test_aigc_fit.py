"""Synthetic probe experiment: the test data cannot select its operating point."""

from typing import Any

import numpy as np
import pytest

from curation.embedding_eval import aigc_fit
from curation.embedding_eval.aigc_fit import fit_evaluate
from curation.fit.calibration import fit_logistic


def test_probe_selects_cut_on_dev_and_reports_heldout_bounds() -> None:
    train_x = np.array([[-2.0], [-1.0], [1.0], [2.0]])
    train_y = np.array([False, False, True, True])
    dev_x = np.array([[-3.0], [-2.0], [1.0], [2.0]])
    dev_y = np.array([False, False, True, True])
    real_x = np.array([[-1.5], [-2.5]])
    heldout_x = np.array([[1.5], [3.0]])
    result = fit_evaluate(
        train_x,
        train_y,
        dev_x,
        dev_y,
        real_x,
        heldout_x,
        l2=0.1,
        max_iter=100,
        tolerance=1e-8,
        dev_fpr_budget=0.1,
        confidence=0.95,
        max_fpr=0.8,
        min_recall=0.2,
    )
    changed = fit_evaluate(
        train_x,
        train_y,
        dev_x,
        dev_y,
        real_x,
        -heldout_x,
        l2=0.1,
        max_iter=100,
        tolerance=1e-8,
        dev_fpr_budget=0.1,
        confidence=0.95,
        max_fpr=0.8,
        min_recall=0.2,
    )
    assert result["threshold"] == changed["threshold"]
    assert result["true_positives"] == 2
    assert changed["true_positives"] == 0
    assert result["false_positives"] == 0


def test_empty_development_real_group_is_inconclusive() -> None:
    x = np.array([[-1.0], [1.0]])
    result = fit_evaluate(
        x,
        np.array([False, True]),
        x,
        np.array([True, True]),
        x,
        x,
        l2=0.1,
        max_iter=100,
        tolerance=1e-8,
        dev_fpr_budget=0.05,
        confidence=0.95,
        max_fpr=0.05,
        min_recall=0.8,
    )
    assert result["status"] == "inconclusive" and not result["passed"]


def test_development_budget_changes_the_selected_cut() -> None:
    train = np.array([[-2.0], [-1.0], [1.0], [2.0]])
    labels = np.array([False, False, True, True])
    dev = np.array([[-2.0], [1.5], [1.0], [2.0]])
    kwargs: dict[str, Any] = dict(
        l2=0.2, max_iter=50, tolerance=1e-6, confidence=0.95, max_fpr=1.0, min_recall=0.8
    )
    strict = fit_evaluate(train, labels, dev, labels, train[:2], train[2:], dev_fpr_budget=0.0, **kwargs)
    relaxed = fit_evaluate(train, labels, dev, labels, train[:2], train[2:], dev_fpr_budget=1.0, **kwargs)
    assert strict["threshold"] > relaxed["threshold"]


def test_optimizer_settings_are_forwarded(monkeypatch: pytest.MonkeyPatch) -> None:
    original = fit_logistic
    seen: dict[str, Any] = {}

    def recording_fit(*args: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(aigc_fit, "fit_logistic", recording_fit)
    vectors = np.array([[-2.0], [-1.0], [1.0], [2.0]])
    labels = np.array([False, False, True, True])
    fit_evaluate(
        vectors,
        labels,
        vectors,
        labels,
        vectors[:2],
        vectors[2:],
        l2=0.2,
        max_iter=50,
        tolerance=1e-6,
        dev_fpr_budget=0.1,
        confidence=0.95,
        max_fpr=0.8,
        min_recall=0.8,
    )
    assert seen == {"l2": 0.2, "max_iter": 50, "tolerance": 1e-6}


def test_wilson_bound_can_make_development_sample_insufficient() -> None:
    x = np.array([[-1.0], [1.0]])
    labels = np.array([False, True])
    result = fit_evaluate(
        x,
        labels,
        x,
        labels,
        x[:1],
        x[1:],
        l2=0.1,
        max_iter=50,
        tolerance=1e-6,
        dev_fpr_budget=0.05,
        confidence=0.95,
        max_fpr=0.05,
        min_recall=0.8,
    )
    assert result["status"] == "inconclusive" and not result["passed"]


def test_wilson_selects_cut_from_hand_counted_negatives() -> None:
    scores = np.array([0.1] * 98 + [0.6, 0.9, 0.8])
    labels = np.array([False] * 100 + [True])
    # At 0.9: 1/100, whose Wilson upper bound exceeds 0.05; at nextafter(0.9), 0/100 passes.
    assert aigc_fit.select_cut(scores, labels, 0.05, 0.95, 0.05) == np.nextafter(0.9, np.inf)
