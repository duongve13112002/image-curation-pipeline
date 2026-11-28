"""T-VLMMAPTIE (decision 268): the VLM fit keeps a fitted map whose test Brier is not significantly worse than the raw
probability's (paired bootstrap interval of map minus raw contains 0 or lies below it) when its test ECE is within
`fit.calibration.ece_max`. Tiny labelled doubles (no stage ran, no model was called); every number is a test value."""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pytest
from cal_helpers import ROLES, cal_settings, vlm_world
from test_vlmfit2_identity import CALIBRATED_TEST, KEY, SHIFTED_DEV, WRONG_TEST, rows

from curation.fit.calibration import (
    BrierDifference,
    CalibrationRefused,
    _bootstrap_interval,
    apply_isotonic,
    brier,
    brier_difference,
    choose_method,
    fit_isotonic,
    reliability,
)
from curation.fit.vlm import IDENTITY, _fit_key, fit_vlm

# dev is slightly shifted against a test on which the raw answer is calibrated: the isotonic map loses 0.0018 Brier on test,
# well inside the noise of 100 test rows (the old point-estimate rule refused it)
NEAR_DEV = [(0.1, 8, 42), (0.9, 45, 5)]
ISOTONIC = {"fit.calibration.isotonic_min_per_class": 20}
PLATT_ONLY = {
    "fit.calibration.isotonic_min_per_class": 1000
}  # a map that loses by 0.0135 with a lower end just above 0


def test_a_map_slightly_worse_inside_the_interval_is_kept_and_the_row_says_so() -> None:
    fit, row, numbers = _fit_key(KEY, rows(NEAR_DEV, CALIBRATED_TEST), cal_settings(router=False, **ISOTONIC))
    assert fit is not None and fit.method == "isotonic" and fit.method != IDENTITY
    assert row["status"] == "fitted" and row["rule"] == "map" and row["method"] == "isotonic"
    assert (
        row["test_brier_calibrated"] > row["test_brier_raw"]
    )  # worse at the point, which the old rule refused
    assert row["brier_diff"] == pytest.approx(row["test_brier_calibrated"] - row["test_brier_raw"])
    assert row["brier_diff_lower"] <= 0 <= row["brier_diff"] <= row["brier_diff_upper"]
    assert "not significantly worse, the map is kept" in row["reason"]
    assert numbers["brier_diff"] == row["brier_diff"]
    assert numbers["brier_diff_interval"] == [row["brier_diff_lower"], row["brier_diff_upper"]]


DIFF_COLUMNS = ("brier_diff", "brier_diff_lower", "brier_diff_upper")
_SHOWN = re.compile(
    r"difference ([+-]\d+\.\d{4}), [\d.]+% paired bootstrap interval \[([+-]\d+\.\d{4}), ([+-]\d+\.\d{4})\]"
)


def shown(row: dict[str, Any]) -> tuple[float, float, float]:
    """The Brier difference of a row, its interval low and high: the columns of a kept map, else the 4-decimal numbers of the
    refused map in the reason of an identity row (its columns are null)."""
    if row["brier_diff"] is not None:
        return row["brier_diff"], row["brier_diff_lower"], row["brier_diff_upper"]
    match = _SHOWN.search(row["reason"])
    assert match is not None, row["reason"]
    return float(match[1]), float(match[2]), float(match[3])


def test_a_map_clearly_worse_than_raw_falls_back_to_the_identity() -> None:
    fit, row, numbers = _fit_key(KEY, rows(SHIFTED_DEV, CALIBRATED_TEST), cal_settings(router=False))
    assert fit is not None and fit.method == IDENTITY
    assert row["status"] == "fitted" and row["rule"] == "identity_map_brier_worse"
    # T-P3BATCH1 item 2: the identity row carries no other method's numbers; the refused map's stay in the reason
    assert all(row[c] is None for c in DIFF_COLUMNS)
    assert (
        "entirely above 0: the map is significantly worse" in row["reason"]
        and "difference +" in row["reason"]
    )
    assert numbers["method"] == IDENTITY and numbers["brier_diff"] is None
    assert numbers["brier_diff_interval"] is None


def test_an_identity_row_after_an_ece_refusal_carries_no_brier_difference_and_names_it_in_the_reason() -> (
    None
):
    data = rows(NEAR_DEV, CALIBRATED_TEST)
    open_row = _fit_key(KEY, data, cal_settings(router=False, **ISOTONIC))[1]
    bound = open_row["test_ece"] / 2
    _, row, numbers = _fit_key(
        KEY, data, cal_settings(router=False, **ISOTONIC, **{"fit.calibration.ece_max": bound})
    )
    assert row["rule"] == "identity_map_ece_over"
    assert all(row[c] is None for c in DIFF_COLUMNS)  # the isotonic map's difference is not the identity's
    assert numbers["brier_diff"] is None and numbers["brier_diff_interval"] is None
    assert (
        f"difference {open_row['brier_diff']:+.4f}" in row["reason"]
    )  # ... and it stays readable in the reason
    # the identity's own Brier is the raw one, so the columns that name it stay equal
    assert row["test_brier_calibrated"] == row["test_brier_raw"]


def test_an_identity_row_without_a_fitted_map_has_the_same_null_columns() -> None:
    # an anti-correlated dev split: Platt's slope is not positive and isotonic is not tried, so no map exists
    anti = [(0.1, 45, 5), (0.9, 8, 42)]
    fit, row, numbers = _fit_key(KEY, rows(anti, CALIBRATED_TEST), cal_settings(router=False, **PLATT_ONLY))
    assert fit is not None and fit.method == IDENTITY and row["rule"] == "identity_no_map"
    assert "no map" in row["reason"]
    # the same artifact schema as the other identity rows: the columns are present and null
    assert all(c in row and row[c] is None for c in DIFF_COLUMNS) and numbers["brier_diff"] is None


def test_a_map_over_ece_max_is_still_refused_even_when_its_brier_is_not_worse() -> None:
    data = rows(NEAR_DEV, CALIBRATED_TEST)
    open_row = _fit_key(KEY, data, cal_settings(router=False, **ISOTONIC))[1]
    assert open_row["rule"] == "map" and open_row["test_ece"] > 0
    bound = (
        open_row["test_ece"] / 2
    )  # the raw probability is exactly calibrated on test (ECE 0), so it passes
    fit, row, _ = _fit_key(
        KEY, data, cal_settings(router=False, **ISOTONIC, **{"fit.calibration.ece_max": bound})
    )
    assert fit is not None and fit.method == IDENTITY and row["rule"] == "identity_map_ece_over"
    assert f"fit.calibration.ece_max {bound}" in row["reason"] and "isotonic map's test ECE" in row["reason"]
    assert (
        "not significantly worse" in row["reason"]
    )  # the Brier test passed: the bound alone refused the map


def test_the_other_rules_are_labelled() -> None:
    refused, row, _ = _fit_key(KEY, rows(SHIFTED_DEV, WRONG_TEST), cal_settings(router=False))
    assert refused is None and row["rule"] == "no_entry_raw_ece_over"
    tiny = [(0.1, 1, 1), (0.9, 1, 1)]
    refused, row, _ = _fit_key(KEY, rows(tiny, tiny), cal_settings(router=False))
    assert refused is None and row["rule"] == "no_entry_small" and "brier_diff" not in row


def test_the_decision_is_deterministic_for_a_fixed_seed_and_follows_the_profile_values() -> None:
    data = rows(NEAR_DEV, CALIBRATED_TEST)
    first = _fit_key(KEY, data, cal_settings(router=False, **PLATT_ONLY))[1]
    assert first == _fit_key(KEY, data, cal_settings(router=False, **PLATT_ONLY))[1]
    assert first["rule"] == "identity_map_brier_worse"
    diff, *interval = shown(first)
    assert interval[0] > 0  # lower end just above 0 at 95%

    def row_of(**overrides: object) -> dict[str, Any]:
        return _fit_key(KEY, data, cal_settings(router=False, **PLATT_ONLY, **overrides))[1]

    # a wider level takes the same rows to an interval that contains 0: the map is kept (the level is the profile's)
    wide = row_of(**{"ground_truth.intervals.confidence": 0.99})
    assert wide["rule"] == "map" and shown(wide)[0] == pytest.approx(diff, abs=1e-4)
    assert shown(wide)[1] < interval[0] and shown(wide)[2] > interval[1]
    narrow = shown(row_of(**{"ground_truth.intervals.confidence": 0.5}))
    assert narrow[1] > interval[0] and narrow[2] < interval[1]
    # the seed and the resample count are the profile's: another value draws another interval over the same point
    other_seed = shown(row_of(**{"ground_truth.seed": 4}))
    assert other_seed[0] == pytest.approx(diff, abs=1e-4) and other_seed[1:] != tuple(interval)
    other_n = shown(row_of(**{"fit.calibration.bootstrap_resamples": 7}))
    assert other_n[0] == pytest.approx(diff, abs=1e-4) and other_n[2] != interval[1]


def test_brier_difference_is_paired_signed_and_contains_its_point() -> None:
    y = np.array([True] * 30 + [False] * 30)
    raw = np.where(y, 0.7, 0.3)
    better = np.where(y, 0.9, 0.1)
    kw = {"resamples": 200, "seed": 1, "confidence": 0.95}
    gain = brier_difference(better, raw, y, **kw)
    assert gain.diff == pytest.approx(brier(better, y) - brier(raw, y)) and gain.diff < 0
    assert gain.lower <= gain.diff <= gain.upper < 0 and gain.not_worse
    loss = brier_difference(raw, better, y, **kw)
    assert loss.diff == pytest.approx(-gain.diff) and loss.lower > 0 and not loss.not_worse
    same = brier_difference(raw, raw, y, **kw)
    assert (same.diff, same.lower, same.upper) == (
        0.0,
        0.0,
        0.0,
    ) and same.not_worse  # paired: no spread at all
    assert brier_difference(better, raw, y, **kw) == gain  # fixed seed, fixed answer


def test_the_edge_of_not_significantly_worse_is_the_closed_interval_of_decision_268() -> None:
    # T-P3BATCH1 item 1: decision 268 keeps the map when the interval CONTAINS 0, so a lower end of exactly 0 is inside
    # (kept) and the smallest float above 0 is outside (refused); there is no tolerance to tune.
    assert BrierDifference(0.0, 0.0, 0.0).not_worse
    assert BrierDifference(0.01, 0.0, 0.02).not_worse  # the edge itself: the interval touches 0
    assert not BrierDifference(0.01, float(np.nextafter(0.0, 1.0)), 0.02).not_worse
    assert BrierDifference(-0.01, -0.02, -0.001).not_worse  # entirely below 0: better than raw
    # and through the bootstrap: a map that is the raw answer shifted by nothing has lower == 0 exactly and is kept
    y = np.array([True, False] * 20)
    p = np.where(y, 0.8, 0.2)
    gap = brier_difference(p, p, y, resamples=50, seed=3, confidence=0.9)
    assert gap.lower == 0.0 and gap.not_worse


def test_an_exact_tie_of_the_dev_cv_brier_goes_to_platt(monkeypatch: pytest.MonkeyPatch) -> None:
    # labelled double: both methods score the same K-fold Brier (the real scores never tie exactly on small data)
    import curation.fit.calibration as calibration

    monkeypatch.setattr(calibration, "_cv", lambda *a, **k: 0.125)
    dev = [r for r in rows(NEAR_DEV, CALIBRATED_TEST) if r.split == "dev"]
    s = cal_settings(router=False, **ISOTONIC)
    choice = choose_method(
        [r.raw for r in dev],
        [r.label for r in dev],
        l2=s.l2,
        max_iter=s.max_iter,
        tolerance=s.tolerance,
        folds=s.cv_folds,
        isotonic_min_per_class=s.isotonic_min_per_class,
        isotonic_min_block_rows=s.isotonic_min_block_rows,
    )
    assert choice.cv_brier == {"platt": 0.125, "isotonic": 0.125} and choice.method == "platt"


def test_the_method_is_chosen_on_dev_by_the_point_cv_brier_and_decision_268_judges_that_one_map() -> None:
    # T-P3BATCH1 item 3: `choose_method` (dev split, K-fold point Brier, tie to Platt) only picks WHICH map is offered; the
    # decision-268 interval is then taken on the test split for that one map against raw. Choosing the method by the test
    # interval would select on the test split, so the point Brier on dev is the consistent choice.
    data = rows(NEAR_DEV, CALIBRATED_TEST)
    s = cal_settings(router=False, **ISOTONIC)
    dev = [r for r in data if r.split == "dev"]
    choice = choose_method(
        [r.raw for r in dev],
        [r.label for r in dev],
        l2=s.l2,
        max_iter=s.max_iter,
        tolerance=s.tolerance,
        folds=s.cv_folds,
        isotonic_min_per_class=s.isotonic_min_per_class,
        isotonic_min_block_rows=s.isotonic_min_block_rows,
    )
    assert choice.method == min(choice.cv_brier, key=lambda m: (choice.cv_brier[m], m != "platt"))
    fit, row, _ = _fit_key(KEY, data, s)
    assert fit is not None and row["method"] == choice.method == "isotonic"
    test = [r for r in data if r.split == "test"]
    raw = np.array([r.raw for r in test])
    expected = brier_difference(
        fit.apply(raw),
        raw,
        [r.label for r in test],
        resamples=s.bootstrap_resamples,
        seed=s.seed,
        confidence=s.confidence,
    )
    assert (row["brier_diff"], row["brier_diff_lower"], row["brier_diff_upper"]) == (
        expected.diff,
        expected.lower,
        expected.upper,
    )  # the interval of decision 268 is of the chosen map only


@pytest.mark.parametrize(
    "kw",
    [{"resamples": 0}, {"seed": -1}, {"confidence": 1.0}, {"confidence": 0.0}],
    ids=lambda kw: next(iter(kw)),
)
def test_brier_difference_refuses_bad_settings_and_shapes(kw: dict[str, float]) -> None:
    ok = {"resamples": 10, "seed": 0, "confidence": 0.9}
    with pytest.raises(CalibrationRefused):
        brier_difference([0.5, 0.5], [0.4, 0.6], [True, False], **{**ok, **kw})  # type: ignore[arg-type]
    with pytest.raises(CalibrationRefused):
        brier_difference([0.5], [0.4, 0.6], [True, False], **ok)  # type: ignore[arg-type]


def test_the_shared_bootstrap_leaves_the_ece_interval_on_its_old_stream() -> None:
    # an independent copy of the inline loop `reliability()` had before the helper was shared (seed 3, 50 draws, same stream)
    ps = np.linspace(0.02, 0.98, 40)
    ys = (np.arange(40) % 3 == 0) | (ps > 0.8)
    rel = reliability(ps, ys, bins=5, resamples=50, seed=3, method="wilson", confidence=0.95)
    rng = np.random.default_rng(3)
    draws = []
    yf = ys.astype(np.float64)
    for _ in range(50):
        pick = rng.integers(0, ps.size, ps.size)
        idx = np.minimum((ps[pick] * 5).astype(np.int64), 4)
        total = sum(
            float((idx == b).sum()) * abs(float(ps[pick][idx == b].mean()) - float(yf[pick][idx == b].mean()))
            for b in range(5)
            if (idx == b).any()
        )
        draws.append(total / ps.size)
    lo, hi = np.quantile(draws, [0.025, 0.975])
    assert (rel.lower, rel.upper) == pytest.approx(
        (min(float(lo), rel.ece), max(float(hi), rel.ece)), abs=1e-12
    )


def test_the_fit_result_names_the_rule_and_the_interval_in_the_table_and_the_summary() -> None:
    # the other kinds are covered so the file is adopted (T-E2ESRC); their keys are not the subject here
    others = vlm_world(kinds=("candidate", "keyword"))
    result = fit_vlm(
        cal_settings(router=False, **ISOTONIC), rows(NEAR_DEV, CALIBRATED_TEST) + others, ROLES, {}
    )
    table = [r for r in result[0].tables["vlm_calibration_keys"] if r["key"].endswith("| own")]
    assert [r["rule"] for r in table] == ["map"] and table[0]["brier_diff"] > 0
    assert "none significantly worse than the raw probability" in result[0].reason
    assert (
        "use the raw probability as is" not in result[0].reason
    )  # the map, not the identity, is in the artifact
    (entry,) = [
        e for e in result[0].artifacts["vlm_fitted.json"]["entries"] if e["key"]["request_kind"] == "own"
    ]
    assert entry["method"] == "isotonic" and entry["x"] != [0.0, 1.0]
    dev_map = fit_isotonic(
        np.array([r.raw for r in rows(NEAR_DEV, [])]),
        np.array([r.label for r in rows(NEAR_DEV, [])]),
        min_block_rows=1,
    )
    assert list(apply_isotonic(dev_map, [0.1, 0.9])) == pytest.approx(
        [8 / 50, 45 / 50]
    )  # the dev rates: the map is the one fitted on dev


def test_the_interval_always_contains_the_point_estimate() -> None:
    # a draw statistic that never reaches the point (a skewed bootstrap): the interval is widened to it, so a map that is no
    # worse at the point is never refused by the Brier test
    assert _bootstrap_interval(10, 20, 0, 0.9, lambda pick: 1.0, 5.0) == (1.0, 5.0)
    assert _bootstrap_interval(10, 20, 0, 0.9, lambda pick: 1.0, -2.0) == (-2.0, 1.0)
