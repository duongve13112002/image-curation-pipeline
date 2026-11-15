"""T-NSFWFIT: the NSFW fits on a benchmark label set (`fit.label_sources.decisive.nsfw`, decision 228).

Labelled doubles only: no stage table is read and no model runs. Hand-computed: with `P` positives and `N` negatives
the positives carry `pi / P` each and the negatives `(1 - pi) / N`.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
from soft_helpers import data, soft_settings
from test_fit_label_sources import defect_inputs, label_values
from test_fit_soft_run import fit_settings

from curation.fit.errors import FitConfigError
from curation.fit.label_sources import LabelSources
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED
from curation.fit.run import run_experiments
from curation.fit.soft import SoftData, SoftImage
from curation.fit.soft_nsfw_sources import CUT_KEY, fit_nsfw_benchmark
from fit_helpers import fit_open_store

POS, NONE = "nsfw_suggestive", "none"
MODEL_LABELS = ("neutral", "low", "medium", "high")


def nsfw_values(**over: Any) -> dict[str, Any]:
    values = label_values()
    ls = values["fit"]["label_sources"]
    ls["decisive"]["nsfw"] = "benchmark"
    ls["assumed_prevalence"]["nsfw"] = 0.1
    for key, value in copy.deepcopy(over).items():
        ls[key].update(value) if isinstance(value, dict) else ls.__setitem__(key, value)
    return values


def labels(**over: Any) -> LabelSources:
    ls = LabelSources.from_values(nsfw_values(**over))
    assert ls is not None
    return ls


def ss(**over: Any) -> Any:
    return soft_settings(
        **{"ground_truth.min_items_per_class": 3, "fit.precision_min.nsfw_suggestive": 0.9, **over}
    )


def images(split: str, pos_scores: list[float], neg_scores: list[float]) -> list[SoftImage]:
    out = []
    for n, s in enumerate(pos_scores):
        out.append(SoftImage(split, f"{split}-p{n}", {"nudenet_suggestive": s}, "high", {"nsfw": POS}))
    for n, s in enumerate(neg_scores):
        out.append(SoftImage(split, f"{split}-n{n}", {"nudenet_suggestive": s}, "neutral", {"nsfw": NONE}))
    return out


def world(*, test_neg: list[float] | None = None, dev_neg: list[float] | None = None) -> SoftData:
    pos = [0.9, 0.8, 0.7, 0.6, 0.55, 0.5]
    low = [0.1 + 0.01 * k for k in range(12)]
    return data(
        [*images("dev", pos, dev_neg or low), *images("test", pos, test_neg or low)], nsfw_labels=MODEL_LABELS
    )


def by_name(results: list[Any]) -> dict[str, Any]:
    return {r.name: r for r in results}


# ---- settings -------------------------------------------------------------------------------------------------------
def test_the_nsfw_entries_are_optional_travel_in_pairs_and_leave_the_old_hash_alone() -> None:
    plain = LabelSources.from_values(label_values())
    assert plain is not None and "nsfw" not in plain.decisive and "nsfw" not in plain.prevalence
    assert plain.view()["decisive"] == {
        "blur": "synthetic",
        "compression": "synthetic",
        "watermark": "synthetic",
    }
    assert set(plain.view()["assumed_prevalence"]) == {"blur", "compression", "watermark"}
    got = labels()
    assert got.decisive["nsfw"] == "benchmark" and got.prevalence["nsfw"] == 0.1
    assert got.view() != plain.view(), "the NSFW entry is part of the stage hash"
    sentinel = labels(assumed_prevalence={"nsfw": "fit_from_pilot"})
    assert sentinel.prevalence["nsfw"] is None
    assert labels(decisive={"nsfw": "silver"}, sources=["synthetic", "silver"]).decisive["nsfw"] == "silver"


@pytest.mark.parametrize(
    ("drop", "fragment"),
    [("decisive", "needs its pair"), ("assumed_prevalence", "needs its pair")],
)
def test_one_nsfw_entry_without_its_pair_is_refused(drop: str, fragment: str) -> None:
    values = nsfw_values()
    del values["fit"]["label_sources"][drop]["nsfw"]
    with pytest.raises(FitConfigError, match=fragment):
        LabelSources.from_values(values)


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"decisive": {"nsfw": "synthetic"}}, "no synthetic NSFW label"),
        ({"decisive": {"nsfw": "gold"}}, "decisive.nsfw"),
        ({"assumed_prevalence": {"nsfw": 0.0}}, "assumed_prevalence.nsfw"),
        ({"assumed_prevalence": {"nsfw": 1.0}}, "assumed_prevalence.nsfw"),
        ({"assumed_prevalence": {"nsfw": "often"}}, "assumed_prevalence.nsfw"),
        ({"sources": ["synthetic"]}, "decisive.nsfw"),  # the decisive source must be a listed one
    ],
)
def test_a_bad_nsfw_entry_is_refused(override: dict[str, Any], fragment: str) -> None:
    with pytest.raises(FitConfigError, match=fragment):
        LabelSources.from_values(nsfw_values(**override))


# ---- the cut ----------------------------------------------------------------------------------------------------------
def test_the_suggestive_cut_is_the_loosest_one_that_reaches_the_reweighted_precision_and_test_confirms() -> (
    None
):
    got = by_name(fit_nsfw_benchmark(ss(), labels(), world(), {}))
    cut = got["soft.nsfw_nudenet"]
    assert cut.status == FITTED and cut.values == {CUT_KEY: pytest.approx(0.5)}
    assert cut.counts["dev"]["raw_precision"] == 1.0 and cut.counts["dev"][
        "weighted_precision"
    ] == pytest.approx(1.0)
    assert cut.counts["class_sizes"] == {"dev": [6, 12], "test": [6, 12]}
    assert cut.counts["assumed_prevalence"] == 0.1 and cut.counts["positive_class"] == POS
    assert any("not fitted, a binary benchmark label" in n for n in cut.notes), (
        "the explicit side is reported"
    )
    assert [m.split for m in cut.metrics] == ["dev", "test"]
    assert "explicit" not in " ".join(cut.values), "only the suggestive key is ever written"


def test_a_lower_precision_target_never_moves_the_cut_above_a_better_one() -> None:
    mixed = world(
        dev_neg=[0.52, *[0.1 + 0.01 * k for k in range(11)]]
    )  # one negative inside the positives' range
    strict = by_name(fit_nsfw_benchmark(ss(), labels(), mixed, {}))["soft.nsfw_nudenet"]
    loose = by_name(
        fit_nsfw_benchmark(ss(**{"fit.precision_min.nsfw_suggestive": 0.5}), labels(), mixed, {})
    )["soft.nsfw_nudenet"]
    assert strict.status == FITTED and loose.status == FITTED
    assert strict.values[CUT_KEY] > loose.values[CUT_KEY], "a stricter target needs a higher cut"


def test_a_test_split_that_does_not_confirm_gives_no_value() -> None:
    got = by_name(fit_nsfw_benchmark(ss(), labels(), world(test_neg=[0.6] * 12), {}))["soft.nsfw_nudenet"]
    assert got.status == UNCONFIRMED and not got.values and "does not confirm" in got.reason


def test_the_prevalence_decides_the_cut_and_a_sentinel_writes_nothing() -> None:
    sentinel = by_name(
        fit_nsfw_benchmark(ss(), labels(assumed_prevalence={"nsfw": "fit_from_pilot"}), world(), {})
    )
    assert (
        sentinel["soft.nsfw_nudenet"].status == NOT_RUN and "sentinel" in sentinel["soft.nsfw_nudenet"].reason
    )
    assert not sentinel["soft.nsfw_nudenet"].values and not sentinel["soft.nsfw_level_map"].values
    low = by_name(fit_nsfw_benchmark(ss(), labels(assumed_prevalence={"nsfw": 0.01}), world(), {}))
    assert low["soft.nsfw_nudenet"].counts["assumed_prevalence"] == 0.01
    one_in_twelve = world(dev_neg=[0.52, *[0.1 + 0.01 * k for k in range(11)]])
    at_01 = by_name(fit_nsfw_benchmark(ss(), labels(assumed_prevalence={"nsfw": 0.1}), one_in_twelve, {}))
    at_90 = by_name(fit_nsfw_benchmark(ss(), labels(assumed_prevalence={"nsfw": 0.9}), one_in_twelve, {}))
    assert at_01["soft.nsfw_nudenet"].values[CUT_KEY] > at_90["soft.nsfw_nudenet"].values[CUT_KEY], (
        "a rarer crawl positive needs a higher cut for the same precision"
    )


def test_a_reject_action_is_refused_when_none_images_would_be_lost() -> None:
    """R-001: with prevalence 0.9 a cut that flags 2 of 12 `none` images still reaches the precision, but the guard refuses."""
    dev_neg = [0.52, 0.51, *[0.1 + 0.01 * k for k in range(10)]]
    strict = ss(**{"filters.nsfw.actions": {"nsfw_suggestive": "reject", "nsfw_explicit": "reject"}})
    got = by_name(
        fit_nsfw_benchmark(strict, labels(assumed_prevalence={"nsfw": 0.9}), world(dev_neg=dev_neg), {})
    )
    assert got["soft.nsfw_nudenet"].status == NOT_RUN and "(R-001)" in got["soft.nsfw_nudenet"].reason
    flag_only = by_name(
        fit_nsfw_benchmark(ss(), labels(assumed_prevalence={"nsfw": 0.9}), world(dev_neg=dev_neg), {})
    )
    assert flag_only["soft.nsfw_nudenet"].status == FITTED


def test_small_classes_a_disabled_filter_and_missing_labels_are_not_run_with_their_reason() -> None:
    few = data(
        [*images("dev", [0.9, 0.8], [0.1] * 12), *images("test", [0.9] * 6, [0.1] * 12)],
        nsfw_labels=MODEL_LABELS,
    )
    small = by_name(fit_nsfw_benchmark(ss(), labels(), few, {}))["soft.nsfw_nudenet"]
    assert (
        small.status == NOT_RUN
        and "min_items_per_class" in small.reason
        and small.counts["class_sizes"]["dev"] == [2, 12]
    )
    off = fit_nsfw_benchmark(ss(**{"filters.nsfw.enabled": False}), labels(), world(), {})
    assert {r.status for r in off} == {NOT_RUN} and all("enabled is false" in r.reason for r in off)
    for absent in (None, data([SoftImage("dev", "x", {}, None, {"blur": "none"})], nsfw_labels=None)):
        none = fit_nsfw_benchmark(ss(), labels(), absent, {})
        assert {r.status for r in none} == {NOT_RUN} and all("no NSFW labels" in r.reason for r in none)


def test_an_image_without_the_nudenet_score_is_not_a_negative() -> None:
    extra = [SoftImage("dev", f"dev-q{n}", {}, "neutral", {"nsfw": NONE}) for n in range(5)]
    base = world()
    got = by_name(
        fit_nsfw_benchmark(ss(), labels(), data([*base.images, *extra], nsfw_labels=MODEL_LABELS), {})
    )
    assert got["soft.nsfw_nudenet"].counts["class_sizes"]["dev"] == [6, 12]


# ---- the level map is evidence only -------------------------------------------------------------------------------------
def test_the_level_map_reports_shares_per_label_and_never_writes_a_value() -> None:
    got = by_name(fit_nsfw_benchmark(ss(), labels(), world(), {}))["soft.nsfw_level_map"]
    assert got.status == NOT_RUN and not got.values and "evidence only" in got.reason
    high, neutral = got.counts["labels"]["high"], got.counts["labels"]["neutral"]
    assert high["dev"] == {"n": 6, "positive": 6, "none": 0, "weighted_positive_share": pytest.approx(1.0)}
    assert neutral["test"]["positive"] == 0 and neutral["test"]["weighted_positive_share"] == pytest.approx(
        0.0
    )
    assert {m.name for m in got.metrics} >= {"label_high_share_at_least_suggestive"}
    assert got.counts["class_sizes"]["dev"] == [6, 12]


def test_the_level_map_without_the_nsfw_scores_says_so() -> None:
    no_scores = data(world().images, nsfw_labels=None)
    got = by_name(fit_nsfw_benchmark(ss(), labels(), no_scores, {}))["soft.nsfw_level_map"]
    assert got.status == NOT_RUN and "nsfw_level" in got.reason


# ---- the run -----------------------------------------------------------------------------------------------------------
def test_the_run_reads_the_benchmark_for_nsfw_when_it_is_decisive_and_resumes(project: Path) -> None:
    store = fit_open_store(project)
    try:
        sources = {"benchmark": world()}
        first, resumed = run_experiments(
            store, fit_settings(), defect_inputs(sources), ss(), label_settings=labels()
        )
        got = {r.name: r for r in first if r.name.startswith("soft.nsfw")}
        assert (
            set(got) == {"soft.nsfw_level_map", "soft.nsfw_nudenet"}
            and got["soft.nsfw_nudenet"].status == FITTED
        )
        assert resumed == []
        _, again = run_experiments(
            store, fit_settings(), defect_inputs(sources), ss(), label_settings=labels()
        )
        assert "soft.nsfw" in again
        _, moved = run_experiments(
            store,
            fit_settings(),
            defect_inputs(sources),
            ss(),
            label_settings=labels(assumed_prevalence={"nsfw": 0.2}),
        )
        assert "soft.nsfw" not in moved, "the assumed prevalence is in the stage hash"
        _, other = run_experiments(
            store,
            fit_settings(),
            defect_inputs(sources),
            ss(**{"fit.precision_min.nsfw_suggestive": 0.8}),
            label_settings=labels(),
        )
        assert "soft.nsfw" not in other, "the precision target is in the stage hash"
    finally:
        store.close("run-1")


def test_a_run_without_the_nsfw_entry_makes_no_nsfw_experiment_without_silver(project: Path) -> None:
    store = fit_open_store(project)
    try:
        plain = LabelSources.from_values(
            label_values(
                sources=["benchmark"],
                decisive={"blur": "benchmark", "compression": "benchmark", "watermark": "benchmark"},
            )
        )
        results, _ = run_experiments(
            store, fit_settings(), defect_inputs({"benchmark": world()}), ss(), label_settings=plain
        )
        assert not [r for r in results if r.name.startswith("soft.nsfw")]
    finally:
        store.close("run-1")
