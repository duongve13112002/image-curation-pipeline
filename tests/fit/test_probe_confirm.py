"""T-032 Part 3: use C's false-clear fit on the acting population (`curation.fit.probe_confirm`, decisions 499, 500, 505).
Synthetic cohorts; every count below is computed by hand from the rows."""

from __future__ import annotations

import pytest
from cal_helpers import cal_settings
from hypothesis import given
from hypothesis import strategies as st
from test_probe_fit import world

from curation.fit.probe import FALSE_CLEAR_ELSEWHERE, fit_probe
from curation.fit.probe_confirm import (
    CONDITIONAL,
    CohortRow,
    ConfirmResult,
    choose_cut,
    confirm_cut,
    fit_confirm,
    overlay_text,
)
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED

# the floor of decision 500 (29 vs 30 below)
FLOOR_30 = cal_settings(**{"ground_truth.min_items_per_class": 30})


def test_the_dev_choice_is_the_lowest_cut_within_the_budget_with_inclusive_ties() -> None:
    # 40 absent: budget 0.05 allows floor(2.0) = 2 false clears; absent at 0.95, 0.9, 0.9 (a tie at 0.9)
    dev = [(0.95, False), (0.9, False), (0.9, False)] + [(0.1, False)] * 37 + [(0.92, True), (0.97, True)]
    cut, counts = choose_cut(dev, 0.05, None)
    # 0.9 clears 3 absent (the tie clears together, `>=`), 0.92 clears 1: the lowest allowed is 0.92
    assert (cut, counts["dev_absent_cleared"], counts["dev_present_cleared"]) == (0.92, 1, 2)
    assert counts["allowed_false_clears"] == 2
    # a larger budget moves the cut down: 0.10 allows 4; 0.1 clears 40 > 4, 0.9 clears 3 <= 4
    assert choose_cut(dev, 0.10, None)[0] == 0.9


def test_the_b_floor_is_strict_and_a_null_floor_allows_every_value() -> None:
    dev = [(0.5, True), (0.6, True)] + [(0.1, False)] * 30
    assert choose_cut(dev, 0.05, 0.5)[0] == 0.6  # a row AT B is never a candidate
    assert choose_cut(dev, 0.05, None)[0] == 0.5


def test_no_useful_clearance_or_no_candidate_keeps_the_sentinel() -> None:
    no_present = [(0.9, False)] + [(0.1, False)] * 30 + [(0.05, True)]
    cut, counts = choose_cut(no_present, 0.05, 0.5)
    assert cut is None and "no present" in counts["reason"]
    all_wrong = [(0.9, False)] * 30 + [(0.8, True)]
    cut, counts = choose_cut(all_wrong, 0.01, None)
    assert cut is None and "no candidate" in counts["reason"]


def test_point_estimate_and_ci_lower_on_the_same_counts() -> None:
    test = [(0.1, False)] * 57 + [(0.99, True)] * 5  # 0 of 57 absent cleared at 0.9
    ok_point, counts = confirm_cut(test, 0.9, 0.03, cal_settings(**{"fit.confirm": "point_estimate"}))
    ok_ci, _ = confirm_cut(test, 0.9, 0.03, cal_settings(**{"fit.confirm": "ci_lower"}))
    assert counts == {"test_absent": 57, "test_absent_cleared": 0, "test_present_cleared": 5}
    assert (ok_point, ok_ci) == (True, False)  # Wilson lower bound at 57/57 is below 0.97


def _cohort(n_absent: int, n_present: int, healthy: bool = True) -> list[CohortRow]:
    rows = []
    for split in ("dev", "test"):
        rows += [CohortRow("s", f"{split}/a{i}", split, False, healthy, 0.1) for i in range(n_absent)]
        rows += [CohortRow("s", f"{split}/p{i}", split, True, healthy, 0.95) for i in range(n_present)]
    return rows


def test_the_floor_is_per_class_and_the_test_is_read_after_the_dev_choice() -> None:
    s = FLOOR_30
    order: list[str] = []
    rows = _cohort(30, 30, healthy=True) + _cohort(29, 30, healthy=False)
    out = fit_confirm(rows, s, budget=0.03, floors={"healthy": 0.5, "unhealthy": 0.5}, log=order)
    by = {r.cls: r for r in out}
    assert (by["healthy"].status, by["healthy"].cut) == (FITTED, 0.95)
    assert by["unhealthy"].status == NOT_RUN and "29 absent" in by["unhealthy"].reason
    assert order == ["dev:healthy", "test:healthy"]


def test_a_failed_test_confirmation_is_unconfirmed() -> None:
    rows = _cohort(30, 30)
    wrong = CohortRow("s", "test/a0", "test", False, True, 0.99)  # one test absent pair above the cut
    rows = [wrong if r.relative_path == "test/a0" else r for r in rows]
    out = fit_confirm(rows, FLOOR_30, budget=0.03, floors={"healthy": 0.5, "unhealthy": None})
    assert out[0].status == UNCONFIRMED and out[0].counts["test_absent_cleared"] == 1


def test_the_overlay_names_the_report_and_holds_only_fitted_keys() -> None:
    text = overlay_text(
        [ConfirmResult("healthy", FITTED, "", 0.9), ConfirmResult("unhealthy", NOT_RUN, "few")],
        "r1",
        "sha256:ab",
    )
    assert CONDITIONAL in text and "sha256:ab" in text
    assert "healthy: 0.9" in text and "unhealthy" not in text.split("confirm_p_min:")[1]


def test_false_clear_leaves_c_to_the_new_command_and_every_other_result_equal() -> None:
    rows = world(n=300, gap=1.0)
    legacy = fit_probe(rows, cal_settings(), false_flag_budget=0.05)
    new = fit_probe(rows, cal_settings(), false_flag_budget=0.05, confirm_rule="false_clear")
    for a, b in zip(legacy.results, new.results, strict=True):
        if a.name.startswith("probe_confirm_"):
            assert (b.status, b.reason) == (NOT_RUN, FALSE_CLEAR_ELSEWHERE)
        else:
            assert a == b
    assert legacy.calibration == new.calibration


@given(
    absent=st.lists(st.floats(0.0, 1.0), min_size=1, max_size=60),
    present=st.lists(st.floats(0.0, 1.0), min_size=0, max_size=30),
    budget=st.floats(0.01, 0.5),
    b=st.one_of(st.none(), st.floats(0.0, 1.0)),
)
def test_the_chosen_cut_respects_the_budget_and_is_the_lowest(
    absent: list[float], present: list[float], budget: float, b: float | None
) -> None:
    dev = [(v, False) for v in absent] + [(v, True) for v in present]
    cut, _ = choose_cut(dev, budget, b)
    allowed = int(budget * len(absent) + 1e-9)
    cands = sorted({v for v, _ in dev if b is None or v > b})
    ok = [c for c in cands if sum(1 for v in absent if v >= c) <= allowed]
    if cut is None:
        assert not ok or not any(v >= ok[0] for v in present)
        return
    assert b is None or cut > b
    assert sum(1 for v in absent if v >= cut) <= allowed
    assert cut == ok[0]  # no lower candidate qualifies


@pytest.mark.parametrize("budget", [0.03, 0.10])
def test_the_budget_moves_the_cut(budget: float) -> None:
    dev = [(0.1 * i, False) for i in range(1, 11)] * 3 + [(0.95, True)]  # 30 absent at 0.1..1.0
    cut, counts = choose_cut(dev, budget, None)
    # 0.03 x 30 = 0 allowed: the cut must sit above every absent value; 0.10 allows 3 (the 1.0 triple)
    # 0.10 allows 3: 0.9 clears 6 (0.9 and 1.0 triples), 0.95 clears 3 (the 1.0 triple)
    assert (cut, counts["allowed_false_clears"]) == ((None, 0) if budget == 0.03 else (0.95, 3))
