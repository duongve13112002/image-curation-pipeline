"""Configuration audit of S5: every key it reads is validated, refused when absent, mistyped or out of range, and a
non-default value reaches the settings. A `fit_from_*` sentinel is `None` (the filter is `not_run`); any other sentinel
is refused. Test values only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.flags import FlagsConfigError, FlagsSettings, PossibleBand
from curation.profile.sentinels import Sentinel
from s5_helpers import FIT, UNFITTED, s5_settings, s5_unfitted_settings, s5_values, s5_without


def test_s5_the_fitted_profile_parses_into_typed_settings(root: Path) -> None:
    s = s5_settings(root)
    assert s.source_ids == ("main",) and s.source_modes == {"main": "folder"} and s.workers == 2
    assert (
        s.filters["blur"].signals == ("lap_fixed", "iqa")
        and s.filters["blur"].thresholds["threshold"] == 0.25
    )
    assert s.filters["watermark"].thresholds == {"slight_min": 0.2, "medium_min": 0.4, "obvious_min": 0.8}
    assert s.filters["nsfw"].thresholds["level_map"]["high"] == "nsfw_explicit"
    assert s.possible_band == PossibleBand(12, 0.8) and s.possible_action == "flag"
    assert all(not f.unfitted() for f in s.filters.values())


@pytest.mark.parametrize("cuts", [{"suggestive": 0.8, "explicit": 0.2}, {"suggestive": 0.4}, None])
def test_s5_nudenet_cuts_refuse_missing_or_invalid_values(root: Path, cuts: Any) -> None:
    with pytest.raises(FlagsConfigError, match="nudenet_cuts"):
        s5_settings(root, **{"filters.nsfw.nudenet_cuts": cuts})


def test_s5_nudenet_cuts_override_changes_flags_hash(root: Path) -> None:
    from curation.flags.filters import filter_signals
    from curation.flags.run import flags_hash

    a = s5_settings(root, **{"filters.nsfw.nudenet_cuts": {"suggestive": 0.2, "explicit": 0.6}})
    suggestive = s5_settings(root, **{"filters.nsfw.nudenet_cuts": {"suggestive": 0.3, "explicit": 0.6}})
    explicit = s5_settings(root, **{"filters.nsfw.nudenet_cuts": {"suggestive": 0.2, "explicit": 0.7}})
    assert flags_hash(a) != flags_hash(suggestive)
    assert flags_hash(a) != flags_hash(explicit)
    assert filter_signals(s5_settings(root).filters["nsfw"]) == ("nsfw_level",)
    assert "nudenet_explicit" in filter_signals(a.filters["nsfw"])


def test_s5_every_fit_sentinel_becomes_none_and_is_listed_by_key(root: Path) -> None:
    s = s5_unfitted_settings(root)
    listed = sorted(k for f in s.filters.values() for k in f.unfitted())
    assert listed == sorted(k for k in UNFITTED if k.startswith("filters."))
    assert s.possible_band is None


# (dotted key, non-default accepted value, attribute check)
OVERRIDES: list[tuple[str, Any, Any]] = [
    ("filters.min_side.flag_below", 99, lambda s: s.filters["min_side"].thresholds["flag_below"] == 99),
    ("filters.aspect.flag_above", 2.5, lambda s: s.filters["aspect"].thresholds["flag_above"] == 2.5),
    ("filters.file_bytes.flag_below", 7, lambda s: s.filters["file_bytes"].thresholds["flag_below"] == 7),
    ("filters.blur.threshold", 0.5, lambda s: s.filters["blur"].thresholds["threshold"] == 0.5),
    ("filters.blur.signals", ["iqa"], lambda s: s.filters["blur"].signals == ("iqa",)),
    ("filters.compression.threshold", 0.9, lambda s: s.filters["compression"].thresholds["threshold"] == 0.9),
    ("filters.aspect.flag_above", 1, lambda s: s.filters["aspect"].thresholds["flag_above"] == 1.0),
    ("filters.min_side.flag_below", 2, lambda s: s.filters["min_side"].thresholds["flag_below"] == 2),
    (
        "filters.watermark.slight_min",
        0.1,
        lambda s: s.filters["watermark"].thresholds["slight_min"] == 0.1,
    ),
    (
        "filters.watermark.medium_min",
        0.5,
        lambda s: s.filters["watermark"].thresholds["medium_min"] == 0.5,
    ),
    (
        "filters.watermark.obvious_min",
        1,
        lambda s: s.filters["watermark"].thresholds["obvious_min"] == 1.0,
    ),
    ("filters.text_heavy.threshold", 0.3, lambda s: s.filters["text_heavy"].thresholds["threshold"] == 0.3),
    ("filters.text_heavy.threshold", 1, lambda s: s.filters["text_heavy"].thresholds["threshold"] == 1.0),
    ("filters.ai_detected.threshold", 0.3, lambda s: s.filters["ai_detected"].thresholds["threshold"] == 0.3),
    (
        "filters.nsfw.level_map",
        {"a": "review", "b": "none"},
        lambda s: s.filters["nsfw"].thresholds["level_map"] == {"a": "review", "b": "none"},
    ),
    ("filters.nsfw.uncertain", "flag", lambda s: s.filters["nsfw"].uncertain == "flag"),
    (
        "filters.nsfw.reject_requires_two_models",
        False,
        lambda s: s.filters["nsfw"].reject_requires_two_models is False,
    ),
    (
        "filters.nsfw.actions.nsfw_explicit",
        "review",
        lambda s: s.filters["nsfw"].actions["nsfw_explicit"] == "review",
    ),
    (
        "filters.nsfw.actions.nsfw_suggestive",
        "reject",
        lambda s: s.filters["nsfw"].actions["nsfw_suggestive"] == "reject",
    ),
    (
        "filters.min_side.actions.low_quality",
        "review",
        lambda s: s.filters["min_side"].actions["low_quality"] == "review",
    ),
    (
        "filters.aspect.actions.low_quality",
        "review",
        lambda s: s.filters["aspect"].actions["low_quality"] == "review",
    ),
    (
        "filters.file_bytes.actions.low_quality",
        "review",
        lambda s: s.filters["file_bytes"].actions["low_quality"] == "review",
    ),
    ("filters.blur.actions.blur", "review", lambda s: s.filters["blur"].actions["blur"] == "review"),
    (
        "filters.compression.actions.over_compressed",
        "review",
        lambda s: s.filters["compression"].actions["over_compressed"] == "review",
    ),
    (
        "filters.watermark.actions.watermark_obvious",
        "review",
        lambda s: s.filters["watermark"].actions["watermark_obvious"] == "review",
    ),
    (
        "filters.watermark.actions.watermark_medium",
        "reject",
        lambda s: s.filters["watermark"].actions["watermark_medium"] == "reject",
    ),
    (
        "filters.watermark.actions.watermark_slight",
        "review",
        lambda s: s.filters["watermark"].actions["watermark_slight"] == "review",
    ),
    (
        "filters.text_heavy.actions.screenshot_document",
        "reject",
        lambda s: s.filters["text_heavy"].actions["screenshot_document"] == "reject",
    ),
    (
        "filters.text_heavy.actions.text_heavy",
        "review",
        lambda s: s.filters["text_heavy"].actions["text_heavy"] == "review",
    ),
    (
        "filters.ai_metadata.actions.c2pa",
        "flag",
        lambda s: s.filters["ai_metadata"].actions["c2pa"] == "flag",
    ),
    (
        "filters.ai_detected.actions.ai_detected",
        "review",
        lambda s: s.filters["ai_detected"].actions["ai_detected"] == "review",
    ),
    ("filters.blur.enabled", False, lambda s: s.filters["blur"].enabled is False),
    ("filters.aesthetic.enabled", True, lambda s: s.filters["aesthetic"].enabled is True),
    (
        "dedup.possible_dup_band",
        {"phash_hamming_max": 3, "sscd_cosine_min": -0.5},
        lambda s: s.possible_band == PossibleBand(3, -0.5),
    ),
    ("features.phash_bits", 64, lambda s: s.phash_bits == 64),
    (  # the widest band under the hash width is accepted: the bound is exclusive
        "dedup.possible_dup_band",
        {"phash_hamming_max": 143, "sscd_cosine_min": 0.5},
        lambda s: s.possible_band == PossibleBand(143, 0.5),
    ),
    ("dedup.possible_dup_action", "review", lambda s: s.possible_action == "review"),
    (
        "dedup.representative_order",
        ["file_bytes", "iqa"],
        lambda s: s.representative_order == ("file_bytes", "iqa"),
    ),
    ("runtime.cpu_workers", 5, lambda s: s.workers == 5),
    ("runtime.cpu_workers", "auto", lambda s: s.workers >= 1),
    ("input.sources[0].mode", "free_style", lambda s: s.source_modes == {"main": "free_style"}),
]


@pytest.mark.parametrize(("key", "value", "check"), OVERRIDES, ids=[o[0] for o in OVERRIDES])
def test_s5_a_non_default_value_reaches_the_settings(root: Path, key: str, value: Any, check: Any) -> None:
    assert check(s5_settings(root, **{key: value}))


REFUSALS: list[tuple[str, Any, str]] = [
    ("filters.min_side.flag_below", 0, "filters.min_side.flag_below must be an integer >= 2"),
    (
        "filters.min_side.flag_below",
        1,
        "filters.min_side.flag_below must be an integer >= 2",
    ),  # flags nothing
    ("filters.min_side.flag_below", 2.5, "filters.min_side.flag_below must be an integer"),
    ("filters.min_side.flag_below", True, "filters.min_side.flag_below must be an integer"),
    ("filters.aspect.flag_above", 0, "filters.aspect.flag_above must be a number >= 1"),
    (
        "filters.aspect.flag_above",
        0.5,
        "filters.aspect.flag_above must be a number >= 1",
    ),  # flags every image
    ("filters.aspect.flag_above", 0.999, "filters.aspect.flag_above must be a number >= 1"),
    ("filters.aspect.flag_above", float("nan"), "filters.aspect.flag_above must be a number >= 1"),
    ("filters.file_bytes.flag_below", -1, "filters.file_bytes.flag_below must be an integer >= 1"),
    ("filters.blur.threshold", 1.5, "filters.blur.threshold must be a number strictly between 0 and 1"),
    ("filters.blur.threshold", "high", "filters.blur.threshold must be a number strictly between 0 and 1"),
    ("filters.blur.threshold", float("nan"), "filters.blur.threshold must be a number strictly between"),
    ("filters.blur.threshold", 0, "filters.blur.threshold must be a number strictly between 0 and 1"),
    ("filters.blur.threshold", 1, "filters.blur.threshold must be a number strictly between 0 and 1"),
    ("filters.compression.threshold", 0, "filters.compression.threshold must be a number strictly between"),
    ("filters.compression.threshold", 1.0, "filters.compression.threshold must be a number strictly between"),
    ("filters.blur.signals", [], "filters.blur.signals must be a non-empty list"),
    ("filters.blur.signals", ["iqa", "iqa"], "filters.blur.signals must be a non-empty list"),
    ("filters.blur.signals", ["sharpness"], "filters.blur.signals must be a non-empty list"),
    (
        "filters.compression.threshold",
        -0.1,
        "filters.compression.threshold must be a number strictly between",
    ),
    ("filters.watermark.obvious_min", 1.5, "filters.watermark.obvious_min must be a number in [0, 1]"),
    ("filters.watermark.slight_min", -0.1, "filters.watermark.slight_min must be a number in (0, 1]"),
    (
        "filters.watermark.slight_min",
        0,
        "filters.watermark.slight_min must be a number in (0, 1]",
    ),  # flags all
    ("filters.watermark.medium_min", "high", "filters.watermark.medium_min must be a number in [0, 1]"),
    ("filters.watermark.medium_min", float("nan"), "filters.watermark.medium_min must be a number in [0, 1]"),
    # the levels are ordered strictly: slight < medium < obvious
    ("filters.watermark.slight_min", 0.9, "filters.watermark.medium_min (0.4) must be greater than"),
    ("filters.watermark.slight_min", 0.4, "filters.watermark.medium_min (0.4) must be greater than"),
    ("filters.watermark.medium_min", 0.1, "filters.watermark.medium_min (0.1) must be greater than"),
    ("filters.watermark.medium_min", 0.8, "filters.watermark.obvious_min (0.8) must be greater than"),
    ("filters.watermark.obvious_min", 0.3, "filters.watermark.obvious_min (0.3) must be greater than"),
    ("filters.text_heavy.threshold", float("inf"), "filters.text_heavy.threshold must be a number in (0, 1]"),
    ("filters.text_heavy.threshold", 0, "filters.text_heavy.threshold must be a number in (0, 1]"),
    ("filters.text_heavy.threshold", 1.5, "filters.text_heavy.threshold must be a number in (0, 1]"),
    ("filters.text_heavy.threshold", -3, "filters.text_heavy.threshold must be a number in (0, 1]"),
    ("filters.ai_detected.threshold", "x", "filters.ai_detected.threshold must be a finite number"),
    ("filters.nsfw.level_map", {}, "filters.nsfw.level_map must be a non-empty mapping"),
    ("filters.nsfw.level_map", {"high": "explicit"}, "filters.nsfw.level_map.high must be one of"),
    ("filters.nsfw.level_map", "none", "filters.nsfw.level_map must be a non-empty mapping"),
    ("filters.nsfw.uncertain", "reject", "filters.nsfw.uncertain must be one of flag, review"),
    ("filters.nsfw.uncertain", "maybe", "filters.nsfw.uncertain must be one of"),
    (
        "filters.nsfw.reject_requires_two_models",
        "yes",
        "filters.nsfw.reject_requires_two_models must be true or false",
    ),
    ("filters.nsfw.actions.nsfw_explicit", "delete", "filters.nsfw.actions.nsfw_explicit must be one of"),
    ("filters.min_side.actions.low_quality", "delete", "filters.min_side.actions.low_quality must be one of"),
    ("filters.blur.actions.blur", None, "filters.blur.actions.blur must be one of"),
    ("filters.blur.enabled", "yes", "filters.blur.enabled must be true or false"),
    (
        "filters.nsfw.actions",
        {"nsfw_explicit": "review", "nsfw_suggestive": "flag", "x": "flag"},
        "filters.nsfw.actions.x is not a flag",
    ),
    (
        "dedup.possible_dup_band",
        {"phash_hamming_max": -1, "sscd_cosine_min": 0.5},
        "dedup.possible_dup_band.phash_hamming_max must be an integer >= 0",
    ),
    (
        "dedup.possible_dup_band",
        {"phash_hamming_max": 3, "sscd_cosine_min": 1.5},
        "dedup.possible_dup_band.sscd_cosine_min must be a number in (-1, 1]",
    ),
    (
        "dedup.possible_dup_band",
        {"phash_hamming_max": 3, "sscd_cosine_min": -1},
        "dedup.possible_dup_band.sscd_cosine_min must be a number in (-1, 1]",  # every possible edge
    ),
    (
        "dedup.possible_dup_band",
        {"phash_hamming_max": 3},
        "dedup.possible_dup_band.sscd_cosine_min is missing",
    ),
    (
        "dedup.possible_dup_band",
        {"phash_hamming_max": 3, "sscd_cosine_min": 0.5, "x": 1},
        "dedup.possible_dup_band.x is not a key",
    ),
    ("dedup.possible_dup_band", [0.8, 0.9], "dedup.possible_dup_band must be a mapping"),
    (  # T-FUP-B: a distance never exceeds the hash width, so a band as wide as it makes every edge `possible`
        "dedup.possible_dup_band",
        {"phash_hamming_max": 144, "sscd_cosine_min": 0.5},
        "dedup.possible_dup_band.phash_hamming_max 144 must be below features.phash_bits (144)",
    ),
    ("features.phash_bits", 0, "features.phash_bits must be an integer >= 1"),
    ("features.phash_bits", "many", "features.phash_bits must be an integer >= 1"),
    ("dedup.possible_dup_action", "reject", "dedup.possible_dup_action must be one of flag, review"),
    ("dedup.representative_order", [], "dedup.representative_order must be a non-empty list"),
    (
        "dedup.representative_order",
        ["resolution", "resolution"],
        "dedup.representative_order must be a non-empty list",
    ),
    ("dedup.representative_order", ["alphabet"], "dedup.representative_order must be a non-empty list"),
    ("runtime.cpu_workers", 0, "runtime.cpu_workers must be 'auto' or an integer >= 1"),
    ("input.sources[0].mode", "mixed", "input.sources[0].mode must be one of folder, free_style"),
]


@pytest.mark.parametrize(
    ("key", "value", "message"), REFUSALS, ids=[f"{r[0]}={r[1]!r}"[:70] for r in REFUSALS]
)
def test_s5_an_out_of_range_value_is_refused_with_its_key(
    root: Path, key: str, value: Any, message: str
) -> None:
    with pytest.raises(
        FlagsConfigError,
        match=message.replace("[", r"\[").replace("]", r"\]").replace("(", r"\(").replace(")", r"\)"),
    ):
        s5_settings(root, **{key: value})


ABSENT = [
    "filters.min_side.flag_below",
    "filters.min_side.actions",
    "filters.min_side.actions.low_quality",
    "filters.aspect.actions.low_quality",
    "filters.file_bytes.actions.low_quality",
    "filters.blur.threshold",
    "filters.blur.signals",
    "filters.blur.enabled",
    "filters.compression.threshold",
    "filters.watermark.slight_min",
    "filters.watermark.medium_min",
    "filters.watermark.obvious_min",
    "filters.watermark.actions.watermark_slight",
    "filters.nsfw.level_map",
    "filters.nsfw.uncertain",
    "filters.nsfw.reject_requires_two_models",
    "filters.ai_metadata.actions",
    "filters.text_heavy.threshold",
    "filters.ai_detected.threshold",
    "filters.aesthetic",
    "dedup.possible_dup_band",
    "dedup.possible_dup_action",
    "dedup.representative_order",
    "runtime.cpu_workers",
    "filters",
    "dedup",
    "features.phash_bits",
    "features",
]


@pytest.mark.parametrize("key", ABSENT)
def test_s5_an_absent_key_is_refused_never_defaulted(root: Path, key: str) -> None:
    with pytest.raises(FlagsConfigError, match="is missing"):
        FlagsSettings.from_values(s5_without(s5_values(root), key))


def test_s5_the_watermark_order_is_checked_across_the_cut_points_that_are_fitted(root: Path) -> None:
    # a cut point still unfitted is skipped, so the other two are compared with each other
    s = s5_settings(root, **{"filters.watermark.medium_min": FIT})
    assert s.filters["watermark"].unfitted() == ["filters.watermark.medium_min"]
    with pytest.raises(FlagsConfigError, match=r"obvious_min \(0.1\) must be greater than"):
        s5_settings(root, **{"filters.watermark.medium_min": FIT, "filters.watermark.obvious_min": 0.1})
    s = s5_settings(root, **{"filters.watermark.slight_min": FIT, "filters.watermark.obvious_min": 0.9})
    assert s.filters["watermark"].thresholds["slight_min"] is None


def test_s5_a_filter_the_stage_does_not_know_is_refused(root: Path) -> None:
    values = s5_values(root)
    values["filters"]["sharpness"] = {"enabled": True}
    with pytest.raises(FlagsConfigError, match="filters.sharpness is not a filter"):
        FlagsSettings.from_values(values)


@pytest.mark.parametrize(
    "key",
    [
        "filters.blur.enabled",
        "filters.nsfw.uncertain",
        "dedup.possible_dup_action",
        "dedup.representative_order",
    ],
)
def test_s5_a_sentinel_on_a_key_that_is_never_fitted_is_refused(root: Path, key: str) -> None:
    with pytest.raises(FlagsConfigError, match="sentinel"):
        s5_settings(root, **{key: FIT})


@pytest.mark.parametrize(
    "key", ["filters.min_side.flag_below", "filters.nsfw.level_map", "dedup.possible_dup_band"]
)
def test_s5_a_fitted_key_refuses_a_sentinel_that_no_experiment_produces(root: Path, key: str) -> None:
    with pytest.raises(FlagsConfigError, match="deploy_required"):
        s5_settings(root, **{key: Sentinel("deploy_required")})
