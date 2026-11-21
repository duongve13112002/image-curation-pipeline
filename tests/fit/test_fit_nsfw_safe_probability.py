"""T-NSFWFIT2: the cut on the `nsfw_level` model's summed safe probability, fitted on a benchmark label set.

Labelled doubles only: no stage table is read and no model runs. A positive carries a tiny safe probability, a negative a
large one; the curve runs on the negative of it, so the fitted value is the largest safe probability that still flags.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from soft_helpers import data, soft_settings, soft_values
from test_fit_label_sources import defect_inputs
from test_fit_nsfw_benchmark import MODEL_LABELS, NONE, POS, by_name, labels
from test_fit_soft_run import fit_settings

from curation.fit.errors import FitConfigError
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED
from curation.fit.run import run_experiments
from curation.fit.soft import SoftData, SoftImage, image_digest
from curation.fit.soft_nsfw_sources import SAFE_KEY, SAFE_P, fit_nsfw_benchmark
from curation.fit.soft_settings import SoftSettings
from fit_helpers import fit_open_store

PAIR = {"filters.nsfw.safe_labels": ["neutral"], "filters.nsfw.safe_probability_max": "fit_from_gt"}


def ss(**over: Any) -> Any:
    return soft_settings(
        **{
            "ground_truth.min_items_per_class": 3,
            "fit.precision_min.nsfw_suggestive": 0.9,
            **PAIR,
            **over,
        }
    )


def probs(safe: float, rest: float | None = None) -> tuple[float, ...]:
    """neutral gets `safe`, the other three labels share the rest (`low` gets `rest` when given)."""
    other = (1.0 - safe) / 3
    return (safe, other if rest is None else rest, other, other)


def images(split: str, pos_safe: list[float], neg_safe: list[float]) -> list[SoftImage]:
    out = [
        SoftImage(split, f"{split}-p{n}", {}, "high", {"nsfw": POS}, probs(s)) for n, s in enumerate(pos_safe)
    ]
    out += [
        SoftImage(split, f"{split}-n{n}", {}, "neutral", {"nsfw": NONE}, probs(s))
        for n, s in enumerate(neg_safe)
    ]
    return out


POS_SAFE = [1e-4, 2e-4, 3e-4, 4e-4, 5e-4, 6e-4]
NEG_SAFE = [0.5 + 0.01 * k for k in range(12)]


def world(*, dev_neg: list[float] | None = None, test_neg: list[float] | None = None) -> SoftData:
    return data(
        [
            *images("dev", POS_SAFE, dev_neg or NEG_SAFE),
            *images("test", POS_SAFE, test_neg or NEG_SAFE),
        ],
        nsfw_labels=MODEL_LABELS,
    )


def safe_fit(settings: Any = None, label_sources: Any = None, world_: SoftData | None = None) -> Any:
    got = fit_nsfw_benchmark(settings or ss(), label_sources or labels(), world_ or world(), {})
    return by_name(got)[SAFE_P]


# ---- the cut ----------------------------------------------------------------------------------------------------------
def test_the_cut_is_the_largest_safe_probability_that_still_reaches_the_precision_and_test_confirms() -> None:
    got = safe_fit()
    assert got.status == FITTED and got.values == {
        SAFE_KEY: pytest.approx(6e-4),
        "filters.nsfw.safe_labels": ["neutral"],  # the pair loads whole, and the cut is bound to its labels
    }
    assert got.counts["dev"]["raw_precision"] == 1.0 and got.counts["test"]["raw_precision"] == 1.0
    assert got.counts["class_sizes"] == {"dev": [6, 12], "test": [6, 12]}
    assert got.counts["recall"] == {"dev": 1.0, "test": 1.0}
    assert [m.split for m in got.metrics] == ["dev", "test"]
    assert any("never writes nsfw_explicit" in n for n in got.notes)


def test_a_looser_precision_target_never_gives_a_lower_cut_and_a_rarer_positive_a_lower_one() -> None:
    mixed = world(dev_neg=[3e-4 + 1e-5, *NEG_SAFE[:11]])  # one negative inside the positives' range
    strict = safe_fit(world_=mixed)
    loose = safe_fit(ss(**{"fit.precision_min.nsfw_suggestive": 0.5}), world_=mixed)
    assert strict.status == FITTED and loose.status == FITTED
    assert strict.values[SAFE_KEY] < loose.values[SAFE_KEY], (
        "a stricter target needs a lower safe probability"
    )
    rare = safe_fit(label_sources=labels(assumed_prevalence={"nsfw": 0.01}), world_=mixed)
    common = safe_fit(label_sources=labels(assumed_prevalence={"nsfw": 0.9}), world_=mixed)
    assert rare.values[SAFE_KEY] < common.values[SAFE_KEY], "a rarer crawl positive needs a lower cut"


def test_the_safe_probability_is_the_sum_over_the_listed_labels() -> None:
    """Positives: neutral 1e-4 and low 0.1 .. 0.6; negatives: neutral 0.2 and low 0.5 .. 0.61. Neutral alone separates the
    classes at 1e-4; neutral+low at the largest positive sum, 0.6001."""
    rows = []
    for split in ("dev", "test"):
        for k in range(6):
            rows.append(
                SoftImage(split, f"{split}-p{k}", {}, "high", {"nsfw": POS}, (1e-4, 0.1 * (k + 1), 0.2, 0.1))
            )
        for k in range(12):
            rows.append(
                SoftImage(
                    split, f"{split}-n{k}", {}, "neutral", {"nsfw": NONE}, (0.2, 0.5 + 0.01 * k, 0.1, 0.1)
                )
            )
    world_ = data(rows, nsfw_labels=MODEL_LABELS)
    alone = safe_fit(world_=world_)
    pair = safe_fit(ss(**{"filters.nsfw.safe_labels": ["neutral", "low"]}), world_=world_)
    assert alone.status == FITTED and alone.values[SAFE_KEY] == pytest.approx(1e-4)
    assert pair.status == FITTED and pair.values[SAFE_KEY] == pytest.approx(0.6001)


def test_a_test_split_that_does_not_confirm_gives_no_value() -> None:
    got = safe_fit(world_=world(test_neg=[4e-4] * 12))
    assert got.status == UNCONFIRMED and not got.values and "does not confirm" in got.reason


def test_a_sentinel_prevalence_writes_nothing() -> None:
    got = safe_fit(label_sources=labels(assumed_prevalence={"nsfw": "fit_from_pilot"}))
    assert got.status == NOT_RUN and not got.values and "sentinel" in got.reason


def test_a_reject_action_is_refused_when_none_images_would_be_lost() -> None:
    """R-001: at prevalence 0.9 a cut that flags 2 of 12 `none` images still reaches the precision; the guard refuses."""
    dev_neg = [3e-4 + 1e-5, 3e-4 + 2e-5, *NEG_SAFE[:10]]
    strict = ss(**{"filters.nsfw.actions": {"nsfw_suggestive": "reject", "nsfw_explicit": "reject"}})
    refused = safe_fit(strict, labels(assumed_prevalence={"nsfw": 0.9}), world(dev_neg=dev_neg))
    assert refused.status == NOT_RUN and "(R-001)" in refused.reason
    flag = safe_fit(ss(), labels(assumed_prevalence={"nsfw": 0.9}), world(dev_neg=dev_neg))
    assert flag.status == FITTED


def test_small_classes_labels_outside_the_model_and_missing_probabilities_are_not_run_with_their_reason() -> (
    None
):
    few = data([*images("dev", POS_SAFE[:2], NEG_SAFE), *images("test", POS_SAFE, NEG_SAFE)], MODEL_LABELS)
    small = safe_fit(world_=few)
    assert small.status == NOT_RUN and "min_items_per_class" in small.reason
    outside = safe_fit(ss(**{"filters.nsfw.safe_labels": ["safe"]}))
    assert outside.status == NOT_RUN and "not within the labels the model stores" in outside.reason
    bare = [SoftImage(i.split, i.content_id, {}, i.nsfw_label, i.labels) for i in world().images]
    no_p = safe_fit(world_=data(bare, MODEL_LABELS))
    assert no_p.status == NOT_RUN and "min_items_per_class" in no_p.reason, (
        "an unscored image is not a negative"
    )
    no_scores = safe_fit(world_=data(world().images, nsfw_labels=None))
    assert no_scores.status == NOT_RUN and "nsfw_level" in no_scores.reason


def test_a_cut_of_zero_is_refused_because_the_profile_needs_one_above_zero() -> None:
    """Positives whose safe probability is exactly 0 give the loosest cut 0: a value the profile refuses."""
    zero = data(
        [*images("dev", [0.0] * 6, NEG_SAFE), *images("test", [0.0] * 6, NEG_SAFE)], nsfw_labels=MODEL_LABELS
    )
    got = safe_fit(world_=zero)
    assert got.status == NOT_RUN and not got.values and "outside (0, 1]" in got.reason


# ---- the pair and the hash -----------------------------------------------------------------------------------------------
def test_the_fit_reads_nsfw_level_and_never_the_nudenet_signal() -> None:
    """T-NSFWSIG (decision 409): a perfectly separating `nudenet_suggestive` over uninformative probabilities gives no
    cut, and probabilities that separate give the cut whatever the NudeNet rows say."""
    flat = (0.7, 0.1, 0.1, 0.1)
    swapped = [
        SoftImage(
            i.split,
            i.content_id,
            {"nudenet_suggestive": 1.0 if i.labels["nsfw"] == POS else 0.0},
            "high",
            i.labels,
            flat,
        )
        for i in world().images
    ]
    blind = safe_fit(world_=data(swapped, MODEL_LABELS))
    assert blind.status == NOT_RUN and not blind.values and "no cut reaches" in blind.reason
    misleading = [
        SoftImage(
            i.split,
            i.content_id,
            {"nudenet_suggestive": 0.0 if i.labels["nsfw"] == POS else 1.0},
            i.nsfw_label,
            i.labels,
            i.nsfw_p,
        )
        for i in world().images
    ]
    assert safe_fit(world_=data(misleading, MODEL_LABELS)).values[SAFE_KEY] == pytest.approx(6e-4)
    only_nude = [
        SoftImage(i.split, i.content_id, {"nudenet_suggestive": 1.0}, i.nsfw_label, i.labels)
        for i in world().images
    ]
    assert safe_fit(world_=data(only_nude, MODEL_LABELS)).status == NOT_RUN


def test_a_profile_without_the_pair_gets_a_not_run_that_names_the_keys() -> None:
    plain = soft_settings(**{"ground_truth.min_items_per_class": 3})
    assert plain.nsfw_safe_labels is None and "nsfw_safe_labels" not in plain.view()
    results = fit_nsfw_benchmark(plain, labels(), world(), {})
    assert [r.name for r in results] == ["soft.nsfw_level_map", SAFE_P]
    cut = results[1]
    assert cut.status == NOT_RUN and not cut.values
    assert "filters.nsfw.safe_labels" in cut.reason and SAFE_KEY in cut.reason


def test_with_the_pair_the_view_and_digest_carry_the_labels() -> None:
    asked = ss()
    assert asked.nsfw_safe_labels == ("neutral",) and asked.view()["nsfw_safe_labels"] == ["neutral"]
    assert [r.name for r in fit_nsfw_benchmark(asked, labels(), world(), {})][-1] == SAFE_P
    image = world().images[0]
    assert "nsfw_p" not in image_digest(image) and image_digest(image, True)["nsfw_p"] == probs(1e-4)
    assert ss(**{"filters.nsfw.safe_labels": ["neutral", "low"]}).view() != asked.view()


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"filters.nsfw.safe_labels": []}, "non-empty list of distinct names"),
        ({"filters.nsfw.safe_labels": ["neutral", "neutral"]}, "non-empty list of distinct names"),
        ({"filters.nsfw.safe_labels": [""]}, "non-empty list of distinct names"),
        ({"filters.nsfw.safe_labels": "neutral"}, "non-empty list of distinct names"),
    ],
)
def test_a_bad_safe_labels_list_is_refused(override: dict[str, Any], fragment: str) -> None:
    with pytest.raises(FitConfigError, match=fragment):
        SoftSettings.from_values(soft_values(**{**PAIR, **override}))


def test_one_of_the_pair_without_the_other_is_refused() -> None:
    labels_only = soft_values(**{"filters.nsfw.safe_labels": ["neutral"]})
    with pytest.raises(FitConfigError, match="safe_probability_max.*go together"):
        SoftSettings.from_values(labels_only)
    cut_only = soft_values(**{"filters.nsfw.safe_probability_max": "fit_from_gt"})
    with pytest.raises(FitConfigError, match="safe_labels.*go together"):
        SoftSettings.from_values(cut_only)


# ---- the run -----------------------------------------------------------------------------------------------------------
def test_the_run_fits_the_cut_resumes_and_a_changed_probability_or_label_set_recomputes(
    project: Path,
) -> None:
    store = fit_open_store(project)
    try:
        sources = {"benchmark": world()}
        first, resumed = run_experiments(
            store, fit_settings(), defect_inputs(sources), ss(), label_settings=labels()
        )
        got = {r.name: r for r in first if r.name.startswith("soft.nsfw")}
        assert set(got) == {"soft.nsfw_level_map", SAFE_P} and got[SAFE_P].status == FITTED
        assert resumed == []
        _, again = run_experiments(
            store, fit_settings(), defect_inputs(sources), ss(), label_settings=labels()
        )
        assert "soft.nsfw" in again
        moved_p = {"benchmark": world(dev_neg=[3e-4 + 1e-5, *NEG_SAFE[:11]])}
        _, changed = run_experiments(
            store, fit_settings(), defect_inputs(moved_p), ss(), label_settings=labels()
        )
        assert "soft.nsfw" not in changed, "the probabilities are in the shard hash when the pair is set"
        _, other = run_experiments(
            store,
            fit_settings(),
            defect_inputs(sources),
            ss(**{"filters.nsfw.safe_labels": ["neutral", "low"]}),
            label_settings=labels(),
        )
        assert "soft.nsfw" not in other, "the label set is in the shard hash"
    finally:
        store.close("run-1")
