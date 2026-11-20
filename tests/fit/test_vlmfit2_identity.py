"""T-VLMFIT2: the VLM fit applies `fit.calibration.ece_max` and falls back to the identity (raw probability) when the fitted
map does not qualify. Tiny labelled doubles (no stage ran, no model was called); every number is a test value."""

from __future__ import annotations

import pytest
from cal_helpers import ROLES, cal_settings, vlm_world

from curation.fit.artifacts import finalize
from curation.fit.errors import FitConfigError
from curation.fit.pairs import SCORER, VlmRow, calibration_key_of
from curation.fit.result import NOT_RUN
from curation.fit.vlm import IDENTITY, NAMES, _fit_key, fit_vlm
from curation.vlm.stage_calibration import KEY_FIELDS, parse_calibration

KEY = calibration_key_of(ROLES[SCORER], "score_first_token", "openai_compatible", "model-a", "own")
Spec = list[tuple[float, int, int]]  # (raw answer, present rows, absent rows)


def rows(dev: Spec, test: Spec) -> list[VlmRow]:
    out: list[VlmRow] = []
    for split, spec in (("dev", dev), ("test", test)):
        for raw, present, absent in spec:
            for label, n in ((True, present), (False, absent)):
                out += [
                    VlmRow(
                        "s",
                        f"{split}-{raw}-{label}-{i}",
                        split,
                        SCORER,
                        "own",
                        KEY,
                        raw,
                        label,
                        "gold" if label else "construction",
                        ask_key=f"ak-{split}-{raw}-{label}-{i}",
                    )
                    for i in range(n)
                ]
    return out


# the raw answer is calibrated on test (10% present at 0.1, 90% at 0.9) but dev is shifted, so a map fitted on dev loses
CALIBRATED_TEST: Spec = [(0.1, 5, 45), (0.9, 45, 5)]
SHIFTED_DEV: Spec = [(0.1, 25, 25), (0.9, 47, 3)]
# the raw answer is miscalibrated on test as well: half of the 0.9 answers are absent
WRONG_TEST: Spec = [(0.1, 25, 25), (0.9, 25, 25)]


def test_a_map_that_loses_to_raw_gives_way_to_the_identity_when_raw_passes_the_bound() -> None:
    fit, row, numbers = _fit_key(KEY, rows(SHIFTED_DEV, CALIBRATED_TEST), cal_settings(router=False))
    assert fit is not None and fit.method == IDENTITY
    assert fit.entry()["method"] == "isotonic" and (fit.entry()["x"], fit.entry()["y"]) == (
        [0.0, 1.0],
        [0.0, 1.0],
    )
    assert row["status"] == "fitted" and row["method"] == IDENTITY
    assert row["test_brier_calibrated"] == row["test_brier_raw"] and "significantly worse" in row["reason"]
    assert row["test_ece"] == pytest.approx(0.0) and numbers["method"] == IDENTITY
    assert list(fit.apply([0.0, 0.37, 1.0])) == pytest.approx([0.0, 0.37, 1.0])


def test_no_entry_when_the_raw_probability_also_fails_the_bound_and_the_reason_says_so() -> None:
    fit, row, _ = _fit_key(KEY, rows(SHIFTED_DEV, WRONG_TEST), cal_settings(router=False))
    assert fit is None and row["status"] == "unconfirmed"
    assert "the raw probability's (identity) test ECE" in row["reason"] and "ece_max 0.2" in row["reason"]
    assert row["raw_test_ece"] > 0.2


# the raw answer is mildly miscalibrated (0.3 answers are 20% present, 0.7 answers 80%); a weakly regularised Platt map fitted on
# dev beats it on Brier, but it is not exactly calibrated, so its ECE is above a tiny bound
MILD: Spec = [(0.3, 10, 40), (0.7, 40, 10)]


def test_a_map_over_ece_max_is_refused_and_a_looser_bound_accepts_the_same_rows() -> None:
    data = rows(MILD, MILD)
    platt_only = {"fit.calibration.isotonic_min_per_class": 1000, "fit.calibration.l2": 0.01}
    fit, row, _ = _fit_key(KEY, data, cal_settings(router=False, **platt_only))
    assert fit is not None and fit.method == "platt" and row["test_ece"] > 0
    bound = row["test_ece"] / 2
    strict = cal_settings(router=False, **platt_only, **{"fit.calibration.ece_max": bound})
    refused, why, _ = _fit_key(KEY, data, strict)
    assert refused is None and why["status"] == "unconfirmed"
    assert f"fit.calibration.ece_max {bound}" in why["reason"] and "platt map's test ECE" in why["reason"]
    assert why["raw_test_ece"] > bound  # the identity fails the same bound, so the kind has no entry


def test_the_confirm_rule_decides_the_identity_like_the_router_head() -> None:
    # raw ECE 0.0 with an interval whose upper end is above the bound: `ci_lower` refuses what `point_estimate` accepts
    data = rows(SHIFTED_DEV, CALIBRATED_TEST)
    loose = _fit_key(KEY, data, cal_settings(router=False, **{"fit.calibration.ece_max": 0.01}))[0]
    strict = _fit_key(
        KEY, data, cal_settings(router=False, **{"fit.calibration.ece_max": 0.01, "fit.confirm": "ci_lower"})
    )[0]
    assert loose is not None and loose.method == IDENTITY and strict is None


def test_the_fit_result_carries_the_identity_entry_the_cuts_and_the_reason_of_a_kind_without_entry() -> None:
    # the other kinds are covered, so the file is adopted (T-E2ESRC: a file S7 refuses is not)
    own = rows(SHIFTED_DEV, CALIBRATED_TEST) + vlm_world(kinds=("candidate", "keyword"))
    result = fit_vlm(cal_settings(router=False), own, ROLES, {})
    doc = result[0].artifacts["vlm_fitted.json"]
    (own_entry,) = [e for e in doc["entries"] if e["key"]["request_kind"] == "own"]
    assert own_entry["method"] == "isotonic" and own_entry["x"] == [0.0, 1.0]
    assert "use the raw probability as is" in result[0].reason
    own_cuts = [r for r in result if r.name == NAMES[2]]
    assert own_cuts and "calibrated keys" not in own_cuts[0].reason  # the own cut is fitted on the raw scale
    # a kind without an entry is named with the fit's reason; the other kinds keep theirs
    mixed = [r for r in vlm_world(kinds=("candidate", "keyword"))] + rows(SHIFTED_DEV, WRONG_TEST)
    blocked = fit_vlm(cal_settings(router=False), mixed, ROLES, {})[0].counts["kinds_without_entry"]
    assert list(blocked) == ["own"] and "the raw probability's (identity) test ECE" in blocked["own"]


def test_the_identity_entry_is_read_by_s7_as_an_ordinary_entry() -> None:
    others = vlm_world(kinds=("candidate", "keyword"))
    result = fit_vlm(cal_settings(router=False), rows(SHIFTED_DEV, CALIBRATED_TEST) + others, ROLES, {})
    doc = finalize(
        dict(result[0].artifacts["vlm_fitted.json"]), "run-x", "evidence/fit/run-x/fit_evidence.md"
    )
    cal = parse_calibration(doc)
    assert not cal.collect and cal.has(KEY) and tuple(doc["entries"][0]["key"]) == KEY_FIELDS
    assert cal.calibrate(KEY, 0.37) == pytest.approx(0.37) and cal.calibrate(KEY, 1.0) == 1.0


def test_no_fitted_key_at_all_is_not_run_with_the_reasons() -> None:
    result = fit_vlm(cal_settings(router=False), rows(SHIFTED_DEV, WRONG_TEST), ROLES, {})
    assert result[0].status == NOT_RUN and "the raw probability's (identity) test ECE" in result[0].reason


@pytest.mark.parametrize("value", [0, -0.1, 1.5, "0.05", None, True])
def test_the_ece_bound_is_a_validated_fraction_and_a_missing_one_is_refused(value: object) -> None:
    with pytest.raises(FitConfigError, match="ece_max"):
        cal_settings(router=False, **{"fit.calibration.ece_max": value})
