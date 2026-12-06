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
from cv_helpers import cv_settings, fit_settings_for_cv, grouped_world
from hypothesis import given
from hypothesis import strategies as st
from test_fit_merge import _bound, _loaded, _write_record
from test_fit_run import DEV_EMBEDDING, StubConfig, fit_settings, fitted_results
from test_fit_run import world as fit_world

from curation.fit import calibration, router
from curation.fit import overlay as fit_overlay
from curation.fit import run as fit_run
from curation.fit.artifacts import finalize
from curation.fit.combine import (
    BASIS_HASH,
    BASIS_RUN,
    COMBINED_NAME,
    GOLD_KEY,
    GOLD_NAME,
    combine_cuts,
    combined_result,
    read_cuts,
    run_combine,
)
from curation.fit.cv_settings import CvSettings
from curation.fit.errors import FitConfigError, FitError, FitInputError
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
from curation.fit.overlay import check_overlay, read_previous, write_overlay
from curation.fit.owned import OWNED_KEYS, SCALE_BOUND, release_to_owner
from curation.fit.pairs import CONCEPT_HEAD, PairRow, concept_key_of
from curation.fit.result import (
    EVIDENCE_ONLY,
    EVIDENCE_VALUES,
    FITTED,
    NOT_RUN,
    UNCONFIRMED,
    FitResult,
    evidence_only,
)
from curation.fit.run import run_fit
from curation.router.artifact import canonical
from curation.router.calibrator import Calibrator, Head
from curation.storage import ObjectNotFound
from fit_helpers import fit_open_store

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


CV = CvSettings("folds", 3, 2, "once", 3, (60, 5))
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


def write_record(
    project: Path,
    run: str,
    results: list[dict[str, Any]],
    model: Any = DEV_EMBEDDING,
    info: dict[str, Any] | None = None,
) -> None:
    directory = project / "evidence" / "fit" / run
    directory.mkdir(parents=True, exist_ok=True)
    (directory / REPORT_MD).write_text("# evidence\n", encoding="utf-8")
    record = {
        "origin": "dev",
        "values": {},
        "embedding_model": model,
        "info": {"scenarios": {}, "embedding_model": model, **(info or {})},
        "results": results,
    }
    (directory / REPORT_JSON).write_text(json.dumps(record), encoding="utf-8")


def gold_result(value: float | None, status: str = FITTED, shape: str = "evidence") -> dict[str, Any]:
    """The gold router fit's candidate-strong result in a record. `evidence` is the shape since fix round 1 (the value in
    `data.evidence_values`); `legacy` is a record written before it (status fitted, the value in `values`)."""
    if shape == "legacy":
        return {
            "name": GOLD_NAME,
            "status": status,
            "reason": "r",
            "values": {} if value is None else {GOLD_KEY: value},
        }
    held = status == FITTED and value is not None
    return {
        "name": GOLD_NAME,
        "status": EVIDENCE_ONLY if held else status,
        "reason": "r",
        "values": {},
        "data": {EVIDENCE_VALUES: {GOLD_KEY: value}} if held else {},
    }


ARTIFACT = "router_calibrator.json"


def external_result(
    value: float | None, fit_id: str = "gold", status: str = FITTED, sha: str = "sha256:good"
) -> dict[str, Any]:
    return {
        "name": EXTERNAL_NAME,
        "status": status,
        "reason": "r",
        "values": {} if value is None else {EXTERNAL_KEY: value},
        "counts": {
            "external": {"frozen_calibrator": {"fit_id": fit_id, "artifact": ARTIFACT, "sha256": sha}}
        },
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
    # labelled double of `Config`: a profile without `router.reference` (decision 292: `combine` reads the block to refuse it)
    def __init__(self) -> None:
        self.values: dict[str, Any] = {}

    def config_hash(self) -> str:
        return "sha256:combine-test"


# ---- fix round 1, F1: `combine` alone adopts router.candidate_strong_p_min (decisions 253 and 256) -----------------------------
def comb_cfg() -> _Config:
    return _Config()


def run_a_combine(project: Path, overlay: Path, gold: float, external: float, run: str = "comb") -> FitResult:
    write_record(
        project, "gold", [gold_result(gold)], info={"calibrator_artifacts": {ARTIFACT: "sha256:good"}}
    )
    write_record(project, "ext", [external_result(external)])
    result, _, _ = run_combine(
        comb_cfg(),
        fit_settings(),
        project_root=project,
        run_id=run,
        overlay=overlay,
        gold_run="gold",
        external_run="ext",
    )
    return result


def gold_fit_results(value: float | None = 0.6) -> list[FitResult]:
    """What the gold router fit hands the overlay for the strong cut: the cut as evidence only, or the status it had."""
    got = FitResult(
        GOLD_NAME,
        FITTED if value is not None else NOT_RUN,
        "labelled double",
        values={} if value is None else {GOLD_KEY: value},
    )
    return [evidence_only(got, COMBINED_NAME)]


def test_the_gold_router_fit_keeps_its_strong_cut_as_evidence_and_adopts_nothing() -> None:
    s = fit_settings_for_cv(**{"fit.calibration.ece_max": 1.0, "router.precision_target": 0.5})
    got = {
        r.name: r
        for r in router.fit_router(s, grouped_world(), {"embedding_model_id": "emb-1"}, cv_settings(3, 2))
    }
    cut = got[GOLD_NAME]
    assert cut.status == EVIDENCE_ONLY and not cut.values and not cut.adopted
    assert isinstance(cut.data[EVIDENCE_VALUES][GOLD_KEY], float) and COMBINED_NAME in cut.reason
    assert FitResult.from_json(cut.to_json(full=True)) == cut  # the record keeps the value for `combine`
    assert not any(GOLD_KEY in r.values for r in got.values())  # no result of the router fit carries the key


def test_the_split_path_also_reports_the_strong_cut_as_evidence_only(monkeypatch: pytest.MonkeyPatch) -> None:
    def fitted(*_: Any) -> FitResult:
        return FitResult(GOLD_NAME, FITTED, "labelled double", values={GOLD_KEY: 0.7})

    monkeypatch.setattr(
        router, "_candidate_strong", fitted
    )  # labelled double: a confirmed cut on the split path
    s = fit_settings_for_cv(**{"fit.calibration.ece_max": 1.0})
    got = {r.name: r for r in router.fit_router(s, grouped_world(), {"embedding_model_id": "emb-1"})}
    assert got[GOLD_NAME].status == EVIDENCE_ONLY and got[GOLD_NAME].data[EVIDENCE_VALUES] == {GOLD_KEY: 0.7}
    assert (
        evidence_only(FitResult("x", UNCONFIRMED, "r"), "o").status == UNCONFIRMED
    )  # no value: left as it is


def test_a_gold_fit_leaves_the_key_out_of_the_overlay(project: Path, unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    results = gold_fit_results(0.6)
    rel = _write_record(project, "g-1", results, ["sc-a"])
    previous, _ = check_overlay(overlay, project, results, [rel], ["sc-a"])
    assert write_overlay(overlay, project, results, [rel], scenarios=["sc-a"], previous=previous) == {}
    assert (
        dict(read_previous(overlay, project).values) == {}
    )  # nothing is written: the key stays the sentinel
    assert not isinstance(_loaded(overlay, project)["router"]["candidate_strong_p_min"], float)


def test_a_stale_gold_value_is_released_by_any_later_fit_while_a_combined_one_stays(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    # an overlay written before the rule: the gold fit adopted the key itself (labelled double of the old writer)
    old = [FitResult(GOLD_NAME, FITTED, "labelled double", values={GOLD_KEY: 0.6})]
    monkeypatch.setattr(fit_overlay, "OWNED_KEYS", {})
    rel = _write_record(project, "g-old", old, ["sc-a"])
    previous, _ = check_overlay(overlay, project, old, [rel], ["sc-a"])
    write_overlay(overlay, project, old, [rel], scenarios=["sc-a"], previous=previous)
    monkeypatch.undo()
    assert GOLD_KEY in read_previous(overlay, project).values
    # a gold fit that confirms a cut on other scenarios still releases it (the owner ran or not: a stale value never stands)
    new = gold_fit_results(0.65)
    rel2 = _write_record(project, "g-new", new, ["sc-other"])
    previous, merged = check_overlay(overlay, project, new, [rel2], ["sc-other"])
    assert GOLD_KEY in merged.released and "decisions 253 and 256" in merged.released[GOLD_KEY]
    write_overlay(overlay, project, new, [rel2], scenarios=["sc-other"], previous=previous)
    assert GOLD_KEY not in read_previous(overlay, project).values


def test_a_gold_refit_after_a_combine_does_not_replace_the_combined_value(
    project: Path, unfitted: Path
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    assert run_a_combine(project, overlay, 0.6, 0.8).values == {GOLD_KEY: 0.8}
    assert _loaded(overlay, project)["router"]["candidate_strong_p_min"] == 0.8
    for scenarios in (
        ["sc-a"],
        [],
    ):  # a refit on other scenarios, and one on none: the combined value is the same
        results = gold_fit_results(0.65)
        rel = _write_record(project, "g-2", results, scenarios)
        previous, merged = check_overlay(overlay, project, results, [rel], scenarios)
        assert GOLD_KEY not in merged.released
        write_overlay(overlay, project, results, [rel], scenarios=scenarios, previous=previous)
        assert _loaded(overlay, project)["router"]["candidate_strong_p_min"] == 0.8
        assert GOLD_KEY in _bound(overlay)["comb"]  # still bound to the combine record


def test_release_to_owner_moves_an_owned_value_and_leaves_everything_else() -> None:
    assert OWNED_KEYS == {GOLD_KEY: COMBINED_NAME}
    legacy = FitResult(GOLD_NAME, FITTED, "r", values={GOLD_KEY: 0.6})  # a shard cached before the rule
    mixed = FitResult("x.y", FITTED, "r", values={GOLD_KEY: 0.7, "a.b": 1})
    own = FitResult(COMBINED_NAME, FITTED, "r", values={GOLD_KEY: 0.8})
    plain = FitResult("p", FITTED, "r", values={"a.b": 2})
    gone = FitResult(GOLD_NAME, UNCONFIRMED, "r")
    a, b, c, d, e = release_to_owner([legacy, mixed, own, plain, gone])
    assert (a.status, dict(a.values), a.data[EVIDENCE_VALUES]) == (EVIDENCE_ONLY, {}, {GOLD_KEY: 0.6})
    assert (b.status, dict(b.values), b.data[EVIDENCE_VALUES]) == (FITTED, {"a.b": 1}, {GOLD_KEY: 0.7})
    assert (c, d, e) == (own, plain, gone) and not a.adopted and b.adopted


def test_run_fit_hands_a_cached_gold_value_back_to_combine(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A router shard cached before the rule still holds the key in `values`: `run_fit` must not adopt it (nor fail)."""
    monkeypatch.setattr(
        fit_run, "load_inputs", lambda store, config, ids: fit_world()
    )  # labelled double of S0-S4
    legacy = FitResult(GOLD_NAME, FITTED, "labelled double", values={GOLD_KEY: 0.6})
    monkeypatch.setattr(
        fit_run,
        "run_experiments",
        lambda store, settings, inputs, soft=None, cal_settings=None: (
            [*fitted_results(project), legacy],
            [],
        ),
    )
    overlay = unfitted / "curation.dev.fitted.yaml"
    store = fit_open_store(project)
    try:
        report = run_fit(
            store, StubConfig(), fit_settings(), ["sc-b"], project_root=project, run_id="r1", overlay=overlay
        )
    finally:
        store.close("run-1")
    assert GOLD_KEY not in report.overlay_values and report.overlay_values  # other keys are adopted as before
    assert {r.name: r.status for r in report.results}[GOLD_NAME] == EVIDENCE_ONLY
    assert GOLD_KEY not in read_previous(overlay, project).values


def test_no_result_but_the_combined_one_may_adopt_the_key(project: Path, unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    for name in (GOLD_NAME, EXTERNAL_NAME, "router.present"):
        rows = [FitResult(name, FITTED, "labelled double", values={GOLD_KEY: 0.9})]
        rel = _write_record(project, "other", rows, ["sc-a"])
        with pytest.raises(FitError, match=r"adopted only by `combine\.candidate_strong`"):
            check_overlay(overlay, project, rows, [rel], ["sc-a"])
    ok = [FitResult(COMBINED_NAME, FITTED, "labelled double", values={GOLD_KEY: 0.9})]
    rel = _write_record(project, "mine", ok, [])
    check_overlay(overlay, project, ok, [rel], None)  # the owner passes


def test_a_later_combine_replaces_an_earlier_combined_value(project: Path, unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    run_a_combine(project, overlay, 0.6, 0.8, run="comb-1")
    run_a_combine(project, overlay, 0.9, 0.8, run="comb-2")
    assert _loaded(overlay, project)["router"]["candidate_strong_p_min"] == 0.9
    assert GOLD_KEY in _bound(overlay)["comb-2"] and "comb-1" not in _bound(overlay)


def test_combine_reads_the_gold_cut_from_the_evidence_record_and_still_reads_an_older_record(
    project: Path,
) -> None:
    write_record(project, "gold", [gold_result(0.6)])  # evidence_only, value in data.evidence_values
    write_record(project, "old", [gold_result(0.7, shape="legacy")])  # fitted, value in values
    write_record(project, "ext", [external_result(0.8)])
    assert read_cuts(project, "evidence/fit", "gold", "ext")[0].value == 0.6
    assert read_cuts(project, "evidence/fit", "old", "ext")[0].value == 0.7
    real = evidence_only(FitResult(GOLD_NAME, FITTED, "r", values={GOLD_KEY: 0.55}), COMBINED_NAME)
    write_record(project, "real", [real.to_json()])  # the record shape the router fit writes
    assert read_cuts(project, "evidence/fit", "real", "ext")[0].value == 0.55
    write_record(project, "none", [gold_result(None, UNCONFIRMED)])
    assert read_cuts(project, "evidence/fit", "none", "ext")[0].value is None


# ---- fix round 1, F6: the one-scale check compares the calibrator hash too -------------------------------------------------
def combine_with(project: Path, unfitted: Path, gold_hashes: dict[str, str] | None, frozen_sha: str) -> Any:
    info = None if gold_hashes is None else {"calibrator_artifacts": gold_hashes}
    write_record(project, "gold", [gold_result(0.6)], info=info)
    write_record(project, "ext", [external_result(0.8, sha=frozen_sha)])
    overlay = unfitted / "curation.dev.fitted.yaml"
    before = overlay.read_bytes()
    result, _, facts = run_combine(
        comb_cfg(),
        fit_settings(),
        project_root=project,
        run_id="comb",
        overlay=overlay,
        gold_run="gold",
        external_run="ext",
    )
    return result, facts, overlay.read_bytes() == before


def test_the_same_run_id_with_another_calibrator_hash_is_not_combined(project: Path, unfitted: Path) -> None:
    result, facts, untouched = combine_with(project, unfitted, {ARTIFACT: "sha256:good"}, "sha256:refit")
    assert result.status == NOT_RUN and "artifact changed after the gold run" in result.reason
    assert "sha256:refit" in result.reason and "sha256:good" in result.reason
    assert facts["combined"] is None and untouched and facts["scale_check"] == BASIS_HASH


def test_the_same_hash_is_combined_and_the_basis_is_recorded(project: Path, unfitted: Path) -> None:
    result, facts, untouched = combine_with(project, unfitted, {ARTIFACT: "sha256:good"}, "sha256:good")
    assert result.status == FITTED and facts["scale_check"] == BASIS_HASH and not untouched


def test_a_gold_record_that_names_no_such_artifact_is_not_combined(project: Path, unfitted: Path) -> None:
    result, _, untouched = combine_with(project, unfitted, {"other.json": "sha256:good"}, "sha256:good")
    assert result.status == NOT_RUN and untouched


def test_a_gold_record_without_a_hash_is_compared_by_run_id_only_and_says_so(
    project: Path, unfitted: Path
) -> None:
    result, facts, untouched = combine_with(project, unfitted, None, "sha256:anything")
    assert result.status == FITTED and facts["scale_check"] == BASIS_RUN and not untouched


# ---- fix round 2, RR1: a cut never outlives the artifact whose scale it is on ---------------------------------------------
KIND_KEY, POINTER_KEY = "router.calibrator.kind", "router.calibrator.artifact"


def refit_with_head(
    project: Path, overlay: Path, sha: str, run: str = "g-2", scenarios: tuple[str, ...] = ("sc-a",)
) -> fit_overlay.Merged:
    """A gold router refit that adopts the head `ARTIFACT` (written with `sha`) and keeps its own strong cut as evidence."""
    head = FitResult(
        "router.calibrator",
        FITTED,
        "labelled double",
        values={KIND_KEY: "logistic", POINTER_KEY: ARTIFACT},
    )
    results = [head, *gold_fit_results(0.65)]
    rel = _write_record(project, run, results, list(scenarios))
    planned = {ARTIFACT: sha}
    previous, merged = check_overlay(overlay, project, results, [rel], list(scenarios), None, planned)
    write_overlay(
        overlay, project, results, [rel], scenarios=list(scenarios), previous=previous, calibrators=planned
    )
    return merged


def test_a_gold_refit_that_changes_the_head_releases_the_combined_cut(project: Path, unfitted: Path) -> None:
    """Opus's probe, inverted: combine, then a gold refit that writes a different head under the same name."""
    overlay = unfitted / "curation.dev.fitted.yaml"
    assert run_a_combine(project, overlay, 0.6, 0.8).values == {GOLD_KEY: 0.8}
    merged = refit_with_head(project, overlay, "sha256:refit")
    assert "sha256:refit" in merged.released[GOLD_KEY] and "sha256:good" in merged.released[GOLD_KEY]
    assert GOLD_KEY not in read_previous(overlay, project).values  # back to the sentinel
    assert not isinstance(_loaded(overlay, project)["router"]["candidate_strong_p_min"], float)
    assert set(_bound(overlay)["g-2"]) == {KIND_KEY, POINTER_KEY}  # the new head itself stands


def test_a_gold_refit_that_writes_the_same_head_keeps_the_combined_cut(project: Path, unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    run_a_combine(project, overlay, 0.6, 0.8)
    merged = refit_with_head(project, overlay, "sha256:good")  # the hash the combine record cites
    assert GOLD_KEY not in merged.released
    assert _loaded(overlay, project)["router"]["candidate_strong_p_min"] == 0.8
    assert GOLD_KEY in _bound(overlay)["comb"]


def test_the_combine_record_cites_the_frozen_calibrator_the_cut_stands_on(
    project: Path, unfitted: Path
) -> None:
    run_a_combine(project, unfitted / "curation.dev.fitted.yaml", 0.6, 0.8)
    saved = json.loads((project / "evidence" / "fit" / "comb" / REPORT_JSON).read_text(encoding="utf-8"))
    assert saved["info"]["calibrator_artifacts"] == {ARTIFACT: "sha256:good"}


def test_run_fit_hands_the_hash_of_the_head_it_writes_to_the_overlay_merge(
    project: Path, unfitted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wiring of `run_fit`: the planned hash of the artifact reaches both the check and the write of the overlay."""
    overlay = unfitted / "curation.dev.fitted.yaml"
    run_a_combine(project, overlay, 0.6, 0.8)
    monkeypatch.setattr(
        fit_run, "load_inputs", lambda store, config, ids: fit_world()
    )  # labelled double of S0-S4
    doc = {"schema": "router_calibrator.v0", "identity": {"fit_id": "", "evidence_report": ""}}
    head = FitResult(
        "router.calibrator",
        FITTED,
        "labelled double",
        values={KIND_KEY: "logistic", POINTER_KEY: ARTIFACT},
        artifacts={ARTIFACT: doc},
    )
    monkeypatch.setattr(
        fit_run,
        "run_experiments",
        lambda store, settings, inputs, soft=None, cal_settings=None: ([head, *gold_fit_results(0.65)], []),
    )
    store = fit_open_store(project)
    try:
        report = run_fit(
            store, StubConfig(), fit_settings(), ["sc-b"], project_root=project, run_id="r1", overlay=overlay
        )
    finally:
        store.close("run-1")
    assert GOLD_KEY in report.overlay_released and GOLD_KEY not in read_previous(overlay, project).values
    assert POINTER_KEY in report.overlay_values


OLD_REPORT, NEW_REPORT = "evidence/fit/old/fit_evidence.md", "evidence/fit/new/fit_evidence.md"


def held(key: str, hashes: dict[str, str]) -> fit_overlay.Previous:
    owner = COMBINED_NAME if key in OWNED_KEYS else "some.experiment"
    return fit_overlay.Previous(
        {key: 0.5}, {key: OLD_REPORT}, {key: owner}, {OLD_REPORT: frozenset({"sc-a"})}, {OLD_REPORT: hashes}
    )


@pytest.mark.parametrize("key", sorted(SCALE_BOUND))
def test_every_scale_bound_key_goes_when_its_artifact_is_replaced_and_stays_otherwise(key: str) -> None:
    results = [FitResult("other.head", FITTED, "labelled double", values={SCALE_BOUND[key]: "a.json"})]

    def run(hashes: dict[str, str], written: dict[str, str] | None) -> fit_overlay.Merged:
        return fit_overlay.merge(held(key, hashes), results, [NEW_REPORT], ["sc-b"], None, written)

    assert key in run({"a.json": "sha256:old"}, {"a.json": "sha256:new"}).released  # another head
    assert (
        key in run({}, {"a.json": "sha256:new"}).released
    )  # the record names no hash: it cannot show the cut fits
    assert (
        key in run({"b.json": "sha256:x"}, {"a.json": "sha256:new"}).released
    )  # no hash for this head either
    same = run({"a.json": "sha256:old"}, {"a.json": "sha256:old"})
    assert key in same.values and key not in same.released  # the same head
    other = run({"a.json": "sha256:old"}, {"b.json": "sha256:new"})
    assert key in other.values  # another artifact is replaced, not this one
    assert key in run({}, None).values  # no artifact written by this run


def test_the_owned_key_is_scale_bound_and_the_table_names_only_pointer_keys() -> None:
    assert set(OWNED_KEYS) <= set(SCALE_BOUND) and SCALE_BOUND[GOLD_KEY] == POINTER_KEY
    assert (
        set(SCALE_BOUND)
        == {  # the sweep of fix round 2: every cut on the probability scale of a fitted artifact
            "router.present_p_min",
            "router.keyword_present_p_min",
            "router.absent_p_max",
            "router.candidate_p_min",
            "router.candidate_strong_p_min",
            "router.reference.present_p_min",  # T-REFFALLBACK (decision 292): the reference head's own scale
            "router.reference.absent_p_max",
            "router.reference.candidate_p_min",
            "decision.vlm_present_p_min",
            "decision.vlm_absent_p_max",
            "decision.vlm_candidate_present_p_min",  # T-VLMKINDS: the candidate kind's cuts are on the same file's scale
            "decision.vlm_candidate_absent_p_max",
            "vlm.keyword_verification.p_min",
        }
    )
    assert set(SCALE_BOUND.values()) == {
        POINTER_KEY,
        "router.reference.artifact",
        "vlm.stage.calibration_artifact",
    }


# ---- fix round 2, RR2: one key, one adopting result per run -------------------------------------------------------------------
def test_two_results_adopting_one_key_in_one_run_are_refused() -> None:
    a = FitResult("exp.one", FITTED, "labelled double", values={"filters.x.y": 1.0})
    b = FitResult("exp.two", FITTED, "labelled double", values={"filters.x.y": 2.0, "filters.z": 3})
    with pytest.raises(FitError, match=r"filters\.x\.y is adopted by both `exp\.one` and `exp\.two`"):
        fit_overlay.merge(fit_overlay.Previous(), [a, b], [NEW_REPORT], None)
    c = FitResult("exp.two", UNCONFIRMED, "labelled double")  # a result that adopts nothing never clashes
    assert fit_overlay.merge(fit_overlay.Previous(), [a, c], [NEW_REPORT], None).adopted == {
        "filters.x.y": 1.0
    }
