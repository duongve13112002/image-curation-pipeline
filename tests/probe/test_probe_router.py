"""T-032 use A in the S6 band rule (decision 461): `absent` by the probe needs `p_own <= p_own_max` AND `p_probe <=
p_probe_max` of the image's health class; never for a multi-keyword concept; the prototype rule still comes first; a
missing signal or an unfitted cut is never `absent`. The S6 stage hash moves only when the probe is on. Test values."""

from __future__ import annotations

import pytest
from s6_helpers import s6_settings

from curation.router.bands import ABSENT, PARTIAL, UNCERTAIN, Evidence, assign_band, band_and_signal
from curation.router.errors import RouterConfigError
from curation.router.run import stage_hash

ON = {"concepts.probe.enabled": True}
HEALTHY_A = {
    **ON,
    "router.probe.absent.healthy.p_own_max": 0.3,
    "router.probe.absent.healthy.p_probe_max": 0.2,
}


def ev(
    p_own: float | None,
    p_probe: float | None,
    *,
    healthy: bool = True,
    n_kw: int = 1,
    proto: float | None = 0.9,
) -> Evidence:
    return Evidence(n_kw, p_own, proto, p_probe, healthy)


def test_probe_is_the_second_absent_signal_per_class() -> None:
    s = s6_settings(**HEALTHY_A)
    assert band_and_signal(s, ev(0.3, 0.2)) == (ABSENT, "probe")
    assert band_and_signal(s, ev(0.31, 0.2)) == (UNCERTAIN, None)  # p_own above its own cut
    assert band_and_signal(s, ev(0.3, 0.21)) == (UNCERTAIN, None)  # the probe is not sure
    assert band_and_signal(s, ev(0.3, 0.2, healthy=False)) == (
        UNCERTAIN,
        None,
    )  # the unhealthy cuts are unfitted
    assert band_and_signal(s, ev(None, 0.0)) == (UNCERTAIN, None)  # a missing signal is never absent
    assert band_and_signal(s, ev(0.3, None)) == (UNCERTAIN, None)
    assert band_and_signal(s, ev(0.0, 0.0, n_kw=2)) == (PARTIAL, None)  # multi-keyword: never absent


def test_unhealthy_class_uses_its_own_cuts() -> None:
    s = s6_settings(
        **ON,
        **{"router.probe.absent.unhealthy.p_own_max": 0.5, "router.probe.absent.unhealthy.p_probe_max": 0.1},
    )
    assert band_and_signal(s, ev(0.45, 0.1, healthy=False)) == (ABSENT, "probe")
    assert band_and_signal(s, ev(0.45, 0.1, healthy=True)) == (UNCERTAIN, None)


def test_prototype_rule_first_and_one_cut_alone_is_inert() -> None:
    s = s6_settings(**HEALTHY_A)
    assert band_and_signal(s, ev(0.05, 0.0, proto=0.1)) == (
        ABSENT,
        "prototype",
    )  # router absent_p_max 0.1, proto 0.2
    half = s6_settings(**ON, **{"router.probe.absent.healthy.p_own_max": 0.3})
    assert band_and_signal(half, ev(0.0, 0.0)) == (UNCERTAIN, None)
    off = s6_settings(**{k: v for k, v in HEALTHY_A.items() if k != "concepts.probe.enabled"})
    assert off.probe is None and band_and_signal(off, ev(0.0, 0.0)) == (UNCERTAIN, None)
    assert assign_band(s, ev(0.3, 0.2)) == ABSENT


def test_calibrator_required_only_when_a_cut_is_fitted() -> None:
    assert not s6_settings(**ON).probe_calibrator_required
    assert s6_settings(**HEALTHY_A).probe_calibrator_required
    assert s6_settings(**ON, **{"decision.probe.confirm_p_min.unhealthy": 0.9}).probe_calibrator_required
    assert not s6_settings(**{"decision.probe.confirm_p_min.unhealthy": 0.9}).probe_calibrator_required


def test_stage_hash_moves_only_with_the_probe_on() -> None:
    base = stage_hash(s6_settings(), None)
    assert (
        stage_hash(s6_settings(**{"router.probe.absent.healthy.p_own_max": 0.3}), None) == base
    )  # off: unchanged
    on = stage_hash(s6_settings(**ON), None)
    assert on != base and stage_hash(s6_settings(**HEALTHY_A), None) != on


def test_router_wraps_probe_refusals() -> None:
    with pytest.raises(RouterConfigError, match=r"router\.probe\.absent\.healthy\.p_probe_max"):
        s6_settings(**{"router.probe.absent.healthy.p_probe_max": "low"})
