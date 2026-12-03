"""The S6 and S7/S8 fits (T-022b) on seeded synthetic worlds: labels, calibrators, cuts, artifacts read back by the real
readers, resume and rule revisions, refusal paths. Labelled doubles only: no stage ran, no model was called."""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from cal_helpers import GROUPS, ROLES, cal_settings, cal_values, router_world, vlm_world
from hypothesis import given
from hypothesis import strategies as st

import curation.fit.overlay as fit_overlay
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
    RoleIdentity,
    VlmRow,
    calibration_key_of,
    label_concept,
    label_keyword,
    merge_runs,
    modes_of_answers,
    router_pairs,
    truth_of,
    vlm_rows,
)
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED
from curation.fit.router import NAMES as ROUTER_NAMES
from curation.fit.router import fit_router
from curation.fit.run import run_experiments
from curation.fit.vlm import NAMES as VLM_NAMES
from curation.fit.vlm import _short_cells, fit_vlm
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


@pytest.mark.parametrize(("outcome", "expected"), [("keep", True), ("no_match", False), (None, None)])
def test_production_router_pairs_use_only_explicit_own_concept(
    outcome: str | None, expected: bool | None
) -> None:
    label = {
        **_label("a", [] if outcome == "no_match" else ["dog"]),
        "expected_outcome": outcome,
        "forbidden_outcomes": [],
    }
    truth, _ = truth_of("s", [label], [_file("a", "c1")], production=True)
    pairs, _ = router_pairs(
        "s",
        truth,
        concept_rows(),
        [score_row("c1")],
        [],
        features=["rank_fraction", "z", "margin", "proto_cos", "is_own"],
        keyword_features=["rank_fraction", "z", "is_own"],
        top_k=2,
        n_keyword_texts=8,
    )
    assert [(pair.ordinal, pair.label) for pair in pairs] == ([] if expected is None else [(0, expected)])


@pytest.mark.parametrize("tags", [[], ["cat"]])
@pytest.mark.parametrize("kind", ["router", "vlm"])
def test_production_keep_without_own_tags_is_excluded(tags: list[str], kind: str) -> None:
    label = {**_label("a", tags), "expected_outcome": "keep", "forbidden_outcomes": []}
    truth, _ = truth_of("s", [label], [_file("a", "c1")], production=True)
    pairs, _ = router_pairs(
        "s",
        truth,
        concept_rows(),
        [score_row("c1")],
        [],
        features=["rank_fraction", "z", "margin", "proto_cos", "is_own"],
        keyword_features=["rank_fraction", "z", "is_own"],
        top_k=2,
        n_keyword_texts=8,
    )
    rows, _ = vlm_rows(
        [_kcall("own", "c1")],
        {"s": truth},
        {("s", 0): ("dog",)},
        ROLES,
        GROUPS,
        folders_of={("s", 0): "dogs"},
    )
    assert not (pairs if kind == "router" else rows)


def test_production_router_excludes_unknown_keyword() -> None:
    label = {**_label("a", [], unknown=["dog"]), "expected_outcome": "keep", "forbidden_outcomes": []}
    truth, _ = truth_of("s", [label], [_file("a", "c1")], production=True)
    keyword = {"content_id": "c1", "concept_ordinal": 0, "keyword_index": 0, "rank": 1, "z": 1.0}
    pairs, _ = router_pairs(
        "s",
        truth,
        concept_rows(),
        [score_row("c1")],
        [keyword],
        features=["rank_fraction", "z", "margin", "proto_cos", "is_own"],
        keyword_features=["rank_fraction", "z", "is_own"],
        top_k=2,
        n_keyword_texts=8,
    )
    assert not pairs


def test_production_contradictory_truth_is_never_labelled() -> None:
    from curation.fit.pairs import production_concept_label

    item = ImageTruth("dev", "dogs", frozenset({"dog"}), frozenset(), "g", True, "no_match")
    assert production_concept_label(["dog"], item, own=True) is None
    keyword = {"content_id": "c1", "concept_ordinal": 0, "keyword_index": 0, "rank": 1, "z": 1.0}
    pairs, _ = router_pairs(
        "s",
        {"c1": item},
        concept_rows(),
        [score_row("c1")],
        [keyword],
        features=["rank_fraction", "z", "margin", "proto_cos", "is_own"],
        keyword_features=["rank_fraction", "z", "is_own"],
        top_k=2,
        n_keyword_texts=8,
    )
    assert not pairs
    calls = [_kcall("own", "c1"), _kcall("keyword", "c1", keyword_index=0)]
    rows, _ = vlm_rows(
        calls, {"s": {"c1": item}}, {("s", 0): ("dog",)}, ROLES, GROUPS, folders_of={("s", 0): "dogs"}
    )
    assert not rows


@pytest.mark.parametrize(
    ("outcome", "forbidden", "expected"),
    [("reject", ["no_match"], None), ("reject", ["keep"], None), (None, ["no_match"], None)],
)
def test_production_forbidden_outcomes_are_explicit(
    outcome: str | None, forbidden: list[str], expected: bool | None
) -> None:
    from curation.fit.pairs import production_concept_label

    item = ImageTruth("dev", "dogs", frozenset(), frozenset(), "g", True, outcome, frozenset(forbidden))
    assert production_concept_label(["dog"], item, own=True) is expected


def test_production_supported_tags_label_the_own_concept() -> None:
    from curation.fit.pairs import production_concept_label

    item = ImageTruth("dev", "dogs", frozenset({"dog"}), frozenset(), "g", True, "reject")
    assert production_concept_label(["dog"], item, own=True) is True
    assert production_concept_label(["cat"], item, own=True) is None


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
                "reference_ann": False,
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


@pytest.mark.parametrize("on", [False, True])
def test_the_router_artifact_records_reference_ann_only_when_on_and_s6_refuses_the_other_toggle(
    project: Path, on: bool
) -> None:
    """Decision 292 (was T-P3BATCH2 item 6): the no-reference artifact never records `reference_ann`; with the reference
    block and the toggle on it is the very document of a run with references off, and its reader accepts either toggle
    (the reference artifact carries the mark: tests/router/test_s6_calibrator_ann.py)."""
    block = {"features": ["z", "ref_max_z"], "artifact": "router_ref.json"}  # labelled test block
    over = {"router.candidates.reference_ann": True, "router.reference": block} if on else {}
    s = cal_settings(vlm=False, **over)
    results = by_name(fit_router(s, router_world(), INFO))
    off = by_name(fit_router(cal_settings(vlm=False), router_world(), INFO))
    doc = results["router.calibrator"].artifacts["router_cal.json"]
    assert "reference_ann" not in doc["identity"]
    assert doc == off["router.calibrator"].artifacts["router_cal.json"]
    store = fit_open_store(project)
    try:
        write_artifacts(store, list(results.values()), s, "run-7", "evidence/fit/run-7/fit_evidence.md")
        shape = type(
            "S",
            (),
            {
                "kind": "logistic",
                "features": tuple(s.features),
                "keyword_features": tuple(s.keyword_features),
                "artifact": "router_cal.json",
                "reference_ann": on,
            },
        )()
        assert load_calibrator(store, shape, model_id="emb-1").fit_id == "run-7"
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
    # the fit writes to fit.vlm_artifact, never over the collection file the profile's S7 reads (T-VLMKINDS)
    assert cal.status == FITTED and cal.values == {"vlm.stage.calibration_artifact": "vlm_fitted.json"}
    entries = cal.artifacts["vlm_fitted.json"]["entries"]
    assert (
        len(entries) == 3  # one entry per request kind
        and {e["key"]["request_kind"] for e in entries} == {"own", "candidate", "keyword"}
        and {e["key"]["prompt_id"] for e in entries} == {"p-scorer", "p-keyword"}
        and {e["key"]["scoring_mode"] for e in entries} == {"score_first_token"}
        and cal.counts["kinds_without_entry"] == {}
    )
    keyword, present, absent = results["vlm.keyword"], results["vlm.present"], results["vlm.absent"]
    assert keyword.values["vlm.keyword_verification.form"] == "per_keyword_calls" and any(
        "only form with a contract" in n for n in keyword.notes
    )
    assert present.status == FITTED and absent.status == FITTED
    assert absent.values["decision.vlm_absent_p_max"] < present.values["decision.vlm_present_p_min"]
    cand_present, cand_absent = results["vlm.candidate_present"], results["vlm.candidate_absent"]
    assert cand_present.status == FITTED and cand_absent.status == FITTED
    assert set(cand_present.values) == {"decision.vlm_candidate_present_p_min"}
    assert (
        cand_absent.values["decision.vlm_candidate_absent_p_max"]
        < cand_present.values["decision.vlm_candidate_present_p_min"]
    )
    assert {r["kind"] for r in cal.tables["vlm_kind_balance"]} == {"own", "candidate", "keyword"}
    store = fit_open_store(project)
    try:
        write_artifacts(store, list(results.values()), s, "run-8", "evidence/fit/run-8/fit_evidence.md")
        loaded = load_calibration(store, "vlm_fitted.json")
        key = calibration_key_of(ROLES["scorer"], "score_first_token", "openai_compatible", "model-a", "own")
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
    modes = {e["key"]["scoring_mode"] for e in cal.artifacts["vlm_fitted.json"]["entries"]}
    assert (
        modes == {"score_first_token"}
        and len(cal.counts["left_out"]) == 3  # one thin key per request kind
        and "minimum" in cal.counts["left_out"][0]
    )


def _entry_of(cal: Any, kind: str) -> dict[str, Any]:
    (found,) = [e for e in cal.artifacts["vlm_fitted.json"]["entries"] if e["key"]["request_kind"] == kind]
    return found  # type: ignore[no-any-return]


def test_no_kind_degrades_another_a_kinds_map_and_cuts_ignore_the_other_kinds_rows() -> None:
    """The point of T-VLMKINDS: moving, thinning or dropping one kind's rows changes nothing of another kind's map or cuts."""
    s = cal_settings(router=False)
    base = by_name(fit_vlm(s, vlm_world(), ROLES, {}))
    moved = by_name(fit_vlm(s, vlm_world(shift={"candidate": -0.3}), ROLES, {}))  # candidate answers drift
    for kind in ("own", "keyword"):
        assert _entry_of(moved["vlm.calibration"], kind) == _entry_of(base["vlm.calibration"], kind), kind
    assert moved["vlm.present"].values == base["vlm.present"].values
    assert moved["vlm.absent"].values == base["vlm.absent"].values
    assert moved["vlm.keyword"].values == base["vlm.keyword"].values
    # and the moved kind's own map did change, so the test can fail
    assert _entry_of(moved["vlm.calibration"], "candidate") != _entry_of(base["vlm.calibration"], "candidate")
    # no candidate rows at all: S7 refuses such a file, so nothing is adopted (T-E2ESRC), but the fitted numbers of the
    # other kinds in the table (the evidence) are those of the full run
    dropped = by_name(fit_vlm(s, vlm_world(kinds=("own", "keyword")), ROLES, {}))["vlm.calibration"]
    assert dropped.status == NOT_RUN and not dropped.values
    shown = {k: v for k, v in dropped.counts["keys"].items() if not k.endswith("| candidate")}
    assert shown and shown == {
        k: v for k, v in base["vlm.calibration"].counts["keys"].items() if not k.endswith("| candidate")
    }


def test_a_kind_without_enough_rows_adopts_nothing_because_s7_refuses_the_file() -> None:
    """T-E2ESRC (defect 3, F2 and F3): S7 refuses a file without an entry for every configured kind, so the fit adopts neither
    the file name nor any cut standing on its maps; each VLM result is `not_run` with the kind and its short cells."""
    rows = [r for r in vlm_world() if r.kind != "candidate"] + [
        r for r in vlm_world(per_class=2) if r.kind == "candidate"
    ]
    res = by_name(fit_vlm(cal_settings(router=False), rows, ROLES, {}))
    cal = res["vlm.calibration"]
    assert set(cal.counts["kinds_without_entry"]) == {"candidate"}
    assert cal.status == NOT_RUN and not cal.values and not cal.artifacts and cal.tables["vlm_kind_balance"]
    assert "kind 'candidate': no entry" in cal.reason and "dev present 2, dev absent 2" in cal.reason
    assert "'vlm_fitted.json' is not adopted" in cal.reason
    assert list(res) == list(VLM_NAMES)
    for name in VLM_NAMES:  # the own and keyword cuts have entries, but they stand on the unadopted file
        r = res[name]
        assert r.status == NOT_RUN and not r.values and not r.artifacts and not r.adopted, name
        assert r.reason == cal.reason, name
    assert planned_artifact_hashes(list(res.values()), "run-9", "evidence/fit/run-9/fit_evidence.md") == {}
    merged = fit_overlay.merge(
        fit_overlay.Previous(), list(res.values()), ["evidence/fit/run-9/fit_evidence.md"], ["sc"], None, {}
    )
    assert not merged.adopted and not merged.values  # nothing reaches the overlay


def test_a_cell_exactly_at_the_minimum_is_not_short() -> None:
    s = cal_settings(router=False)
    at_floor = vlm_world(per_class=s.min_items_per_class, kinds=("candidate",))
    assert _short_cells(at_floor, "candidate", s) == "none"
    below = [r for r in at_floor if not (r.split == "dev" and r.label)][:-1]
    assert _short_cells(below, "candidate", s).startswith("dev present 0")


def test_a_short_cell_in_one_split_blocks_the_kind_and_names_that_cell_only() -> None:
    """F3: the kind has rows on both splits, only the test present cell is below the minimum."""
    full = [r for r in vlm_world() if r.kind != "candidate"]
    cand = vlm_world(kinds=("candidate",))
    test_present = [r for r in cand if r.split == "test" and r.label]
    thin = [r for r in cand if r not in test_present] + test_present[:4]
    res = by_name(fit_vlm(cal_settings(router=False), full + thin, ROLES, {}))
    reason = res["vlm.calibration"].reason
    assert res["vlm.calibration"].status == NOT_RUN
    assert "test present 4" in reason and "dev present" not in reason.split("cells below")[1]


def test_two_kinds_named_one_group_pool_their_rows_on_purpose() -> None:
    pooled = {"own": "scorer", "candidate": "scorer", "keyword": "keyword"}
    s = cal_settings(router=False, **{"vlm.stage.calibration_kinds": pooled})
    res = by_name(fit_vlm(s, vlm_world(groups=pooled), ROLES, {}))
    entries = res["vlm.calibration"].artifacts["vlm_fitted.json"]["entries"]
    assert sorted(e["key"]["request_kind"] for e in entries) == [
        "keyword",
        "scorer",
    ]  # one map for both kinds
    assert res["vlm.present"].status == FITTED and res["vlm.candidate_present"].status == FITTED


def test_a_vlm_world_with_no_usable_key_is_not_run_with_the_reasons() -> None:
    res = by_name(fit_vlm(cal_settings(router=False), vlm_world(per_class=2), ROLES, {}))
    assert all(r.status == NOT_RUN and not r.values and not r.artifacts for r in res.values())
    assert "no key has an entry" in res["vlm.calibration"].reason


def test_one_sided_vlm_pool_retains_sentinels_and_explains_why() -> None:
    rows = [row for row in vlm_world() if row.label]
    results = by_name(fit_vlm(cal_settings(router=False), rows, ROLES, {}))
    assert all(result.status == NOT_RUN and not result.values for result in results.values())
    assert "no key has an entry" in results["vlm.calibration"].reason


@pytest.mark.parametrize(
    ("options", "reason"),
    [({"silver_run": "silver"}, "silver.*AI"), ({"benchmark_sources": ("bench",)}, "benchmark.*public")],
)
def test_production_refuses_nonproduction_label_sources(options: dict[str, Any], reason: str) -> None:
    from curation.fit.errors import FitError
    from curation.fit.run import check_production_label_sources

    with pytest.raises(FitError, match=reason):
        check_production_label_sources(**options)


@pytest.mark.parametrize("field", ["user_verdicts_file", "vlm_label_exclusions_file"])
def test_production_calibration_refuses_external_verdict_files(field: str) -> None:
    from curation.fit.cal_inputs import load_cal_inputs

    settings = (
        replace(cal_settings(), user_verdicts_file="external.parquet")
        if field == "user_verdicts_file"
        else replace(cal_settings(), vlm_label_exclusions_file="external.parquet")
    )
    with pytest.raises(FitInputError, match="manifest labels only"):
        load_cal_inputs(None, None, Path("."), [], settings, router=True, vlm=True, production=True)


def test_a_mode_other_than_the_configured_one_never_receives_a_limit() -> None:
    rows = vlm_world(mode="structured_answer")
    res = by_name(fit_vlm(cal_settings(router=False), rows, ROLES, {}))
    # every kind lacks an entry in the configured mode, so S7 would refuse the file: nothing is adopted (T-E2ESRC)
    assert (
        res["vlm.calibration"].status == NOT_RUN
        and not res["vlm.calibration"].artifacts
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
            "concept_folder": "dogs",
            "relative_path": "dogs/a.png",
            "keyword_index": None,
            "prompt_id": "p-scorer",
            "scoring_mode": "score_first_token",
            "provider": "prov",
            "model_id": "m",
            "raw_p_present": 0.7,
            "p_present": None,
            "ask_key": "ak-0",
            **over,
        }

    rows, counts = vlm_rows(
        [call(), call(concept_ordinal=1), call(content_id="zz"), call(raw_p_present=None)],
        truth,
        kw,
        ROLES,
        GROUPS,
    )
    assert (
        [(r.label, r.raw) for r in rows] == [(True, 0.7), (False, 0.7)]
        and counts["without_label"] == 1
        and counts["no_raw_probability"] == 1
    )
    assert [r.key[-1] for r in rows] == ["own", "own"] and [r.population for r in rows] == [
        "gold",
        "construction",
    ]
    with pytest.raises(FitInputError, match="not from a collection run"):
        vlm_rows([call(p_present=0.4)], truth, kw, ROLES, GROUPS)
    with pytest.raises(FitInputError, match="another prompt"):
        vlm_rows([call(prompt_id="other")], truth, kw, ROLES, GROUPS)


@pytest.mark.parametrize(("outcome", "expected"), [("keep", True), ("no_match", False), (None, None)])
def test_production_vlm_rows_exclude_unlabelled_concepts(outcome: str | None, expected: bool | None) -> None:
    label = {
        **_label("a", [] if outcome == "no_match" else ["dog"]),
        "expected_outcome": outcome,
        "forbidden_outcomes": [],
    }
    truth, _ = truth_of("s", [label], [_file("a", "c1")], production=True)
    base = {
        "call_id": "k1",
        "source_id": "s",
        "content_id": "c1",
        "request_kind": "own",
        "concept_source_id": "s",
        "concept_ordinal": 0,
        "concept_folder": "dogs",
        "relative_path": "dogs/a",
        "keyword_index": None,
        "prompt_id": "p-scorer",
        "scoring_mode": "score_first_token",
        "provider": "prov",
        "model_id": "m",
        "raw_p_present": 0.7,
        "p_present": None,
        "ask_key": "ak-0",
    }
    other = {
        **base,
        "call_id": "k2",
        "ask_key": "ak-1",
        "request_kind": "candidate",
        "concept_ordinal": 1,
        "concept_folder": "cats",
    }
    spoofed = {**other, "call_id": "k3", "ask_key": "ak-2", "concept_folder": "dogs"}
    rows, _ = vlm_rows(
        [base, other, spoofed],
        {"s": truth},
        {("s", 0): ("dog",), ("s", 1): ("cat",)},
        ROLES,
        GROUPS,
        folders_of={("s", 0): "dogs", ("s", 1): "cats"},
    )
    assert [row.label for row in rows] == ([] if expected is None else [expected])
    assert all(row.population == "gold" for row in rows)


def test_the_request_kind_group_is_the_last_key_field_and_follows_the_profile() -> None:
    truth = {"s": {"c1": ImageTruth("dev", "dogs", frozenset({"dog"}), frozenset())}}
    kw = {("s", 0): ("dog",), ("s", 1): ("cat",)}
    base = {
        "call_id": "k1",
        "source_id": "s",
        "content_id": "c1",
        "concept_source_id": "s",
        "concept_ordinal": 0,
        "prompt_id": "p-scorer",
        "scoring_mode": "score_first_token",
        "provider": "prov",
        "model_id": "m",
        "raw_p_present": 0.7,
        "p_present": None,
        "relative_path": "a/b.png",
        "concept_folder": "dogs",
        "ask_key": "ak-0",
    }
    own = {**base, "request_kind": "own", "keyword_index": None}
    cand = {**base, "request_kind": "candidate", "concept_ordinal": 1, "keyword_index": None}
    rows, _ = vlm_rows([own, cand], truth, kw, ROLES, {"own": "g1", "candidate": "g2", "keyword": "g3"})
    assert [(r.kind, r.key[-1]) for r in rows] == [("own", "g1"), ("candidate", "g2")]
    rows, _ = vlm_rows([own, cand], truth, kw, ROLES, {"own": "one", "candidate": "one", "keyword": "g3"})
    assert {r.key for r in rows} == {rows[0].key}  # one group name: one key, kinds pooled on purpose


def _kcall(kind: str, content: str, **over: Any) -> dict[str, Any]:
    return {
        "call_id": f"{kind}-{content}",
        "source_id": "s",
        "content_id": content,
        "request_kind": kind,
        "concept_source_id": "s",
        "concept_ordinal": 0,
        "concept_folder": "dogs",
        "keyword_index": None,
        "prompt_id": "p-keyword" if kind == "keyword" else "p-scorer",
        "scoring_mode": "score_first_token",
        "provider": "prov",
        "model_id": "m",
        "raw_p_present": 0.1,
        "p_present": None,
        "relative_path": f"dogs/{content}.png",
        # what S7 stores: the answer store's key, one per question (never the path: a copy of an image asks the same question)
        "ask_key": f"ak:{kind}:{content}:{over.get('concept_ordinal', 0)}:{over.get('keyword_index')}",
        **over,
    }


@given(
    st.lists(
        st.tuples(
            st.sampled_from(["c1", "c2", "c3"]),
            st.sampled_from(["own", "candidate", "keyword"]),
            st.booleans(),
        ),
        max_size=12,
    )
)
def test_property_merging_runs_is_idempotent_and_keeps_one_row_per_question(
    spec: list[tuple[str, str, bool]],
) -> None:
    rows = {
        (c, k): VlmRow(
            "s",
            c,
            "dev",
            "scorer",
            k,
            ("m", "m", "m", "m", "m", 0, "m", "m", "m"),
            0.5,
            label,
            words=("w",),
            ask_key=f"{c}|{k}",
        )
        for c, k, label in spec  # one label per question: two labels for one question are a refusal, tested apart
    }
    run = list(rows.values())
    merged, _ = merge_runs([("a", run), ("b", run), ("c", list(reversed(run)))])
    assert sorted((r.content_id, r.kind) for r in merged) == sorted(rows)


def test_an_own_request_for_a_wrong_folder_image_is_a_pessimistic_negative_counted_apart() -> None:
    # the image sits in folder "dogs" (own concept: dogs) but its key names another folder: not judgeable as present, so the
    # fit labels it absent under population `own_wrong_folder` (T-VLMKINDS decision 251/259), never mixed with gold absent
    wrong = ImageTruth(
        "dev",
        "dogs",
        frozenset({"cat"}),
        frozenset({"dog"}),
    )
    truth = {"s": {"c1": wrong}}
    kw = {("s", 0): ("dog",)}
    rows, counts = vlm_rows([_kcall("own", "c1")], truth, kw, ROLES, GROUPS)
    assert [(r.label, r.population) for r in rows] == [(False, "own_wrong_folder")]
    assert counts["own_absent_own_wrong_folder"] == 1
    # a candidate request on the same pair is not an own request: it stays dropped (unknown), never relabelled
    rows, counts = vlm_rows([_kcall("candidate", "c1")], truth, kw, ROLES, GROUPS)
    assert rows == [] and counts["unknown_or_partial"] == 1


def test_a_keyword_the_key_does_not_know_for_the_own_folder_is_a_pessimistic_negative() -> None:
    truth = {"s": {"c1": ImageTruth("dev", "dogs", frozenset({"cat"}), frozenset({"dog"}))}}
    kw = {("s", 0): ("dog", "cat")}
    rows, _ = vlm_rows(
        [_kcall("keyword", "c1", keyword_index=0), _kcall("keyword", "c1", keyword_index=1, call_id="x")],
        truth,
        kw,
        ROLES,
        GROUPS,
    )
    assert [(r.keyword, r.label, r.population) for r in rows] == [
        ("dog", False, "own_wrong_folder"),
        ("cat", True, "gold"),
    ]


def test_a_gold_image_copied_into_two_scenarios_counts_once_and_runs_agree_or_are_refused() -> None:
    """PM answer 6: row identity = the ask_key (the question asked); the occurrence is not part of it."""
    truth = {"s": {"c1": ImageTruth("dev", "dogs", frozenset({"dog"}), frozenset())}}
    kw = {("s", 0): ("dog",)}
    here, _ = vlm_rows([_kcall("own", "c1", relative_path="dogs/a.png")], truth, kw, ROLES, GROUPS)
    copy, _ = vlm_rows(
        [_kcall("own", "c1", relative_path="copy/a.png")], truth, kw, ROLES, GROUPS
    )  # same content
    other, _ = vlm_rows(
        [_kcall("own", "c2", relative_path="dogs/b.png")], {"s": {"c2": truth["s"]["c1"]}}, kw, ROLES, GROUPS
    )
    merged, stats = merge_runs([("main", here + other), ("extra", copy + other)])
    assert [r.content_id for r in merged] == ["c1", "c2"]
    assert stats["runs"]["extra"] == {
        "rows": 2,
        "kept": 0,
        "kept_as_another_kind": 0,
        "duplicate_of_an_earlier_run": 2,
        "population_differs": 0,
    }
    # inside one run a copy counts once too
    assert len(merge_runs([("main", here + copy)])[0]) == 1
    # the same question with another kind, keyword or key is another row
    cand, _ = vlm_rows([_kcall("candidate", "c1")], truth, kw, ROLES, GROUPS)
    assert len(merge_runs([("main", here), ("extra", cand)])[0]) == 2
    # two keywords of one concept asked about one image are two rows (same content, kind, words and key; the keyword differs)
    two = {("s", 0): ("dog", "cat")}
    kt = {"s": {"c1": ImageTruth("dev", "dogs", frozenset({"dog", "cat"}), frozenset())}}
    k0, _ = vlm_rows([_kcall("keyword", "c1", keyword_index=0)], kt, two, ROLES, GROUPS)
    k1, _ = vlm_rows([_kcall("keyword", "c1", keyword_index=1, call_id="x")], kt, two, ROLES, GROUPS)
    assert [r.keyword for r in merge_runs([("main", k0), ("extra", k1)])[0]] == ["dog", "cat"]
    # two runs that disagree about one question are refused, never guessed
    changed, _ = vlm_rows([_kcall("own", "c1", raw_p_present=0.9)], truth, kw, ROLES, GROUPS)
    with pytest.raises(FitInputError, match="different answers, labels or splits"):
        merge_runs([("main", here), ("extra", changed)])


def _two_runs(**second: Any) -> tuple[list[VlmRow], list[VlmRow]]:
    """One own question about one gold image, read from two runs (the second run's call may differ in `second`)."""
    truth = {"s": {"c1": ImageTruth("dev", "dogs", frozenset({"dog"}), frozenset())}}
    kw = {("s", 0): ("dog",)}
    first, _ = vlm_rows([_kcall("own", "c1")], truth, kw, ROLES, GROUPS)
    other, _ = vlm_rows([_kcall("own", "c1", **second)], truth, kw, ROLES, GROUPS)
    return first, other


def test_two_prompts_for_one_image_and_keywords_are_two_questions_not_a_refusal() -> None:
    """F1 (Opus review): the prompt also holds the concept's description and its sibling keywords, so two runs that agree on
    the image, the words and the keyword but not on those ask two paid questions (two ask_keys, two raw answers). They are
    two rows, never one question and never a disagreement."""
    first, other = _two_runs(ask_key="ak:own:c1:0:other-description", raw_p_present=0.35)
    assert (first[0].words, first[0].keyword, first[0].key) == (
        other[0].words,
        other[0].keyword,
        other[0].key,
    )
    merged, stats = merge_runs([("main", first), ("extra", other)])
    assert [r.raw for r in merged] == [0.1, 0.35]
    assert stats["runs"]["extra"] == {
        "rows": 1,
        "kept": 1,
        "kept_as_another_kind": 0,
        "duplicate_of_an_earlier_run": 0,
        "population_differs": 0,
    }
    # the same ask_key (the same question) counts once, whatever the occurrence
    first, same = _two_runs(relative_path="copy/a.png")
    assert len(merge_runs([("main", first), ("extra", same)])[0]) == 1


@pytest.mark.parametrize("what", ["split", "label", "raw"])
def test_one_ask_key_with_another_split_label_or_raw_answer_is_refused(what: str) -> None:
    """F3: the leak guard. A copy of an image inherits its original's split (`ground_truth/split.py`), so one question
    that two runs put on both sides of the split, give two labels or two answers would leak or contradict: refused."""
    dog = ImageTruth("dev", "dogs", frozenset({"dog"}), frozenset())
    kw = {("s", 0): ("dog",)}
    first, _ = vlm_rows([_kcall("own", "c1")], {"s": {"c1": dog}}, kw, ROLES, GROUPS)
    changed_truth = {
        "split": ImageTruth("test", "dogs", frozenset({"dog"}), frozenset()),
        "label": ImageTruth("dev", "dogs", frozenset({"cat"}), frozenset()),
        "raw": dog,
    }[what]
    raw = 0.9 if what == "raw" else 0.1  # `_kcall`'s own answer: only one thing differs
    other, _ = vlm_rows(
        [_kcall("own", "c1", raw_p_present=raw)], {"s": {"c1": changed_truth}}, kw, ROLES, GROUPS
    )
    assert (other[0].split, other[0].label, other[0].raw) != (first[0].split, first[0].label, first[0].raw)
    assert other[0].ask_key == first[0].ask_key
    with pytest.raises(FitInputError, match="different answers, labels or splits"):
        merge_runs([("main", first), ("extra", other)])


def test_a_row_without_an_ask_key_is_refused_by_the_reader_and_the_merge() -> None:
    truth = {"s": {"c1": ImageTruth("dev", "dogs", frozenset({"dog"}), frozenset())}}
    kw = {("s", 0): ("dog",)}
    call = _kcall("own", "c1")
    for broken in ({**call, "ask_key": None}, {k: v for k, v in call.items() if k != "ask_key"}):
        with pytest.raises(FitInputError, match="no ask_key.*vlm_stage.v5"):
            vlm_rows([broken], truth, kw, ROLES, GROUPS)
    rows, _ = vlm_rows([call], truth, kw, ROLES, GROUPS)
    with pytest.raises(FitInputError, match="no ask_key"):
        merge_runs([("main", [replace(rows[0], ask_key="")])])


def _structured_roles() -> tuple[dict[str, RoleIdentity], list[VlmRow]]:
    # fix round 1 (F4): the client's fallback stores `structured_answer` for a backend without logprobs, and for that
    # backend S7 expects `structured_answer` only (`expected_modes_of`, as `load_cal_inputs` derives it)
    roles = {n: replace(r, answer_modes=("structured_answer",)) for n, r in ROLES.items()}
    return roles, vlm_world(mode="structured_answer")


def test_the_mode_of_an_answer_is_the_stored_one_not_the_profiles() -> None:
    """Scoring-mode note: a first-token role answered by the client's fallback stores `structured_answer`; the fit follows
    the rows (and says so), keeps the configured mode when the rows hold it, and refuses several modes that are not it."""
    roles, rows = _structured_roles()
    assert {r.mode for r in roles.values()} == {"score_first_token"}
    followed, notes = modes_of_answers(roles, rows)
    assert {r.mode for r in followed.values()} == {"structured_answer"}
    assert notes == {n: {"configured": "score_first_token", "stored": "structured_answer"} for n in ROLES}
    assert all(followed[n].prompt_id == roles[n].prompt_id for n in roles)  # only the mode moves
    unchanged, none = modes_of_answers(roles, vlm_world(mode="score_first_token"))
    assert unchanged == roles and none == {}
    mixed = vlm_world(mode="score_first_token") + vlm_world(mode="structured_answer")
    assert modes_of_answers(roles, mixed)[1] == {}  # the configured mode is among them: nothing changes
    only_other = [replace(r, key=("another_mode", *r.key[1:])) for r in mixed[: len(mixed) // 2]] + [
        r for r in vlm_world(mode="structured_answer")
    ]
    with pytest.raises(FitInputError, match="scored in 2 modes.*another_mode.*structured_answer"):
        modes_of_answers(roles, only_other)


def test_a_fit_on_answers_scored_in_another_mode_than_the_profiles_gets_its_limits_and_states_the_consequence() -> (
    None
):
    roles, rows = _structured_roles()
    assert (
        "configured mode"
        in by_name(fit_vlm(cal_settings(router=False), rows, roles, {}))["vlm.present"].reason
    )
    followed, notes = modes_of_answers(roles, rows)
    res = by_name(
        fit_vlm(
            cal_settings(router=False), rows, followed, {"calibration": {"vlm_mode_follows_answers": notes}}
        )
    )
    assert res["vlm.present"].status == FITTED
    # F4: the same followed rows for a backend S7 expects first-token answers from fit no key it reads: not adopted
    first_only = {n: replace(r, answer_modes=("score_first_token",)) for n, r in followed.items()}
    refused = by_name(
        fit_vlm(
            cal_settings(router=False), rows, first_only, {"calibration": {"vlm_mode_follows_answers": notes}}
        )
    )
    assert (
        refused["vlm.present"].status != FITTED
        and "S7 expects answers in score_first_token" in refused["vlm.present"].reason
    )
    assert "stored structured_answer, configured score_first_token" in res["vlm.calibration"].reason
    # S7's start check follows the mode the role's backend answers in (F4), so the fit no longer says it refuses to start
    assert (
        "S7 starts on this file when the role's backend answers in that mode" in res["vlm.calibration"].reason
    )
    assert "S7 refuses to start on this file until" not in res["vlm.calibration"].reason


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


def test_a_router_shard_stored_before_the_identity_reference_ann_member_is_recomputed(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-P3BATCH2 F1: revision 6 added `identity.reference_ann` to the artifact, so a shard of revision 5 (whose stored
    artifact has no such member) must not resume: S6 and the fit's write check would refuse it, and a refit would resume it."""
    store = fit_open_store(project)
    s = cal_settings()
    try:
        assert fit_run.RULE_REVISIONS["router"] >= 6
        with monkeypatch.context() as old:
            old.setitem(fit_run.RULE_REVISIONS, "router", 5)
            assert run_experiments(store, fit_settings(), world_inputs(), cal_settings=s)[1] == []
        assert run_experiments(store, fit_settings(), world_inputs(), cal_settings=s)[1] == ["vlm"]
    finally:
        store.close("run-1")


def test_kwfix_a_vlm_shard_stored_under_the_old_isotonic_rule_is_recomputed(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-KWFIX (R-031): revision 2 pools small isotonic blocks and fills a gap with the pooled level; at
    `isotonic_min_block_rows` 1 the view holds the same keys as before, so only the revision keeps a revision-1 shard
    (computed by the ramp map) from resuming."""
    store = fit_open_store(project)
    s = cal_settings()
    try:
        assert fit_run.RULE_REVISIONS["vlm"] >= 2  # T-KWREFIT moved it to 3
        with monkeypatch.context() as old:
            old.setitem(fit_run.RULE_REVISIONS, "vlm", 1)
            assert run_experiments(store, fit_settings(), world_inputs(), cal_settings=s)[1] == []
        assert run_experiments(store, fit_settings(), world_inputs(), cal_settings=s)[1] == ["router"]
    finally:
        store.close("run-1")


def test_kwrefit_a_vlm_shard_stored_before_the_label_exclusions_is_recomputed(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-KWREFIT (R-031): revision 3 leaves excluded keyword rows out; a revision-2 shard must not resume."""
    store = fit_open_store(project)
    s = cal_settings()
    try:
        assert fit_run.RULE_REVISIONS["vlm"] == 3
        with monkeypatch.context() as old:
            old.setitem(fit_run.RULE_REVISIONS, "vlm", 2)
            assert run_experiments(store, fit_settings(), world_inputs(), cal_settings=s)[1] == []
        assert run_experiments(store, fit_settings(), world_inputs(), cal_settings=s)[1] == ["router"]
    finally:
        store.close("run-1")


def test_an_artifact_is_put_back_when_the_run_fails_after_writing_it(project: Path) -> None:
    store = fit_open_store(project)
    s = cal_settings(router=False)
    try:
        results = fit_vlm(s, vlm_world(), ROLES, {})
        old = collect_document(
            [
                calibration_key_of(
                    ROLES["scorer"], "score_first_token", "openai_compatible", "model-a", "own"
                ),
            ]
        )
        from curation.router.artifact import canonical
        from curation.storage.base import write_bytes

        write_bytes(store.backend, "vlm_fitted.json", canonical(old))
        written = write_artifacts(store, results, s, "run-9", "ev.md")
        assert not load_calibration(store, "vlm_fitted.json").collect
        written.undo()
        assert load_calibration(store, "vlm_fitted.json").collect  # the previous bytes are back
        store.backend.delete("vlm_fitted.json")
        fresh = write_artifacts(store, results, s, "run-9", "ev.md")
        fresh.undo()
        with pytest.raises(ObjectNotFound):
            store.backend.read("vlm_fitted.json")  # a file that did not exist before the run is gone again
    finally:
        store.close("run-1")


def test_a_bad_artifact_is_refused_by_the_reader_before_anything_is_written(project: Path) -> None:
    store = fit_open_store(project)
    s = cal_settings(router=False)
    try:
        good = fit_vlm(s, vlm_world(), ROLES, {})
        doc = good[0].artifacts["vlm_fitted.json"]
        broken = type(good[0])(
            **{
                **good[0].__dict__,
                "artifacts": {"vlm_fitted.json": {**doc, "entries": [doc["entries"][0], doc["entries"][0]]}},
            }
        )
        with pytest.raises(Exception, match="repeats the key"):
            write_artifacts(store, [broken], s, "run-9", "ev.md")
        with pytest.raises(ObjectNotFound):
            store.backend.read("vlm_fitted.json")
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
        ("fit.vlm_precision_min.candidate", 0),
        ("fit.vlm_precision_min.candidate", "ask_user"),
        ("vlm.stage.calibration_artifact", ".."),
        ("fit.vlm_artifact", "a/b.json"),
        (
            "fit.vlm_artifact",
            "vlm_cal.json",
        ),  # equals vlm.stage.calibration_artifact: would overwrite the collection file
        ("vlm.stage.calibration_kinds", {"own": "o", "candidate": "", "keyword": "k"}),
        ("vlm.stage.calibration_kinds", {"own": "o", "candidate": 3, "keyword": "k"}),
        ("fit.vlm_runs", []),
        (
            "fit.vlm_runs",
            [
                {"id": "a", "data_root": None, "chunk_set": None},
                {"id": "a", "data_root": "x", "chunk_set": None},
            ],
        ),  # ids not distinct
        (
            "fit.vlm_runs",
            [
                {"id": "a", "data_root": "x", "chunk_set": "s1"},
                {"id": "b", "data_root": "x", "chunk_set": "s1"},
            ],
        ),  # one (root, set) pair read twice
        (
            "fit.vlm_runs",
            [
                {"id": "a", "data_root": "x", "chunk_set": None},
                {"id": "b", "data_root": "x", "chunk_set": None},
            ],
        ),  # the unnamed layout of one root read twice
        ("fit.vlm_runs", [{"id": "a", "data_root": None, "chunk_set": None, "extra": 1}]),
        ("fit.vlm_runs", [{"id": "a", "data_root": None}]),  # chunk_set is required in every entry
        ("fit.vlm_runs", [{"id": " ", "data_root": None, "chunk_set": None}]),
        ("fit.vlm_runs", [{"id": "a", "data_root": "", "chunk_set": None}]),
        ("fit.vlm_runs", [{"id": "a", "data_root": None, "chunk_set": "12345"}]),  # only digits
        ("fit.vlm_runs", [{"id": "a", "data_root": None, "chunk_set": "a/b"}]),
        ("fit.vlm_runs", [{"id": "a", "data_root": None, "chunk_set": ""}]),
        ("fit.vlm_runs", [{"id": "a", "data_root": None, "chunk_set": "x" * 65}]),
        ("fit.vlm_runs", [{"id": "a", "data_root": None, "chunk_set": 3}]),
    ],
)
def test_a_bad_calibration_setting_is_refused_with_its_key(dotted: str, value: Any) -> None:
    with pytest.raises(FitConfigError, match=dotted.split(".")[-1]):
        CalSettings.from_values(cal_values(**{dotted: value}), router=True, vlm=True)


def test_a_non_default_vlm_kind_run_and_artifact_setting_is_taken() -> None:
    s = cal_settings(
        **{
            "fit.vlm_artifact": "other_fit.json",
            "vlm.stage.calibration_kinds": {"own": "a", "candidate": "a", "keyword": "b"},
            "fit.vlm_runs": [
                {"id": "r1", "data_root": None, "chunk_set": "sc-a"},
                {
                    "id": "r2",
                    "data_root": None,
                    "chunk_set": "sc-b",
                },  # one data root, two sets: distinct (T-VLMFITID)
                {"id": "r3", "data_root": "data/other", "chunk_set": None},
            ],
            "fit.vlm_precision_min.candidate": 0.75,
        }
    )
    assert s.vlm_artifact == "other_fit.json" and s.vlm_collection_artifact == "vlm_cal.json"
    assert s.vlm_kind_groups == {"own": "a", "candidate": "a", "keyword": "b"}
    assert (
        s.vlm_runs
        == (
            ("r1", None, "sc-a"),
            ("r2", None, "sc-b"),
            ("r3", "data/other", None),
        )
        and s.vlm_precision_candidate == 0.75
    )
    assert [(e.id, e.data_root, e.chunk_set) for e in s.vlm_runs][1] == ("r2", None, "sc-b")


@given(
    st.lists(
        st.tuples(
            st.text(min_size=1, max_size=4),
            st.one_of(st.none(), st.text(min_size=1, max_size=4)),
            st.sampled_from([None, "sc-a", "sc-b"]),
        ),
        min_size=1,
        max_size=5,
    )
)
def test_property_fit_vlm_runs_accepts_exactly_distinct_ids_and_distinct_root_set_pairs(
    entries: list[tuple[str, str | None, str | None]],
) -> None:
    runs = [{"id": i, "data_root": r, "chunk_set": c} for i, r, c in entries]
    blank = any(not i.strip() or (r is not None and not r.strip()) for i, r, _ in entries)
    ids, places = [i for i, _, _ in entries], [(r, c) for _, r, c in entries]
    distinct = len(set(ids)) == len(ids) and len(set(places)) == len(places)
    try:
        s = CalSettings.from_values(cal_values(**{"fit.vlm_runs": runs}), router=False, vlm=True)
    except FitConfigError:
        assert blank or not distinct
        return
    assert not blank and distinct and s.vlm_runs == tuple(entries)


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
