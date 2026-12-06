"""T-NSFWFIT: the NSFW fits on a benchmark label set (`fit.label_sources.decisive.nsfw`, decision 228).

Labelled doubles only: no stage table is read and no model runs. The cut itself (T-NSFWSIG, decision 409: the soft
suggestive cut reads `nsfw_level` only) is tested in `test_fit_nsfw_safe_probability.py`; this file holds the label-source
settings, the level-map evidence, the disabled and missing-label results and the run.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
from soft_helpers import data, soft_settings
from test_fit_label_sources import defect_inputs, label_values
from test_fit_soft_run import fit_settings

from curation.fit import run as fit_run
from curation.fit.errors import FitConfigError
from curation.fit.label_sources import LabelSources
from curation.fit.result import FITTED, NOT_RUN, FitResult
from curation.fit.run import run_experiments
from curation.fit.soft import SoftData, SoftImage
from curation.fit.soft_nsfw_sources import fit_nsfw_benchmark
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


def images(split: str, n_pos: int, n_neg: int) -> list[SoftImage]:
    """Labelled images with no score row: the level map reads only the model label, the cut reads probabilities."""
    out = [SoftImage(split, f"{split}-p{n}", {}, "high", {"nsfw": POS}) for n in range(n_pos)]
    out += [SoftImage(split, f"{split}-n{n}", {}, "neutral", {"nsfw": NONE}) for n in range(n_neg)]
    return out


def world() -> SoftData:
    return data([*images("dev", 6, 12), *images("test", 6, 12)], nsfw_labels=MODEL_LABELS)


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


# ---- the two benchmark experiments ----------------------------------------------------------------------------------------
def test_a_disabled_filter_and_missing_labels_are_not_run_with_their_reason() -> None:
    off = fit_nsfw_benchmark(ss(**{"filters.nsfw.enabled": False}), labels(), world(), {})
    assert {r.status for r in off} == {NOT_RUN} and all("enabled is false" in r.reason for r in off)
    for absent in (None, data([SoftImage("dev", "x", {}, None, {"blur": "none"})], nsfw_labels=None)):
        none = fit_nsfw_benchmark(ss(), labels(), absent, {})
        assert {r.status for r in none} == {NOT_RUN} and all("no NSFW labels" in r.reason for r in none)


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
        # T-NSFWSIG: a profile without the pair still lists the cut, as a not_run that names the missing keys
        assert set(got) == {"soft.nsfw_level_map", "soft.nsfw_safe_probability"}
        assert got["soft.nsfw_safe_probability"].status == NOT_RUN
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


def _old_benchmark_fit(*_args: Any) -> list[FitResult]:
    """Labelled result formerly produced by the benchmark rule."""
    return [FitResult("soft.nsfw_nudenet", FITTED, "committed by the old rule")]


def test_a_shard_committed_under_the_old_nsfw_revision_is_recomputed_not_resumed(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-NSFWSIG fix round 1 (R-031): the benchmark experiment set changed, so the `soft.nsfw` revision moved on and a
    shard written under revision 2 (which held `soft.nsfw_nudenet`) never resumes."""
    assert fit_run.RULE_REVISIONS["soft.nsfw"] >= 3
    store = fit_open_store(project)
    try:
        sources = {"benchmark": world()}
        with monkeypatch.context() as old:
            old.setitem(fit_run.RULE_REVISIONS, "soft.nsfw", 2)
            old.setattr(fit_run, "fit_nsfw_benchmark", _old_benchmark_fit)
            written, _ = run_experiments(
                store, fit_settings(), defect_inputs(sources), ss(), label_settings=labels()
            )
        assert "soft.nsfw_nudenet" in {r.name for r in written}
        results, resumed = run_experiments(
            store, fit_settings(), defect_inputs(sources), ss(), label_settings=labels()
        )
        assert "soft.nsfw" not in resumed
        names = {r.name for r in results if r.name.startswith("soft.nsfw")}
        assert names == {"soft.nsfw_level_map", "soft.nsfw_safe_probability"}
        _, again = run_experiments(
            store, fit_settings(), defect_inputs(sources), ss(), label_settings=labels()
        )
        assert "soft.nsfw" in again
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
