"""`FitSettings`: every key read from values, a non-default override changes the field, a bad or missing value is refused."""

from __future__ import annotations

from typing import Any

import pytest

from curation.fit import FitConfigError, FitSettings
from curation.profile import Sentinel
from fit_helpers import fit_minus, fit_set, fit_settings, fit_values

OVERRIDES: list[tuple[str, Any, str, Any]] = [
    ("decision.recall_target", 0.75, "recall_target", 0.75),
    ("decision.review_budget_fraction", 0.0, "review_budget_fraction", 0.0),
    ("ground_truth.intervals.method", "normal", "interval_method", "normal"),
    ("ground_truth.intervals.confidence", 0.8, "confidence", 0.8),
    ("ground_truth.min_items_per_class", 17, "min_items_per_class", 17),
    ("fit.min_folders_per_class", 9, "min_folders_per_class", 9),
    ("fit.dup_merge_precision_min", 0.97, "dup_merge_precision_min", 0.97),
    ("fit.confirm", "ci_lower", "confirm", "ci_lower"),
    ("fit.report_root", "runs/other/fit", "report_root", "runs/other/fit"),
    ("fit.evidence_root", "ev/other", "evidence_root", "ev/other"),
    ("dedup.near_dup.start.phash_hamming_max", 10, "start_phash_hamming_max", 10),
    ("dedup.near_dup.start.sscd_cosine_min", 0.7, "start_sscd_cosine_min", 0.7),
]


@pytest.mark.parametrize(("key", "value", "field", "expected"), OVERRIDES)
def test_a_non_default_value_reaches_the_settings(key: str, value: Any, field: str, expected: Any) -> None:
    assert getattr(fit_settings(**{key: value}), field) == expected


@pytest.mark.parametrize("name", ["min_side", "aspect", "file_bytes"])
def test_filter_start_and_enabled_reach_the_settings(name: str) -> None:
    s = fit_settings(**{f"filters.{name}.start": 77, f"filters.{name}.enabled": False})
    cut = getattr(s, name)
    assert cut.start == 77 and cut.enabled is False


BAD: list[tuple[str, Any]] = [
    ("decision.recall_target", 0),
    ("decision.recall_target", 1.2),
    ("decision.review_budget_fraction", -0.1),
    ("ground_truth.intervals.method", "bayes"),
    ("ground_truth.intervals.confidence", 1.0),
    ("ground_truth.min_items_per_class", 0),
    ("ground_truth.min_items_per_class", True),
    ("fit.min_folders_per_class", 0),
    ("fit.dup_merge_precision_min", 0),
    ("fit.confirm", "always"),
    ("fit.report_root", "/abs/runs"),
    ("fit.report_root", "../outside"),
    ("fit.report_root", "C:/x"),
    ("fit.evidence_root", "/abs/ev"),
    ("fit.evidence_root", "../outside"),
    ("filters.min_side.start", 0),
    ("filters.aspect.start", 0),
    ("filters.file_bytes.enabled", "yes"),
    ("dedup.near_dup.start.phash_hamming_max", -1),
    ("dedup.near_dup.start.sscd_cosine_min", 1.5),
]


@pytest.mark.parametrize(("key", "value"), BAD)
def test_an_out_of_range_value_is_refused_with_its_key(key: str, value: Any) -> None:
    with pytest.raises(FitConfigError, match=key.rsplit(".", 1)[-1]):
        FitSettings.from_values(fit_set(fit_values(), key, value))


@pytest.mark.parametrize(
    "key",
    [
        "decision",
        "decision.recall_target",
        "decision.review_budget_fraction",  # the health fit reads it (T-HEALTHFIT)
        "ground_truth.intervals",
        "ground_truth.min_items_per_class",
        "fit",
        "fit.min_folders_per_class",
        "fit.dup_merge_precision_min",
        "fit.confirm",
        "fit.report_root",
        "fit.evidence_root",
        "filters.min_side.start",
        "filters.aspect.enabled",
        "dedup.near_dup.start",
    ],
)
def test_a_missing_value_is_refused_not_defaulted(key: str) -> None:
    with pytest.raises(FitConfigError, match="missing"):
        FitSettings.from_values(fit_minus(fit_values(), key))


@pytest.mark.parametrize(
    "key", ["ground_truth.min_items_per_class", "fit.min_folders_per_class", "fit.confirm"]
)
def test_a_sentinel_is_refused_and_names_it(key: str) -> None:
    values = fit_set(fit_values(), key, Sentinel("design_required"))
    with pytest.raises(FitConfigError, match="design_required"):
        FitSettings.from_values(values)


def test_the_view_changes_with_every_value_that_changes_a_result() -> None:
    base = fit_settings().view()
    for key, value, _, _ in OVERRIDES:
        if key in ("fit.report_root", "fit.evidence_root"):
            assert fit_settings(**{key: value}).view() == base  # where the report goes is not a result
        else:
            assert fit_settings(**{key: value}).view() != base, key
