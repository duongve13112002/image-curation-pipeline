"""S6 settings: every value validated, refused when absent, mistyped, out of range or a `fit_from_*` sentinel (R-004), and a
non-default override reaches the settings object (AGENTS.md section 5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from s6_helpers import s6_minus, s6_settings, s6_values

from curation.profile import load_profile
from curation.profile.sentinels import Sentinel
from curation.router import RouterConfigError, RouterSettings

REPO = Path(__file__).resolve().parents[2]


def test_s6_the_test_values_load_and_expose_every_field() -> None:
    s = s6_settings()
    assert (s.kind, s.features, s.keyword_features) == (
        "logistic",
        ("z", "proto_cos", "is_own"),
        ("z", "is_own"),
    )
    assert (s.present_p_min, s.absent_p_max, s.absent_proto_cos_max) == (0.9, 0.1, 0.2)
    assert (s.candidate_p_min, s.keyword_present_p_min, s.precision_target, s.top_k) == (0.3, 0.6, 0.95, 3)
    assert [(x.id, x.mode) for x in s.sources] == [("a", "folder"), ("f", "free_style")]
    assert s.mid == pytest.approx(0.5)


@pytest.mark.parametrize(
    ("dotted", "value", "check"),
    [
        ("router.calibrator.kind", "gbm", lambda s: s.kind == "gbm"),
        (
            "router.calibrator.features",
            ["rank_fraction", "margin"],
            lambda s: s.features == ("rank_fraction", "margin"),
        ),
        (
            "router.calibrator.keyword_features",
            ["rank_fraction"],
            lambda s: s.keyword_features == ("rank_fraction",),
        ),
        ("router.calibrator.artifact", "other.json", lambda s: s.artifact == "other.json"),
        ("router.keyword_auto_accept", False, lambda s: s.keyword_auto_accept is False),
        ("router.present_p_min", 0.95, lambda s: s.present_p_min == 0.95),
        ("router.absent_p_max", 0.05, lambda s: s.absent_p_max == 0.05),
        ("router.absent_proto_cos_max", -0.5, lambda s: s.absent_proto_cos_max == -0.5),
        ("router.candidate_p_min", 0.4, lambda s: s.candidate_p_min == 0.4),
        ("router.keyword_present_p_min", 0.7, lambda s: s.keyword_present_p_min == 0.7),
        ("router.precision_target", 0.5, lambda s: s.precision_target == 0.5),
        ("concepts.top_k", 7, lambda s: s.top_k == 7),
        ("runtime.cpu_workers", 5, lambda s: s.workers == 5),
    ],
)
def test_s6_a_non_default_value_reaches_the_settings(dotted: str, value: Any, check: Any) -> None:
    assert check(s6_settings(**{dotted: value}))


KEYS = [
    "router.calibrator.kind",
    "router.calibrator.features",
    "router.calibrator.keyword_features",
    "router.calibrator.artifact",
    "router.present_auto_accept",
    "router.keyword_auto_accept",
    "router.present_p_min",
    "router.absent_p_max",
    "router.absent_proto_cos_max",
    "router.candidate_p_min",
    "router.keyword_present_p_min",
    "router.precision_target",
    "concepts.top_k",
    "runtime.cpu_workers",
    "input.sources",
]


@pytest.mark.parametrize("dotted", KEYS)
def test_s6_a_missing_key_is_refused_with_its_name(dotted: str) -> None:
    with pytest.raises(RouterConfigError, match=dotted.rsplit(".", 1)[-1]):
        RouterSettings.from_values(s6_minus(s6_values(), dotted))


@pytest.mark.parametrize(
    "dotted", [k for k in KEYS if k not in ("runtime.cpu_workers", "input.sources", "concepts.top_k")]
)
def test_s6_a_fit_sentinel_is_refused_not_replaced_by_a_value(dotted: str) -> None:
    with pytest.raises(RouterConfigError, match="sentinel 'fit_from_gt'"):
        RouterSettings.from_values(s6_values(**{dotted: Sentinel("fit_from_gt")}))


@pytest.mark.parametrize(
    ("dotted", "value"),
    [
        ("router.calibrator.kind", "isotonic"),  # a family the artifact format does not carry
        ("router.calibrator.features", []),
        ("router.calibrator.features", ["z", "z"]),
        ("router.calibrator.features", ["colour"]),
        ("router.calibrator.keyword_features", ["margin"]),  # S3 gives no margin per keyword
        ("router.calibrator.keyword_features", ["proto_cos"]),
        ("router.calibrator.artifact", "dir/file.json"),
        ("router.calibrator.artifact", ""),
        ("router.present_auto_accept", 1),
        ("router.keyword_auto_accept", 1),
        ("router.keyword_auto_accept", "false"),
        ("router.present_p_min", 1.5),
        ("router.present_p_min", True),
        ("router.absent_p_max", -0.1),
        ("router.absent_p_max", 0.95),  # not below present_p_min
        ("router.absent_proto_cos_max", 1.5),
        ("router.absent_proto_cos_max", "low"),
        ("router.candidate_p_min", 2),
        ("router.keyword_present_p_min", float("nan")),
        ("router.precision_target", 0.0),
        ("concepts.top_k", 0),
        ("runtime.cpu_workers", 0),
        ("runtime.cpu_workers", "many"),
        ("input.sources", []),
    ],
)
def test_s6_an_out_of_range_value_is_refused(dotted: str, value: Any) -> None:
    with pytest.raises(RouterConfigError):
        RouterSettings.from_values(s6_values(**{dotted: value}))


def test_keyword_auto_accept_missing_refused() -> None:
    with pytest.raises(RouterConfigError, match="router.keyword_auto_accept is missing"):
        RouterSettings.from_values(s6_minus(s6_values(), "router.keyword_auto_accept"))


def test_keyword_auto_accept_non_bool_refused() -> None:
    for bad in (0, 1, "true", None):
        with pytest.raises(RouterConfigError, match="keyword_auto_accept"):
            RouterSettings.from_values(s6_values(**{"router.keyword_auto_accept": bad}))


def test_keyword_auto_accept_true_with_present_auto_accept_false_refused() -> None:
    both_off = s6_settings(**{"router.present_auto_accept": False, "router.keyword_auto_accept": False})
    assert both_off.present_auto_accept is False and both_off.keyword_auto_accept is False
    with pytest.raises(
        RouterConfigError, match="keyword_auto_accept is true while router.present_auto_accept"
    ):
        RouterSettings.from_values(
            s6_values(**{"router.present_auto_accept": False, "router.keyword_auto_accept": True})
        )
    # the other three combinations load
    for present, keyword in ((True, True), (True, False)):
        s = s6_settings(**{"router.present_auto_accept": present, "router.keyword_auto_accept": keyword})
        assert (s.present_auto_accept, s.keyword_auto_accept) == (present, keyword)


def test_s6_a_source_with_an_unknown_mode_or_a_repeated_id_is_refused() -> None:
    with pytest.raises(RouterConfigError, match="mode"):
        RouterSettings.from_values(s6_values(**{"input.sources": [{"id": "a", "mode": "both"}]}))
    with pytest.raises(RouterConfigError, match="unique"):
        RouterSettings.from_values(
            s6_values(**{"input.sources": [{"id": "a", "mode": "folder"}, {"id": "a", "mode": "folder"}]})
        )


def test_s6_auto_workers_resolve_to_a_positive_count() -> None:
    assert s6_settings(**{"runtime.cpu_workers": "auto"}).workers >= 1


def test_s6_the_example_profiles_are_refused_while_their_values_are_sentinels(tmp_path: Path) -> None:
    """The shipped profiles hold `fit_from_gt` for the calibrator and the cut points: S6 refuses them at load."""
    for name in ("configs/curation.example.yaml", "configs/curation.dev.example.yaml"):
        config = load_profile(REPO / name, project_root=REPO)
        with pytest.raises(RouterConfigError, match="sentinel"):
            RouterSettings.from_config(config)
