"""T-VLMMAPTIE (decision 268): the VLM fit keeps a fitted map whose test Brier is not significantly worse than the raw
probability's (paired bootstrap interval of map minus raw contains 0 or lies below it) when its test ECE is within
`fit.calibration.ece_max`. Tiny labelled doubles (no stage ran, no model was called); every number is a test value."""

from __future__ import annotations

import numpy as np
import pytest
from cal_helpers import ROLES, cal_settings
from test_vlmfit2_identity import CALIBRATED_TEST, KEY, SHIFTED_DEV, WRONG_TEST, rows

from curation.fit.calibration import (
    CalibrationRefused,
    _bootstrap_interval,
    apply_isotonic,
    brier,
    brier_difference,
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


def test_a_map_clearly_worse_than_raw_falls_back_to_the_identity() -> None:
    fit, row, numbers = _fit_key(KEY, rows(SHIFTED_DEV, CALIBRATED_TEST), cal_settings(router=False))
    assert fit is not None and fit.method == IDENTITY
    assert row["status"] == "fitted" and row["rule"] == "identity_map_brier_worse"
    assert 0 < row["brier_diff_lower"] <= row["brier_diff"] <= row["brier_diff_upper"]
    assert "entirely above 0: the map is significantly worse" in row["reason"]
    assert numbers["method"] == IDENTITY and numbers["brier_diff"] == row["brier_diff"]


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
    assert row["brier_diff_lower"] <= 0  # the Brier test passed: the bound alone refused the map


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
    assert (
        first["rule"] == "identity_map_brier_worse" and 0 < first["brier_diff_lower"]
    )  # lower end just above 0 at 95%
    interval = (first["brier_diff_lower"], first["brier_diff_upper"])

    def row_of(**overrides: object) -> dict[str, object]:
        return _fit_key(KEY, data, cal_settings(router=False, **PLATT_ONLY, **overrides))[1]

    # a wider level takes the same rows to an interval that contains 0: the map is kept (the level is the profile's)
    wide = row_of(**{"ground_truth.intervals.confidence": 0.99})
    assert wide["rule"] == "map" and wide["brier_diff"] == first["brier_diff"]
    assert wide["brier_diff_lower"] < interval[0] and wide["brier_diff_upper"] > interval[1]
    narrow = row_of(**{"ground_truth.intervals.confidence": 0.5})
    assert narrow["brier_diff_lower"] > interval[0] and narrow["brier_diff_upper"] < interval[1]
    # the seed and the resample count are the profile's: another value draws another interval over the same point
    other_seed = row_of(**{"ground_truth.seed": 4})
    assert other_seed["brier_diff"] == first["brier_diff"] and (other_seed["brier_diff_lower"],) != (
        interval[0],
    )
    other_n = row_of(**{"fit.calibration.bootstrap_resamples": 7})
    assert other_n["brier_diff"] == first["brier_diff"] and other_n["brier_diff_upper"] != interval[1]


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
    result = fit_vlm(cal_settings(router=False, **ISOTONIC), rows(NEAR_DEV, CALIBRATED_TEST), ROLES, {})
    table = result[0].tables["vlm_calibration_keys"]
    assert [r["rule"] for r in table] == ["map"] and table[0]["brier_diff"] > 0
    assert "none significantly worse than the raw probability" in result[0].reason
    assert (
        "use the raw probability as is" not in result[0].reason
    )  # the map, not the identity, is in the artifact
    entry = result[0].artifacts["vlm_fitted.json"]["entries"][0]
    assert entry["method"] == "isotonic" and entry["x"] != [0.0, 1.0]
    dev_map = fit_isotonic(
        np.array([r.raw for r in rows(NEAR_DEV, [])]), np.array([r.label for r in rows(NEAR_DEV, [])])
    )
    assert list(apply_isotonic(dev_map, [0.1, 0.9])) == pytest.approx(
        [8 / 50, 45 / 50]
    )  # the dev rates: the map is the one fitted on dev


def test_the_interval_always_contains_the_point_estimate() -> None:
    # a draw statistic that never reaches the point (a skewed bootstrap): the interval is widened to it, so a map that is no
    # worse at the point is never refused by the Brier test
    assert _bootstrap_interval(10, 20, 0, 0.9, lambda pick: 1.0, 5.0) == (1.0, 5.0)
    assert _bootstrap_interval(10, 20, 0, 0.9, lambda pick: 1.0, -2.0) == (-2.0, 1.0)
