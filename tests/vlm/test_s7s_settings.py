"""S7 stage settings: every value the stage reads is validated, refused when absent, mistyped or a sentinel (R-004, decision
88: no request without a counted budget), and a non-default override reaches the settings object."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from s7s_helpers import s7s_config, s7s_settings

from curation.profile.sentinels import Sentinel
from curation.vlm import VlmConfigError
from curation.vlm.stage_settings import StageSettings


def test_s7s_the_ready_profile_loads_with_the_stage_values(root: Path) -> None:
    s = s7s_settings(root)
    assert (s.chunk_requests, s.max_calls_per_cluster, s.keyword_form, s.keyword_p_min) == (
        4,
        3,
        "per_keyword_calls",
        0.6,
    )
    assert s.calibration_artifact == "vlm_calibration.json"
    assert (
        s.chunk_set is None
    )  # the ready profile names no chunk set: the unnamed `vlm/N` layout (T-VLMFITID)
    assert s.vlm.image_max_side is None and set(s.vlm.roles) == {"scorer", "keyword_scorer"}
    assert s.vlm.roles["keyword_scorer"].prompt_id == "keyword_visibility_abcd_v0"
    assert [(x.id, x.root, x.mode) for x in s.sources] == [("dataset", "in", "folder")]
    assert s.root_of("dataset") == "in"


@pytest.mark.parametrize(
    ("dotted", "value", "check"),
    [
        ("vlm.stage.chunk_requests", 9, lambda s: s.chunk_requests == 9),
        ("vlm.stage.chunk_set", "sc-6333676d054a2b1b", lambda s: s.chunk_set == "sc-6333676d054a2b1b"),
        ("vlm.stage.chunk_set", "a" * 64, lambda s: s.chunk_set == "a" * 64),  # the longest name
        ("vlm.stage.chunk_set", "Run_2-b", lambda s: s.chunk_set == "Run_2-b"),
        ("vlm.stage.calibration_artifact", "other.json", lambda s: s.calibration_artifact == "other.json"),
        ("vlm.max_calls_per_cluster", 1, lambda s: s.max_calls_per_cluster == 1),
        ("vlm.keyword_verification.p_min", 0.9, lambda s: s.keyword_p_min == 0.9),
        ("router.keyword_auto_accept", True, lambda s: s.keyword_auto_accept is True),
        ("router.keyword_auto_accept", False, lambda s: s.keyword_auto_accept is False),
        ("vlm.image_max_side", 1024, lambda s: s.vlm.image_max_side == 1024),
        ("vlm.image_max_side", 512, lambda s: s.vlm.image_max_side == 512),
        ("integrity.max_image_pixels", 333000, lambda s: s.vlm.max_image_pixels == 333000),
        ("vlm.stage.calibration_kinds.own", "pooled", lambda s: s.group_of("own") == "pooled"),
        ("vlm.stage.calibration_kinds.candidate", "c2", lambda s: s.group_of("candidate") == "c2"),
        ("vlm.stage.calibration_kinds.keyword", "k2", lambda s: s.group_of("keyword") == "k2"),
        ("vlm.stage.calibration_probes.seed", 7, lambda s: s.probes.seed == 7),
        (
            "vlm.stage.calibration_probes.other_keyword_fraction",
            0.25,
            lambda s: s.probes.other_keyword_fraction == 0.25 and s.probes.enabled,
        ),
        (
            "vlm.stage.calibration_probes.own_keyword_fraction",
            1,
            lambda s: s.probes.own_keyword_fraction == 1 and s.probes.enabled,
        ),
        (
            "vlm.stage.calibration_probes.other_keyword_source",
            "seeded_concept",
            lambda s: s.probes.other_keyword_source == "seeded_concept",
        ),
        (
            "input.sources",
            [{"id": "z", "root": "elsewhere", "mode": "folder", "info_root": None}],
            lambda s: s.root_of("z") == "elsewhere",
        ),
    ],
)
def test_s7s_a_non_default_value_reaches_the_settings(
    root: Path, dotted: str, value: Any, check: Any
) -> None:
    assert check(s7s_settings(root, **{dotted: value}))


@pytest.mark.parametrize(
    "dotted",
    [
        "vlm.stage.chunk_requests",
        "vlm.stage.chunk_set",  # T-VLMFITID: required; an absent key is never read as null
        "vlm.stage.calibration_artifact",
        "vlm.max_calls_per_cluster",
        "vlm.keyword_verification.form",
        "vlm.keyword_verification.p_min",
        "router.keyword_auto_accept",
        "input.sources",
        "vlm.stage.calibration_kinds.own",
        "vlm.stage.calibration_kinds.candidate",
        "vlm.stage.calibration_kinds.keyword",
        "vlm.stage.calibration_probes.seed",
        "vlm.stage.calibration_probes.other_keyword_fraction",
        "vlm.stage.calibration_probes.own_keyword_fraction",
        "vlm.stage.calibration_probes.other_keyword_source",
    ],
)
def test_s7s_a_missing_key_is_refused_with_its_name(root: Path, dotted: str) -> None:
    cfg = s7s_config(root).delete(dotted)
    with pytest.raises(VlmConfigError, match=dotted.replace(".", r"\.")):
        StageSettings.from_config(cfg, root)


@pytest.mark.parametrize(
    "dotted",
    [
        "vlm.max_calls_per_cluster",  # fit_from_pilot
        "vlm.keyword_verification.form",
        "vlm.keyword_verification.p_min",
        "vlm.stage.chunk_requests",
        "vlm.stage.chunk_set",
    ],
)
def test_s7s_a_sentinel_is_refused(root: Path, dotted: str) -> None:
    cfg = s7s_config(root).set(dotted, Sentinel("fit_from_gt"))
    with pytest.raises(VlmConfigError, match="sentinel"):
        StageSettings.from_config(cfg, root)


@pytest.mark.parametrize(
    "dotted",
    [
        "vlm.stage.calibration_kinds.own",  # `design_required` in the main example: a profile must choose the groups
        "vlm.stage.calibration_kinds.candidate",
        "vlm.stage.calibration_kinds.keyword",
    ],
)
def test_s7s_a_design_required_kind_group_is_refused(root: Path, dotted: str) -> None:
    cfg = s7s_config(root).set(dotted, Sentinel("design_required"))
    with pytest.raises(VlmConfigError, match="sentinel"):
        StageSettings.from_config(cfg, root)


def test_s7s_an_unset_call_budget_refuses_the_stage(root: Path) -> None:
    cfg = s7s_config(root).set("vlm.budget_calls.main", Sentinel("ask_user"))
    with pytest.raises(VlmConfigError, match=r"budget_calls\.main.*ask_user"):
        StageSettings.from_config(cfg, root)


@pytest.mark.parametrize(
    ("dotted", "value"),
    [
        ("vlm.stage.chunk_requests", 0),
        ("vlm.stage.chunk_requests", 2.5),
        ("vlm.stage.chunk_requests", True),
        ("vlm.stage.chunk_set", "12345"),  # only digits: would read as a chunk index
        ("vlm.stage.chunk_set", "a/b"),
        ("vlm.stage.chunk_set", "a\\b"),
        ("vlm.stage.chunk_set", ".."),
        ("vlm.stage.chunk_set", "-lead"),
        ("vlm.stage.chunk_set", "has space"),
        ("vlm.stage.chunk_set", ""),
        ("vlm.stage.chunk_set", "a" * 65),  # over the bounded length
        ("vlm.stage.chunk_set", 7),
        ("vlm.stage.chunk_set", True),
        ("vlm.stage.calibration_artifact", "a/b.json"),
        ("vlm.stage.calibration_artifact", ""),
        ("vlm.max_calls_per_cluster", 0),
        ("vlm.keyword_verification.p_min", 1.5),
        ("vlm.keyword_verification.p_min", -0.1),
        ("vlm.keyword_verification.form", "both"),
        ("router.keyword_auto_accept", 1),
        ("router.keyword_auto_accept", "true"),
        ("vlm.image_max_side", 0),
        ("vlm.image_max_side", 1.5),
        ("integrity.max_image_pixels", 0),
        ("integrity.max_image_pixels", True),
        ("input.sources", []),
        ("input.sources", [{"id": "a", "mode": "folder"}]),  # no root
        ("vlm.stage.calibration_kinds.own", ""),
        ("vlm.stage.calibration_kinds.candidate", 3),
        ("vlm.stage.calibration_probes.seed", -1),
        ("vlm.stage.calibration_probes.seed", 1.5),
        ("vlm.stage.calibration_probes.other_keyword_fraction", 1.5),
        ("vlm.stage.calibration_probes.other_keyword_fraction", -0.1),
        ("vlm.stage.calibration_probes.own_keyword_fraction", float("nan")),
        ("vlm.stage.calibration_probes.own_keyword_fraction", "0.1"),
        ("vlm.stage.calibration_probes.other_keyword_source", "any_concept"),
    ],
)
def test_s7s_an_out_of_range_value_is_refused(root: Path, dotted: str, value: Any) -> None:
    with pytest.raises(VlmConfigError):
        StageSettings.from_config(s7s_config(root).set(dotted, value), root)


def test_s7s_subset_call_is_refused_until_experiment_a16_gives_it_a_contract(root: Path) -> None:
    with pytest.raises(VlmConfigError, match="subset_call has no prompt or schema contract"):
        StageSettings.from_config(s7s_config(root).set("vlm.keyword_verification.form", "subset_call"), root)


@pytest.mark.parametrize("role", ["scorer", "keyword_scorer"])
def test_s7s_a_prompt_id_without_a_template_is_refused(root: Path, role: str) -> None:
    cfg = s7s_config(root).set(f"vlm.roles.{role}.prompt_id", "concept_visibility_abcd_v1")
    with pytest.raises(VlmConfigError, match="prompt_id"):
        StageSettings.from_config(cfg, root)


def test_s7s_the_keyword_role_is_required(root: Path) -> None:
    cfg = s7s_config(root)
    del cfg.values["vlm"]["roles"]["keyword_scorer"]
    with pytest.raises(VlmConfigError, match="keyword_scorer"):
        StageSettings.from_config(cfg, root)
