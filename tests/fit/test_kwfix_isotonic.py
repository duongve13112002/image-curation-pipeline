"""T-KWFIX (decision 545): the isotonic map shows its blocks, pools a block below `fit.calibration.isotonic_min_block_rows`
into its closer neighbour, holds the pooled level of the two neighbours across a raw range without rows (no ramp, no
step: fix round 1), and a calibrated value one rounding error below a present cut still counts at the cut
(`at_or_above`). The rule changes advance the S7, S8 and FIT identities (R-031)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from cal_helpers import ROLES, cal_settings, cal_values, vlm_world
from hypothesis import given
from hypothesis import strategies as st

from curation.fit.cal_settings import CalSettings
from curation.fit.calibration import CalibrationRefused, apply_isotonic, apply_platt, fit_isotonic, fit_platt
from curation.fit.errors import FitConfigError
from curation.fit.vlm import fit_vlm
from curation.vlm.stage_calibration import CUT_TOLERANCE, at_or_above, parse_calibration

SOLVER: dict[str, Any] = {"l2": 1e-3, "max_iter": 100, "tolerance": 1e-9}


def _rows(*groups: tuple[float, int, int]) -> tuple[list[float], list[bool]]:
    """(raw, rows, present) groups -> raw values and labels."""
    raw: list[float] = []
    y: list[bool] = []
    for value, n, present in groups:
        raw += [value] * n
        y += [True] * present + [False] * (n - present)
    return raw, y


# the decision 541 shape: a top block that starts at ONE row (0.25) far below the rest of it (0.9)
KEYWORD_LIKE = _rows(
    (0.01, 40, 0), (0.07, 10, 10), (0.1667, 11, 9), (0.25, 1, 1), (0.9, 30, 30), (1.0, 31, 30)
)


def test_the_blocks_are_reported_with_their_raw_range_rows_and_present_count() -> None:
    m = fit_isotonic(*KEYWORD_LIKE, min_block_rows=1)
    blocks = [(b.raw_lo, b.raw_hi, b.rows, b.present) for b in m.blocks]
    assert blocks == [(0.01, 0.01, 40, 0), (0.07, 0.1667, 21, 19), (0.25, 1.0, 62, 61)]
    assert [b.level for b in m.blocks] == [0.0, 19 / 21, 61 / 62]


def test_a_raw_range_without_rows_holds_the_pooled_level_of_its_two_neighbours() -> None:
    m = fit_isotonic(*KEYWORD_LIKE, min_block_rows=1)
    # 0.2 lies between the 0.1667 block (19/21) and the 0.25 block (61/62): before T-KWFIX np.interp ramped it to ~0.95
    pooled = (19 + 61) / (21 + 62)
    for raw in (float(np.nextafter(0.1667, 1.0)), 0.2, float(np.nextafter(0.25, 0.0))):
        assert float(apply_isotonic(m, raw)) == pooled, raw
    assert float(apply_isotonic(m, 0.1667)) == 19 / 21 and float(apply_isotonic(m, 0.25)) == 61 / 62
    assert float(apply_isotonic(m, 0.04)) == (0 + 19) / (40 + 21)  # the gap 0.01-0.07 too
    reader = parse_calibration(_doc(m))
    assert reader.calibrate(_key(), 0.2) == pooled


# the refit's own key (`runs/kwfix/evidence/kwfix-vlmfit`): blocks 80/1 [0.01-0.07] and 40/33 [0.1-0.9], no row between
OWN_LIKE = _rows((0.01, 50, 1), (0.07, 30, 0), (0.1, 10, 6), (0.9, 30, 27), (0.96, 100, 100))


def test_an_unseen_raw_in_a_gap_clears_neither_a_cut_at_the_lower_nor_at_the_upper_level() -> None:
    """Review 1 P3-1 (R-001): fitted cuts are block levels. With the step (lower level held) raw 0.085 mapped to 1/80,
    equal to the absent cut fitted at that level, so the gap became absent-eligible by construction."""
    m = fit_isotonic(*OWN_LIKE, min_block_rows=30)
    levels = [b.level for b in m.blocks]
    assert [(b.raw_lo, b.raw_hi, b.rows, b.present) for b in m.blocks] == [
        (0.01, 0.07, 80, 1),
        (0.1, 0.9, 40, 33),
        (0.96, 0.96, 100, 100),
    ]
    assert float(apply_isotonic(m, 0.085)) == 34 / 120  # was 1/80 under the step
    for lower, upper in zip(levels, levels[1:], strict=False):
        lo_raw = next(b.raw_hi for b in m.blocks if b.level == lower)
        hi_raw = next(b.raw_lo for b in m.blocks if b.level == upper)
        for raw in np.linspace(lo_raw, hi_raw, 9)[1:-1]:
            q = float(apply_isotonic(m, raw))
            # `q <= absent cut at lower` and `at_or_above(q, present cut at upper)` both fail
            assert lower < q < upper
            assert not q <= lower and not at_or_above(q, upper)


def test_a_block_below_the_minimum_is_pooled_into_the_closer_neighbour() -> None:
    raw, y = _rows((0.1, 40, 0), (0.3, 5, 1), (0.6, 40, 40))
    assert len(fit_isotonic(raw, y, min_block_rows=1).blocks) == 3
    m = fit_isotonic(raw, y, min_block_rows=30)
    assert [(b.raw_lo, b.raw_hi, b.rows, b.present) for b in m.blocks] == [
        (0.1, 0.3, 45, 1),
        (0.6, 0.6, 40, 40),
    ]
    assert float(apply_isotonic(m, 0.3)) == pytest.approx(1 / 45)


def test_a_small_block_at_equal_cost_goes_to_the_lower_neighbour() -> None:
    raw, y = _rows((0.1, 40, 0), (0.3, 4, 2), (0.6, 40, 40))  # level 0.5: equally far from 0 and 1
    m = fit_isotonic(raw, y, min_block_rows=30)
    assert [(b.raw_lo, b.rows) for b in m.blocks] == [(0.1, 44), (0.6, 40)]


def test_every_block_reaches_the_minimum_or_the_map_is_one_block() -> None:
    raw, y = KEYWORD_LIKE
    for m_rows in (1, 5, 21, 22, 40):
        m = fit_isotonic(raw, y, min_block_rows=m_rows)
        assert all(b.rows >= m_rows for b in m.blocks)
        assert sum(b.rows for b in m.blocks) == len(raw)
    # F-078: pooling to a single constant block (m_rows >= 62 on 123 rows) is degenerate and refused
    for m_rows in (62, 200):
        with pytest.raises(CalibrationRefused):
            fit_isotonic(raw, y, min_block_rows=m_rows)


@pytest.mark.parametrize("bad", [0, -1, True, 1.5])
def test_the_minimum_block_rows_must_be_a_positive_integer(bad: Any) -> None:
    with pytest.raises(CalibrationRefused, match="min_block_rows"):
        fit_isotonic(*KEYWORD_LIKE, min_block_rows=bad)


@given(
    st.lists(st.tuples(st.floats(0, 1, allow_nan=False), st.booleans()), min_size=4, max_size=60),
    st.integers(1, 30),
)
def test_pooled_maps_stay_monotone_keep_the_mean_and_load_in_the_reader(
    points: list[tuple[float, bool]], m_rows: int
) -> None:
    raw, y = [p[0] for p in points], [p[1] for p in points]
    if all(y) or not any(y) or len(set(raw)) < 2:
        return
    try:
        m = fit_isotonic(raw, y, min_block_rows=m_rows)
    except CalibrationRefused:
        return  # one raw value left after pooling: no map between two knots
    assert all(b > a for a, b in zip(m.x, m.x[1:], strict=False))
    assert all(b >= a for a, b in zip(m.y, m.y[1:], strict=False))
    # pooling keeps the levels strictly increasing (`_pool_small`: no equal neighbours to pool afterwards)
    assert all(b.level > a.level for a, b in zip(m.blocks, m.blocks[1:], strict=False))
    # a gap lies strictly between its two levels (P3-1)
    for a, b in zip(m.blocks, m.blocks[1:], strict=False):
        inside = float(np.nextafter(a.raw_hi, np.inf))
        if inside < b.raw_lo:
            assert a.level < float(apply_isotonic(m, inside)) < b.level
    assert float(np.mean(apply_isotonic(m, raw))) == pytest.approx(float(np.mean(y)), abs=1e-9)
    assert parse_calibration(_doc(m)).calibrate(_key(), raw[0]) == float(apply_isotonic(m, raw[0]))


def test_the_fit_settings_carry_a_non_default_minimum_block_rows_from_the_profile() -> None:
    v = cal_values()
    v["fit"]["calibration"]["isotonic_min_block_rows"] = 7
    assert CalSettings.from_values(v, router=False, vlm=True).isotonic_min_block_rows == 7


@pytest.mark.parametrize("bad", [None, 0])
def test_the_fit_settings_refuse_a_missing_or_zero_minimum_block_rows(bad: Any) -> None:
    v = cal_values()
    if bad is None:
        del v["fit"]["calibration"]["isotonic_min_block_rows"]
    else:
        v["fit"]["calibration"]["isotonic_min_block_rows"] = bad
    with pytest.raises(FitConfigError, match="isotonic_min_block_rows"):
        CalSettings.from_values(v, router=False, vlm=True)


# ---- the fit evidence -----------------------------------------------------------------------------------------------
def test_the_vlm_fit_records_the_blocks_of_every_isotonic_entry() -> None:
    s = cal_settings(router=False)
    cal = next(r for r in fit_vlm(s, vlm_world(), ROLES, {}) if r.name == "vlm.calibration")
    table = cal.tables["vlm_isotonic_blocks"]
    iso = {k for k, v in cal.counts["keys"].items() if v.get("method") == "isotonic"}
    # an offered map that lost to the identity keeps its evidence too
    assert iso and iso <= {r["key"] for r in table}
    for key in iso:
        blocks = cal.counts["keys"][key]["isotonic_blocks"]
        assert blocks == [{k: r[k] for k in blocks[0]} for r in table if r["key"] == key]
        assert all(b["rows"] >= s.isotonic_min_block_rows for b in blocks) or len(blocks) == 1


# ---- the tie at a cut -------------------------------------------------------------------------------------------------
def test_a_value_one_rounding_error_below_the_cut_counts_at_the_cut() -> None:
    cut = 19 / 21
    below = float(np.nextafter(cut, 0.0))
    assert below < cut and at_or_above(below, cut) and at_or_above(cut, cut)
    assert not at_or_above(cut - 10 * CUT_TOLERANCE, cut)


@given(st.floats(0, 1, allow_nan=False))
def test_the_reader_value_at_a_platt_cut_the_fit_computed_passes_the_guard(raw0: float) -> None:
    # the fit's arithmetic (tanh form) and the reader's (exp form) may differ by rounding: the cut is the fit's value
    m = fit_platt([0.1, 0.2, 0.4, 0.6, 0.8, 0.9], [False, False, True, False, True, True], **SOLVER)
    cut = float(apply_platt(m, raw0))
    q = parse_calibration(_doc_platt(m.a, m.b)).calibrate(_key(), raw0)
    assert q is not None and at_or_above(q, cut)


def test_the_present_cuts_use_the_guard_and_the_absent_cuts_stay_exact() -> None:
    import inspect

    from curation.decision import policy
    from curation.vlm import stage

    assert "at_or_above(calibrated, settings.keyword_p_min)" in inspect.getsource(stage)
    src = inspect.getsource(policy)
    for cut in ("vlm_candidate_present_p_min", "vlm_present_p_min"):
        assert f"at_or_above(q, p.{cut})" in src
    for cut in ("vlm_candidate_absent_p_max", "vlm_absent_p_max"):
        assert f"q <= p.{cut}" in src  # R-001: no tolerance that adds a removal


# ---- helpers --------------------------------------------------------------------------------------------------------
def _key() -> Any:
    from test_fit_calibration import _key as key

    return key()


def _doc(m: Any) -> Any:
    from test_fit_calibration import _doc as doc

    return doc({"method": "isotonic", "x": list(m.x), "y": list(m.y)})


def _doc_platt(a: float, b: float) -> Any:
    from test_fit_calibration import _doc as doc

    return doc({"method": "platt", "a": a, "b": b})
