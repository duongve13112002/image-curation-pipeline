"""The S6 and S7/S8 fits (T-022b) on seeded synthetic worlds: labels, calibrators, cuts, artifacts read back by the real
readers, resume and rule revisions, refusal paths. Labelled doubles only: no stage ran, no model was called."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from cal_helpers import ROLES, cal_settings, cal_values, router_world, vlm_world
from hypothesis import given
from hypothesis import strategies as st

import curation.fit.run as fit_run
from curation.fit.artifacts import (
    CALIBRATOR_ARTIFACTS,
    Written,
    collect_document,
    info_with_hashes,
    planned_artifact_hashes,
    write_artifacts,
)
from curation.fit.cal_cuts import recall_cut
from curation.fit.cal_inputs import CalData
from curation.fit.cal_settings import CalSettings
from curation.fit.errors import FitConfigError, FitError, FitInputError
from curation.fit.inputs import FitInputs
from curation.fit.pairs import (
    ImageTruth,
    calibration_key_of,
    label_concept,
    label_keyword,
    router_pairs,
    truth_of,
    vlm_rows,
)
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED
from curation.fit.router import NAMES as ROUTER_NAMES
from curation.fit.router import fit_router
from curation.fit.run import run_experiments
from curation.fit.vlm import NAMES as VLM_NAMES
from curation.fit.vlm import fit_vlm
from curation.router.calibrator import load_calibrator
from curation.router.errors import CalibratorError
from curation.storage import ObjectNotFound
from curation.vlm.stage_calibration import load_calibration
from fit_helpers import fit_open_store, fit_settings

INFO = {"embedding_model_id": "emb-1"}


def by_name(results: list[Any]) -> dict[str, Any]:
    return {r.name: r for r in results}


# ---- labels ------------------------------------------------------------------------------------------------------
T = ImageTruth("dev", "dogs", frozenset({"dog", "puppy"}), frozenset({"park"}))


@pytest.mark.parametrize(
    ("keywords", "expected"),
    [
        (["dog"], True),
        (["dog", "puppy"], True),
        (["cat"], False),
        (["dog", "cat"], None),
        (["park"], None),
        (["dog", "park"], None),
        ([], None),
    ],
)
def test_a_concept_is_present_unknown_or_a_construction_negative(
    keywords: list[str], expected: bool | None
) -> None:
    assert label_concept(keywords, T) is expected


def test_a_keyword_is_present_unknown_or_a_construction_negative() -> None:
    assert (label_keyword("dog", T), label_keyword("park", T), label_keyword("cat", T)) == (True, None, False)


def _label(
    rel: str,
    tags: list[str],
    *,
    certainty: str = "gold_exact",
    unknown: list[str] | None = None,
    split: str = "dev",
) -> dict[str, Any]:
    return {
        "occurrence_id": {"source_id": "s", "relative_path": rel},
        "tier": "gold",
        "annotator": "user",
        "label_certainty": certainty,
        "split": split,
        "known_present_tags": tags,
        "expected_tags": tags,
        "unknown_tags": unknown or [],
    }


def _file(rel: str, content: str | None, status: str = "ok") -> dict[str, Any]:
    return {"source_id": "s", "relative_path": rel, "folder": "dogs", "content_id": content, "status": status}


def test_the_truth_of_a_scenario_keeps_gold_and_counts_what_it_drops() -> None:
    labels = [
        _label("a", ["dog"]),
        _label("b", ["dog"], certainty="construction_only"),
        _label("c", ["dog"]),
        _label("d", ["x"]),
        _label("e", ["dog"]),
    ]
    files = [
        _file("a", "ca"),
        _file("b", "cb"),
        _file("c", None, "undecodable"),
        _file("d", "cd"),
        _file("e", "cd"),
    ]
    truth, counts = truth_of("s", labels, files)
    assert sorted(truth) == ["ca"] and counts == {"not_decoded": 1, "conflicting_labels": 1, "images": 1}
    with pytest.raises(FitInputError, match="no row"):
        truth_of("s", [_label("zz", ["dog"])], files)


def concept_rows() -> list[dict[str, Any]]:
    return [
        {"concept_ordinal": i, "folder": f, "keywords": k}
        for i, (f, k) in enumerate([("dogs", ["dog"]), ("cats", ["cat"]), ("cars", ["car"])])
    ]


def score_row(content: str) -> dict[str, Any]:
    return {
        "content_id": content,
        "own_concept_ids": [0],
        "own_rank": [1],
        "own_z": [3.0],
        "own_margin": [0.2],
        "proto_cos_own": [None],
        "topk_concept_ids": [0, 1, 2],
        "topk_scores": [0.9, 0.5, 0.1],
        "topk_z": [3.0, 1.0, None],
    }


def test_router_pairs_hand_the_calibrator_the_features_s6_builds() -> None:
    truth = {"c1": ImageTruth("dev", "dogs", frozenset({"dog"}), frozenset())}
    kw = [{"content_id": "c1", "concept_ordinal": 1, "keyword_index": 0, "rank": 4, "z": None}]
    pairs, counts = router_pairs(
        "s",
        truth,
        concept_rows(),
        [score_row("c1"), score_row("c1"), score_row("nolabel")],
        kw,
        features=["rank_fraction", "z", "margin", "proto_cos", "is_own"],
        keyword_features=["rank_fraction", "z", "is_own"],
        top_k=2,
        n_keyword_texts=8,
    )
    own, cand, keyword = pairs
    assert (own.role, own.label, own.ordinal) == ("own", True, 0)
    assert (
        own.features[:3] == pytest.approx((1 / 3, 3.0, 0.2))
        and math.isnan(own.features[3])
        and own.features[4] == 1.0
        and own.proto is None
    )
    assert (cand.role, cand.label, cand.ordinal, cand.features[0]) == (
        "candidate",
        False,
        1,
        2 / 3,
    )  # top_k 2: ids 0 and 1, own skipped
    assert math.isnan(cand.features[2])  # the margin needs the next score, which top_k 2 cuts off (as in S6)
    assert (keyword.head, keyword.label, keyword.features[0]) == ("keyword", False, 0.5) and math.isnan(
        keyword.features[1]
    )
    assert counts["scored_without_label"] == 1 and counts["pairs"] == 3


# ---- the router fit -------------------------------------------------------------------------------------------------
def test_the_router_fit_writes_a_calibrator_the_reader_loads_and_limits_inside_the_bands(
    project: Path,
) -> None:
    s = cal_settings(vlm=False)
    results = by_name(fit_router(s, router_world(), INFO))
    assert list(results) == list(ROUTER_NAMES)
    cal = results["router.calibrator"]
    assert (
        cal.status == FITTED
        and cal.values
        == {"router.calibrator.kind": "logistic", "router.calibrator.artifact": "router_cal.json"}
        and "router_cal.json" in cal.artifacts
    )
    assert any("no calibrator-family comparison" in n for n in cal.notes) and any(
        "ASSUMPTION" in n or "construction negatives" in n for n in cal.notes
    )
    assert cal.counts["concept"]["test_ece"] <= s.ece_max and "reliability_router_concept_test" in cal.tables
    present, absent = results["router.present"], results["router.absent"]
    assert present.status == FITTED and absent.status == FITTED
    assert absent.values["router.absent_p_max"] < present.values["router.present_p_min"]
    assert 0 <= absent.values["router.absent_proto_cos_max"] <= 1
    store = fit_open_store(project)
    try:
        written = write_artifacts(
            store, list(results.values()), s, "run-7", "evidence/fit/run-7/fit_evidence.md"
        )
        assert written.names == ["router_cal.json"]
        on_disk = json.loads(store.backend.read("router_cal.json"))
        assert written.sha256 == {
            "router_cal.json": on_disk["sha256"]
        }  # the hash the record will cite (T-CANDEXT F6)
        # RR1: the overlay is planned before the file is written, so the hash must be known beforehand and be the same
        planned = planned_artifact_hashes(
            list(results.values()), "run-7", "evidence/fit/run-7/fit_evidence.md"
        )
        assert planned == written.sha256
        assert planned != planned_artifact_hashes(
            list(results.values()), "run-8", "evidence/fit/run-8/fit_evidence.md"
        )  # another run id writes another hash, so a refit always replaces the scale
        assert info_with_hashes({"a": 1}, written) == {"a": 1, CALIBRATOR_ARTIFACTS: written.sha256}
        assert info_with_hashes({"a": 1}, None) == {"a": 1} == info_with_hashes({"a": 1}, Written([], []))
        shape = type(
            "S",
            (),
            {
                "kind": "logistic",
                "features": tuple(s.features),
                "keyword_features": tuple(s.keyword_features),
                "artifact": "router_cal.json",
            },
        )()
        loaded = load_calibrator(store, shape, model_id="emb-1")
        rows = [r for r in router_world() if r.head == "concept"][:30]
        x = np.array([r.features for r in rows])
        assert loaded.fit_id == "run-7"
        mine = np.array(_predict(cal, rows, s))
        assert np.allclose(
            loaded.concept.predict(x), mine, atol=1e-9
        )  # the fit's probabilities are the reader's
        with pytest.raises(CalibratorError, match="embedding"):
            load_calibrator(store, shape, model_id="other-model")
    finally:
        store.close("run-1")


def _predict(cal: Any, rows: list[Any], s: CalSettings) -> list[float]:
    from curation.fit.router import HeadFit

    doc = cal.artifacts["router_cal.json"]["heads"]["concept"]
    head = HeadFit(tuple(doc["features"]), doc["fill"], tuple(doc["coef"]), doc["intercept"], None, True)  # type: ignore[arg-type]
    return [float(v) for v in head.predict(rows)]


def test_a_calibrator_that_fails_the_test_split_bound_is_not_run_and_nothing_follows() -> None:
    results = by_name(
        fit_router(cal_settings(vlm=False, **{"fit.calibration.ece_max": 1e-6}), router_world(), INFO)
    )
    assert results["router.calibrator"].status == NOT_RUN and "ece_max" in results["router.calibrator"].reason
    assert not results["router.calibrator"].artifacts and all(
        r.status == NOT_RUN and not r.values for r in results.values()
    )
    assert all(
        "calibrator was not fitted" in r.reason for n, r in results.items() if n != "router.calibrator"
    )


def test_too_few_items_or_an_all_null_feature_keep_the_sentinels() -> None:
    few = [r for r in router_world() if r.role != "candidate" or r.label][:25]
    assert by_name(fit_router(cal_settings(vlm=False), few, INFO))["router.calibrator"].status == NOT_RUN
    no_proto = [
        type(r)(**{**r.__dict__, "features": (*r.features[:2], math.nan, math.nan, r.features[4])})
        if r.head == "concept"
        else r
        for r in router_world()
    ]
    res = by_name(fit_router(cal_settings(vlm=False), no_proto, INFO))["router.calibrator"]
    assert res.status == NOT_RUN and "no fill value" in res.reason


def test_the_absent_limit_is_not_run_when_the_second_signal_has_too_few_present_pairs() -> None:
    world = [
        r
        for r in router_world()
        if not (r.role == "own" and r.proto is not None) or r.split == "dev" and r.content_id.endswith("0")
    ]
    res = by_name(fit_router(cal_settings(vlm=False), world, INFO))
    assert res["router.absent"].status == NOT_RUN


@given(
    st.lists(st.tuples(st.floats(0, 1, allow_nan=False), st.booleans()), min_size=3, max_size=40),
    st.booleans(),
)
def test_the_recall_cut_equals_a_brute_force_search_and_always_keeps_the_target(
    points: list[tuple[float, bool]], below: bool
) -> None:
    s = cal_settings(vlm=False)
    cut = recall_cut(points, points, below=below, s=s)
    pos = [v for v, label in points if label]
    if not pos:
        assert cut.reason
        return
    allowed = math.floor((1 - s.recall_target) * len(pos) + 1e-9)

    def lost(c: float) -> int:
        return sum(1 for v in pos if (v <= c if below else v < c))

    feasible = [c for c in sorted({v for v, _ in points}) if lost(c) <= allowed]
    if below:
        assert (cut.reason != "") == (not feasible)
        if feasible:
            assert cut.value == max(feasible) and lost(cut.value) <= allowed
    else:
        assert cut.value == max(feasible) and lost(cut.value) <= allowed


# ---- the VLM fit ----------------------------------------------------------------------------------------------------
def test_the_vlm_fit_writes_one_entry_per_key_the_stage_reader_loads_and_the_limits(project: Path) -> None:
    s = cal_settings(router=False)
    results = by_name(fit_vlm(s, vlm_world(), ROLES, {}))
    assert list(results) == list(VLM_NAMES)
    cal = results["vlm.calibration"]
    assert cal.status == FITTED and cal.values == {"vlm.stage.calibration_artifact": "vlm_cal.json"}
    entries = cal.artifacts["vlm_cal.json"]["entries"]
    assert (
        len(entries) == 2
        and {e["key"]["prompt_id"] for e in entries} == {"p-scorer", "p-keyword"}
        and {e["key"]["scoring_mode"] for e in entries} == {"score_first_token"}
    )
    keyword, present, absent = results["vlm.keyword"], results["vlm.present"], results["vlm.absent"]
    assert keyword.values["vlm.keyword_verification.form"] == "per_keyword_calls" and any(
        "only form with a contract" in n for n in keyword.notes
    )
    assert present.status == FITTED and absent.status == FITTED
    assert absent.values["decision.vlm_absent_p_max"] < present.values["decision.vlm_present_p_min"]
    store = fit_open_store(project)
    try:
        write_artifacts(store, list(results.values()), s, "run-8", "evidence/fit/run-8/fit_evidence.md")
        loaded = load_calibration(store, "vlm_cal.json")
        key = calibration_key_of(ROLES["scorer"], "score_first_token", "openai_compatible", "model-a")
        high, low = loaded.calibrate(key, 0.9), loaded.calibrate(key, 0.1)
        assert not loaded.collect and loaded.fit_id == "run-8"
        assert high is not None and low is not None and high > low
        assert (
            loaded.calibrate(("structured_answer", *key[1:]), 0.9) is None
        )  # another mode has no entry: never a neighbour's
    finally:
        store.close("run-1")


def test_two_answer_modes_are_two_keys_and_a_thin_mode_gets_no_entry() -> None:
    rows = vlm_world() + vlm_world(seed=4, mode="structured_answer", per_class=3)
    cal = by_name(fit_vlm(cal_settings(router=False), rows, ROLES, {}))["vlm.calibration"]
    modes = {e["key"]["scoring_mode"] for e in cal.artifacts["vlm_cal.json"]["entries"]}
    assert (
        modes == {"score_first_token"}
        and len(cal.counts["left_out"]) == 2
        and "minimum" in cal.counts["left_out"][0]
    )


def test_a_vlm_world_with_no_usable_key_is_not_run_with_the_reasons() -> None:
    res = by_name(fit_vlm(cal_settings(router=False), vlm_world(per_class=2), ROLES, {}))
    assert all(r.status == NOT_RUN and not r.values and not r.artifacts for r in res.values())
    assert "no key has an entry" in res["vlm.calibration"].reason


def test_a_mode_other_than_the_configured_one_never_receives_a_limit() -> None:
    rows = vlm_world(mode="structured_answer")
    res = by_name(fit_vlm(cal_settings(router=False), rows, ROLES, {}))
    assert (
        res["vlm.calibration"].status == FITTED
        and res["vlm.present"].status == NOT_RUN
        and "configured mode" in res["vlm.present"].reason
    )


def test_vlm_rows_refuse_a_calibrated_run_and_another_prompt_and_count_the_unlabelled() -> None:
    truth = {"s": {"c1": ImageTruth("dev", "dogs", frozenset({"dog"}), frozenset())}}
    kw = {("s", 0): ("dog",), ("s", 1): ("cat",)}

    def call(**over: Any) -> dict[str, Any]:
        return {
            "call_id": "k1",
            "source_id": "s",
            "content_id": "c1",
            "request_kind": "own",
            "concept_source_id": "s",
            "concept_ordinal": 0,
            "keyword_index": None,
            "prompt_id": "p-scorer",
            "scoring_mode": "score_first_token",
            "provider": "prov",
            "model_id": "m",
            "raw_p_present": 0.7,
            "p_present": None,
            **over,
        }

    rows, counts = vlm_rows(
        [call(), call(concept_ordinal=1), call(content_id="zz"), call(raw_p_present=None)], truth, kw, ROLES
    )
    assert (
        [(r.label, r.raw) for r in rows] == [(True, 0.7), (False, 0.7)]
        and counts["without_label"] == 1
        and counts["no_raw_probability"] == 1
    )
    with pytest.raises(FitInputError, match="not from a collection run"):
        vlm_rows([call(p_present=0.4)], truth, kw, ROLES)
    with pytest.raises(FitInputError, match="another prompt"):
        vlm_rows([call(prompt_id="other")], truth, kw, ROLES)


# ---- the run: resume, revisions, artifacts that never outlive a failed run ----------------------------------------------
def world_inputs() -> FitInputs:
    return FitInputs(
        None, None, None, dict(INFO), cal=CalData(pairs=router_world(), vlm=vlm_world(), roles=dict(ROLES))
    )


def test_a_rerun_resumes_and_a_new_rule_revision_or_setting_recomputes(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = fit_open_store(project)
    s = cal_settings()
    try:
        first, resumed = run_experiments(store, fit_settings(), world_inputs(), cal_settings=s)
        assert resumed == [] and [r.name for r in first if r.name.startswith(("router", "vlm"))] == [
            *ROUTER_NAMES,
            *VLM_NAMES,
        ]
        again, resumed = run_experiments(store, fit_settings(), world_inputs(), cal_settings=s)

        def body(rs: list[Any]) -> list[dict[str, Any]]:  # `data` is the run's info, refreshed on a resume
            return [{k: v for k, v in r.to_json(full=True).items() if k != "data"} for r in rs]

        assert sorted(resumed) == ["router", "vlm"] and body(again) == body(first)
        monkeypatch.setitem(fit_run.RULE_REVISIONS, "router", fit_run.RULE_REVISIONS["router"] + 1)
        assert run_experiments(store, fit_settings(), world_inputs(), cal_settings=s)[1] == ["vlm"]
        assert (
            run_experiments(
                store,
                fit_settings(),
                world_inputs(),
                cal_settings=cal_settings(**{"fit.calibration.l2": 2.0}),
            )[1]
            == []
        )
        with pytest.raises(FitError, match="together"):
            run_experiments(store, fit_settings(), world_inputs())
    finally:
        store.close("run-1")


def test_an_artifact_is_put_back_when_the_run_fails_after_writing_it(project: Path) -> None:
    store = fit_open_store(project)
    s = cal_settings(router=False)
    try:
        results = fit_vlm(s, vlm_world(), ROLES, {})
        old = collect_document(
            [calibration_key_of(ROLES["scorer"], "score_first_token", "openai_compatible", "model-a")]
        )
        from curation.router.artifact import canonical
        from curation.storage.base import write_bytes

        write_bytes(store.backend, "vlm_cal.json", canonical(old))
        written = write_artifacts(store, results, s, "run-9", "ev.md")
        assert not load_calibration(store, "vlm_cal.json").collect
        written.undo()
        assert load_calibration(store, "vlm_cal.json").collect  # the previous bytes are back
        store.backend.delete("vlm_cal.json")
        fresh = write_artifacts(store, results, s, "run-9", "ev.md")
        fresh.undo()
        with pytest.raises(ObjectNotFound):
            store.backend.read("vlm_cal.json")  # a file that did not exist before the run is gone again
    finally:
        store.close("run-1")


def test_a_bad_artifact_is_refused_by_the_reader_before_anything_is_written(project: Path) -> None:
    store = fit_open_store(project)
    s = cal_settings(router=False)
    try:
        good = fit_vlm(s, vlm_world(), ROLES, {})
        doc = good[0].artifacts["vlm_cal.json"]
        broken = type(good[0])(
            **{
                **good[0].__dict__,
                "artifacts": {"vlm_cal.json": {**doc, "entries": [doc["entries"][0], doc["entries"][0]]}},
            }
        )
        with pytest.raises(Exception, match="repeats the key"):
            write_artifacts(store, [broken], s, "run-9", "ev.md")
        with pytest.raises(ObjectNotFound):
            store.backend.read("vlm_cal.json")
    finally:
        store.close("run-1")


# ---- settings -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("dotted", "value"),
    [
        ("fit.calibration.l2", 0),
        ("fit.calibration.max_iter", 0),
        ("fit.calibration.tolerance", 0),
        ("fit.calibration.cv_folds", 1),
        ("fit.calibration.reliability_bins", 1),
        ("fit.calibration.ece_max", 0),
        ("fit.calibration.ece_max", 1.5),
        ("router.precision_target", "ask_user"),
        ("router.calibrator.artifact", "a/b.json"),
        ("router.calibrator.features", ["z", "z"]),
        ("fit.vlm_precision_min.present", 0),
        ("vlm.stage.calibration_artifact", ".."),
    ],
)
def test_a_bad_calibration_setting_is_refused_with_its_key(dotted: str, value: Any) -> None:
    with pytest.raises(FitConfigError, match=dotted.split(".")[-1]):
        CalSettings.from_values(cal_values(**{dotted: value}), router=True, vlm=True)


def test_the_router_and_vlm_targets_are_read_only_by_the_fit_that_needs_them() -> None:
    values = cal_values()
    del values["fit"]["vlm_precision_min"]
    assert CalSettings.from_values(values, router=True, vlm=False).vlm_precision_present is None
    with pytest.raises(FitConfigError, match="vlm_precision_min"):
        CalSettings.from_values(values, router=True, vlm=True)
    del values["router"]["precision_target"]
    with pytest.raises(FitConfigError, match="precision_target"):
        CalSettings.from_values(values, router=True, vlm=False)
    assert UNCONFIRMED == "unconfirmed"
