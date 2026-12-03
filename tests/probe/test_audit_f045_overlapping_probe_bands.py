"""F-045, R-002: profile validation must reject overlapping probe decision bands."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# fixture fix: parents[1] resolves to tests/ from tests/probe/ (repro lived under tests/audit_repro/<batch>/).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "profile"))
from probe_values import decision_probe_values, probe_values

from curation.probe.errors import ProbeConfigError
from curation.probe.settings import DecisionProbe
from curation.profile import ProfileError
from profile_helpers import load_data, make_root, ready_data


def test_overlapping_probe_bands_are_refused(tmp_path: Path) -> None:
    root = make_root(tmp_path / "project")
    values = ready_data(root)
    values["decision"]["probe"]["doubt_p_max"]["healthy"] = 0.9
    values["decision"]["probe"]["confirm_p_min"]["healthy"] = 0.2
    with pytest.raises(ProfileError, match="probe"):
        load_data(root, values)


@pytest.mark.parametrize("cls", ["healthy", "unhealthy"])
def test_equal_probe_bands_refused_and_non_overlapping_or_sentinel_load(tmp_path: Path, cls: str) -> None:
    root = make_root(tmp_path / "project")
    values = ready_data(root)
    # non-overlapping bands load cleanly
    values["decision"]["probe"]["doubt_p_max"][cls] = 0.2
    values["decision"]["probe"]["confirm_p_min"][cls] = 0.9
    load_data(root, values)
    # sentinel on either side leaves the pair inert and loads cleanly
    values["decision"]["probe"]["confirm_p_min"][cls] = "fit_from_gt"
    load_data(root, values)
    # equal bands overlap at that probability (`not doubt < confirm`) and are refused, matching DecisionProbe
    values["decision"]["probe"]["doubt_p_max"][cls] = 0.5
    values["decision"]["probe"]["confirm_p_min"][cls] = 0.5
    with pytest.raises(ProfileError, match=rf"decision\.probe\.doubt_p_max\.{cls}"):
        load_data(root, values)


@pytest.mark.parametrize("cls", ["healthy", "unhealthy"])
@pytest.mark.parametrize(("doubt", "confirm"), [(0.9, 0.2), (0.5, 0.5)])
def test_decision_probe_settings_refuses_overlapping_or_equal_bands(
    cls: str, doubt: float, confirm: float
) -> None:
    dec = decision_probe_values()
    dec["doubt_p_max"][cls] = doubt
    dec["confirm_p_min"][cls] = confirm
    with pytest.raises(ProbeConfigError, match=rf"decision\.probe\.doubt_p_max\.{cls}"):
        DecisionProbe.from_values({"concepts": {"probe": probe_values()}, "decision": {"probe": dec}})
