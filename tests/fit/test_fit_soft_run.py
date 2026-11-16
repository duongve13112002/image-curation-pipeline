"""The silver-label fits end to end on labelled doubles: the pure join of the silver tables to the stage tables, the
resumable experiments, the evidence report with the teacher's provenance and the overlay reloaded by the real profile.

The stage readers are doubles (`load_soft_inputs` is replaced by synthetic tables); the store, the shard state files, the
report files, the overlay rewrite and the profile reload are real."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import pytest
from soft_helpers import data, image, soft_settings
from test_fit_run import INFO, StubConfig, evidence_file
from test_fit_soft_fits import FLAG_ONLY, KEY, LABELS, PLAN, band_world, nsfw_world, share_world, wm_world

from curation.fit import FitError
from curation.fit import run as fit_run
from curation.fit.errors import FitInputError
from curation.fit.evidence import REPORT_JSON, REPORT_MD
from curation.fit.inputs import FitInputs
from curation.fit.overlay import write_overlay
from curation.fit.result import FITTED, FitResult, metric, not_run
from curation.fit.run import run_experiments, run_fit
from curation.fit.soft import SOFT_NAMES, SoftData, SoftImage, share_for
from curation.fit.soft_inputs import argmax_label, join_soft_data, scorer_models, silver_info
from curation.fit.soft_settings import SoftSettings
from curation.ground_truth.errors import SameFamilyError
from curation.ground_truth.silver import SilverTables
from curation.profile import load_profile, thaw
from curation.storage.keys import shard_id_for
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


# ---- a changed fit rule never resumes an older rule's result (F5) -------------------------------------------------------------
def legacy_inputs() -> FitInputs:
    """The band fixture and the NSFW fixture in one population, with the info of an accepted silver run."""
    soft = data([*band_world().images, *nsfw_world(PLAN).images], LABELS)
    return FitInputs(None, None, None, {**INFO, "silver": dict(SILVER)}, soft=soft)


def legacy_settings() -> SoftSettings:
    return soft_settings(**FLAG_ONLY, **{"fit.precision_min.watermark_slight": 0.75})


def legacy_results() -> dict[str, list[FitResult]]:
    """What the fits of commit 3b0e624 computed on `legacy_inputs` with `legacy_settings` (recorded by running that
    commit's `fit/soft.py` in a scratch copy): cuts of cumulative sets (slight 0.07 measured 40 of 53 where the emitted band
    is 10 of 23) and a level map with no metrics. A recorded historical result, not a double of current behaviour."""
    cuts = {
        "filters.watermark.slight_min": 0.07,
        "filters.watermark.medium_min": 0.37,
        "filters.watermark.obvious_min": 0.58,
    }
    precision = (("slight", 40, 53), ("medium", 30, 33), ("obvious", 20, 22))
    metrics = tuple(
        metric(f"watermark_{level}_precision", split, k, n, "wilson", 0.95)
        for level, k, n in precision
        for split in ("dev", "test")
    )
    watermark = FitResult(
        "soft.watermark",
        FITTED,
        "loosest cut per level on dev that reaches its precision target, confirmed on test: "
        "watermark_slight 0.07, watermark_medium 0.37, watermark_obvious 0.58",
        values=cuts,
        metrics=metrics,
    )
    level_map = {
        "sfw": "none",
        "suggestive": "nsfw_suggestive",
        "explicit": "nsfw_explicit",
        "mixed": "review",
    }
    nsfw = [
        FitResult(
            "soft.nsfw_level_map",
            FITTED,
            "per model label: ...",
            values={"filters.nsfw.level_map": level_map},
        ),
        not_run("soft.nsfw_nudenet", "no asked image has a `nudenet_suggestive` row"),
    ]
    return {"soft.watermark": [watermark], "soft.nsfw": nsfw}


def commit_as_fit_1(
    store: Any, name: str, results: list[FitResult], settings: SoftSettings, inputs: FitInputs
) -> None:
    """Commit `results` under the identity 3b0e624 wrote: `fit-1`, the experiment name and the settings view, with no fit-rule
    revision. The real store and the real state files; only the identity formula is the old one."""
    assert inputs.soft is not None
    silver_id = {k: inputs.info["silver"][k] for k in ("run_id", "teacher", "prompt_hash")}
    digest = {
        "images": [asdict(i) for i in inputs.soft.images],
        "nsfw_labels": inputs.soft.nsfw_labels,
        "silver": silver_id,
    }
    stage_hash = fit_run._digest("fit-1", name, settings.view())
    input_digest = fit_run._digest("fit-1", name, digest)
    body = json.dumps([r.to_json(full=True) for r in results], ensure_ascii=False, sort_keys=True).encode(
        "utf-8"
    )
    with store.shard_writer(fit_run.STAGE, shard_id_for(name), stage_hash, input_digest) as writer:
        writer.write_bytes(fit_run.RESULTS_FILE, body)


def test_results_committed_by_the_earlier_rules_are_recomputed_not_resumed(project: Path) -> None:
    inputs, settings = legacy_inputs(), legacy_settings()
    store = fit_open_store(project)
    try:
        for name, results in legacy_results().items():
            commit_as_fit_1(store, name, results, settings, inputs)
        results, resumed = run_experiments(store, fit_settings(), inputs, settings)
        assert "soft.watermark" not in resumed and "soft.nsfw" not in resumed
        by = {r.name: r for r in results}
        fresh = by["soft.watermark"]
        # the cuts of the cumulative sets (0.07, 0.37, 0.58) are not the ones the emitted bands support
        assert fresh.values != legacy_results()["soft.watermark"][0].values
        assert "emitted" in fresh.counts
        assert len(by["soft.nsfw_level_map"].metrics) > 0  # the earlier level map carried none
        again, resumed_again = run_experiments(store, fit_settings(), inputs, settings)
        assert sorted(resumed_again) == ["soft.blur", "soft.compression", "soft.nsfw", "soft.watermark"]
        assert [r.to_json(full=True) for r in again] == [r.to_json(full=True) for r in results]
    finally:
        store.close("run-1")


def test_a_fit_rule_revision_invalidates_only_its_own_experiment(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = fit_open_store(project)
    try:
        run_experiments(store, fit_settings(), soft_world(), ss())
        monkeypatch.setitem(
            fit_run.RULE_REVISIONS, "soft.watermark", fit_run.RULE_REVISIONS["soft.watermark"] + 1
        )
        _, resumed = run_experiments(store, fit_settings(), soft_world(), ss())
        assert sorted(resumed) == ["soft.blur", "soft.compression", "soft.nsfw"]
    finally:
        store.close("run-1")


def test_every_experiment_declares_a_fit_rule_revision_and_an_unknown_one_is_refused(project: Path) -> None:
    assert set(fit_run.RULE_REVISIONS) == {
        "technical",
        "health",
        "dedup",
        *(f"soft.{n}" for n in ("blur", "compression", "watermark", "nsfw")),
        "router",  # T-022b
        "external",  # T-CANDEXT
        "vlm",
    }
    store = fit_open_store(project)
    try:
        with pytest.raises(FitError, match="RULE_REVISIONS"):
            fit_run._experiment(store, {}, "soft.invented", {}, lambda: [], {})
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
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        fit_run, "load_inputs", lambda store, config, ids: FitInputs(None, None, None, dict(INFO))
    )
    tables = SilverTables("s1", [srow("a", "blur", "none")], [], {})
    monkeypatch.setattr(fit_run, "read_silver", lambda store, run_id: tables)
    monkeypatch.setattr(SoftSettings, "from_config", classmethod(lambda cls, config: ss()))
    inputs = soft_world()
    monkeypatch.setattr(fit_run, "load_soft_inputs", lambda *args: (inputs.soft, dict(SILVER)))
    overlay = unfitted / "curation.dev.fitted.yaml"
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
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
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
    overlay = unfitted / "curation.dev.fitted.yaml"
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


def agent_run(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch, flag: bool, run_id: str
) -> tuple[dict[str, Any], str]:
    """`run_fit` with the doubles of the silver test and a labelled double of the agent-label table (T-022c)."""
    from curation.ground_truth.silver_agent_labels import AgentLabels

    seen: dict[str, Any] = {}
    labels = AgentLabels(
        "s1",
        [],
        [],
        {
            "judges": [{"agent": "J", "model": "m"}],
            "excluded": {"unsure": 1},
            "not_exported": 0,
            "input_digest": "d",
        },
    )
    monkeypatch.setattr(
        fit_run, "load_inputs", lambda store, config, ids: FitInputs(None, None, None, dict(INFO))
    )
    monkeypatch.setattr(
        fit_run, "read_silver", lambda store, run_id: SilverTables("s1", [srow("a", "blur", "none")], [], {})
    )
    monkeypatch.setattr(SoftSettings, "from_config", classmethod(lambda cls, config: ss()))
    monkeypatch.setattr(fit_run, "read_agent_labels", lambda store, rid: seen.setdefault("read", labels))
    inputs = soft_world()

    def load(store: Any, config: Any, ids: Any, tables: Any, settings: Any, agent: Any = None) -> Any:
        seen["agent"] = agent
        info = dict(SILVER)
        if agent is not None:
            info["agent_labels"] = {
                "labels": 3,
                "excluded": dict(agent.record["excluded"]),
                "judges": agent.record["judges"],
            }
        return inputs.soft, info

    monkeypatch.setattr(fit_run, "load_soft_inputs", load)
    store = fit_open_store(project)
    try:
        run_fit(
            store,
            StubConfig(),
            fit_settings(),
            ["sc-b"],
            project_root=project,
            run_id=run_id,
            overlay=unfitted / "curation.dev.fitted.yaml",
            silver_run="s1",
            silver_agent_labels=flag,
        )
    finally:
        store.close("run-1")
    return seen, (project / "evidence" / "fit" / run_id / REPORT_MD).read_text(encoding="utf-8")


def test_the_agent_labels_are_joined_only_when_asked_and_the_report_says_so(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen, md = agent_run(project, unfitted, monkeypatch, False, "r4")
    assert "read" not in seen and seen["agent"] is None and "Agent labels joined" not in md
    seen, md = agent_run(project, unfitted, monkeypatch, True, "r5")
    assert seen["agent"] is seen["read"]
    assert "Agent labels joined (R-007): 3 judged fields became labels" in md and '"unsure": 1' in md


def test_asking_for_agent_labels_without_a_silver_run_is_refused(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        fit_run, "load_inputs", lambda store, config, ids: FitInputs(None, None, None, dict(INFO))
    )
    store = fit_open_store(project)
    try:
        with pytest.raises(FitError, match="name it with --silver-run"):
            run_fit(
                store,
                StubConfig(),
                fit_settings(),
                ["sc-b"],
                project_root=project,
                run_id="r6",
                overlay=unfitted / "curation.dev.fitted.yaml",
                silver_agent_labels=True,
            )
    finally:
        store.close("run-1")


def test_the_soft_values_load_back_through_the_real_profile(project: Path, unfitted: Path) -> None:
    """The overlay writer feeds the values of every soft fit to the real validator: a share, three rising watermark cuts, a
    label map and the two NudeNet cuts all pass it."""
    store = fit_open_store(project)
    try:
        results, _ = run_experiments(store, fit_settings(), soft_world(), ss())
    finally:
        store.close("run-1")
    overlay = unfitted / "curation.dev.fitted.yaml"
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
