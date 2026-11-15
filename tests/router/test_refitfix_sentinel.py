"""T-REFITFIX (A): `router.keyword_present_p_min` may stay a `fit_from_gt` sentinel only while `router.keyword_auto_accept` is
false (decision 223 analogue); S6 then keeps no keyword by score. Labelled values, no stores."""

from __future__ import annotations

import pytest
from s6_helpers import s6_settings, s6_values

from curation.profile.reads import refusals
from curation.profile.sentinels import Sentinel
from curation.router import RouterConfigError, RouterSettings
from curation.router.bands import present_by_score
from curation.router.run import stage_hash

SENTINEL = Sentinel("fit_from_gt")
OFF = {"router.keyword_auto_accept": False}


def test_a_sentinel_cut_loads_as_none_while_keyword_auto_accept_is_false() -> None:
    both_off = s6_settings(**OFF, **{"router.keyword_present_p_min": SENTINEL})
    assert both_off.keyword_present_p_min is None and both_off.keyword_auto_accept is False
    # with the present head accepting by score too (the other allowed combination) the keyword cut is still unused
    present_on = s6_settings(
        **OFF, **{"router.present_auto_accept": True, "router.keyword_present_p_min": SENTINEL}
    )
    assert present_on.keyword_present_p_min is None


def test_a_sentinel_cut_is_refused_when_keyword_auto_accept_is_true() -> None:
    with pytest.raises(RouterConfigError, match="sentinel 'fit_from_gt'"):
        # the test default of `keyword_auto_accept` is true
        RouterSettings.from_values(s6_values(**{"router.keyword_present_p_min": SENTINEL}))


def test_only_the_gold_fit_sentinel_is_tolerated_for_the_keyword_cut() -> None:
    with pytest.raises(RouterConfigError, match="sentinel 'fit_from_audit'"):
        RouterSettings.from_values(
            s6_values(**OFF, **{"router.keyword_present_p_min": Sentinel("fit_from_audit")})
        )


def test_a_concrete_cut_is_read_as_before_with_either_switch() -> None:
    assert s6_settings(**{"router.keyword_present_p_min": 0.7}).keyword_present_p_min == 0.7
    assert s6_settings(**OFF, **{"router.keyword_present_p_min": 0.7}).keyword_present_p_min == 0.7
    for bad in (1.5, float("nan"), "high", True):
        with pytest.raises(RouterConfigError):
            RouterSettings.from_values(s6_values(**OFF, **{"router.keyword_present_p_min": bad}))


def test_no_keyword_is_present_by_score_while_the_cut_is_unfitted() -> None:
    unfitted = s6_settings(**OFF, **{"router.keyword_present_p_min": SENTINEL})
    assert present_by_score(unfitted, [1.0, 0.0, None]) == [False, False, False]
    fitted = s6_settings(**OFF, **{"router.keyword_present_p_min": 0.6})
    assert present_by_score(fitted, [0.6, 0.59, None]) == [True, False, False]


def test_the_stage_hash_tells_an_unfitted_cut_from_a_fitted_one() -> None:
    unfitted = stage_hash(s6_settings(**OFF, **{"router.keyword_present_p_min": SENTINEL}), None)
    fitted = stage_hash(s6_settings(**OFF, **{"router.keyword_present_p_min": 0.6}), None)
    other = stage_hash(s6_settings(**OFF, **{"router.keyword_present_p_min": 0.7}), None)
    assert len({unfitted, fitted, other}) == 3


def _values(auto_accept: bool) -> dict[str, object]:
    return {"router": {"keyword_auto_accept": auto_accept, "keyword_present_p_min": SENTINEL}}


@pytest.mark.parametrize("mode", ["route", "decide"])
def test_the_run_modes_tolerate_the_sentinel_only_with_auto_accept_off(mode: str) -> None:
    assert [r.path for r in refusals(_values(False), mode)] == []
    assert [r.path for r in refusals(_values(True), mode)] == ["router.keyword_present_p_min"]


def test_the_tolerance_is_for_the_keyword_cut_alone() -> None:
    values = {"router": {"keyword_auto_accept": False, "candidate_p_min": SENTINEL}}
    assert [r.path for r in refusals(values, "route")] == ["router.candidate_p_min"]
