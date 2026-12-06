"""T-CANDKEYS (decisions 242, 244, 245, 246): the profile keys `router.candidate_strong_p_min`, `router.candidate_recall_target`
and the record `fit.operating_points`. A non-default value loads, a bad or missing one is refused with its key, and the
shipped examples carry what the decisions say (the user's operating point is recorded as such, never as a fitted value)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from curation.decision import DecisionSettings
from curation.profile import load_profile, reads, thaw
from curation.profile.load import shadowed_operating_points
from profile_helpers import EXAMPLE, del_path, has_problem, load_data, problems_of, set_path

SIGLIP_DEV = "configs/curation.dev.siglip.example.yaml"
HEALTH = ["concepts.health.coherence_rank_fraction", "concepts.health.min_coherence"]
POINT = {"keys": HEALTH, "decision": 245, "source": "tasks/active/T-014-RCA.md line 71"}


@pytest.mark.parametrize(
    ("path", "value"), [("router.candidate_strong_p_min", 0.5), ("router.candidate_recall_target", 0.9)]
)
def test_a_non_default_value_loads_and_reaches_its_reader(
    root: Path, ready: dict[str, Any], path: str, value: float
) -> None:
    default = load_data(root, ready).get(path)
    set_path(ready, path, value)
    config = load_data(root, ready, "decide")
    assert config.get(path) == value != default
    if path.endswith("strong_p_min"):
        assert DecisionSettings.from_config(config).candidate_strong_p_min == value


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("router.candidate_strong_p_min", 1.5),
        ("router.candidate_strong_p_min", -0.1),
        ("router.candidate_strong_p_min", "high"),
        (
            "router.candidate_strong_p_min",
            "fit_from_pilot",
        ),  # only the sentinel the fit mode produces from gold
        ("router.candidate_recall_target", 0),  # (0, 1]: a recall of zero is no target
        ("router.candidate_recall_target", 1.5),
        ("router.candidate_recall_target", "high"),
        ("router.candidate_recall_target", "fit_from_gt"),  # a user number: no sentinel
    ],
)
def test_a_bad_value_is_refused_with_its_key(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    set_path(ready, path, value)
    assert has_problem(problems_of(root, ready), path)


@pytest.mark.parametrize("path", ["router.candidate_strong_p_min", "router.candidate_recall_target"])
def test_a_missing_key_is_refused(root: Path, ready: dict[str, Any], path: str) -> None:
    del_path(ready, path)
    assert has_problem(problems_of(root, ready), path)


def test_the_two_keys_are_read_by_the_stages_that_use_them_and_no_other(
    root: Path, ready: dict[str, Any]
) -> None:
    values = load_data(root, ready).values
    assert reads.readers("router.candidate_strong_p_min", values) == {"S8"}
    assert reads.readers("router.candidate_recall_target", values) == {"FIT"}
    assert "S8" not in reads.readers("router.present_p_min", values)  # S8's evidence moved to its own key


def test_stage_hashes_follow_the_readers(root: Path, ready: dict[str, Any]) -> None:
    base = load_data(root, ready)
    strong = set_path_copy(root, ready, "router.candidate_strong_p_min", 0.55)
    assert strong.stage_hash_input("S8") != base.stage_hash_input("S8")
    assert strong.stage_hash_input("S6") == base.stage_hash_input("S6")
    target = set_path_copy(root, ready, "router.candidate_recall_target", 0.9)
    assert target.stage_hash_input("S6") == base.stage_hash_input("S6")
    assert target.stage_hash_input("S8") == base.stage_hash_input("S8")
    assert target.config_hash() != base.config_hash()


def set_path_copy(root: Path, ready: dict[str, Any], path: str, value: Any) -> Any:
    import copy

    data = copy.deepcopy(ready)
    set_path(data, path, value)
    return load_data(root, data)


def test_an_unfitted_strong_cut_is_tolerated_by_decide_and_by_nothing_it_does_not_read(
    root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, "router.candidate_strong_p_min", "fit_from_gt")
    for mode in ("decide", "route", "fit"):
        assert not [p for p in problems_of(root, ready, mode) if p.path == "router.candidate_strong_p_min"], (
            mode
        )
    settings = DecisionSettings.from_config(load_data(root, ready, "decide"))
    assert settings.candidate_strong_p_min is None  # S8 sends the candidates that need it to review


def test_the_other_sentinel_decide_exemptions_stay_exactly_as_they_were(
    root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, "router.candidate_p_min", "fit_from_gt")
    assert has_problem(problems_of(root, ready, "decide"), "router.candidate_p_min", "sentinel")


# ---- fit.operating_points ---------------------------------------------------------------------------------------------------
def test_an_operating_point_record_loads_and_names_its_decision(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "fit.operating_points", [dict(POINT, decision=300)])
    config = load_data(root, ready)
    assert thaw(config.get("fit.operating_points"))[0]["decision"] == 300


@pytest.mark.parametrize(
    ("point", "code"),
    [
        (dict(POINT, decision=0), None),
        (dict(POINT, decision="245"), None),
        (dict(POINT, source=""), None),
        (dict(POINT, keys=[]), None),
        (dict(POINT, keys=["Concepts.Health"]), None),  # not a dotted lower-case name
        (dict(POINT, keys=["concepts.health.nope"]), "cross"),  # names no key of this profile
        (dict(POINT, keys=[HEALTH[1], HEALTH[1]]), None),  # a repeated key in the list
        ({k: v for k, v in POINT.items() if k != "decision"}, None),
        ({**POINT, "extra": 1}, None),
    ],
)
def test_a_bad_operating_point_is_refused(
    root: Path, ready: dict[str, Any], point: dict[str, Any], code: str | None
) -> None:
    set_path(ready, "fit.operating_points", [point])
    problems = problems_of(root, ready)
    assert any(p.path.startswith("fit.operating_points") for p in problems), problems
    if code is not None:
        assert any(p.path.startswith("fit.operating_points") and p.code == code for p in problems)


def test_an_operating_point_over_a_sentinel_and_a_key_listed_twice_are_refused(
    root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, HEALTH[1], "fit_from_gt")
    set_path(ready, "fit.operating_points", [POINT])
    problems = problems_of(root, ready)
    assert any(p.path.startswith("fit.operating_points") and "sentinel" in p.message for p in problems), (
        problems
    )
    set_path(ready, HEALTH[1], 0.9)
    set_path(ready, "fit.operating_points", [POINT, dict(POINT, keys=[HEALTH[1]])])
    assert any("listed twice" in p.message for p in problems_of(root, ready))


@pytest.mark.parametrize(
    "key", ["router.candidate_strong_p_min", "router.absent_p_max", "router.candidate_p_min"]
)
def test_a_fitted_router_key_typed_as_an_operating_point_is_refused_with_its_key_and_reason(
    root: Path, ready: dict[str, Any], key: str
) -> None:
    """F1 (R-004): a key holding a value is not enough; the fit must declare it can yield an operating point."""
    set_path(ready, key, 0.3)
    set_path(ready, "fit.operating_points", [{"keys": [key], "decision": 999999, "source": "x"}])
    problems = problems_of(root, ready)
    bad = [p for p in problems if p.path == "fit.operating_points[0].keys"]
    assert len(bad) == 1 and key in bad[0].message and "no fit result declares one" in bad[0].message, (
        problems
    )


def test_a_health_key_next_to_a_fitted_key_is_refused_for_the_fitted_key_only(
    root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, "router.absent_p_max", 0.3)
    point = {**POINT, "keys": [*HEALTH, "router.absent_p_max"]}
    set_path(ready, "fit.operating_points", [point])
    bad = [p for p in problems_of(root, ready) if p.path.startswith("fit.operating_points")]
    assert len(bad) == 1 and "router.absent_p_max" in bad[0].message


def test_an_ineligible_key_in_a_later_entry_is_refused_at_that_entry(
    root: Path, ready: dict[str, Any]
) -> None:
    """Re-review 1 R1: every entry is checked, not only the first."""
    set_path(ready, "router.absent_p_max", 0.3)
    later = {"keys": ["router.absent_p_max"], "decision": 999999, "source": "x"}
    set_path(ready, "fit.operating_points", [POINT, later])
    bad = [p for p in problems_of(root, ready) if p.path.startswith("fit.operating_points")]
    assert [p.path for p in bad] == ["fit.operating_points[1].keys"], bad


# ---- F5: a fitted overlay value over a recorded operating point warns -----------------------------------------------------------
def test_the_shadowing_check_names_the_key_the_operating_point_and_the_effective_value() -> None:
    values = {
        "fit": {"operating_points": [{"keys": HEALTH, "decision": 245, "source": "s"}]},
        "fitted": {"keys": [HEALTH[1], "filters.min_side.flag_below"]},
        "concepts": {"health": {"coherence_rank_fraction": 0.4878, "min_coherence": 1.0}},
    }
    inherited = {HEALTH[0]: 0.4878, HEALTH[1]: 0.9}
    got = shadowed_operating_points(values, inherited)
    assert len(got) == 1 and got[0].startswith(HEALTH[1]) and "0.9" in got[0] and "1.0" in got[0]
    assert "decision 245" in got[0]
    assert (
        "unknown" in shadowed_operating_points(values, None)[0]
    )  # one file: the operating point is not recoverable
    assert (
        shadowed_operating_points({**values, "fitted": {"keys": ["filters.min_side.flag_below"]}}, inherited)
        == []
    )
    assert shadowed_operating_points({"fit": values["fit"]}, inherited) == []  # no fit record
    assert shadowed_operating_points({"fitted": values["fitted"]}, inherited) == []  # no operating points


def test_the_parent_alone_holds_the_users_value_and_loading_it_does_not_warn(
    root: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="curation.profile.load")
    load_profile(SIGLIP_DEV, project_root=root)
    assert not [r for r in caplog.records if r.name == "curation.profile.load"]
    # the loaded-overlay case (the warning names key, operating point, effective value) is in tests/fit/test_candkeys_fit.py


def test_a_profile_without_the_block_loads_as_before(root: Path, ready: dict[str, Any]) -> None:
    ready["fit"].pop("operating_points", None)
    assert problems_of(root, ready) == []


# ---- the shipped examples ----------------------------------------------------------------------------------------------------
def test_the_main_example_asks_for_the_strong_cut_and_holds_the_candidate_target_of_decision_254(
    root: Path,
) -> None:
    config = load_profile(EXAMPLE, project_root=root)
    assert config.get("router.candidate_recall_target") == 0.975  # decision 254, every example profile
    assert config.get("decision.recall_target") == 0.98  # every other fit keeps it
    assert str(config.get("router.candidate_strong_p_min")) == "fit_from_gt"
    assert "operating_points" not in thaw(config.values)["fit"]  # production holds no operating point


def test_the_siglip_dev_example_records_the_users_health_operating_point(root: Path) -> None:
    config = load_profile(SIGLIP_DEV, project_root=root)
    assert config.get("router.candidate_recall_target") == 0.975
    assert config.get("decision.recall_target") == 0.98  # every other fit keeps it
    assert (
        config.get("concepts.health.coherence_rank_fraction"),
        config.get("concepts.health.min_coherence"),
    ) == (
        0.4878,
        0.9,
    )
    record = thaw(config.get("fit.operating_points"))
    assert [(r["decision"], r["keys"]) for r in record] == [(245, HEALTH)]
    assert "T-014-RCA" in record[0]["source"]
    assert "fitted" not in thaw(config.values)  # nothing here is presented as fitted evidence
