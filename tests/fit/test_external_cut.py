"""T-CANDEXT: the frozen-head external fit of `router.candidate_strong_p_min` and decision 256's `combine_cuts`.

Labelled doubles: the rows are synthetic pairs, the calibrator is a hand-made logistic head (probability = sigmoid(z - 1)); the
frozen-head check, the fold confirmation, the per-pair table, the overlay merge and the profile reload are real."""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from cal_helpers import FEATURES, cal_settings
from hypothesis import given
from hypothesis import strategies as st
from test_fit_run import DEV_EMBEDDING, fit_settings

from curation.fit import calibration, router
from curation.fit.artifacts import finalize
from curation.fit.combine import (
    GOLD_KEY,
    GOLD_NAME,
    combine_cuts,
    combined_result,
    read_cuts,
    run_combine,
)
from curation.fit.cv_settings import CvSettings
from curation.fit.errors import FitConfigError, FitInputError
from curation.fit.evidence import REPORT_JSON, REPORT_MD
from curation.fit.external import (
    EXTERNAL_KEY,
    EXTERNAL_NAME,
    PAIRS_TABLE,
    ExternalSettings,
    fit_external,
    load_frozen,
    pair_table,
)
from curation.fit.pairs import CONCEPT_HEAD, PairRow, concept_key_of
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED
from curation.router.artifact import canonical
from curation.router.calibrator import Calibrator, Head
from curation.storage import ObjectNotFound

# every number is a test value
MODEL = "model-x"
FILL = {"z": 0.0, "margin": 0.0, "proto_cos": 0.5}  # the nullable features of the concept head


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z))


def frozen_head(fit_id: str = "gold-run") -> Calibrator:
    head = Head(tuple(FEATURES), FILL, np.array([0.0, 1.0, 0.0, 0.0, 0.0]), -1.0, 1.0, ())
    return Calibrator(
        "logistic", MODEL, fit_id, f"evidence/fit/{fit_id}/{REPORT_MD}", "sha256:abc", head, head
    )


def pair(content: str, group: int, concept: str, label: bool, z: float, scenario: str = "s1") -> PairRow:
    return PairRow(
        scenario,
        content,
        "dev",
        CONCEPT_HEAD,
        "candidate",
        1,
        None,
        (0.1, z, 0.0, math.nan, 0.0),
        None,
        label,
        f"g{group}",
        concept_key_of([concept], None, 0),
    )


def world(*, siblings: int = 0, scenarios: tuple[str, ...] = ("s1",)) -> list[PairRow]:
    """Six folders, 20 candidate images each: ten present (z 2.0 to 4.7), ten absent (z -2.0 to -1.1). With `siblings`, that many
    extra absent images of folder 5 sit at z 3.0 (p 0.88): a confusable sibling pair."""
    rows: list[PairRow] = []
    for g in range(6):
        for i in range(10):
            rows.append(pair(f"p{g}-{i}", g, f"c{g}", True, 2.0 + 0.3 * i))
            rows.append(pair(f"a{g}-{i}", g, f"c{g}", False, -2.0 + 0.1 * i))
    rows += [pair(f"sib{i}", 5, "sibling", False, 3.0) for i in range(siblings)]
    rows += [pair(f"sp{i}", 5, "sibling", True, 4.0 + 0.1 * i) for i in range(5 if siblings else 0)]
    return [replace(r, scenario=s) for s in scenarios for r in rows]


CV = CvSettings("folds", 3, 2, "once", 3)
INFO = {"embedding_model_id": MODEL}


def fit(rows: list[PairRow], cv: CvSettings = CV, head: Calibrator | None = None, **over: Any) -> Any:
    # precision_target 0.99 unless overridden: with 60 present pairs no absent pair may sit above the cut
    return fit_external(
        cal_settings(vlm=False, **{"router.precision_target": 0.99, **over}),
        rows,
        INFO,
        cv,
        head or frozen_head(),
        "router_calibrator.json",
        {(r.scenario, r.content_id): f"folder{r.group[1:]}" for r in rows},  # the image's folder, by group
    )


# ---- the fit ------------------------------------------------------------------------------------------------------------
def test_the_cut_is_the_loosest_one_that_reaches_the_precision_and_is_confirmed_over_the_folds() -> None:
    r = fit(world())
    assert (r.name, r.status) == (EXTERNAL_NAME, FITTED)
    assert r.values == {
        EXTERNAL_KEY: pytest.approx(sigmoid(1.0))
    }  # the lowest present probability: nothing absent reaches it
    assert r.counts["external"]["folds"]["confirming_folds"] == 3
    assert r.counts["external"]["candidate_rows"] == 120 and r.counts["external"]["candidate_present"] == 60


def test_one_confusable_sibling_pair_raises_the_cut_and_the_table_names_it() -> None:
    r = fit(world(siblings=12))
    table = {(t["image_folder"], t["candidate_keywords"]): t for t in r.tables[PAIRS_TABLE]}
    sibling = table[("folder5", json.dumps(["sibling"]))]
    assert sibling["absent"] == 12 and sibling["max_p_absent"] == pytest.approx(sigmoid(2.0))
    # two of three folds confirm their own cut (the minimum is 2), but the fold that saw the siblings fails and the pooled
    # held-out counts (49 of 61) miss the target: both conditions are needed, so nothing is adopted
    folds = r.counts["external"]["folds"]
    assert r.status == UNCONFIRMED and r.values == {}
    assert folds["confirming_folds"] == folds["min_confirming_folds"] == 2
    assert folds["pooled"]["confirmed"] is False and (folds["pooled"]["k"], folds["pooled"]["n"]) == (49, 61)


def test_a_row_exactly_at_the_cut_counts_as_flagged() -> None:
    rows = [pair("a", 1, "c", False, 0.0), pair("b", 1, "c", True, 0.0), pair("c", 1, "c", True, -1.0)]
    p = np.array([0.5, 0.5, 0.25])
    (entry,), noted = pair_table(rows, p, 0.5, {(r.scenario, r.content_id): "folder1" for r in rows})
    assert (entry["flagged"], entry["flagged_present"], entry["present"], entry["absent"]) == (2, 1, 2, 1)
    assert len(noted) == 1 and noted[0].startswith(
        "folder1 -> "
    )  # the absent image at the cut makes the pair confusable
    (none_flagged,), _ = pair_table(rows, p, None, {})
    assert none_flagged["flagged"] == 0


def test_the_frozen_head_is_never_refitted(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a logistic fit ran: the head must stay frozen")

    monkeypatch.setattr(router, "fit_logistic", boom)
    monkeypatch.setattr(calibration, "fit_logistic", boom)
    assert fit(world()).status == FITTED
    steeper = Head(tuple(FEATURES), FILL, np.array([0.0, 2.0, 0.0, 0.0, 0.0]), -2.0, 1.0, ())
    other = replace(frozen_head(), concept=steeper)
    assert fit(world(), head=other).values[EXTERNAL_KEY] == pytest.approx(
        sigmoid(2.0)
    )  # another frozen head, another value


def test_the_scale_shift_and_the_head_identity_are_reported() -> None:
    external = fit(world()).counts["external"]
    assert (
        external["frozen_calibrator"]["fit_id"] == "gold-run"
        and external["frozen_calibrator"]["sha256"] == "sha256:abc"
    )
    shift = external["scale_shift"]
    assert 0 <= shift["mean_p_candidate"] <= 1 and shift["observed_rate_candidate"] == pytest.approx(0.5)
    assert shift["ece_candidate_rows"]["ece"] >= 0 and shift["mean_features_candidate"]["z"] is not None


def test_rows_replayed_by_several_scenarios_count_once() -> None:
    once = fit(world())
    thrice = fit(world(scenarios=("s1", "s2", "s3")))
    assert thrice.counts["external"]["candidate_rows"] == once.counts["external"]["candidate_rows"] == 120
    assert thrice.counts["external"]["replicated_rows"]["rows_before"] == 360


def test_no_cut_reaching_the_target_leaves_the_sentinel_with_the_reason() -> None:
    # present pairs score exactly as the absent ones (same z for the same index): no cut separates them
    rows = [
        replace(r, features=(0.1, -2.0 + 0.1 * int(r.content_id.split("-")[1]), 0.0, math.nan, 0.0))
        if r.label
        else r
        for r in world()
    ]
    r = fit(rows)
    assert r.status == NOT_RUN and r.values == {} and "no observed cut" in r.reason


@pytest.mark.parametrize(
    "cv",
    [CvSettings("test_split", None, None, "once", 3), CvSettings("folds", 3, 2, "every", 3)],
)
def test_the_scope_and_the_replicated_row_rule_are_required(cv: CvSettings) -> None:
    with pytest.raises(FitConfigError, match="confirm_scope: folds and fit.replicated_rows: once"):
        fit(world(), cv=cv)


def test_a_folds_run_with_fewer_groups_than_folds_is_refused() -> None:
    with pytest.raises(FitInputError, match="fit.folds.k is 7"):
        fit(world(), cv=CvSettings("folds", 7, 2, "once", 3))


def test_the_precision_target_is_the_profile_value() -> None:
    loose = fit(world(siblings=12), **{"router.precision_target": 0.5})
    strict = fit(world(siblings=12), **{"router.precision_target": 0.99})
    assert loose.status == FITTED
    assert loose.target["precision_min"] == 0.5 and strict.target["precision_min"] == 0.99


# ---- the frozen artifact and its settings -------------------------------------------------------------------------------
class _Backend:
    def __init__(self, blobs: dict[str, bytes]) -> None:
        self.blobs = blobs

    def read(self, key: str) -> bytes:
        if key not in self.blobs:
            raise ObjectNotFound(key)
        return self.blobs[key]


class _Store:
    def __init__(self, blobs: dict[str, bytes]) -> None:
        self.backend = _Backend(blobs)


def artifact(model: str = MODEL) -> bytes:
    head = {"features": FEATURES, "fill": FILL, "coef": [0.0, 1.0, 0.0, 0.0, 0.0], "intercept": -1.0}
    keyword = {
        "features": ["rank_fraction", "z", "is_own"],
        "fill": {"z": 0.0},
        "coef": [0.0, 1.0, 0.0],
        "intercept": 0.0,
    }
    doc = {
        "schema": "router_calibrator.v0",
        "kind": "logistic",
        "identity": {"embedding_model_id": model, "fit_id": "", "evidence_report": ""},
        "heads": {"concept": head, "keyword": keyword},
    }
    return canonical(finalize(doc, "gold-run", "evidence/fit/gold-run/fit_evidence.md"))


def test_the_frozen_artifact_is_read_by_the_s6_reader_and_a_wrong_one_is_refused() -> None:
    s = cal_settings(vlm=False)
    store: Any = _Store({"cal.json": artifact()})
    assert load_frozen(store, s, "cal.json", MODEL).fit_id == "gold-run"
    with pytest.raises(FitInputError, match="no file 'gone.json'"):
        load_frozen(store, s, "gone.json", MODEL)
    with pytest.raises(FitInputError, match="fitted on embedding model"):
        load_frozen(store, s, "cal.json", "another-model")
    store.backend.blobs["bad.json"] = artifact().replace(b'"intercept":-1.0', b'"intercept":-2.0')
    with pytest.raises(FitInputError, match="sha256 does not match"):
        load_frozen(store, s, "bad.json", MODEL)


def test_the_external_settings_need_the_calibrator_and_refuse_a_path() -> None:
    assert (
        ExternalSettings.from_values({"fit": {"external_validation": {"calibrator": "c.json"}}}).calibrator
        == "c.json"
    )
    for fit_block, text in (
        ({}, "external_validation: missing|missing"),
        ({"external_validation": {}}, "calibrator: missing"),
        ({"external_validation": {"calibrator": "a/b.json"}}, "plain artifact name"),
        ({"external_validation": {"calibrator": 3}}, "plain artifact name"),
        ({"external_validation": {"calibrator": "c.json", "x": 1}}, "unknown keys"),
    ):
        with pytest.raises(FitConfigError, match=text):
            ExternalSettings.from_values({"fit": fit_block})


# ---- decision 256 -------------------------------------------------------------------------------------------------------
@given(st.floats(0.01, 0.99), st.floats(0.01, 0.99))
def test_the_combined_cut_is_the_higher_of_the_two(a: float, b: float) -> None:
    assert combine_cuts(a, b) == combine_cuts(b, a) == max(a, b) and combine_cuts(a, b) >= min(a, b)


def test_one_missing_cut_adopts_nothing() -> None:
    assert (
        combine_cuts(None, 0.5) is None
        and combine_cuts(0.5, None) is None
        and combine_cuts(None, None) is None
    )


def write_record(project: Path, run: str, results: list[dict[str, Any]], model: Any = DEV_EMBEDDING) -> None:
    directory = project / "evidence" / "fit" / run
    directory.mkdir(parents=True, exist_ok=True)
    (directory / REPORT_MD).write_text("# evidence\n", encoding="utf-8")
    record = {
        "origin": "dev",
        "values": {},
        "embedding_model": model,
        "info": {"scenarios": {}, "embedding_model": model},
        "results": results,
    }
    (directory / REPORT_JSON).write_text(json.dumps(record), encoding="utf-8")


def gold_result(value: float | None, status: str = FITTED) -> dict[str, Any]:
    return {
        "name": GOLD_NAME,
        "status": status,
        "reason": "r",
        "values": {} if value is None else {GOLD_KEY: value},
    }


def external_result(value: float | None, fit_id: str = "gold", status: str = FITTED) -> dict[str, Any]:
    return {
        "name": EXTERNAL_NAME,
        "status": status,
        "reason": "r",
        "values": {} if value is None else {EXTERNAL_KEY: value},
        "counts": {"external": {"frozen_calibrator": {"fit_id": fit_id}}},
    }


@pytest.mark.parametrize(
    ("gold", "external", "expected"),
    [(0.6, 0.8, 0.8), (0.9, 0.8, 0.9), (0.7, 0.7, 0.7)],
)
def test_the_overlay_gets_the_stricter_cut_through_the_one_writer_and_cites_both_records(
    project: Path, unfitted: Path, gold: float, external: float, expected: float
) -> None:
    write_record(project, "gold", [gold_result(gold)])
    write_record(project, "ext", [external_result(external)])
    overlay = unfitted / "curation.dev.fitted.yaml"
    result, record, facts = run_combine(
        _Config(),
        fit_settings(),
        project_root=project,
        run_id="comb",
        overlay=overlay,
        gold_run="gold",
        external_run="ext",
    )
    assert result.status == FITTED and result.values == {GOLD_KEY: expected} and facts["combined"] == expected
    text = overlay.read_text(encoding="utf-8")
    assert f"evidence/fit/comb/{REPORT_MD}" in text and "router:" in text
    saved = json.loads(record.read_text(encoding="utf-8"))
    cited = saved["info"]["combine"]
    assert cited["gold"]["evidence"].endswith("gold/fit_result.json") and cited["external"][
        "evidence"
    ].endswith("ext/fit_result.json")


@pytest.mark.parametrize(
    ("gold", "external", "text"),
    [
        (gold_result(None, NOT_RUN), external_result(0.8), "router.candidate_strong is 'not_run'"),
        (
            gold_result(0.6),
            external_result(None, status=UNCONFIRMED),
            "external.candidate_strong is 'unconfirmed'",
        ),
        (gold_result(0.6), external_result(0.8, fit_id="another-run"), "different probability scales"),
    ],
)
def test_without_two_confirmed_cuts_on_one_scale_only_evidence_is_written(
    project: Path, unfitted: Path, gold: dict[str, Any], external: dict[str, Any], text: str
) -> None:
    write_record(project, "gold", [gold])
    write_record(project, "ext", [external])
    overlay = unfitted / "curation.dev.fitted.yaml"
    before = overlay.read_bytes()
    result, record, facts = run_combine(
        _Config(),
        fit_settings(),
        project_root=project,
        run_id="comb",
        overlay=overlay,
        gold_run="gold",
        external_run="ext",
    )
    assert result.status == NOT_RUN and text in result.reason and facts["combined"] is None
    assert overlay.read_bytes() == before and record.is_file()  # evidence only, the overlay is untouched


def test_a_missing_record_or_the_same_run_id_is_refused(project: Path, unfitted: Path) -> None:
    with pytest.raises(FitInputError, match="cannot be read"):
        read_cuts(project, "evidence/fit", "gold", "ext")
    write_record(project, "gold", [gold_result(0.6)])
    write_record(project, "ext", [external_result(0.8)])
    with pytest.raises(Exception, match="must differ"):
        run_combine(
            _Config(),
            fit_settings(),
            project_root=project,
            run_id="gold",
            overlay=unfitted / "curation.dev.fitted.yaml",
            gold_run="gold",
            external_run="ext",
        )
    gold, ext = read_cuts(project, "evidence/fit", "gold", "ext")
    assert combined_result(gold, ext, "gold", "ext")[0].values == {GOLD_KEY: 0.8}


class _Config:
    def config_hash(self) -> str:
        return "sha256:combine-test"
