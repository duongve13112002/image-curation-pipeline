"""The silver-label fits end to end on labelled doubles: the pure join of the silver tables to the stage tables, the
resumable experiments, the evidence report with the teacher's provenance and the overlay reloaded by the real profile.

The stage readers are doubles (`load_soft_inputs` is replaced by synthetic tables); the store, the shard state files, the
report files, the overlay rewrite and the profile reload are real."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from soft_helpers import data, image, soft_settings
from test_fit_run import INFO, StubConfig, evidence_file
from test_fit_soft_fits import KEY, nsfw_world, share_world, wm_world

from curation.fit import FitError
from curation.fit import run as fit_run
from curation.fit.errors import FitInputError
from curation.fit.evidence import REPORT_JSON, REPORT_MD
from curation.fit.inputs import FitInputs
from curation.fit.overlay import write_overlay
from curation.fit.result import FITTED
from curation.fit.run import run_experiments, run_fit
from curation.fit.soft import SOFT_NAMES, SoftData, SoftImage, share_for
from curation.fit.soft_inputs import argmax_label, join_soft_data, scorer_models, silver_info
from curation.fit.soft_settings import SoftSettings
from curation.ground_truth.errors import SameFamilyError
from curation.ground_truth.silver import SilverTables
from curation.profile import load_profile, thaw
from fit_helpers import fit_open_store
from fit_helpers import fit_settings as base_settings

SILVER = {
    "run_id": "s1",
    "teacher": {"annotator": "vlm:local:model-a", "model_id": "model-a", "model_revision": "rev-1"},
    "prompt_id": "teacher_label_v0",
    "prompt_hash": "ph-1",
    "schema_id": "teacher_label.v0",
    "labels": 10,
    "review_items": 2,
    "gold_check": ["concept recall on gold: 12 of 12 (target 0.9 from decision.recall_target)"],
    "join": {},
    "score_models": {"iqa": "iqa-model"},
}


def fit_settings(**over: Any) -> Any:
    return base_settings(**{"dedup.near_dup.start.sscd_cosine_min": 0.86, **over})


# ---- the join (pure) ---------------------------------------------------------------------------------------------------
def srow(path: str, field: str, value: str, split: str = "dev") -> dict[str, Any]:
    return {"source_id": "s", "relative_path": path, "split": split, "field": field, "value": value}


def frow(path: str, content: str | None, status: str = "ok") -> dict[str, Any]:
    return {"source_id": "s", "relative_path": path, "content_id": content, "status": status}


def nsfw_extra(p: tuple[float, ...], labels: tuple[str, ...] = ("sfw", "nsfw")) -> str:
    return json.dumps({"labels": list(labels), "p": list(p)})


def test_the_join_combines_silver_files_features_and_scores() -> None:
    got = join_soft_data(
        [srow("a", "blur", "severe"), srow("a", "watermark", "none"), srow("b", "blur", "none", "test")],
        [{"source_id": "s", "relative_path": "c", "split": "dev"}],
        [frow("a", "ca"), frow("b", "cb"), frow("c", "cc")],
        {
            "ca": {"blur_lap": 0.5, "bytes_per_pixel": 0.25},
            "cb": {"blur_lap": float("nan"), "bytes_per_pixel": 1.0},
        },
        {
            "iqa": {"ca": (0.4, None)},
            "watermark_p": {"cb": (0.9, None)},
            "nsfw_level": {"ca": (0.0, nsfw_extra((0.2, 0.8)))},
        },
    )
    by = {i.content_id: i for i in got.images}
    assert got.nsfw_labels == ("sfw", "nsfw") and by["ca"].nsfw_label == "nsfw"
    assert dict(by["ca"].values) == {"lap_fixed": 0.5, "bytes_per_pixel": 0.25, "iqa": 0.4}
    assert dict(by["cb"].values) == {
        "bytes_per_pixel": 1.0,
        "watermark_p": 0.9,
    }  # a non-finite value is absent
    assert dict(by["ca"].labels) == {"blur": "severe", "watermark": "none"} and by["cb"].split == "test"
    assert (
        dict(by["cc"].labels) == {} and got.counts["occurrences"] == 3
    )  # a review-item-only image is asked, unlabelled


def test_the_join_counts_what_it_drops_and_never_makes_a_negative_of_it() -> None:
    got = join_soft_data(
        [
            srow("a", "blur", "none"),
            srow("b", "blur", "none"),
            srow("c", "blur", "severe"),
            srow("d", "blur", "none"),
        ],
        [],
        [frow("a", "x"), frow("b", "x"), frow("c", None, "decode_failed"), frow("d", "y")],
        {},
        {},
    )
    assert [i.content_id for i in got.images] == ["x", "y"]
    assert (got.counts["not_decoded"], got.counts["duplicate_content"], got.counts["without_features"]) == (
        1,
        1,
        2,
    )
    clash = join_soft_data(
        [srow("a", "blur", "none"), srow("b", "blur", "severe")], [], [frow("a", "x"), frow("b", "x")], {}, {}
    )
    assert (
        dict(clash.images[0].labels) == {} and clash.counts["conflicting_labels"] == 1
    )  # two copies disagree: no label


def test_the_join_refuses_what_it_cannot_place() -> None:
    with pytest.raises(FitInputError, match="no row for"):
        join_soft_data([srow("a", "blur", "none")], [], [], {}, {})
    with pytest.raises(FitInputError, match="both split sides"):
        join_soft_data(
            [srow("a", "blur", "none"), srow("b", "blur", "none", "test")],
            [],
            [frow("a", "x"), frow("b", "x")],
            {},
            {},
        )
    with pytest.raises(FitInputError, match="NSFW labels"):
        join_soft_data(
            [srow("a", "blur", "none"), srow("b", "blur", "none")],
            [],
            [frow("a", "x"), frow("b", "y")],
            {},
            {
                "nsfw_level": {
                    "x": (0.0, nsfw_extra((0.5, 0.5))),
                    "y": (0.0, nsfw_extra((0.5, 0.5), ("a", "b"))),
                }
            },
        )


def test_the_nsfw_label_is_the_largest_probability_the_first_on_a_tie() -> None:
    assert argmax_label(nsfw_extra((0.2, 0.8)), "c") == (("sfw", "nsfw"), "nsfw")
    assert argmax_label(nsfw_extra((0.5, 0.5)), "c")[1] == "sfw"
    for bad in (
        None,
        "not json",
        json.dumps({"labels": ["a"], "p": [0.1, 0.9]}),
        json.dumps({"labels": [], "p": []}),
    ):
        with pytest.raises(FitInputError, match="nsfw_level"):
            argmax_label(bad, "c")


def test_the_scorers_to_keep_apart_from_the_teacher_are_the_enabled_fits_models() -> None:
    models = {
        "iqa": "m-iqa",
        "watermark_p": "m-wm",
        "nsfw_level": "m-nsfw",
        "nudenet_explicit": "m-nude",
        "other": "x",
    }
    assert scorer_models(soft_settings(), models) == ["m-iqa", "m-nsfw", "m-nude", "m-wm"]
    off = soft_settings(**{"filters.nsfw.enabled": False, "filters.watermark.enabled": False})
    assert scorer_models(off, models) == ["m-iqa"]
    assert scorer_models(soft_settings(**{"filters.blur.signals": ["lap_fixed"]}), {"iqa": "m-iqa"}) == []


def test_the_silver_info_names_the_teacher_prompt_and_check() -> None:
    tables = SilverTables(
        "s1",
        [srow("a", "blur", "none")],
        [],
        {
            "teacher": {"annotator": "x"},
            "prompt_id": "p",
            "prompt_hash": "h",
            "schema_id": "s",
            "parts": ["l1"],
            "candidates": 3,
        },
    )
    info = silver_info(tables, SoftData((), None, {"occurrences": 1}))
    assert (info["run_id"], info["prompt_hash"], info["gold_check"], info["labels"]) == ("s1", "h", ["l1"], 1)


# ---- experiments: resume ------------------------------------------------------------------------------------------------
def soft_world() -> FitInputs:
    """Blur, compression, watermark and NSFW images in one population (no technical, health or dedup data)."""
    blur = [replace(i, values={**i.values}) for i in share_world().images]
    comp = [
        image(
            i.split,
            "c" + i.content_id,
            scores={"bytes_per_pixel": i.values["lap_fixed"]},
            compression=i.labels["blur"],
        )
        for i in blur
    ]
    imgs = (
        list(blur)
        + comp
        + list(wm_world().images)
        + list(
            nsfw_world(
                {
                    "sfw": [("neutral", 20)],
                    "suggestive": [("medium", 10)],
                    "explicit": [("high", 10)],
                    "mixed": [("neutral", 5), ("high", 5)],
                }
            ).images
        )
    )
    info = {**INFO, "silver": dict(SILVER)}
    return FitInputs(None, None, None, info, soft=data(imgs, ("sfw", "suggestive", "explicit", "mixed")))


def ss(**over: Any) -> Any:
    flag_only = {"filters.nsfw.actions": {"nsfw_suggestive": "flag", "nsfw_explicit": "flag"}}
    targets = {
        f"fit.precision_min.{f}": 1.0
        for f in ("blur", "compression", "watermark_slight", "watermark_medium", "watermark_obvious")
    }
    return soft_settings(**{**flag_only, **targets, **over})


def test_the_soft_experiments_follow_the_gold_ones_in_the_documented_order(project: Path) -> None:
    store = fit_open_store(project)
    try:
        results, resumed = run_experiments(store, fit_settings(), soft_world(), ss())
    finally:
        store.close("run-1")
    assert [r.name for r in results if r.name.startswith("soft.")] == list(SOFT_NAMES)
    assert resumed == [] and results[-1].name == "soft.nsfw_nudenet"
    status = {r.name: r.status for r in results}
    assert status["soft.blur"] == status["soft.compression"] == status["soft.watermark"] == FITTED
    assert status["soft.nsfw_level_map"] == FITTED


def test_a_rerun_resumes_the_soft_fits_and_only_their_own_inputs_recompute(project: Path) -> None:
    store = fit_open_store(project)
    try:
        first, _ = run_experiments(store, fit_settings(), soft_world(), ss())
        again, resumed = run_experiments(store, fit_settings(), soft_world(), ss())
        assert sorted(resumed) == ["soft.blur", "soft.compression", "soft.nsfw", "soft.watermark"]
        assert [r.to_json(full=True) for r in again] == [r.to_json(full=True) for r in first]
        _, after_target = run_experiments(
            store, fit_settings(), soft_world(), ss(**{"fit.precision_min.blur": 0.9})
        )
        assert after_target == []  # the precision targets are in the stage hash
        changed = soft_world()
        assert changed.soft is not None
        extra = SoftImage("dev", "cx", {"watermark_p": 0.99}, None, {"watermark": "obvious"})
        changed.soft = SoftData((*changed.soft.images, extra), changed.soft.nsfw_labels, {})
        _, after_data = run_experiments(store, fit_settings(), changed, ss())
        assert (
            after_data == []
        )  # the four fits share one digest of the extracted rows: any new image recomputes all
        other_teacher = soft_world()
        other_teacher.info["silver"] = {**SILVER, "prompt_hash": "ph-2"}
        assert (
            sorted(run_experiments(store, fit_settings(), other_teacher, ss())[1]) == []
        )  # another prompt: all again
    finally:
        store.close("run-1")


def test_the_silver_data_and_the_soft_settings_come_together_or_not_at_all(project: Path) -> None:
    store = fit_open_store(project)
    try:
        with pytest.raises(FitError, match="together"):
            run_experiments(store, fit_settings(), soft_world())
        gold_only = FitInputs(None, None, None, dict(INFO))
        with pytest.raises(FitError, match="together"):
            run_experiments(store, fit_settings(), gold_only, ss())
    finally:
        store.close("run-1")


# ---- run_fit: report, overlay, reload ---------------------------------------------------------------------------------------
def test_run_fit_with_a_silver_run_writes_the_provenance_and_an_overlay_the_profile_loads(
    project: Path, configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        fit_run, "load_inputs", lambda store, config, ids: FitInputs(None, None, None, dict(INFO))
    )
    tables = SilverTables("s1", [srow("a", "blur", "none")], [], {})
    monkeypatch.setattr(fit_run, "read_silver", lambda store, run_id: tables)
    monkeypatch.setattr(SoftSettings, "from_config", classmethod(lambda cls, config: ss()))
    inputs = soft_world()
    monkeypatch.setattr(fit_run, "load_soft_inputs", lambda *args: (inputs.soft, dict(SILVER)))
    overlay = configs / "curation.dev.fitted.yaml"
    store = fit_open_store(project)
    try:
        report = run_fit(
            store,
            StubConfig(),
            fit_settings(),
            ["sc-b"],
            project_root=project,
            run_id="r2",
            overlay=overlay,
            silver_run="s1",
        )
    finally:
        store.close("run-1")
    md = (project / "evidence" / "fit" / "r2" / REPORT_MD).read_text(encoding="utf-8")
    for needle in (
        "vlm:local:model-a",
        "model-a",
        "ph-1",
        "teacher_label_v0",
        "concept recall on gold",
        "R-007",
    ):
        assert needle in md, needle
    # R-004: the NSFW label map reaches the page with the interval of every label share, before the map is adopted
    row = next(
        line for line in md.splitlines() if line.startswith("| label_suggestive_share_nsfw_suggestive | dev")
    )
    assert "| 10 / 10 |" in row and row.rstrip().endswith(
        "[0.7225, 1.0000] |"
    )  # Wilson 95% of ten out of ten
    assert {"filters.blur.threshold", "filters.compression.threshold", "filters.watermark.slight_min"} <= set(
        report.overlay_values
    )
    assert report.overlay_values[KEY] == share_for(10, 40)
    record = json.loads((project / "evidence" / "fit" / "r2" / REPORT_JSON).read_text(encoding="utf-8"))
    assert record["values"]["filters.nsfw.level_map"]["explicit"] == "nsfw_explicit"
    loaded = thaw(load_profile(overlay, project_root=project).values)
    assert loaded["filters"]["blur"]["threshold"] == report.overlay_values[KEY]
    assert loaded["filters"]["nsfw"]["level_map"] == report.overlay_values["filters.nsfw.level_map"]
    assert loaded["filters"]["watermark"]["slight_min"] < loaded["filters"]["watermark"]["medium_min"]


def test_a_teacher_of_a_scorers_family_stops_the_fit_before_any_value_is_written(
    project: Path, configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        fit_run, "load_inputs", lambda store, config, ids: FitInputs(None, None, None, dict(INFO))
    )
    monkeypatch.setattr(
        fit_run, "read_silver", lambda store, run_id: SilverTables("s1", [srow("a", "blur", "none")], [], {})
    )
    monkeypatch.setattr(SoftSettings, "from_config", classmethod(lambda cls, config: ss()))

    def refuse(*args: Any) -> Any:
        raise SameFamilyError("the teacher is of the scorer's family (R-007)")

    monkeypatch.setattr(fit_run, "load_soft_inputs", refuse)
    overlay = configs / "curation.dev.fitted.yaml"
    before = overlay.read_bytes()
    store = fit_open_store(project)
    try:
        with pytest.raises(SameFamilyError):
            run_fit(
                store,
                StubConfig(),
                fit_settings(),
                ["sc-b"],
                project_root=project,
                run_id="r3",
                overlay=overlay,
                silver_run="s1",
            )
    finally:
        store.close("run-1")
    assert overlay.read_bytes() == before and not (project / "evidence" / "fit" / "r3").exists()


def test_the_soft_values_load_back_through_the_real_profile(project: Path, configs: Path) -> None:
    """The overlay writer feeds the values of every soft fit to the real validator: a share, three rising watermark cuts, a
    label map and the two NudeNet cuts all pass it."""
    store = fit_open_store(project)
    try:
        results, _ = run_experiments(store, fit_settings(), soft_world(), ss())
    finally:
        store.close("run-1")
    overlay = configs / "curation.dev.fitted.yaml"
    values = write_overlay(overlay, project, results, [evidence_file(project, results)])
    loaded = thaw(load_profile(overlay, project_root=project).values)
    wm = loaded["filters"]["watermark"]
    assert (wm["slight_min"], wm["medium_min"], wm["obvious_min"]) == (0.2, 0.4, 0.7)
    assert (
        "filters.nsfw.nudenet_cuts.suggestive" not in values
    )  # the double holds no NudeNet scores: sentinels stay
    assert set(values) >= {
        "filters.blur.threshold",
        "filters.compression.threshold",
        "filters.nsfw.level_map",
    }
