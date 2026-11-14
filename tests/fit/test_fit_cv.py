"""T-FITCV: the router fit confirmed by folds (`fit/cv.py`): the aggregation across folds, the three pre-mortem cases (a leak
across folds, an empty fold, held-out rows scored at the wrong cut), concurrency, evidence, and that the defaults leave
today's fit untouched. A crafted fold run is a labelled double of `_fold_run`; the rest runs the real code on synthetic rows."""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from cal_helpers import cal_settings
from cv_helpers import INFO, cv_settings, fit_settings_for_cv, grouped_world

from curation.fit import cv as cv_module
from curation.fit import router as router_module
from curation.fit import run as fit_run
from curation.fit.cal_inputs import CalData
from curation.fit.cv import FoldRun, Outcome, fit_router_folds
from curation.fit.cv_settings import CvSettings
from curation.fit.errors import FitConfigError, FitError
from curation.fit.evidence import render_markdown
from curation.fit.inputs import FitInputs
from curation.fit.pairs import PairRow
from curation.fit.result import DEV, FITTED, NOT_RUN, TEST, UNCONFIRMED, FitResult
from curation.fit.router import NAMES, _fit_router_split, fit_router
from curation.fit.run import run_experiments, run_fit
from fit_helpers import fit_open_store
from fit_helpers import fit_settings as base_settings
from test_fit_health import folders as health_world

C, F, N = "confirmed", "unconfirmed", "not_run"
Plan = dict[str, Sequence[tuple[str, int | None, int | None]]]


def by_name(results: Sequence[FitResult]) -> dict[str, FitResult]:
    return {r.name: r for r in results}


def crafted(plan: Plan) -> Callable[..., FoldRun]:
    """A labelled double of `_fold_run`: the outcomes come from `plan` (name -> one (status, k, n) per fold); the held-out
    probabilities are a constant, so only the aggregation across folds is under test."""

    def run(
        s: Any, concept: Sequence[PairRow], keyword: Sequence[PairRow], fold_of: dict[str, int], f: int
    ) -> FoldRun:
        held_c = [i for i, r in enumerate(concept) if fold_of[r.group] == f]
        held_k = [i for i, r in enumerate(keyword) if fold_of[r.group] == f]
        out = {
            name: Outcome(name, f, *plan.get(name, [(C, 1, 1)] * 9)[f], reason="crafted") for name in NAMES
        }
        return FoldRun(
            f, 2, len(held_c), len(held_k), out, {i: 0.5 for i in held_c}, {i: 0.5 for i in held_k}
        )

    return run


def settings_loose() -> Any:
    """The ECE bound 1.0 passes any probabilities, so the crafted folds decide the cuts alone."""
    return fit_settings_for_cv(**{"fit.calibration.ece_max": 1.0})


def run_plan(monkeypatch: pytest.MonkeyPatch, plan: Plan, need: int) -> dict[str, FitResult]:
    monkeypatch.setattr(cv_module, "_fold_run", crafted(plan))
    return by_name(fit_router_folds(settings_loose(), grouped_world(), INFO, cv_settings(3, need)))


# ---- the rule across folds (the off-by-one and the pooled counts) -------------------------------------------------------
GOOD = [(C, 48, 50), (C, 48, 50), (F, 45, 50)]  # precision target 0.9: 141 / 150 pooled


def test_a_value_needs_the_confirming_count_and_both_cases_of_the_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    two = run_plan(monkeypatch, {NAMES[1]: GOOD}, 2)[NAMES[1]]
    three = run_plan(monkeypatch, {NAMES[1]: GOOD}, 3)[NAMES[1]]
    assert two.status == FITTED and "2 of 3 folds confirm" in two.reason
    assert three.status == UNCONFIRMED and not three.values and "needs 3" in three.reason


def test_the_pooled_out_of_fold_counts_must_confirm_too(monkeypatch: pytest.MonkeyPatch) -> None:
    weak = [(C, 48, 50), (C, 48, 50), (F, 20, 50)]  # two folds confirm, but 116 / 150 = 0.77 pooled
    got = run_plan(monkeypatch, {NAMES[1]: weak}, 2)[NAMES[1]]
    assert got.status == UNCONFIRMED and not got.values
    assert got.counts["folds"]["pooled"] == {
        "k": 116,
        "n": 150,
        "confirmed": False,
        "folds_without_counts": 0,
    }
    assert [m.split for m in got.metrics] == ["out_of_fold"] and (got.metrics[0].k, got.metrics[0].n) == (
        116,
        150,
    )


def test_a_fold_without_counts_fails_and_a_run_of_empty_folds_confirms_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one_missing = [(C, 48, 50), (C, 48, 50), (N, None, None)]
    ok = run_plan(monkeypatch, {NAMES[1]: one_missing}, 2)[NAMES[1]]
    assert ok.status == FITTED and ok.counts["folds"]["pooled"]["folds_without_counts"] == 1
    assert run_plan(monkeypatch, {NAMES[1]: one_missing}, 3)[NAMES[1]].status == UNCONFIRMED
    empty = [(C, 0, 0)] * 3  # every fold "confirms" with nothing held out: the pooled count has no rows
    assert run_plan(monkeypatch, {NAMES[1]: empty}, 1)[NAMES[1]].status == UNCONFIRMED


def test_absent_needs_a_confirmed_present_and_the_calibrator_needs_its_folds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan: Plan = {NAMES[1]: [(F, 20, 50)] * 3, NAMES[2]: [(C, 48, 50)] * 3}
    got = run_plan(monkeypatch, plan, 2)
    assert got[NAMES[1]].status == UNCONFIRMED
    assert got[NAMES[2]].status == NOT_RUN and "not confirmed" in got[NAMES[2]].reason
    bad_cal = run_plan(monkeypatch, {NAMES[0]: [(C, None, None), (F, None, None), (F, None, None)]}, 2)
    assert (
        bad_cal[NAMES[0]].status == NOT_RUN
        and "only 1 of 3 folds confirm the calibration" in bad_cal[NAMES[0]].reason
    )
    assert all(
        bad_cal[n].status == NOT_RUN and "calibrator was not fitted" in bad_cal[n].reason for n in NAMES[1:]
    )


def test_the_confirmed_values_are_the_refit_on_all_pooled_rows_not_a_folds_cut(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    got = run_plan(monkeypatch, {n: [(C, 50, 50)] * 3 for n in NAMES}, 2)
    rows = grouped_world()
    both = [replace(r, split=DEV) for r in rows] + [replace(r, split=TEST) for r in rows]
    pooled = by_name(_fit_router_split(settings_loose(), both, INFO, gate_calibration=False))
    assert dict(got[NAMES[1]].values) == dict(pooled[NAMES[1]].values) and got[NAMES[1]].values
    assert dict(got[NAMES[3]].values) == dict(pooled[NAMES[3]].values)
    assert got[NAMES[0]].artifacts == pooled[NAMES[0]].artifacts


# ---- pre-mortem 1: a group never sits on both sides of a fold --------------------------------------------------------------
def test_no_split_group_is_in_the_training_part_and_the_held_out_part_of_one_fold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = router_module._fit_head
    seen: list[tuple[set[str], set[str]]] = []

    def spy(name: str, names: tuple[str, ...], rows: Sequence[PairRow], s: Any) -> Any:
        seen.append(({r.group for r in rows if r.split == DEV}, {r.group for r in rows if r.split == TEST}))
        return real(name, names, rows, s)

    monkeypatch.setattr(cv_module, "_fit_head", spy)
    fit_router_folds(fit_settings_for_cv(), grouped_world(), INFO, cv_settings())
    assert len(seen) == 6 and all(train and held and not (train & held) for train, held in seen)


# ---- pre-mortem 2: an empty fold ----------------------------------------------------------------------------------------
def test_a_fold_that_holds_no_present_rows_confirms_nothing_when_every_fold_is_needed() -> None:
    rows = grouped_world(groups=3)
    rows = [r for r in rows if r.group != "g2" or not r.label]  # the group g2 has no present row at all
    results = by_name(fit_router_folds(fit_settings_for_cv(), rows, INFO, cv_settings(3, 3)))
    cal = results[NAMES[0]]
    assert cal.status == NOT_RUN and "only 2 of 3 folds confirm the calibration" in cal.reason
    held = [r for r in cal.counts["folds"]["table"] if r["status"] == N]
    assert len(held) == 1 and held[0]["k"] is None and "0 present" in held[0]["reason"]  # listed, no counts
    assert all(results[n].status == NOT_RUN for n in NAMES[1:])


# ---- pre-mortem 3: held-out rows are scored at the fold's own cut, never in-sample ----------------------------------
def test_a_group_the_other_folds_cannot_predict_fails_its_own_fold_from_held_out_rows_only() -> None:
    rows = [replace(r, label=not r.label) if r.group == "g0" else r for r in grouped_world(groups=3)]
    s = fit_settings_for_cv()
    fold_of = {"g0": 0, "g1": 1, "g2": 2}
    concept = [r for r in rows if r.head == "concept"]
    keyword = [r for r in rows if r.head == "keyword"]
    run0 = cv_module._fold_run(s, concept, keyword, fold_of, 0)
    present = run0.outcomes[NAMES[1]]
    assert present.status != C and present.k is not None and present.n is not None
    assert 0 < present.n <= run0.held_concept and present.k / present.n < s.precision_target
    run1 = cv_module._fold_run(
        s, concept, keyword, fold_of, 1
    )  # another fold, trained with the flipped group: not 0 / 0
    n1 = run1.outcomes[NAMES[1]].n
    assert n1 is None or n1 <= run1.held_concept
    assert set(run0.oof_concept) == {i for i, r in enumerate(concept) if r.group == "g0"}


# ---- the folds are independent: they run at the same time ------------------------------------------------------------------
def test_the_folds_run_concurrently_one_worker_per_fold(monkeypatch: pytest.MonkeyPatch) -> None:
    gate = threading.Barrier(
        3, timeout=20
    )  # all three folds must be inside `_fold_run` at once, or the barrier breaks
    inner = crafted({})

    def waiting(*args: Any) -> FoldRun:
        gate.wait()
        return inner(*args)

    monkeypatch.setattr(cv_module, "_fold_run", waiting)
    fit_router_folds(settings_loose(), grouped_world(), INFO, cv_settings(3, 1))
    assert gate.n_waiting == 0


# ---- a real run: the shape of the result and the evidence -------------------------------------------------------------------
def test_a_real_folds_run_reports_every_fold_and_the_scope_in_the_evidence() -> None:
    results = fit_router_folds(fit_settings_for_cv(), grouped_world(), INFO, cv_settings())
    assert [r.name for r in results] == list(NAMES)
    block = results[1].counts["folds"]
    assert block["folds"] == 3 and block["min_confirming_folds"] == 2 and len(block["table"]) == 3
    assert block["assignment_digest"].startswith("sha256:") and sum(block["groups_per_fold"]) == 6
    assert block["seed"] == 3 and "no_untouched_split" in block
    assert {row["name"] for row in results[0].tables["cv_folds_router"]} == set(NAMES)
    assert "reliability_router_concept_oof" in results[0].tables
    text = render_markdown(
        results,
        run_id="r",
        config_hash="sha256:x",
        settings=base_settings(),
        info={"confirm_scope": {"scope": "folds", "folds": 3, "min_confirming_folds": 2, "seed": 3}},
        overlay="o",
        bulk="b",
    )
    assert "no untouched split remains" in text and "| Fold | Outcome | Held-out k / n" in text
    assert block["assignment_digest"] in text


def test_a_rerun_gives_the_same_results_whatever_the_thread_timing() -> None:
    a = [
        r.to_json(full=True)
        for r in fit_router_folds(fit_settings_for_cv(), grouped_world(), INFO, cv_settings())
    ]
    b = [
        r.to_json(full=True)
        for r in fit_router_folds(fit_settings_for_cv(), grouped_world(), INFO, cv_settings())
    ]
    assert a == b


def test_more_folds_than_groups_is_refused_with_the_counts() -> None:
    with pytest.raises(FitError, match=r"fit\.folds\.k is 8 but the labelled rows hold only 6 split group"):
        fit_router_folds(fit_settings_for_cv(), grouped_world(), INFO, cv_settings(8, 2))


def test_rows_without_a_group_are_refused_by_the_folds_scope_only() -> None:
    rows = [replace(r, group="") for r in grouped_world()]
    with pytest.raises(FitError, match="no split group"):
        fit_router(fit_settings_for_cv(), rows, INFO, cv_settings())
    assert (
        fit_router(fit_settings_for_cv(), rows, INFO)[0].status == FITTED
    )  # the test split never reads the group


# ---- the defaults leave today's fit untouched; `once` counts a replayed pair once -----------------------------------------
def dump(results: Sequence[FitResult]) -> list[dict[str, Any]]:
    return [r.to_json(full=True) for r in results]


def test_the_default_scope_gives_the_result_of_the_single_split_whatever_the_group_and_key_fields_hold() -> (
    None
):
    rows = grouped_world()
    plain = [replace(r, group="", concept_key="") for r in rows]
    s = fit_settings_for_cv()
    default = CvSettings.from_values({"fit": {"confirm": "point_estimate"}, "ground_truth": {"seed": 3}})
    assert dump(fit_router(s, rows, INFO)) == dump(fit_router(s, plain, INFO))
    assert dump(fit_router(s, rows, INFO, default)) == dump(fit_router(s, plain, INFO))
    assert dump(fit_router(s, rows, INFO, default)) == dump(_fit_router_split(s, rows, INFO))


def test_once_counts_a_pair_replayed_by_three_scenarios_as_one_and_says_so() -> None:
    rows = grouped_world()
    copies = [replace(r, scenario=f"s{j}") for j in range(3) for r in rows]
    s = fit_settings_for_cv()
    once = CvSettings("test_split", None, None, "once", 3)
    got = fit_router(s, copies, INFO, once)
    single = fit_router(s, rows, INFO)
    assert [(r.name, r.status, dict(r.values)) for r in got] == [
        (r.name, r.status, dict(r.values)) for r in single
    ]
    report = got[0].counts["replicated_rows"]
    assert (report["rows_before"], report["rows_after"], report["pairs_with_differing_features"]) == (
        3 * len(rows),
        len(rows),
        0,
    )
    assert any("fit.replicated_rows is `once`" in n for n in got[0].notes)
    every = fit_router(s, copies, INFO)
    assert "replicated_rows" not in every[0].counts


def test_once_composes_with_the_folds_scope() -> None:
    rows = grouped_world()
    copies = [replace(r, scenario=f"s{j}") for j in range(2) for r in rows]
    got = fit_router(fit_settings_for_cv(), copies, INFO, cv_settings(3, 2, "once"))
    assert (
        got[0].counts["replicated_rows"]["rows_after"] == len(rows) and got[0].counts["folds"]["folds"] == 3
    )


# ---- the run: refusals, router-only, and the stage hash and digest of a default run -----------------------------------
def capture(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any, Any]]:
    seen: list[tuple[str, Any, Any]] = []

    def fake(
        store: Any, view: Any, name: str, digest: Any, compute: Any, info: Any
    ) -> tuple[list[FitResult], bool]:
        seen.append((name, view, digest))
        return [], False

    monkeypatch.setattr(fit_run, "_experiment", fake)
    return seen


NO_STORE: Any = None  # the refusals and the captured experiments never touch the store


def router_inputs() -> FitInputs:
    return FitInputs(None, None, None, dict(INFO), cal=CalData(pairs=grouped_world(), info={}))


def test_a_default_run_keeps_its_stage_hash_view_and_digest_rows(
    monkeypatch: pytest.MonkeyPatch, project: Path
) -> None:
    seen = capture(monkeypatch)
    s = cal_settings(vlm=False)
    run_experiments(NO_STORE, base_settings(), router_inputs(), cal_settings=s)
    (_, view, digest), *_ = [x for x in seen if x[0] == "router"]
    assert view == s.view()
    assert all("group" not in r and "concept_key" not in r for r in digest["pairs"])
    seen.clear()
    run_experiments(
        NO_STORE, base_settings(), router_inputs(), cal_settings=s, cv_settings=cv_settings(3, 2, "once")
    )
    (_, view, digest), *_ = [x for x in seen if x[0] == "router"]
    assert view == {**s.view(), "confirm_scope": ["folds", 3, 2, 3], "replicated_rows": "once"}
    assert all("group" in r and "concept_key" in r for r in digest["pairs"])


def test_the_folds_scope_refuses_the_fits_that_have_no_fold_builder_and_router_only_skips_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    items = health_world("dev", 10, 4) + health_world("test", 10, 4)
    with_health = FitInputs(None, items, None, dict(INFO), cal=CalData(pairs=grouped_world(), info={}))
    s = cal_settings(vlm=False)
    with pytest.raises(FitConfigError, match=r"fit\.confirm_scope: 'folds'.*health.*--router-only"):
        run_experiments(NO_STORE, base_settings(), with_health, cal_settings=s, cv_settings=cv_settings())
    seen = capture(monkeypatch)
    run_experiments(
        NO_STORE, base_settings(), with_health, cal_settings=s, cv_settings=cv_settings(), router_only=True
    )
    assert [x[0] for x in seen] == ["router"]  # no technical, health or dedup shard
    vlm_inputs = FitInputs(None, None, None, dict(INFO), cal=CalData(pairs=grouped_world(), vlm=[], roles={}))
    with pytest.raises(FitConfigError, match="not the VLM fit"):
        run_experiments(
            NO_STORE,
            base_settings(),
            vlm_inputs,
            cal_settings=cal_settings(),
            cv_settings=cv_settings(),
            router_only=True,
        )


def test_run_fit_refuses_folds_without_the_router_and_router_only_without_its_needs(project: Path) -> None:
    folds = base_settings(**{"fit.confirm_scope": "folds"})
    args: dict[str, Any] = {"project_root": project, "run_id": "r", "overlay": project / "o.yaml"}
    with pytest.raises(FitConfigError, match=r"fit\.confirm_scope: 'folds'.*add --router"):
        run_fit(NO_STORE, None, folds, [], **args)
    with pytest.raises(FitError, match="--router-only runs the router fit alone"):
        run_fit(NO_STORE, None, base_settings(), [], router_only=True, **args)
    with pytest.raises(FitError, match="--router-only runs the router fit alone"):
        run_fit(NO_STORE, None, base_settings(), [], router=True, router_only=True, vlm_calls=True, **args)


def test_the_store_is_untouched_by_the_refusals(project: Path) -> None:
    store = fit_open_store(project)
    try:
        with pytest.raises(FitConfigError):
            run_fit(
                store,
                None,
                base_settings(**{"fit.confirm_scope": "folds"}),
                [],
                project_root=project,
                run_id="run-1",
                overlay=project / "o.yaml",
            )
    finally:
        store.close("run-1")
