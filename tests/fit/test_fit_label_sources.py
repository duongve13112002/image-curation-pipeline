"""T-SYNTH: the blur, compression and watermark fits on labels from provenance (`fit.label_sources`).

Labelled doubles only: the stage tables are not read, no model runs. Re-weighting is checked against hand-computed
values: with `P` positives and `N` negatives, the positives carry `pi / P` each and the negatives `(1 - pi) / N`.
"""

from __future__ import annotations

import copy
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from soft_helpers import data, image, soft_settings
from test_fit_run import INFO
from test_fit_soft_run import fit_settings

from curation.fit.errors import FitConfigError, FitError, FitInputError
from curation.fit.inputs import FitInputs
from curation.fit.label_sources import LabelSources
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED
from curation.fit.run import run_experiments
from curation.fit.soft import SoftData, SoftImage, fit_blur
from curation.fit.soft_inputs import defect_digest, join_defect_data
from curation.fit.soft_sources import (
    class_weights,
    fit_share_source,
    fit_watermark_source,
    fit_with_sources,
    weighted_curve,
)
from fit_helpers import fit_open_store


def label_values(**over: Any) -> dict[str, Any]:
    block = {
        "sources": ["synthetic", "benchmark"],
        "decisive": {"blur": "synthetic", "compression": "synthetic", "watermark": "synthetic"},
        "assumed_prevalence": {"blur": 0.05, "compression": 0.05, "watermark": 0.5},
    }
    block.update(copy.deepcopy(over))
    return {"fit": {"label_sources": block}}


def labels(**over: Any) -> LabelSources:
    ls = LabelSources.from_values(label_values(**over))
    assert ls is not None
    return ls


def ss(**over: Any) -> Any:
    base = {"filters.blur.signals": ["lap_fixed"], "ground_truth.min_items_per_class": 5}
    return soft_settings(
        **{**base, "fit.precision_min.blur": 0.9, "fit.precision_min.compression": 0.9, **over}
    )


def share_images(split: str, field: str = "blur", *, tag: str = "", flip: int = 0) -> list[SoftImage]:
    """6 positives with the lowest scores 1..6 and 6 negatives scoring 10..15; `flip` swaps that many pairs."""
    score = "lap_fixed" if field == "blur" else "bytes_per_pixel"
    pos = [(float(i), "severe") for i in range(1, 7)]
    neg = [(float(i), "none") for i in range(10, 16)]
    for k in range(flip):
        pos[k], neg[k] = (neg[k][0], "severe"), (pos[k][0], "none")
    return [
        SoftImage(
            split, f"{tag}{field}-{split}-{n}", {score: s}, None, {field: lvl, field + ".strength": f"s{lvl}"}
        )
        for n, (s, lvl) in enumerate(pos + neg)
    ]


def synth(*, flip_test: int = 0, field: str = "blur") -> SoftData:
    return data([*share_images("dev", field), *share_images("test", field, flip=flip_test)])


# ---- settings ---------------------------------------------------------------------------------------------------
def test_an_absent_block_means_silver_only_and_a_present_one_is_read_exactly() -> None:
    assert LabelSources.from_values({"fit": {}}) is None and LabelSources.from_values({}) is None
    ls = labels()
    assert ls.sources == ("synthetic", "benchmark") and ls.decisive["blur"] == "synthetic"
    assert ls.prevalence == {"blur": 0.05, "compression": 0.05, "watermark": 0.5}
    assert ls.view()["rule"] == "label-sources-1" and ls.view()["assumed_prevalence"]["watermark"] == 0.5
    sentinel = labels(assumed_prevalence={"blur": "fit_from_pilot", "compression": 0.1, "watermark": 0.1})
    assert sentinel.prevalence["blur"] is None and sentinel.view() != ls.view()


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"sources": []}, "sources"),
        ({"sources": ["synthetic", "synthetic"]}, "sources"),
        ({"sources": ["gold"]}, "sources"),
        (
            {"decisive": {"blur": "silver", "compression": "synthetic", "watermark": "synthetic"}},
            "decisive.blur",
        ),
        ({"decisive": {"blur": "synthetic"}}, "decisive.compression"),
        (
            {"assumed_prevalence": {"blur": 0.0, "compression": 0.1, "watermark": 0.1}},
            "assumed_prevalence.blur",
        ),
        (
            {"assumed_prevalence": {"blur": 1.0, "compression": 0.1, "watermark": 0.1}},
            "assumed_prevalence.blur",
        ),
        (
            {"assumed_prevalence": {"blur": True, "compression": 0.1, "watermark": 0.1}},
            "assumed_prevalence.blur",
        ),
        (
            {"assumed_prevalence": {"blur": float("nan"), "compression": 0.1, "watermark": 0.1}},
            "assumed_prevalence.blur",
        ),
        (
            {"assumed_prevalence": {"blur": "often", "compression": 0.1, "watermark": 0.1}},
            "assumed_prevalence.blur",
        ),
        ({"surprise": 1}, "unknown key"),
    ],
)
def test_a_bad_label_sources_block_is_refused(override: dict[str, Any], fragment: str) -> None:
    with pytest.raises(FitConfigError, match=fragment):
        LabelSources.from_values(label_values(**override))


def test_a_missing_key_of_the_block_is_refused() -> None:
    for key in ("sources", "decisive", "assumed_prevalence"):
        values = label_values()
        del values["fit"]["label_sources"][key]
        with pytest.raises(FitConfigError, match="missing"):
            LabelSources.from_values(values)


# ---- the weights, by hand ---------------------------------------------------------------------------------------
def test_class_weights_give_the_positives_exactly_the_assumed_prevalence() -> None:
    wp, wn = class_weights([True] * 4 + [False] * 6, 0.2)
    assert wp == pytest.approx(0.05) and wn == pytest.approx(0.8 / 6)
    assert 4 * wp == pytest.approx(0.2) and 6 * wn == pytest.approx(0.8)


def test_the_weighted_curve_counts_raw_and_weighted_flagged_images() -> None:
    pts = [(3.0, True, 0.1), (2.0, False, 0.3), (2.0, True, 0.1), (1.0, False, 0.5)]
    rows = weighted_curve(pts)
    assert [r.cut for r in rows] == [1.0, 2.0, 3.0]
    top, mid, low = rows[2], rows[1], rows[0]
    assert (top.flagged, top.positives) == (1, 1) and top.precision == pytest.approx(1.0)
    assert (mid.flagged, mid.positives) == (3, 2) and mid.precision == pytest.approx(0.2 / 0.5)
    assert low.w_flagged == pytest.approx(1.0) and low.precision == pytest.approx(0.2)


# ---- blur and compression: the share is re-weighted --------------------------------------------------------------
def test_the_share_is_the_assumed_prevalence_not_the_construction_share() -> None:
    result = fit_share_source("blur", ss(), labels(), "synthetic", synth(), {})
    assert result.status == FITTED
    assert result.values["filters.blur.threshold"] == pytest.approx(0.05), "raw share would be 6/12 = 0.5"
    assert result.counts["dev"]["weighted_flagged_share"] == pytest.approx(0.05)
    assert result.counts["dev"]["raw_precision"] == 1.0 and result.counts["test"]["positive"] == 6
    assert result.counts["class_sizes"] == {"dev": [6, 6], "test": [6, 6]}
    other = fit_share_source(
        "blur",
        ss(),
        labels(assumed_prevalence={"blur": 0.2, "compression": 0.05, "watermark": 0.5}),
        "synthetic",
        synth(),
        {},
    )
    assert other.values["filters.blur.threshold"] == pytest.approx(0.2)
    assert any("synthetic positives may not match the crawl distribution" in n for n in result.notes)
    assert any("F3" in n for n in result.notes)


def test_compression_reads_bytes_per_pixel_and_its_own_prevalence_and_levels() -> None:
    result = fit_share_source("compression", ss(), labels(), "synthetic", synth(field="compression"), {})
    assert result.status == FITTED and result.values == {"filters.compression.threshold": pytest.approx(0.05)}
    mild = ss(**{"fit.positive_levels.compression": ["mild"]})
    refused = fit_share_source("compression", mild, labels(), "synthetic", synth(field="compression"), {})
    assert refused.status == NOT_RUN and "min_items_per_class" in refused.reason


def test_a_sentinel_prevalence_writes_no_value_and_says_why() -> None:
    ls = labels(assumed_prevalence={"blur": "fit_from_pilot", "compression": 0.1, "watermark": 0.1})
    result = fit_share_source("blur", ss(), ls, "benchmark", synth(), {})
    assert result.status == NOT_RUN and not result.values
    assert "sentinel" in result.reason and "benchmark" in result.reason


def test_too_few_labelled_images_of_a_class_is_not_run_with_counts() -> None:
    few = data([*share_images("dev")[:7], *share_images("test")])
    result = fit_share_source("blur", ss(), labels(), "synthetic", few, {})
    assert (
        result.status == NOT_RUN
        and "synthetic labels" in result.reason
        and result.counts["class_sizes"]["dev"] == [6, 1]
    )


def test_a_disabled_filter_is_not_fitted() -> None:
    result = fit_share_source(
        "blur", ss(**{"filters.blur.enabled": False}), labels(), "synthetic", synth(), {}
    )
    assert result.status == NOT_RUN and "enabled is false" in result.reason


def test_a_test_split_that_does_not_confirm_gives_no_value() -> None:
    result = fit_share_source("blur", ss(), labels(), "synthetic", synth(flip_test=3), {})
    assert result.status == UNCONFIRMED and not result.values
    assert "test split does not confirm" in result.reason


def test_a_test_row_below_the_target_is_refused_under_the_point_estimate_rule() -> None:
    """A test rank exists at the dev share but its re-weighted precision (5/6 raw) is under the target of 0.9."""
    half = labels(assumed_prevalence={"blur": 0.5, "compression": 0.05, "watermark": 0.5})
    result = fit_share_source("blur", ss(), half, "synthetic", synth(flip_test=1), {})
    assert result.status == UNCONFIRMED and not result.values
    assert "no test rank" not in result.reason and "test 5/6 raw" in result.reason
    assert fit_share_source("blur", ss(), half, "synthetic", synth(), {}).status == FITTED


def test_no_share_that_reaches_the_target_is_not_run() -> None:
    mixed = data([*share_images("dev", flip=5), *share_images("test")])
    result = fit_share_source("blur", ss(**{"fit.precision_min.blur": 1.0}), labels(), "synthetic", mixed, {})
    assert result.status == NOT_RUN and "no share reaches" in result.reason


def test_a_reject_action_is_refused_when_clean_images_would_be_lost() -> None:
    """R-001: a clean (negative) image flagged above `1 - recall_target` refuses the value."""
    dev = share_images("dev")
    # one negative scores among the positives: the loosest share reaching 0.9 has to flag it
    pos = [(float(i), "severe") for i in range(1, 11)]
    neg = [(5.5, "none")] + [(float(i), "none") for i in range(20, 29)]
    mixed = [
        SoftImage("dev", f"m{i}", {"lap_fixed": s}, None, {"blur": lvl})
        for i, (s, lvl) in enumerate(pos + neg)
    ]
    world = data(
        [*mixed, *[replace(i, split="test", content_id="t" + i.content_id) for i in mixed], *dev[:0]]
    )
    strict = ss(
        **{
            "filters.blur.actions": {"blur": "reject"},
            "decision.recall_target": 0.99,
            "fit.precision_min.blur": 0.5,
        }
    )
    result = fit_share_source(
        "blur",
        strict,
        labels(assumed_prevalence={"blur": 0.5, "compression": 0.1, "watermark": 0.1}),
        "synthetic",
        world,
        {},
    )
    assert result.status == NOT_RUN and "R-001" in result.reason and not result.values
    lenient = fit_share_source(
        "blur",
        replace(strict, actions={**strict.actions, "blur": "flag"}),
        labels(assumed_prevalence={"blur": 0.5, "compression": 0.1, "watermark": 0.1}),
        "synthetic",
        world,
        {},
    )
    assert lenient.status == FITTED


# ---- watermark: three cuts -----------------------------------------------------------------------------------------
LEVELS = {
    "none": [0.0, 0.05, 0.1, 0.15, 0.2, 0.25],
    "slight": [0.3, 0.32, 0.34, 0.36, 0.38],
    "medium": [0.5, 0.52, 0.54, 0.56, 0.58],
    "obvious": [0.8, 0.82, 0.84, 0.86, 0.88],
}


def wm_images(split: str, extra_none: float | None = None) -> list[SoftImage]:
    out = [
        SoftImage(
            split,
            f"w-{split}-{lvl}-{n}",
            {"watermark_p": s},
            None,
            {"watermark": lvl, "watermark.strength": f"x{lvl}"},
        )
        for lvl, scores in LEVELS.items()
        for n, s in enumerate(scores)
    ]
    if extra_none is not None:
        out.append(
            SoftImage(split, f"w-{split}-odd", {"watermark_p": extra_none}, None, {"watermark": "none"})
        )
    return out


def wm_ss(**over: Any) -> Any:
    flags = {f"fit.precision_min.watermark_{lvl}": 0.9 for lvl in ("slight", "medium", "obvious")}
    return soft_settings(**{"ground_truth.min_items_per_class": 5, **flags, **over})


def test_watermark_cuts_are_chosen_top_down_on_the_reweighted_bands() -> None:
    world = data([*wm_images("dev"), *wm_images("test")])
    result = fit_watermark_source(wm_ss(), labels(), "synthetic", world, {})
    assert result.status == FITTED
    assert result.values == {
        "filters.watermark.obvious_min": 0.8,
        "filters.watermark.medium_min": 0.5,
        "filters.watermark.slight_min": 0.3,
    }
    assert result.counts["levels"]["watermark_obvious"]["dev"] == [5, 16]
    assert result.counts["levels"]["watermark_slight"]["test_row"]["weighted_precision"] == pytest.approx(1.0)


def test_the_assumed_prevalence_moves_the_watermark_cut() -> None:
    """One clean image scores 0.35, inside the slight band: raw precision at 0.3 is 5/6; re-weighted it depends on pi."""
    world = data([*wm_images("dev", 0.35), *wm_images("test", 0.35)])
    high = labels(assumed_prevalence={"blur": 0.1, "compression": 0.1, "watermark": 0.9})
    low = labels(assumed_prevalence={"blur": 0.1, "compression": 0.1, "watermark": 0.1})
    got_high = fit_watermark_source(wm_ss(), high, "synthetic", world, {})
    got_low = fit_watermark_source(wm_ss(), low, "synthetic", world, {})
    assert got_high.status == FITTED and got_high.values["filters.watermark.slight_min"] == pytest.approx(
        0.25
    )
    assert got_low.status == FITTED, "a stricter cut still reaches the target at low prevalence"
    assert got_low.values["filters.watermark.slight_min"] > got_high.values["filters.watermark.slight_min"]


def test_a_watermark_sentinel_prevalence_and_a_small_class_are_not_run() -> None:
    sentinel = labels(assumed_prevalence={"blur": 0.1, "compression": 0.1, "watermark": "fit_from_pilot"})
    world = data([*wm_images("dev"), *wm_images("test")])
    assert "sentinel" in fit_watermark_source(wm_ss(), sentinel, "benchmark", world, {}).reason
    small = data([*wm_images("dev"), *wm_images("test")[:7]])
    got = fit_watermark_source(wm_ss(), labels(), "synthetic", small, {})
    assert got.status == NOT_RUN and "min_items_per_class" in got.reason


# ---- the decision and the cross-checks ----------------------------------------------------------------------------
def test_the_decisive_source_writes_the_value_and_the_others_report_its_test_counts() -> None:
    bench = data([*share_images("dev", tag="b"), *share_images("test", tag="b")])
    result = fit_with_sources("blur", ss(), labels(), {"synthetic": synth(), "benchmark": bench}, {})
    assert result.status == FITTED and result.values["filters.blur.threshold"] == pytest.approx(0.05)
    report = result.counts["label_sources"]
    assert report["synthetic"]["role"] == "decisive" and report["benchmark"]["role"] == "cross_check"
    test = report["benchmark"]["test"]
    assert report["benchmark"]["evaluated"] is True and test["positive"] == 6 and test["raw_precision"] == 1.0
    assert (
        test["weighted_precision"] == pytest.approx(1.0) and report["benchmark"]["assumed_prevalence"] == 0.05
    )
    strengths = test["recall_by_strength"]
    assert strengths == {"ssevere": [6, 6]}, "per strength: [flagged, positives] at the chosen share"


def test_a_cross_check_never_picks_a_value_and_reports_a_decisive_failure() -> None:
    ls = labels(decisive={"blur": "benchmark", "compression": "synthetic", "watermark": "synthetic"})
    bench = data([*share_images("dev", tag="b", flip=5), *share_images("test", tag="b")])
    result = fit_with_sources(
        "blur", ss(**{"fit.precision_min.blur": 1.0}), ls, {"synthetic": synth(), "benchmark": bench}, {}
    )
    assert result.status == NOT_RUN and not result.values
    assert result.counts["label_sources"]["synthetic"]["evaluated"] is False
    assert "wrote no value" in result.counts["label_sources"]["synthetic"]["reason"]


def test_a_silver_decision_is_the_unchanged_silver_fit_and_silver_cross_checks_use_raw_rates() -> None:
    silver = data([*share_images("dev", tag="s"), *share_images("test", tag="s")])
    ls = labels(
        sources=["silver", "synthetic"],
        decisive={"blur": "silver", "compression": "silver", "watermark": "silver"},
    )
    result = fit_with_sources("blur", ss(), ls, {"silver": silver, "synthetic": synth()}, {})
    plain = fit_blur(ss(), silver, {})
    assert (result.status, dict(result.values)) == (plain.status, dict(plain.values))
    assert result.counts["label_sources"]["synthetic"]["evaluated"] is True
    ls2 = labels(
        sources=["synthetic", "silver"],
        assumed_prevalence={"blur": 0.5, "compression": 0.5, "watermark": 0.5},
    )
    rev = fit_with_sources("blur", ss(), ls2, {"silver": silver, "synthetic": synth()}, {})
    cross = rev.counts["label_sources"]["silver"]
    assert cross["assumed_prevalence"] is None and cross["test"]["weighted_precision"] is None
    assert cross["test"]["raw_precision"] == 1.0


def test_watermark_cross_check_reports_every_level_band_with_strength_recall() -> None:
    world = data([*wm_images("dev"), *wm_images("test")])
    other = data([*wm_images("dev"), *wm_images("test")])
    result = fit_with_sources("watermark", wm_ss(), labels(), {"synthetic": world, "benchmark": other}, {})
    levels = result.counts["label_sources"]["benchmark"]["levels"]
    assert set(levels) == {"watermark_slight", "watermark_medium", "watermark_obvious"}
    assert levels["watermark_obvious"]["positive"] == 5 and levels["watermark_obvious"]["flagged"] == 5
    assert levels["watermark_slight"]["recall_by_strength"]["xslight"] == [5, 5]


# ---- the experiments: resume keys and the overlay ------------------------------------------------------------------
def defect_inputs(sources: dict[str, SoftData], *, silver: SoftData | None = None) -> FitInputs:
    info = {**INFO, "label_sources": {"listed": sorted(sources)}}
    return FitInputs(None, None, None, info, soft=silver, defect=sources)


def test_the_label_source_fits_resume_and_their_keys_follow_the_block_and_the_labels(project: Path) -> None:
    world = {
        "synthetic": synth(),
        "benchmark": data([*share_images("dev", tag="b"), *share_images("test", tag="b")]),
    }
    store = fit_open_store(project)
    try:
        settings = ss()
        first, resumed = run_experiments(
            store, fit_settings(), defect_inputs(world), settings, label_settings=labels()
        )
        assert resumed == []
        names = [r.name for r in first if r.name.startswith("soft.")]
        assert names == ["soft.blur", "soft.compression", "soft.watermark"], (
            "no NSFW fit without silver labels"
        )
        again, resumed = run_experiments(
            store, fit_settings(), defect_inputs(world), settings, label_settings=labels()
        )
        assert sorted(resumed) == ["soft.blur", "soft.compression", "soft.watermark"]
        assert [r.to_json(full=True) for r in again] == [r.to_json(full=True) for r in first]
        moved = labels(assumed_prevalence={"blur": 0.2, "compression": 0.05, "watermark": 0.5})
        _, resumed = run_experiments(
            store, fit_settings(), defect_inputs(world), settings, label_settings=moved
        )
        assert resumed == [], "the assumed prevalence is in the stage hash"
        more = {
            **world,
            "synthetic": data(
                [*world["synthetic"].images, image("dev", "x", scores={"lap_fixed": 3.0}, blur="none")]
            ),
        }
        _, resumed = run_experiments(
            store, fit_settings(), defect_inputs(more), settings, label_settings=labels()
        )
        assert resumed == [], "the label rows are in the input digest"
        _, resumed = run_experiments(
            store,
            fit_settings(),
            defect_inputs(world),
            settings,
            label_settings=labels(
                decisive={"blur": "benchmark", "compression": "synthetic", "watermark": "synthetic"}
            ),
        )
        assert resumed == [] or "soft.blur" not in resumed
    finally:
        store.close("run-1")


def test_labelled_data_and_the_block_come_together_or_not_at_all(project: Path) -> None:
    store = fit_open_store(project)
    try:
        with pytest.raises(FitError, match="together or not at all"):
            run_experiments(
                store, fit_settings(), defect_inputs({"synthetic": synth()}), ss(), label_settings=None
            )
    finally:
        store.close("run-1")


def test_a_decisive_source_with_no_labels_in_the_run_is_not_run_and_a_listed_absent_class_is_skipped(
    project: Path,
) -> None:
    bench = data([*share_images("dev", tag="b"), *share_images("test", tag="b")])
    ls = labels(sources=["synthetic", "benchmark"])  # decisive: synthetic for every fit
    result = fit_with_sources("blur", ss(), ls, {"benchmark": bench}, {})
    assert result.status == NOT_RUN and "no labels in this run" in result.reason and not result.values
    assert result.counts["label_sources"] == {
        "synthetic": {"available": False},
        "benchmark": {"available": True},
    }
    only_synth = fit_with_sources("blur", ss(), ls, {"synthetic": synth()}, {})
    assert only_synth.counts["label_sources"]["benchmark"]["evaluated"] is False
    store = fit_open_store(project)
    try:
        results, _ = run_experiments(
            store, fit_settings(), defect_inputs({"benchmark": bench}), ss(), label_settings=ls
        )
        assert {r.name: r.status for r in results if r.name.startswith("soft.")} == {
            "soft.blur": NOT_RUN,
            "soft.compression": NOT_RUN,
            "soft.watermark": NOT_RUN,
        }
    finally:
        store.close("run-1")


def frow(path: str, content: str | None, status: str = "ok") -> dict[str, Any]:
    return {"source_id": "sc-1", "relative_path": path, "content_id": content, "status": status}


def drow(path: str, field: str, level: str, strength: str | None, split: str = "dev") -> dict[str, Any]:
    return {
        "occurrence_id": {"source_id": "sc-1", "relative_path": path},
        "field": field,
        "level": level,
        "strength": strength,
        "split": split,
    }


def test_defect_rows_join_to_the_stage_tables_with_the_strength_as_a_label() -> None:
    rows = [
        drow("a.png", "blur", "severe", '{"op":"blur"}'),
        drow("a.png", "watermark", "none", None),
        drow("b.png", "blur", "none", None, "test"),
        drow("c.png", "blur", "none", None),
    ]
    files = [frow("a.png", "ca"), frow("b.png", "cb"), frow("c.png", None, "undecodable")]
    got = join_defect_data(
        rows, files, {"ca": {"blur_lap": 3.0, "bytes_per_pixel": 0.5}}, {"watermark_p": {"cb": (0.7, None)}}
    )
    by_id = {i.content_id: i for i in got.images}
    assert set(by_id) == {"ca", "cb"} and got.counts["not_decoded"] == 1
    assert dict(by_id["ca"].labels) == {
        "blur": "severe",
        "blur.strength": '{"op":"blur"}',
        "watermark": "none",
    }
    assert by_id["ca"].values == {"lap_fixed": 3.0, "bytes_per_pixel": 0.5} and by_id["ca"].split == "dev"
    assert by_id["cb"].values == {"watermark_p": 0.7} and by_id["cb"].split == "test"
    with pytest.raises(FitInputError, match="no row"):
        join_defect_data(rows, [frow("a.png", "ca")], {}, {})


def test_the_evidence_names_the_label_classes_and_the_caveats_only_when_they_are_used(tmp_path: Path) -> None:
    from curation.fit.evidence import render_markdown
    from fit_helpers import fit_settings as base

    info = {
        **INFO,
        "label_sources": {
            "synthetic": {
                "rows": 40,
                "sources": ["sc-1"],
                "levels": {"dev/blur/none": 8},
                "join": {},
                "label_digest": "sha256:x",
            },
            "score_models": {"iqa": "m"},
            "listed": ["synthetic"],
        },
    }
    text = render_markdown(
        [], run_id="r", config_hash="h", settings=base(), info=info, overlay="o.yaml", bulk="b"
    )
    assert "Labelled sources" in text and "`synthetic`: 40 label rows" in text and "F3" in text
    assert "does not match the crawl" not in text and "may not match the crawl distribution" in text
    plain = render_markdown(
        [], run_id="r", config_hash="h", settings=base(), info=INFO, overlay="o.yaml", bulk="b"
    )
    assert "Labelled sources" not in plain and "no silver labels" in plain


def test_the_defect_digest_changes_with_every_label_and_split() -> None:
    row = {
        "occurrence_id": {"source_id": "s", "relative_path": "a"},
        "field": "blur",
        "level": "mild",
        "split": "dev",
    }
    base = defect_digest([row])
    assert base == defect_digest([dict(row)])
    for key, value in (("level", "severe"), ("split", "test"), ("field", "watermark")):
        assert defect_digest([{**row, key: value}]) != base
    assert math.isfinite(1.0)
