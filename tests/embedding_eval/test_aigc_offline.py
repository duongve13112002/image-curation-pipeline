"""Synthetic fixtures for the offline AI-image pilot components."""

from __future__ import annotations

import pytest

from curation.embedding_eval.aigc_offline import FilePlan, plan_fetch, wilson_outcome


def test_fetch_plan_respects_cumulative_budget() -> None:
    file = FilePlan("https://example.invalid/a", "revision", "license: example", "a", 100, "a" * 64)
    assert plan_fetch([file], budget_bytes=101) == 100
    with pytest.raises(ValueError, match="budget"):
        plan_fetch(
            [file, FilePlan("https://example.invalid/b", "revision", "license: example", "b", 100, "b" * 64)],
            budget_bytes=150,
        )
    with pytest.raises(ValueError):
        plan_fetch([FilePlan("https://example.invalid/a", "", "license: example", "a", 100, "a" * 64)], 101)


def test_fetch_plan_rejects_credential_url_and_unsafe_filename() -> None:
    with pytest.raises(ValueError):
        plan_fetch([FilePlan("https://user@example.invalid/a", "revision", "license", "a", 1, "a" * 64)], 2)
    with pytest.raises(ValueError):
        plan_fetch([FilePlan("https://example.invalid/a", "revision", "license", "C:a", 1, "a" * 64)], 2)


def test_wilson_bounds_determine_pass_and_missing_data_fails() -> None:
    result = wilson_outcome(0, 200, 200, 200, confidence=0.95, max_fpr=0.05, min_recall=0.8)
    assert result["passed"] is True
    assert result["fpr_upper"] < 0.05
    assert result["recall_lower"] > 0.8
    assert wilson_outcome(0, 0, 200, 200, confidence=0.95, max_fpr=0.05, min_recall=0.8)["passed"] is False


def test_criterion_overrides_change_bounds_and_verdict() -> None:
    base = wilson_outcome(0, 200, 200, 200, confidence=0.95, max_fpr=0.05, min_recall=0.8)
    stricter_confidence = wilson_outcome(0, 200, 200, 200, confidence=0.99, max_fpr=0.05, min_recall=0.8)
    assert stricter_confidence["fpr_upper"] > base["fpr_upper"]
    assert stricter_confidence["recall_lower"] < base["recall_lower"]
    assert wilson_outcome(0, 200, 200, 200, confidence=0.95, max_fpr=0.001, min_recall=0.8)["passed"] is False
    assert wilson_outcome(0, 200, 200, 200, confidence=0.95, max_fpr=0.05, min_recall=1.0)["passed"] is False
    for key in ("confidence", "max_fpr", "min_recall"):
        args = {"confidence": 0.95, "max_fpr": 0.05, "min_recall": 0.8}
        args[key] = float("nan")
        with pytest.raises(ValueError, match=key):
            wilson_outcome(0, 200, 200, 200, **args)
