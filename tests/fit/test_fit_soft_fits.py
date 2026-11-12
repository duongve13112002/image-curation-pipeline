"""The four silver-label fits on synthetic worlds with a known optimum (test-only data, no stage, no model).

Each world is built so the answer is known before the fit runs; a mutation of the rule (the precision inequality, the class
minimum, the split used to confirm, the order check) changes the answer or the status.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pytest
from soft_helpers import data, image, soft_settings, soft_values, values_minus, values_set

from curation.fit.errors import FitConfigError
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED
from curation.fit.soft import (
    WATERMARK_ORDER,
    fit_blur,
    fit_compression,
    fit_nsfw_level_map,
    fit_nsfw_nudenet,
    fit_watermark,
    share_for,
)
from curation.fit.soft_settings import PRECISION_FLAGS, SoftSettings
from curation.flags.filters import lowest_fraction

INFO: dict[str, Any] = {}
KEY = "filters.blur.threshold"


# ---- settings -----------------------------------------------------------------------------------------------------
def test_settings_read_every_value_from_the_mapping() -> None:
    s = soft_settings()
    assert (
        s.precision_min["watermark_medium"] == 0.9
        and s.recall_target == 0.9
        and s.confirm == "point_estimate"
    )
    assert s.positive_levels == {"blur": ("severe",), "compression": ("severe",)}
    assert s.actions["nsfw_explicit"] == "reject" and s.rejects("nsfw_explicit") and not s.rejects("blur")
    assert s.teacher_levels["high"] == "nsfw_explicit" and s.blur_signals == ("lap_fixed", "iqa")


def test_a_non_default_value_reaches_the_settings_and_the_stage_hash_view() -> None:
    base = soft_settings()
    for dotted, value in (
        ("fit.precision_min.blur", 0.95),
        ("fit.positive_levels.blur", ["mild", "severe"]),
        ("fit.nsfw.teacher_levels.medium", "nsfw_explicit"),
        ("decision.recall_target", 0.8),
        ("fit.confirm", "ci_lower"),
        ("filters.blur.signals", ["iqa"]),
        ("filters.nsfw.enabled", False),
        ("filters.nsfw.actions", {"nsfw_suggestive": "reject", "nsfw_explicit": "reject"}),
        ("ground_truth.min_items_per_class", 9),
    ):
        changed = soft_settings(**{dotted: value})
        assert changed.view() != base.view(), dotted


@pytest.mark.parametrize(
    "dotted",
    [f"fit.precision_min.{f}" for f in PRECISION_FLAGS]
    + [
        "fit.positive_levels.blur",
        "fit.positive_levels.compression",
        "fit.nsfw.teacher_levels.high",
        "ground_truth.silver",
        "filters.blur.signals",
        "filters.watermark.actions.watermark_obvious",
    ],
)
def test_a_missing_value_is_refused_naming_its_key(dotted: str) -> None:
    with pytest.raises(FitConfigError, match=dotted.split(".")[-1]):
        SoftSettings.from_values(values_minus(soft_values(), dotted))


@pytest.mark.parametrize(
    ("dotted", "bad"),
    [
        ("fit.precision_min.blur", 0),
        ("fit.precision_min.blur", 1.5),
        ("fit.precision_min.nsfw_explicit", "design_required"),
        ("fit.positive_levels.blur", []),
        ("fit.positive_levels.blur", ["none"]),
        ("fit.positive_levels.compression", ["mild", "mild"]),
        ("fit.nsfw.teacher_levels.low", "review"),
        ("filters.blur.signals", ["lap_fixed", "lap_fixed"]),
        ("filters.blur.signals", ["tenengrad"]),
        ("ground_truth.silver.families", {"m": ""}),
        ("ground_truth.silver.families", ["m"]),
    ],
)
def test_a_bad_value_is_refused(dotted: str, bad: Any) -> None:
    with pytest.raises(FitConfigError):
        SoftSettings.from_values(values_set(soft_values(), dotted, bad))


# ---- blur / compression (share fits) -------------------------------------------------------------------------------
def share_world(
    *,
    severe: int = 10,
    other: int = 30,
    mild: int = 0,
    signals: tuple[str, ...] = ("lap_fixed", "iqa"),
    field: str = "blur",
) -> Any:
    """Per split the `severe` lowest-scored images, then `mild`, then `other`; scores rise with the rank."""
    imgs = []
    for split in ("dev", "test"):
        levels = ["severe"] * severe + ["mild"] * mild + ["none"] * other
        for rank, level in enumerate(levels):
            score = 0.01 * (rank + 1)
            imgs.append(image(split, f"{rank}", scores={s: score for s in signals}, **{field: level}))
    return data(imgs)


def test_blur_takes_the_loosest_share_that_still_reaches_the_target() -> None:
    s = soft_settings(**{"fit.precision_min.blur": 1.0})
    result = fit_blur(s, share_world(), INFO)
    assert result.status == FITTED
    assert result.values == {KEY: share_for(10, 40)}
    # S5 flags exactly the ten severe images at the value written
    scores = np.array([0.01 * (r + 1) for r in range(40)])
    assert lowest_fraction(scores, result.values[KEY]).sum() == 10
    assert {m.split for m in result.metrics} == {"dev", "test"}


def test_blur_with_a_lower_target_admits_one_false_flag_per_ten() -> None:
    result = fit_blur(soft_settings(**{"fit.precision_min.blur": 0.9}), share_world(), INFO)
    assert result.values == {KEY: share_for(11, 40)}  # 10 of 11 labelled flagged images are severe


def test_blur_counts_an_unlabelled_image_as_flagged_never_as_negative() -> None:
    imgs = list(share_world(other=28).images)
    for split in ("dev", "test"):
        for extra, score in (("u1", 0.101), ("u2", 0.102)):  # between the severe images and the rest
            imgs.append(image(split, extra, scores={"lap_fixed": score, "iqa": score}))
    result = fit_blur(soft_settings(**{"fit.precision_min.blur": 1.0}), data(imgs), INFO)
    assert result.status == FITTED
    assert result.values[KEY] == share_for(12, 40)  # ranks 11 and 12 are the unlabelled images
    assert result.counts["labelled"] == {"dev": 38, "test": 38}


def test_blur_needs_the_defect_to_be_in_positive_levels() -> None:
    world = share_world(severe=0, mild=10, other=30)
    assert fit_blur(soft_settings(), world, INFO).status == NOT_RUN  # only `severe` counts: no positive class
    mild = soft_settings(**{"fit.positive_levels.blur": ["mild"], "fit.precision_min.blur": 1.0})
    assert fit_blur(mild, world, INFO).values == {KEY: share_for(10, 40)}


def test_blur_below_the_class_minimum_keeps_the_sentinel_and_says_why() -> None:
    result = fit_blur(soft_settings(), share_world(severe=4), INFO)
    assert result.status == NOT_RUN and not result.values
    assert "ground_truth.min_items_per_class 5" in result.reason and "4 positive" in result.reason


def test_blur_with_exactly_the_class_minimum_is_fitted() -> None:
    result = fit_blur(
        soft_settings(**{"fit.precision_min.blur": 1.0}), share_world(severe=5), INFO
    )  # minimum is 5
    assert result.status == FITTED and result.values == {KEY: share_for(5, 35)}


def test_a_reject_action_may_flag_exactly_the_recall_budget() -> None:
    s = soft_settings(**{"fit.precision_min.blur": 1.0, "filters.blur.actions": {"blur": "reject"}})
    assert (
        fit_blur(s, share_world(severe=10, other=90), INFO).status == FITTED
    )  # 10 of 100 = 1 - 0.9, not above it


def test_blur_not_confirmed_on_test_writes_no_value() -> None:
    imgs = [i for i in share_world().images if i.split == "dev"]
    for rank in range(40):  # test: only 5 of the 10 lowest are severe, the rest are sharp
        level = "severe" if rank in (0, 2, 4, 6, 8) else "none"
        score = 0.01 * (rank + 1)
        imgs.append(image("test", f"t{rank}", scores={"lap_fixed": score, "iqa": score}, blur=level))
    result = fit_blur(soft_settings(**{"fit.precision_min.blur": 1.0}), data(imgs), INFO)
    assert (
        result.status == UNCONFIRMED and not result.values and "test split does not confirm" in result.reason
    )


def test_blur_refuses_a_reject_action_that_flags_more_than_the_recall_budget() -> None:
    s = soft_settings(**{"fit.precision_min.blur": 1.0, "filters.blur.actions": {"blur": "reject"}})
    result = fit_blur(s, share_world(), INFO)  # 10 of 40 flagged = 0.25 > 1 - 0.9
    assert result.status == NOT_RUN and "R-001" in result.reason and not result.values


def test_blur_disabled_and_blur_without_a_signal_are_not_run() -> None:
    off = soft_settings(**{"filters.blur.enabled": False})
    assert "enabled is false" in fit_blur(off, share_world(), INFO).reason
    only_lap = share_world(signals=("lap_fixed",))
    assert fit_blur(soft_settings(), only_lap, INFO).status == NOT_RUN  # `iqa` is configured and absent
    assert (
        fit_blur(
            soft_settings(**{"filters.blur.signals": ["lap_fixed"], "fit.precision_min.blur": 1.0}),
            only_lap,
            INFO,
        ).status
        == FITTED
    )


def test_compression_reads_bytes_per_pixel_and_its_own_target() -> None:
    world = share_world(signals=("bytes_per_pixel",), field="compression")
    s = soft_settings(**{"fit.precision_min.compression": 1.0})
    result = fit_compression(s, world, INFO)
    assert result.values == {"filters.compression.threshold": share_for(10, 40)}
    assert (
        fit_compression(
            soft_settings(**{"fit.precision_min.compression": 1.0, "filters.compression.enabled": False}),
            world,
            INFO,
        ).status
        == NOT_RUN
    )


# ---- watermark -----------------------------------------------------------------------------------------------------
def wm_world(
    extra_test: tuple[tuple[str, float], ...] = (),
    skip: str | None = None,
    low_none: Mapping[str, int] | None = None,
) -> Any:
    """Ten images per level and split; `low_none` adds that many more clean images per split, all scoring below 0.1
    (they change no precise cut, only how large a flagged band is next to the scored population)."""
    ranges = {"none": 0.05, "slight": 0.2, "medium": 0.4, "obvious": 0.7}
    imgs = []
    for split, n in (low_none or {}).items():
        for i in range(n):
            imgs.append(
                image(split, f"low{i}", scores={"watermark_p": round(0.0009 * i, 4)}, watermark="none")
            )
    for split in ("dev", "test"):
        for level, base in ranges.items():
            if level == skip:
                continue
            for i in range(10):
                imgs.append(
                    image(
                        split,
                        f"{level}{i}",
                        scores={"watermark_p": round(base + 0.01 * i, 2)},
                        watermark=level,
                    )
                )
    for n, (level, p) in enumerate(extra_test):
        imgs.append(image("test", f"x{n}", scores={"watermark_p": p}, watermark=level))
    return data(imgs)


def wm_settings(**over: Any) -> SoftSettings:
    targets = {
        f"fit.precision_min.{f}": 1.0 for f in ("watermark_slight", "watermark_medium", "watermark_obvious")
    }
    return soft_settings(**{**targets, **over})


def test_watermark_gives_each_level_its_loosest_precise_cut() -> None:
    result = fit_watermark(wm_settings(), wm_world(), INFO)
    assert result.status == FITTED
    assert result.values == {
        "filters.watermark.slight_min": 0.2,
        "filters.watermark.medium_min": 0.4,
        "filters.watermark.obvious_min": 0.7,
    }
    assert {m.name for m in result.metrics} == {
        f"watermark_{lv}_precision" for lv in ("slight", "medium", "obvious")
    }


def test_watermark_with_exactly_the_class_minimum_per_level_is_fitted() -> None:
    def surplus(content_id: str) -> bool:  # the sixth obvious image onward, in each split
        return "obvious" in content_id and int(content_id.rsplit("obvious", 1)[1]) >= 5

    thin = [i for i in wm_world().images if not surplus(i.content_id)]
    assert sum(1 for i in thin if i.split == "dev" and i.labels["watermark"] == "obvious") == 5
    result = fit_watermark(wm_settings(), data(thin), INFO)
    assert result.status == FITTED and result.values["filters.watermark.obvious_min"] == 0.7


def test_watermark_with_a_missing_level_is_not_run() -> None:
    result = fit_watermark(wm_settings(), wm_world(skip="obvious"), INFO)
    assert result.status == NOT_RUN and not result.values and "watermark_obvious" in result.reason
    assert "min_items_per_class" in result.reason


def test_watermark_levels_the_scores_cannot_separate_keep_the_sentinels() -> None:
    imgs = []
    for split in ("dev", "test"):
        for i in range(10):
            imgs.append(
                image(split, f"n{i}", scores={"watermark_p": round(0.05 + 0.01 * i, 2)}, watermark="none")
            )
            imgs.append(
                image(split, f"s{i}", scores={"watermark_p": round(0.2 + 0.01 * i, 2)}, watermark="slight")
            )
            imgs.append(
                image(split, f"m{i}", scores={"watermark_p": round(0.4 + 0.01 * i, 2)}, watermark="medium")
            )
            imgs.append(
                image(split, f"o{i}", scores={"watermark_p": round(0.4 + 0.01 * i, 2)}, watermark="obvious")
            )
    s = wm_settings(**{"fit.precision_min.watermark_obvious": 0.5})
    result = fit_watermark(s, data(imgs), INFO)
    # the obvious cut (0.4) takes every medium and obvious score; no medium image is left below it for the next band
    assert result.status == NOT_RUN and not result.values
    assert "watermark_medium" in result.reason and "min_items_per_class" in result.reason


def band_world() -> Any:
    """Per split: 20 obvious (0.80-0.99), 10 medium (0.50-0.59), 10 slight (0.30-0.39), 5 clean at 0.20-0.24 and 10 clean at
    0.05-0.14. The cumulative precision of a slight cut at 0.07 is 40/53 (0.755) while the band S5 emits for slight at
    that cut is 10/23."""
    layout = (
        ("obvious", 0.8, 20),
        ("medium", 0.5, 10),
        ("slight", 0.3, 10),
        ("none", 0.2, 5),
        ("none", 0.05, 10),
    )
    imgs = [
        image(split, f"{level}{base}-{i}", scores={"watermark_p": round(base + 0.01 * i, 2)}, watermark=level)
        for split in ("dev", "test")
        for level, base, n in layout
        for i in range(n)
    ]
    return data(imgs)


def emitted_precision(world: Any, split: str, cut: float, upper: float, level: str) -> tuple[int, int]:
    """(images of the level or above, images) among the split's scores in the band S5 emits: `cut <= score < upper`."""
    rank = {v: n for n, v in enumerate(WATERMARK_ORDER)}
    band = [i for i in world.images if i.split == split and cut <= i.values["watermark_p"] < upper]
    return sum(1 for i in band if rank[i.labels["watermark"]] >= rank[level]), len(band)


def test_watermark_precision_is_confirmed_on_the_band_s5_emits() -> None:
    world = band_world()
    s = wm_settings(**{"fit.precision_min.watermark_slight": 0.75})
    result = fit_watermark(s, world, INFO)
    assert result.status == FITTED
    slight = result.values["filters.watermark.slight_min"]
    medium = result.values["filters.watermark.medium_min"]
    obvious = result.values["filters.watermark.obvious_min"]
    # the cumulative sets would have taken a cut near 0.07; the band is clean only from 0.22 upward
    assert (slight, medium, obvious) == (0.22, 0.5, 0.8)
    for split in ("dev", "test"):
        for level, lo, hi in (
            ("slight", slight, medium),
            ("medium", medium, obvious),
            ("obvious", obvious, 2.0),
        ):
            k, n = emitted_precision(world, split, lo, hi, level)
            assert k / n >= s.precision_min[f"watermark_{level}"] - 1e-9, (split, level, k, n)
    by = {(m.name, m.split): (m.k, m.n) for m in result.metrics}
    assert by[("watermark_slight_precision", "dev")] == (10, 13)  # the band, not the cumulative set (40 / 53)
    assert by[("watermark_slight_precision", "test")] == (10, 13)


def test_watermark_slight_is_not_confirmed_when_the_test_band_is_dirty() -> None:
    # test only: ten clean images inside the slight band (0.22 to 0.5), so the band is 10 / 23 there
    imgs = [*band_world().images]
    imgs += [image("test", f"z{n}", scores={"watermark_p": 0.45}, watermark="none") for n in range(10)]
    s = wm_settings(**{"fit.precision_min.watermark_slight": 0.75})
    result = fit_watermark(s, data(imgs), INFO)
    assert result.status == UNCONFIRMED and "watermark_slight" in result.reason and not result.values


def watermark_rejects(**over: Any) -> SoftSettings:
    actions = {"watermark_slight": "flag", "watermark_medium": "flag", "watermark_obvious": "reject"}
    return wm_settings(**{"filters.watermark.actions": actions, **over})


def test_a_watermark_reject_is_judged_on_the_split_it_flags() -> None:
    # 10 obvious of 60 scored on each split: 0.167 above the 0.1 budget. A dev count over both splits is 10 / 120.
    result = fit_watermark(watermark_rejects(), wm_world(low_none={"dev": 20, "test": 20}), INFO)
    assert result.status == NOT_RUN and not result.values
    assert (
        "watermark_obvious" in result.reason
        and "R-001" in result.reason
        and "dev gold images" in result.reason
    )


def test_a_watermark_reject_is_refused_when_only_the_test_split_is_over_the_budget() -> None:
    # dev: 10 of 100 is exactly the budget and passes; test: 10 of 40 does not. Dev flags over both splits is 10 / 140.
    result = fit_watermark(watermark_rejects(), wm_world(low_none={"dev": 60}), INFO)
    assert result.status == NOT_RUN and not result.values
    assert "test gold images" in result.reason and "R-001" in result.reason
    ok = fit_watermark(watermark_rejects(), wm_world(low_none={"dev": 60, "test": 60}), INFO)
    assert ok.status == FITTED  # 10 of 100 on both splits


def test_a_watermark_reject_counts_the_band_not_the_cumulative_set() -> None:
    # `slight` rejected: its band is 10 of 40 on each split (0.25). The cumulative set (30) would only be larger, so a mutation
    # that counts `score >= cut` and one that counts the band give different shares: pin the band with a wide budget.
    wide = {
        "decision.recall_target": 0.7,
        "filters.watermark.actions": {
            "watermark_slight": "reject",
            "watermark_medium": "flag",
            "watermark_obvious": "flag",
        },
    }
    result = fit_watermark(wm_settings(**wide), wm_world(), INFO)
    assert (
        result.status == FITTED
    )  # 10 of 40 = 0.25 <= 0.3; counting `score >= 0.2` (30 of 40, 0.75) would refuse
    assert result.counts["emitted"]["watermark_slight"] == {"dev": 10, "test": 10}


def test_watermark_not_confirmed_on_test_writes_nothing() -> None:
    world = wm_world(
        extra_test=tuple(("none", 0.25) for _ in range(10))
    )  # false flags only the test split has
    result = fit_watermark(wm_settings(), world, INFO)
    assert result.status == UNCONFIRMED and not result.values and "watermark_slight" in result.reason


def test_watermark_without_scores_or_disabled_is_not_run() -> None:
    assert (
        "watermark_p"
        in fit_watermark(wm_settings(), data([image("dev", "a", watermark="none")]), INFO).reason
    )
    assert (
        "enabled is false"
        in fit_watermark(wm_settings(**{"filters.watermark.enabled": False}), wm_world(), INFO).reason
    )


# ---- NSFW ----------------------------------------------------------------------------------------------------------
LABELS = ("sfw", "suggestive", "explicit", "mixed")
FLAG_ONLY = {"filters.nsfw.actions": {"nsfw_suggestive": "flag", "nsfw_explicit": "flag"}}


def nsfw_world(plan: dict[str, list[tuple[str, int]]], extra_sfw: Mapping[str, int] | None = None) -> Any:
    """Every split holds `plan`; `extra_sfw` adds neutral `sfw` images to the named splits only."""
    imgs = []
    for split in ("dev", "test"):
        for label, parts in plan.items():
            for level, n in parts:
                for i in range(n):
                    imgs.append(image(split, f"{label}{level}{i}", nsfw_label=label, nsfw_level=level))
        for i in range((extra_sfw or {}).get(split, 0)):
            imgs.append(image(split, f"extra{i}", nsfw_label="sfw", nsfw_level="neutral"))
    return data(imgs, LABELS)


PLAN = {
    "sfw": [("neutral", 20)],
    "suggestive": [("medium", 10)],
    "explicit": [("high", 10)],
    "mixed": [("neutral", 5), ("high", 5)],
}


def test_the_level_map_follows_each_labels_teacher_classes() -> None:
    result = fit_nsfw_level_map(soft_settings(**FLAG_ONLY), nsfw_world(PLAN), INFO)
    assert result.status == FITTED
    assert result.values == {
        "filters.nsfw.level_map": {
            "sfw": "none",
            "suggestive": "nsfw_suggestive",
            "explicit": "nsfw_explicit",
            "mixed": "review",
        }
    }
    assert any("mixed" in n for n in result.notes)


def test_a_label_with_too_few_images_maps_to_review() -> None:
    plan = {**PLAN, "explicit": [("high", 3)]}
    out = fit_nsfw_level_map(soft_settings(**FLAG_ONLY), nsfw_world(plan), INFO).values[
        "filters.nsfw.level_map"
    ]
    assert out["explicit"] == "review" and out["suggestive"] == "nsfw_suggestive"


def test_the_teacher_mapping_is_a_profile_value() -> None:
    s = soft_settings(**FLAG_ONLY, **{"fit.nsfw.teacher_levels.medium": "nsfw_explicit"})
    out = fit_nsfw_level_map(s, nsfw_world(PLAN), INFO).values["filters.nsfw.level_map"]
    assert out["suggestive"] == "nsfw_explicit"


def test_a_label_not_confirmed_on_test_goes_to_review() -> None:
    imgs = [i for i in nsfw_world(PLAN).images if not (i.split == "test" and i.nsfw_label == "explicit")]
    for n in range(10):  # on test the `explicit` label holds neutral images only
        imgs.append(image("test", f"e{n}", nsfw_label="explicit", nsfw_level="neutral"))
    out = fit_nsfw_level_map(soft_settings(**FLAG_ONLY), data(imgs, LABELS), INFO)
    assert out.values["filters.nsfw.level_map"]["explicit"] == "review"
    assert any("test does not" in n for n in out.notes)


def test_every_label_in_review_keeps_the_sentinel() -> None:
    plan = {label: [("neutral", 2)] for label in LABELS}
    result = fit_nsfw_level_map(soft_settings(**FLAG_ONLY), nsfw_world(plan), INFO)
    assert result.status == NOT_RUN and not result.values and "review" in result.reason


def test_an_explicit_reject_is_refused_when_it_flags_more_than_the_recall_budget() -> None:
    result = fit_nsfw_level_map(
        soft_settings(), nsfw_world(PLAN), INFO
    )  # explicit action is reject; 10 of 50 flagged
    assert result.status == NOT_RUN and "R-001" in result.reason
    plan = {**PLAN, "sfw": [("neutral", 200)]}
    assert (
        fit_nsfw_level_map(soft_settings(), nsfw_world(plan), INFO).status == FITTED
    )  # 10 of 230 is within 0.1


def test_a_suggestive_reject_is_guarded_like_an_explicit_one() -> None:
    actions = {"filters.nsfw.actions": {"nsfw_suggestive": "reject", "nsfw_explicit": "flag"}}
    result = fit_nsfw_level_map(soft_settings(**actions), nsfw_world(PLAN), INFO)  # 10 of 50 per split
    assert result.status == NOT_RUN and "nsfw_suggestive" in result.reason and "R-001" in result.reason
    plan = {**PLAN, "sfw": [("neutral", 200)]}
    assert fit_nsfw_level_map(soft_settings(**actions), nsfw_world(plan), INFO).status == FITTED  # 10 of 230


def test_the_level_map_guard_judges_each_split_on_its_own_images() -> None:
    # dev holds 100 more clean images: 10 of 150 on dev is within the budget, 10 of 50 on test is not. The two splits
    # together flag 20 of 200, which is exactly the budget, so a pooled count would let it through.
    result = fit_nsfw_level_map(soft_settings(), nsfw_world(PLAN, extra_sfw={"dev": 100}), INFO)
    assert result.status == NOT_RUN and "test gold images" in result.reason and "R-001" in result.reason
    both = fit_nsfw_level_map(soft_settings(), nsfw_world(PLAN, extra_sfw={"dev": 100, "test": 100}), INFO)
    assert both.status == FITTED  # 10 of 150 on each split


def test_the_level_map_records_every_labels_shares_with_intervals() -> None:
    result = fit_nsfw_level_map(soft_settings(**FLAG_ONLY), nsfw_world(PLAN), INFO)
    by = {(m.name, m.split): m for m in result.metrics}
    for label in LABELS:  # every label, mapped or sent to review, has all three shares on both splits
        for target in ("nsfw_explicit", "nsfw_suggestive", "none"):
            for split in ("dev", "test"):
                assert (f"label_{label}_share_{target}", split) in by
    m = by[("label_explicit_share_nsfw_explicit", "dev")]
    assert (m.k, m.n) == (10, 10) and m.upper is not None and m.lower is not None
    assert 0.5 < m.lower < 1.0  # an interval, not a point: ten images do not prove a share of one
    mixed = by[("label_mixed_share_nsfw_explicit", "test")]  # the review label rests on these counts
    assert (mixed.k, mixed.n) == (5, 10) and mixed.lower is not None and mixed.lower < 0.5 < mixed.upper


def test_the_level_map_intervals_follow_the_profile_interval_settings() -> None:
    half = soft_settings(**FLAG_ONLY, **{"ground_truth.intervals.confidence": 0.5})
    narrow = {m.name: m for m in fit_nsfw_level_map(half, nsfw_world(PLAN), INFO).metrics if m.split == "dev"}
    default = {
        m.name: m
        for m in fit_nsfw_level_map(soft_settings(**FLAG_ONLY), nsfw_world(PLAN), INFO).metrics
        if m.split == "dev"
    }
    name = "label_explicit_share_nsfw_explicit"
    assert narrow[name].lower > default[name].lower


def test_a_level_map_that_is_not_run_still_carries_its_metrics() -> None:
    plan = {label: [("neutral", 2)] for label in LABELS}
    result = fit_nsfw_level_map(soft_settings(**FLAG_ONLY), nsfw_world(plan), INFO)
    assert result.status == NOT_RUN and {m.name for m in result.metrics} >= {"label_sfw_share_none"}


def test_the_level_map_without_nsfw_scores_or_disabled_is_not_run() -> None:
    assert "nsfw_level" in fit_nsfw_level_map(soft_settings(), data([image("dev", "a")]), INFO).reason
    off = soft_settings(**{"filters.nsfw.enabled": False})
    assert "enabled is false" in fit_nsfw_level_map(off, nsfw_world(PLAN), INFO).reason


def nudenet_world(
    sug_high: float = 0.7,
    sug_medium: float = 0.5,
    exp_high: float = 0.8,
    low_neutral: Mapping[str, int] | None = None,
) -> Any:
    """`low_neutral` adds that many neutral images per named split scoring below 0.01 on both signals."""
    imgs = []
    for split in ("dev", "test"):
        for i in range((low_neutral or {}).get(split, 0)):
            imgs.append(
                image(
                    split,
                    f"low{i}",
                    scores={"nudenet_suggestive": 0.0001 * i, "nudenet_explicit": 0.0001 * i},
                    nsfw_level="neutral",
                )
            )
        for i in range(20):
            imgs.append(
                image(
                    split,
                    f"n{i}",
                    scores={
                        "nudenet_suggestive": round(0.01 * (i + 1), 2),
                        "nudenet_explicit": round(0.01 * (i + 1), 2),
                    },
                    nsfw_level="neutral",
                )
            )
        for i in range(10):
            imgs.append(
                image(
                    split,
                    f"m{i}",
                    scores={
                        "nudenet_suggestive": round(sug_medium + 0.01 * i, 2),
                        "nudenet_explicit": round(0.01 * (i + 1), 2),
                    },
                    nsfw_level="medium",
                )
            )
            imgs.append(
                image(
                    split,
                    f"h{i}",
                    scores={
                        "nudenet_suggestive": round(sug_high + 0.01 * i, 2),
                        "nudenet_explicit": round(exp_high + 0.01 * i, 2),
                    },
                    nsfw_level="high",
                )
            )
    return data(imgs)


def nude_settings(**over: Any) -> SoftSettings:
    return soft_settings(
        **FLAG_ONLY,
        **{"fit.precision_min.nsfw_suggestive": 1.0, "fit.precision_min.nsfw_explicit": 1.0, **over},
    )


def test_the_nudenet_cuts_are_the_loosest_precise_scores_per_signal() -> None:
    result = fit_nsfw_nudenet(nude_settings(), nudenet_world(), INFO)
    assert result.status == FITTED
    assert result.values == {
        "filters.nsfw.nudenet_cuts.suggestive": 0.5,
        "filters.nsfw.nudenet_cuts.explicit": 0.8,
    }


def nude_rejects() -> SoftSettings:
    """Explicit rejects (the default action of the test profile), suggestive only flags; both targets at 1.0."""
    return soft_settings(**{"fit.precision_min.nsfw_suggestive": 1.0, "fit.precision_min.nsfw_explicit": 1.0})


def test_a_nudenet_reject_is_judged_on_the_split_it_flags() -> None:
    # explicit cut 0.8 flags 10 of 60 asked images on each split (0.167 > 0.1); dev flags over both splits is 10 / 120
    world = nudenet_world(low_neutral={"dev": 20, "test": 20})
    result = fit_nsfw_nudenet(nude_rejects(), world, INFO)
    assert "filters.nsfw.nudenet_cuts.explicit" not in result.values
    assert any("nsfw_explicit" in n and "R-001" in n and "dev gold images" in n for n in result.notes)
    assert "filters.nsfw.nudenet_cuts.suggestive" in result.values  # a flag-only signal is not guarded


def test_a_nudenet_reject_is_refused_when_only_the_test_split_is_over_the_budget() -> None:
    # dev: 10 of 100 is exactly the budget; test: 10 of 40 is not (a dev-only numerator over both splits is 10 / 140)
    result = fit_nsfw_nudenet(nude_rejects(), nudenet_world(low_neutral={"dev": 60}), INFO)
    assert "filters.nsfw.nudenet_cuts.explicit" not in result.values
    assert any("test gold images" in n for n in result.notes)
    ok = fit_nsfw_nudenet(nude_rejects(), nudenet_world(low_neutral={"dev": 60, "test": 60}), INFO)
    assert ok.values["filters.nsfw.nudenet_cuts.explicit"] == 0.8


def test_a_suggestive_cut_above_the_explicit_cut_adopts_neither() -> None:
    world = nudenet_world(sug_high=0.9, sug_medium=0.9, exp_high=0.6)
    result = fit_nsfw_nudenet(nude_settings(), world, INFO)
    assert result.status == NOT_RUN and not result.values and "refuses that order" in result.reason


def test_a_signal_nobody_scored_is_not_a_negative_and_the_other_cut_survives() -> None:
    imgs = [
        image(
            i.split,
            i.content_id,
            scores={k: v for k, v in i.values.items() if k != "nudenet_explicit"},
            nsfw_level=i.labels["nsfw_level"],
        )
        for i in nudenet_world().images
    ]
    result = fit_nsfw_nudenet(nude_settings(), data(imgs), INFO)
    assert result.status == FITTED and list(result.values) == ["filters.nsfw.nudenet_cuts.suggestive"]
    assert any("nudenet_explicit" in n for n in result.notes)


def test_nudenet_with_a_small_class_or_disabled_is_not_run() -> None:
    no_high = data([i for i in nudenet_world().images if i.labels["nsfw_level"] != "high"])
    partial = fit_nsfw_nudenet(
        nude_settings(), no_high, INFO
    )  # explicit has no positive class, suggestive still fits
    assert partial.status == FITTED and list(partial.values) == ["filters.nsfw.nudenet_cuts.suggestive"]
    assert any("nsfw_explicit" in n and "min_items_per_class" in n for n in partial.notes)
    neutral = data([i for i in nudenet_world().images if i.labels["nsfw_level"] == "neutral"])
    none_left = fit_nsfw_nudenet(nude_settings(), neutral, INFO)
    assert none_left.status == NOT_RUN and not none_left.values
    off = nude_settings(**{"filters.nsfw.enabled": False})
    assert "enabled is false" in fit_nsfw_nudenet(off, nudenet_world(), INFO).reason
