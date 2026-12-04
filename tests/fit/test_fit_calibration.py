"""The numerics of the calibration fits (T-022b): closed forms, Hypothesis properties (derandomized `ci` profile, conftest),
refusal of degenerate inputs, and equality with the readers' arithmetic."""

from __future__ import annotations

import json
import math
from typing import Any

import numpy as np
import pytest
from cal_helpers import ROLES, cal_settings
from hypothesis import given
from hypothesis import strategies as st

from curation.fit.artifacts import collect_document, finalize
from curation.fit.calibration import (
    CalibrationRefused,
    apply_isotonic,
    apply_platt,
    brier,
    choose_method,
    ece_confirms,
    fit_isotonic,
    fit_logistic,
    fit_platt,
    predict_logistic,
    reliability,
)
from curation.fit.pairs import calibration_key_of
from curation.vlm.stage_calibration import parse_calibration

SOLVER: dict[str, Any] = {"l2": 1e-3, "max_iter": 100, "tolerance": 1e-9}
# T-KWFIX: plain pool-adjacent-violators levels
CHOICE: dict[str, Any] = {**SOLVER, "isotonic_min_block_rows": 1}
scores = st.lists(st.floats(0, 1, allow_nan=False), min_size=4, max_size=40)


def labelled(raw: list[float]) -> tuple[list[float], list[bool]]:
    """Labels that rise with the score, both classes present (a monotone world: the fit has a finite optimum)."""
    ordered = sorted(raw)
    return ordered, [i >= len(ordered) // 2 for i in range(len(ordered))]


# ---- logistic ------------------------------------------------------------------------------------------------------
def test_a_logistic_fit_on_a_separable_line_rises_with_the_feature_and_stays_finite() -> None:
    x = [[v] for v in (0.0, 0.1, 0.2, 0.3, 0.7, 0.8, 0.9, 1.0)]
    y = [False] * 4 + [True] * 4
    model = fit_logistic(x, y, **SOLVER)
    p = predict_logistic(model, x)
    assert model.coef[0] > 0 and all(np.isfinite(model.coef)) and np.all(np.diff(p) >= 0)
    assert p[0] < 0.5 < p[-1]


def test_the_ridge_term_shrinks_the_weight() -> None:
    x = [[v] for v in (0.0, 0.1, 0.2, 0.3, 0.7, 0.8, 0.9, 1.0)]
    y = [False] * 4 + [True] * 4
    weak = fit_logistic(x, y, l2=1e-3, max_iter=100, tolerance=1e-9)
    strong = fit_logistic(x, y, l2=10.0, max_iter=100, tolerance=1e-9)
    assert 0 < strong.coef[0] < weak.coef[0]


@pytest.mark.parametrize(
    ("x", "y", "kwargs", "why"),
    [
        ([[0.0], [1.0]], [True, True], {}, "one class"),
        ([[0.0], [1.0]], [False, False], {}, "one class"),
        ([[0.0], [math.nan]], [True, False], {}, "not finite"),
        ([[0.0], [math.inf]], [True, False], {}, "not finite"),
        ([[0.0], [1.0], [2.0]], [True, False], {}, "do not match"),
        ([[0.0]], [True], {}, "nothing to fit|one class"),
        ([[0.0], [1.0]], [True, False], {"l2": 0.0}, "above 0"),
        ([[0.0], [1.0]], [True, False], {"max_iter": 0}, "max_iter"),
        ([[0.0], [1.0]], [True, False], {"tolerance": 0.0}, "above 0"),
    ],
)
def test_logistic_refuses_degenerate_input(
    x: list[list[float]], y: list[bool], kwargs: dict[str, float], why: str
) -> None:
    with pytest.raises(CalibrationRefused, match=why):
        fit_logistic(x, y, **{**SOLVER, **kwargs})


def test_logistic_reports_no_convergence_instead_of_a_half_fit() -> None:
    with pytest.raises(CalibrationRefused, match="no convergence"):
        fit_logistic(
            [[0.0], [0.4], [0.6], [1.0]], [False, True, False, True], l2=1e-3, max_iter=1, tolerance=1e-12
        )


@given(scores)
def test_logistic_probabilities_are_bounded_and_monotone_in_a_positive_feature(raw: list[float]) -> None:
    ordered, y = labelled(raw)
    if len(set(ordered)) < 2:
        return
    p = predict_logistic(fit_logistic([[v] for v in ordered], y, **SOLVER), [[v] for v in ordered])
    assert np.all((p >= 0) & (p <= 1)) and np.all(np.diff(p) >= -1e-12)


# ---- Platt and isotonic ---------------------------------------------------------------------------------------------
@given(scores)
def test_platt_matches_the_reader_arithmetic_and_keeps_its_slope_positive(raw: list[float]) -> None:
    ordered, y = labelled(raw)
    if len(set(ordered)) < 2:
        return
    m = fit_platt(ordered, y, **SOLVER)
    assert m.a > 0
    doc = _doc({"method": "platt", "a": m.a, "b": m.b})
    for v in ordered:
        assert parse_calibration(doc).calibrate(_key(), v) == pytest.approx(
            float(apply_platt(m, v)), abs=1e-12
        )


def test_platt_refuses_a_score_that_falls_with_the_label() -> None:
    with pytest.raises(CalibrationRefused, match="slope"):
        fit_platt([0.1, 0.2, 0.3, 0.8, 0.9, 0.95], [True, True, True, False, False, False], **SOLVER)


@given(st.lists(st.tuples(st.floats(0, 1, allow_nan=False), st.booleans()), min_size=4, max_size=50))
def test_isotonic_is_a_bounded_monotone_map_that_keeps_the_mean_and_loads_in_the_reader(
    points: list[tuple[float, bool]],
) -> None:
    raw, y = [p[0] for p in points], [p[1] for p in points]
    if all(y) or not any(y) or len(set(raw)) < 2:
        return
    try:
        m = fit_isotonic(raw, y, min_block_rows=1)
    except CalibrationRefused:
        return  # F-078: PAV collapsed every block into one constant level
    assert all(b > a for a, b in zip(m.x, m.x[1:], strict=False))
    assert all(b >= a for a, b in zip(m.y, m.y[1:], strict=False)) and 0 <= m.y[0] and m.y[-1] <= 1
    assert float(np.mean(apply_isotonic(m, raw))) == pytest.approx(float(np.mean(y)), abs=1e-9)
    reader = parse_calibration(_doc({"method": "isotonic", "x": list(m.x), "y": list(m.y)}))
    for v in raw:
        assert reader.calibrate(_key(), v) == pytest.approx(float(apply_isotonic(m, v)), abs=1e-12)


def test_isotonic_pools_adjacent_violators_to_their_mean() -> None:
    m = fit_isotonic([0.1, 0.2, 0.3, 0.4], [False, True, False, True], min_block_rows=1)
    # T-KWFIX fix round 1: the open range between two blocks holds the level of the two blocks pooled
    up = [float(np.nextafter(v, 1.0)) for v in (0.1, 0.3)]
    down = [float(np.nextafter(v, 0.0)) for v in (0.2, 0.4)]
    assert m.x == (0.1, up[0], down[0], 0.2, 0.3, up[1], down[1], 0.4)
    assert m.y == (0.0, 1 / 3, 1 / 3, 0.5, 0.5, 2 / 3, 2 / 3, 1.0)


@pytest.mark.parametrize(
    ("raw", "y"),
    [([0.1, 0.2], [True, True]), ([0.5, 0.5, 0.5], [True, False, True]), ([0.2, 1.5], [True, False])],
)
def test_isotonic_refuses_one_class_one_raw_value_or_a_raw_outside_the_unit_interval(
    raw: list[float], y: list[bool]
) -> None:
    with pytest.raises(CalibrationRefused):
        fit_isotonic(raw, y, min_block_rows=1)


# T-KWFIX: two raw shapes. Continuous (logprob mode): 100 distinct raws, so each K-fold hold-out falls in a raw range
# without training rows. Repeated (verbal answers 0.02, 0.05, 0.10...): ten rows per raw, so every hold-out is a training raw.
CONTINUOUS_RAW = [i / 99 for i in range(100)]
STEP_RAW = [i / 9 for i in range(10) for _ in range(10)]


@pytest.mark.parametrize("min_block_rows", [1, 30])
def test_on_continuous_raws_a_step_is_still_chosen_as_isotonic(min_block_rows: int) -> None:
    """Review 1 P3-2: under the step gap rule Platt won this case on the edge hold-outs alone; a gap at its neighbours'
    pooled level keeps the base choice (the pre-T-KWFIX fixture, restored)."""
    step = [v > 0.5 for v in CONTINUOUS_RAW]
    solver = {**CHOICE, "isotonic_min_block_rows": min_block_rows}
    choice = choose_method(CONTINUOUS_RAW, step, folds=4, isotonic_min_per_class=10, **solver)
    assert choice.method == "isotonic" and choice.cv_brier["isotonic"] < choice.cv_brier["platt"]


def test_the_method_choice_is_the_lower_cross_validated_brier_and_a_tie_goes_to_platt() -> None:
    raw = STEP_RAW
    step = [v > 0.5 for v in raw]  # a step: isotonic reproduces it, Platt cannot
    choice = choose_method(raw, step, folds=4, isotonic_min_per_class=10, **CHOICE)
    assert choice.method == "isotonic" and choice.cv_brier["isotonic"] < choice.cv_brier["platt"]
    small = choose_method(raw, step, folds=4, isotonic_min_per_class=60, **CHOICE)
    assert small.method == "platt" and "isotonic" in small.skipped and small.isotonic is None


def test_isotonic_is_eligible_at_exactly_the_per_class_minimum() -> None:
    raw = STEP_RAW
    step = [v > 0.5 for v in raw]  # 50 present and 50 absent
    assert choose_method(raw, step, folds=4, isotonic_min_per_class=50, **CHOICE).method == "isotonic"
    assert "isotonic" in choose_method(raw, step, folds=4, isotonic_min_per_class=51, **CHOICE).skipped


def test_one_class_too_small_on_either_split_is_reported_and_a_test_failure_is_unconfirmed() -> None:
    from curation.fit.cal_cuts import precision_cut, small_reason
    from curation.fit.result import NOT_RUN, UNCONFIRMED

    s = cal_settings()
    n = s.min_items_per_class + 2
    few = s.min_items_per_class - 1
    full = [(0.1, False)] * n + [(0.9, True)] * n
    assert small_reason(full, full, s, "x") is None
    for dev, test in (
        ([(0.1, False)] * n + [(0.9, True)] * few, full),  # too few present
        ([(0.1, False)] * few + [(0.9, True)] * n, full),  # too few absent
        (full, [(0.1, False)] * n + [(0.9, True)] * few),
        (full, [(0.1, False)] * few + [(0.9, True)] * n),
    ):
        assert small_reason(dev, test, s, "x") is not None
        assert precision_cut("n", "k", dev, test, 0.9, s, what="x").status == NOT_RUN
    # the cut is perfect on dev and wrong on test: it is `unconfirmed`, whatever the dev numbers say
    bad_test = [(0.1, False)] * n + [(0.1, True)] * n + [(0.9, False)] * n + [(0.9, True)]
    assert precision_cut("n", "k", full, bad_test, 0.9, s, what="x").status == UNCONFIRMED


def test_the_method_choice_refuses_one_class_and_bad_folds() -> None:
    with pytest.raises(CalibrationRefused, match="one class"):
        choose_method([0.1, 0.9], [True, True], folds=2, isotonic_min_per_class=1, **CHOICE)
    with pytest.raises(CalibrationRefused, match="folds"):
        choose_method([0.1, 0.9], [True, False], folds=1, isotonic_min_per_class=1, **CHOICE)


# ---- reliability and ECE --------------------------------------------------------------------------------------------
def test_a_calibrated_set_has_zero_ece_and_a_seeded_interval_that_repeats() -> None:
    p = [0.25] * 40 + [0.75] * 40
    y = [i % 4 == 0 for i in range(40)] + [i % 4 != 0 for i in range(40)]
    one = reliability(p, y, bins=4, resamples=100, seed=1, method="wilson", confidence=0.95)
    again = reliability(p, y, bins=4, resamples=100, seed=1, method="wilson", confidence=0.95)
    assert one.ece == pytest.approx(0.0) and one == again
    assert one.lower <= one.ece <= one.upper and {r["bin"] for r in one.rows} == {1, 3}
    assert all(r["rate_lower"] <= r["present_rate"] <= r["rate_upper"] for r in one.rows)


def test_a_wrong_set_shows_its_ece_and_the_two_confirm_rules_differ() -> None:
    rel = reliability(
        [0.9] * 50,
        [False] * 25 + [True] * 25,
        bins=5,
        resamples=200,
        seed=0,
        method="wilson",
        confidence=0.95,
    )
    assert rel.ece == pytest.approx(0.4)
    assert not ece_confirms(rel, 0.3, "point_estimate") and ece_confirms(rel, 0.4 + 1e-9, "point_estimate")
    assert ece_confirms(rel, rel.upper, "ci_lower") and not ece_confirms(rel, rel.upper - 1e-6, "ci_lower")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"p": [0.5, 1.5], "y": [True, False]},
        {"p": [], "y": []},
        {"p": [0.5], "y": [True, False]},
        {"p": [0.5], "y": [True], "bins": 1},
        {"p": [0.5], "y": [True], "resamples": 0},
    ],
)
def test_reliability_refuses_degenerate_input(kwargs: dict[str, object]) -> None:
    base: dict[str, object] = {"bins": 5, "resamples": 10, "seed": 0, "method": "wilson", "confidence": 0.95}
    base.update(kwargs)
    with pytest.raises(CalibrationRefused):
        reliability(base.pop("p"), base.pop("y"), **base)  # type: ignore[arg-type]


@given(st.lists(st.tuples(st.floats(0, 1, allow_nan=False), st.booleans()), min_size=1, max_size=60))
def test_the_ece_is_a_share_and_the_brier_score_is_bounded(points: list[tuple[float, bool]]) -> None:
    p, y = [a for a, _ in points], [b for _, b in points]
    rel = reliability(p, y, bins=5, resamples=5, seed=0, method="wilson", confidence=0.9)
    assert 0 <= rel.lower <= rel.ece <= rel.upper <= 1 and 0 <= brier(p, y) <= 1


# ---- the collection file and the artifact identity ------------------------------------------------------------------
def _key(group: str = "own") -> tuple[str, str, str, str | None, str, int | None, str, str, str]:
    return calibration_key_of(ROLES["scorer"], "score_first_token", "prov", "model-a", group)


def _doc(entry: dict[str, object]) -> dict[str, object]:
    return finalize(
        {
            "schema": "vlm_calibration.v2",
            "identity": {"fit_id": "", "evidence_report": ""},
            "entries": [{"key": dict(zip(_names(), _key(), strict=True)), **entry}],
        },
        "run-x",
        "evidence/fit/run-x/fit_evidence.md",
    )


def _names() -> tuple[str, ...]:
    from curation.vlm.stage_calibration import KEY_FIELDS

    return KEY_FIELDS


def test_the_collection_file_loads_but_never_gives_a_probability() -> None:
    cal = parse_calibration(collect_document([_key(), _key()]))
    assert cal.collect and len(cal.entries) == 1 and cal.has(_key())
    assert cal.calibrate(_key(), 0.7) is None  # the stage keeps raw_p_present and the row stays unadjudicated
    kinds = parse_calibration(collect_document([_key("own"), _key("candidate"), _key("own")]))
    assert len(kinds.entries) == 2 and kinds.has(_key("candidate")) and not kinds.has(_key("keyword"))
    real = parse_calibration(_doc({"method": "platt", "a": 2.0, "b": -1.0}))
    assert not real.collect and real.calibrate(_key(), 0.7) is not None


def test_finalize_fills_the_current_runs_identity_and_the_hash_covers_it() -> None:
    doc = _doc({"method": "platt", "a": 1.0, "b": 0.0})
    other = finalize({k: v for k, v in doc.items() if k != "sha256"}, "run-y", "ev/y.md")
    assert doc["identity"] == {"fit_id": "run-x", "evidence_report": "evidence/fit/run-x/fit_evidence.md"}
    assert other["sha256"] != doc["sha256"] and json.loads(json.dumps(doc)) == doc


def test_calibration_settings_are_validated_and_hashed() -> None:
    s = cal_settings()
    assert s.view() == cal_settings().view() != cal_settings(**{"fit.calibration.l2": 2.0}).view()
