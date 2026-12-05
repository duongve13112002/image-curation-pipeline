"""T-032 settings: a refusal test and a non-default override test for every new key (`concepts.probe.*`,
`router.probe.absent.<class>.*`, `decision.probe.<use>.<class>`), the inert default (probe off: no S6/S8 probe settings)
and the stage-hash view (results only; devices, workers and the block width are not results). Values are test values."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from probe_values import decision_probe_values, probe_values, router_probe_values

from curation.probe.errors import ProbeConfigError
from curation.probe.settings import DecisionProbe, ProbeSettings, RouterProbe
from curation.profile.sentinels import Sentinel

# key -> (a non-default valid value, the settings attribute it sets, bad values)
STAGE_KEYS: dict[str, tuple[Any, str, list[Any]]] = {
    "enabled": (True, "enabled", [1, "yes", None]),
    "compute": ("gpu", "compute", ["tpu", 0, None]),
    "cpu_processes": (3, "cpu_processes", [0, 1.5, True]),
    "population_cache_max_bytes": (2000000, "population_cache_max_bytes", [0, True]),
    "precision": ("float32", "precision", ["float16", None]),
    "folds": (7, "folds", [1, 0, "5"]),
    "min_positives": (4, "min_positives", [0, -1]),
    "negatives_per_concept": (99, "negatives_per_concept", [0, 2.0]),
    "l2": (0.5, "l2", [0, -1.0, float("nan"), float("inf"), True]),
    "max_iter": (17, "max_iter", [0]),
    "tolerance": (1e-3, "tolerance", [0.0, float("nan")]),
    "seed": (42, "seed", [-1, "0"]),
    "concept_block": (5, "concept_block", [0]),
    "calibrator_artifact": ("other.json", "calibrator_artifact", ["", "a/b.json", "a\\b.json", "..", 3]),
}


def _values(**stage: Any) -> dict[str, Any]:
    return {
        "concepts": {"probe": probe_values(**stage)},
        "router": {"probe": router_probe_values()},
        "decision": {"probe": decision_probe_values()},
    }


@pytest.mark.parametrize("key", sorted(STAGE_KEYS))
def test_every_stage_key_overrides(key: str) -> None:
    value, attr, _ = STAGE_KEYS[key]
    s = ProbeSettings.from_values(_values(**{key: value}))
    assert getattr(s, attr) == value
    assert getattr(ProbeSettings.from_values(_values()), attr) != value


@pytest.mark.parametrize(
    ("key", "bad"), [(k, b) for k, (_, _, bads) in sorted(STAGE_KEYS.items()) for b in bads]
)
def test_every_stage_key_refuses_a_bad_value(key: str, bad: Any) -> None:
    with pytest.raises(ProbeConfigError, match=rf"concepts\.probe\.{key}"):
        ProbeSettings.from_values(_values(**{key: bad}))


@pytest.mark.parametrize("key", sorted(STAGE_KEYS))
def test_every_stage_key_is_required(key: str) -> None:
    v = _values()
    del v["concepts"]["probe"][key]
    with pytest.raises(ProbeConfigError, match=rf"concepts\.probe\.{key} is missing"):
        ProbeSettings.from_values(v)


def test_a_missing_block_is_refused() -> None:
    for path in (("concepts", "probe"), ("router", "probe"), ("decision", "probe")):
        v = _values(enabled=True)
        del v[path[0]][path[1]]
        with pytest.raises(ProbeConfigError, match=rf"{path[0]}\.probe must be a mapping"):
            ProbeSettings.from_values(v)
            RouterProbe.from_values(v)
            DecisionProbe.from_values(v)


def test_view_holds_results_only() -> None:
    base = ProbeSettings.from_values(_values()).view()
    for key in (
        "compute",
        "cpu_processes",
        "population_cache_max_bytes",
        "concept_block",
        "enabled",
        "calibrator_artifact",
    ):
        assert ProbeSettings.from_values(_values(**{key: STAGE_KEYS[key][0]})).view() == base
    for key in (
        "precision",
        "folds",
        "min_positives",
        "negatives_per_concept",
        "l2",
        "max_iter",
        "tolerance",
        "seed",
    ):
        assert ProbeSettings.from_values(_values(**{key: STAGE_KEYS[key][0]})).view() != base, key


ROUTER_CUTS = [(c, k) for c in ("healthy", "unhealthy") for k in ("p_own_max", "p_probe_max")]
DECISION_CUTS = [(u, c) for u in ("doubt_p_max", "confirm_p_min") for c in ("healthy", "unhealthy")]


def test_disabled_probe_gives_no_s6_or_s8_settings_but_still_validates() -> None:
    assert RouterProbe.from_values(_values()) is None and DecisionProbe.from_values(_values()) is None
    v = _values()
    v["router"]["probe"]["absent"]["healthy"]["p_own_max"] = 1.5
    with pytest.raises(ProbeConfigError, match=r"router\.probe\.absent\.healthy\.p_own_max"):
        RouterProbe.from_values(v)


@pytest.mark.parametrize(("cls", "key"), ROUTER_CUTS)
def test_every_router_cut_overrides_and_refuses(cls: str, key: str) -> None:
    v = _values(enabled=True)
    v["router"]["probe"]["absent"][cls][key] = 0.25
    rp = RouterProbe.from_values(v)
    assert rp is not None and getattr(rp.of(cls == "healthy"), key) == 0.25
    assert getattr(rp.of(cls != "healthy"), key) is None and not rp.of(cls == "healthy").fitted
    for bad in (-0.1, 1.01, "0.2", True, Sentinel("fit_from_bench")):
        w = copy.deepcopy(v)
        w["router"]["probe"]["absent"][cls][key] = bad
        with pytest.raises(ProbeConfigError, match=rf"router\.probe\.absent\.{cls}\.{key}"):
            RouterProbe.from_values(w)
    del v["router"]["probe"]["absent"][cls][key]
    with pytest.raises(ProbeConfigError, match="is missing"):
        RouterProbe.from_values(v)


@pytest.mark.parametrize(("use", "cls"), DECISION_CUTS)
def test_every_decision_cut_overrides_and_refuses(use: str, cls: str) -> None:
    v = _values(enabled=True)
    v["decision"]["probe"][use][cls] = 0.4
    dp = DecisionProbe.from_values(v)
    assert dp is not None and getattr(dp, use).of(cls == "healthy") == 0.4
    assert getattr(dp, use).of(cls != "healthy") is None
    for bad in (-0.5, 2, None, Sentinel("fit_from_bench")):
        w = copy.deepcopy(v)
        w["decision"]["probe"][use][cls] = bad
        with pytest.raises(ProbeConfigError, match=rf"decision\.probe\.{use}\.{cls}"):
            DecisionProbe.from_values(w)
    del v["decision"]["probe"][use][cls]
    with pytest.raises(ProbeConfigError, match="is missing"):
        DecisionProbe.from_values(v)


def test_both_absent_cuts_make_use_a_fitted() -> None:
    v = _values(enabled=True)
    v["router"]["probe"]["absent"]["unhealthy"] = {"p_own_max": 0.1, "p_probe_max": 0.2}
    rp = RouterProbe.from_values(v)
    assert rp is not None and rp.any_fitted and rp.unhealthy.fitted and not rp.healthy.fitted
