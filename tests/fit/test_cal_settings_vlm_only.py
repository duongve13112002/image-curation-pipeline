"""T-P3BATCH2 item 5: a VLM-only fit reads none of the router keys (`router.calibrator.*`, `concepts.top_k`), so a profile
without them loads there and a router-only change cannot move its stage hash; the router fit still needs every one."""

from typing import Any

import pytest
from cal_helpers import cal_values

from curation.fit.cal_settings import CalSettings
from curation.fit.errors import FitError


def _vlm_only(values: dict[str, Any]) -> CalSettings:
    return CalSettings.from_values(values, router=False, vlm=True)


def test_a_profile_without_the_router_keys_loads_for_a_vlm_only_fit() -> None:
    values = cal_values()
    del values["router"]
    del values["concepts"]
    s = _vlm_only(values)
    assert s.features == () and s.keyword_features == () and s.top_k is None and s.router_artifact == ""


@pytest.mark.parametrize(
    "change",
    [
        {"router.calibrator.features": ["rank_fraction"]},
        {"router.calibrator.keyword_features": ["z"]},
        {"router.calibrator.artifact": "other.json"},
        {"concepts.top_k": 9},
    ],
)
def test_a_router_only_change_does_not_move_the_vlm_fit_view(change: dict[str, Any]) -> None:
    assert _vlm_only(cal_values(**change)).view() == _vlm_only(cal_values()).view()


def test_a_non_default_router_value_still_reaches_the_router_fit() -> None:
    s = CalSettings.from_values(cal_values(**{"concepts.top_k": 9}), router=True, vlm=False)
    assert s.top_k == 9 and s.features and s.router_artifact == "router_cal.json"


@pytest.mark.parametrize("missing", ["router", "concepts"])
def test_the_router_fit_refuses_a_missing_router_block(missing: str) -> None:
    values = cal_values()
    del values[missing]
    with pytest.raises(FitError):
        CalSettings.from_values(values, router=True, vlm=False)
