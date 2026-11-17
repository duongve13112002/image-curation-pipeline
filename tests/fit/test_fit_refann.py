"""T-REFINFO B5: the fit's settings read `router.candidates.reference_ann` (router fit only) and refuse a reference
feature without `has_references`, as S6 does."""

from __future__ import annotations

from typing import Any

import pytest
from cal_helpers import cal_settings, cal_values

from curation.fit.cal_settings import CalSettings
from curation.fit.errors import FitConfigError


def test_override() -> None:
    assert cal_settings(**{"router.candidates.reference_ann": True}).reference_ann is True
    assert cal_settings().reference_ann is False


@pytest.mark.parametrize("bad", [None, "true", 1])
def test_refused(bad: Any) -> None:
    with pytest.raises(FitConfigError, match="reference_ann"):
        cal_settings(**{"router.candidates.reference_ann": bad})


def test_router_only() -> None:
    values = cal_values()
    del values["router"]["candidates"]
    with pytest.raises(FitConfigError, match="router.candidates"):
        CalSettings.from_values(values, router=True, vlm=False)
    assert CalSettings.from_values(values, router=False, vlm=True).reference_ann is None


def test_indicator() -> None:
    with pytest.raises(FitConfigError, match="has_references"):
        cal_settings(**{"router.calibrator.features": ["z", "ref_topm_z"]})
    s = cal_settings(**{"router.calibrator.features": ["z", "ref_topm_z", "has_references"]})
    assert s.features == ("z", "ref_topm_z", "has_references")
