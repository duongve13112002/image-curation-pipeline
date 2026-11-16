"""T-CANDKEYS (decisions 242, 244, 245, 246): the router fit cuts `candidate_p_min` against `router.candidate_recall_target`,
fits `candidate_strong_p_min` as a precision cut on the candidate pairs, and the fit leaves a user's operating point alone.

Labelled doubles: crafted probabilities on plain `PairRow`s for the cuts (the head is not fitted here), the seeded world for
the folds scope, and the real overlay merge with the profile reload for the operating point."""

from __future__ import annotations

import copy
import logging
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from cal_helpers import cal_settings, cal_values
from cv_helpers import cv_settings, fit_settings_for_cv, grouped_world
from hypothesis import given
from hypothesis import strategies as st
from test_fit_merge import ASPECT, _bound, _loaded, _subset, _write_record
from test_fit_run import fitted_results

from curation.fit import FitConfigError, FitError, FitSettings
from curation.fit.cal_cuts import recall_cut, recall_result
from curation.fit.cal_settings import CalSettings
from curation.fit.cv import fit_router_folds
from curation.fit.health import OPERATING_POINT_KEYS
from curation.fit.operating import (
    OperatingPoint,
    apply_operating_points,
    eligible_keys,
    ineligible_reason,
    read_operating_points,
)
from curation.fit.overlay import Previous, check_overlay, merge, write_overlay
from curation.fit.pairs import CONCEPT_HEAD, PairRow
from curation.fit.result import FITTED, NOT_RUN, OPERATING_POINT, UNCONFIRMED, FitResult
from curation.fit.router import NAMES, _candidate, _candidate_strong, fit_router
from curation.fit.run import RULE_REVISIONS
from curation.profile.sentinels import Sentinel
from fit_helpers import fit_values

INFO = {"embedding_model_id": "emb-1"}
HEALTH = ("concepts.health.coherence_rank_fraction", "concepts.health.min_coherence")


def cand(split: str, i: int, label: bool, role: str = "candidate") -> PairRow:
    return PairRow("s", f"{split}-{role}-{i}", split, CONCEPT_HEAD, role, 0, None, (0.0,), None, label)


def recall_world() -> tuple[list[PairRow], np.ndarray]:
    """Per split: 40 present candidates (p 0.30..0.69) and 20 absent ones (p 0.00..0.19)."""
    rows: list[PairRow] = []
    p: list[float] = []
    for split in ("dev", "test"):
        for i in range(40):
            rows.append(cand(split, i, True))
            p.append(0.30 + 0.01 * i)
        for j in range(20):
            rows.append(cand(split, 100 + j, False))
            p.append(0.01 * j)
    return rows, np.array(p)


# ---- candidate_recall_target (decisions 244, 246) ----------------------------------------------------------------------------
def test_the_router_fit_reads_the_candidate_recall_target_and_the_other_fits_keep_theirs() -> None:
    s = cal_settings(vlm=False)
    assert (s.candidate_recall_target, s.recall_target) == (
        0.85,
        0.9,
    )  # the helper profile sets them apart on purpose
    other = cal_settings(vlm=False, **{"router.candidate_recall_target": 0.6})
    assert (other.candidate_recall_target, other.recall_target) == (0.6, 0.9)
    assert (
        "candidate_recall_target" in s.view()
    )  # hashed into every router shard: a changed target never resumes


def test_the_candidate_cut_moves_with_the_candidate_target_and_ignores_the_decision_target() -> None:
    rows, p = recall_world()
    cuts = {}
    for candidate, decision in ((0.9, 0.9), (0.85, 0.9), (0.9, 0.5), (0.5, 0.9)):
        s = cal_settings(
            vlm=False, **{"router.candidate_recall_target": candidate, "decision.recall_target": decision}
        )
        got = _candidate(s, rows, p)
        assert got.status == FITTED, got.reason
        cuts[(candidate, decision)] = got.values["router.candidate_p_min"]
        assert (
            got.target["recall_target"] == candidate
            and got.target["recall_target_key"] == "router.candidate_recall_target"
        )
    # 40 present: 0.9 loses at most 4 (cut = the 5th lowest, 0.34), 0.85 loses 6 (0.36), 0.5 loses 20 (0.50)
    assert cuts[(0.9, 0.9)] == pytest.approx(0.34) == cuts[(0.9, 0.5)]
    assert cuts[(0.85, 0.9)] == pytest.approx(0.36)
    assert cuts[(0.5, 0.9)] == pytest.approx(0.50)


def test_the_absent_cut_and_the_plain_recall_result_still_use_the_decision_target() -> None:
    rows, p = recall_world()
    s = cal_settings(vlm=False, **{"router.candidate_recall_target": 0.5, "decision.recall_target": 0.9})
    pts = [(float(v), r.label) for r, v in zip(rows, p, strict=True)]
    cut = recall_cut(pts, pts, below=False, s=s)
    assert cut.value == pytest.approx(0.34)  # no `target`: decision.recall_target
    assert recall_cut(pts, pts, below=False, s=s, target=0.5).value == pytest.approx(0.50)
    result = recall_result("x", {"k": cut.value}, cut, pts, pts, s, what="w", below=False)
    assert (
        result.target["recall_target"] == 0.9 and "recall_target_key" not in result.target
    )  # report bytes unchanged


@pytest.mark.parametrize("bad", [0, 0.0, 1.5, -0.2, "high", True, Sentinel("fit_from_gt"), None])
def test_a_bad_candidate_recall_target_is_refused_with_its_key(bad: Any) -> None:
    values = cal_values()
    values["router"]["candidate_recall_target"] = bad
    with pytest.raises(FitConfigError, match="candidate_recall_target"):
        CalSettings.from_values(values, router=True, vlm=False)


def test_a_missing_candidate_recall_target_is_refused_and_the_vlm_only_fit_does_not_need_it() -> None:
    values = cal_values()
    del values["router"]["candidate_recall_target"]
    with pytest.raises(FitConfigError, match="candidate_recall_target"):
        CalSettings.from_values(values, router=True, vlm=False)
    assert CalSettings.from_values(values, router=False, vlm=False).candidate_recall_target is None


# ---- candidate_strong_p_min (decision 242) ----------------------------------------------------------------------------------
def strong_world() -> tuple[list[PairRow], np.ndarray]:
    """Per split: 30 present candidates (p 0.50..0.79), 60 absent ones (p 0.00..0.59), and own pairs (all present, p 0.95)
    that must not change the cut."""
    rows: list[PairRow] = []
    p: list[float] = []
    for split in ("dev", "test"):
        for i in range(30):
            rows.append(cand(split, i, True))
            p.append(0.50 + 0.01 * i)
        for j in range(60):
            rows.append(cand(split, 100 + j, False))
            p.append(0.01 * j)
        for k in range(10):
            rows.append(cand(split, 200 + k, True, role="own"))
            p.append(0.95)
    return rows, np.array(p)


def test_the_strong_cut_is_a_precision_cut_on_the_candidate_pairs_only() -> None:
    rows, p = strong_world()
    s = cal_settings(vlm=False)  # router.precision_target 0.9
    got = _candidate_strong(s, rows, p)
    assert got.name == NAMES[5] and got.status == FITTED, got.reason
    cut = got.values["router.candidate_strong_p_min"]
    # loosest cut with precision >= 0.9: at 0.58 two absent pairs (0.58, 0.59) meet 22 present ones, 22/24; at 0.57 it is 23/26
    assert cut == pytest.approx(0.58)
    assert any("candidate pairs only" in n for n in got.notes)
    assert got.target["precision_min"] == 0.9
    # the own pairs (all present at 0.95) would pull a cut on the pooled rows far lower: they are not read
    assert not any(m.k > m.n for m in got.metrics)


def test_the_strong_cut_follows_router_precision_target_and_stays_a_sentinel_when_no_cut_reaches_it() -> None:
    rows, p = strong_world()
    loose = _candidate_strong(cal_settings(vlm=False, **{"router.precision_target": 0.5}), rows, p)
    tight = _candidate_strong(cal_settings(vlm=False, **{"router.precision_target": 0.999}), rows, p)
    assert loose.status == tight.status == FITTED
    assert loose.values["router.candidate_strong_p_min"] < tight.values["router.candidate_strong_p_min"]
    # every absent pair above every present one: no cut reaches 0.9 on dev, so no value is written (R-004: no looser target)
    flipped = np.array([1.0 - v if r.role == "candidate" else v for r, v in zip(rows, p, strict=True)])
    refused = _candidate_strong(cal_settings(vlm=False), rows, flipped)
    assert refused.status in (NOT_RUN, UNCONFIRMED) and not refused.values and not refused.adopted
    assert "precision" in refused.reason


def test_the_strong_cut_is_refused_when_the_candidate_classes_are_too_small() -> None:
    rows, p = strong_world()
    few = [(r, v) for r, v in zip(rows, p, strict=True) if not (r.role == "candidate" and r.label)]
    got = _candidate_strong(cal_settings(vlm=False), [r for r, _ in few], np.array([v for _, v in few]))
    assert got.status == NOT_RUN and "min_items_per_class" in got.reason


def test_the_router_fit_returns_the_sixth_result_after_the_five_old_ones() -> None:
    assert (
        NAMES[:5]
        == (
            "router.calibrator",
            "router.present",
            "router.absent",
            "router.candidate",
            "router.keyword_present",
        )
        and NAMES[5] == "router.candidate_strong"
    )
    s = fit_settings_for_cv(**{"fit.calibration.ece_max": 1.0})
    results = fit_router(s, grouped_world(), INFO)
    assert [r.name for r in results] == list(NAMES)
    assert RULE_REVISIONS["router"] == 5  # a shard cached under the old rule never resumes


def test_the_folds_scope_fits_both_candidate_cuts_with_their_own_targets() -> None:
    s = fit_settings_for_cv(**{"fit.calibration.ece_max": 1.0, "router.candidate_recall_target": 0.7})
    got = {r.name: r for r in fit_router_folds(s, grouped_world(), INFO, cv_settings(3, 2))}
    assert list(got) == list(NAMES)
    for name in (NAMES[3], NAMES[5]):
        assert got[name].counts["folds"], name  # per-fold outcomes are reported for the new result too
    if got[NAMES[3]].status != NOT_RUN:
        assert got[NAMES[3]].target["recall_target"] == 0.7


def test_the_folds_pooled_confirmation_of_the_candidate_cut_uses_the_candidate_target() -> None:
    """The pooled out-of-fold recall is judged against `router.candidate_recall_target`, not `decision.recall_target`: with a
    very low candidate target every fold's own cut confirms and so does the pool, while 0.9 would refuse the pool."""
    low = fit_settings_for_cv(
        **{
            "fit.calibration.ece_max": 1.0,
            "router.candidate_recall_target": 0.05,
            "decision.recall_target": 0.9,
        }
    )
    got = {r.name: r for r in fit_router_folds(low, grouped_world(), INFO, cv_settings(3, 2))}
    assert got[NAMES[3]].status == FITTED, got[NAMES[3]].reason
    assert got[NAMES[3]].counts["folds"]["pooled"]["confirmed"] is True


def test_an_uncalibrated_head_leaves_the_strong_cut_not_run() -> None:
    s = fit_settings_for_cv(**{"fit.calibration.ece_max": 1e-9})
    results = fit_router(s, grouped_world(), INFO)
    assert [r.name for r in results] == list(NAMES) and all(r.status == NOT_RUN for r in results)


# ---- fit.operating_points (decision 245) ------------------------------------------------------------------------------------
def values_with_point(**point: Any) -> dict[str, Any]:
    values = fit_values()
    values["concepts"] = {"health": {"coherence_rank_fraction": 0.4878, "min_coherence": 0.9}}
    values["fit"]["operating_points"] = [
        {"keys": list(HEALTH), "decision": 245, "source": "T-014-RCA.md line 71", **point}
    ]
    return values


def test_the_fit_settings_carry_the_operating_points_and_default_to_none() -> None:
    assert fit_values().get("fit", {}).get("operating_points") is None
    assert FitSettings.from_values(fit_values()).operating_points == {}
    got = FitSettings.from_values(values_with_point()).operating_points
    assert set(got) == set(HEALTH) and got[HEALTH[1]] == OperatingPoint(
        HEALTH[1], 245, "T-014-RCA.md line 71"
    )
    other = FitSettings.from_values(values_with_point(decision=300)).operating_points
    assert other[HEALTH[0]].decision == 300  # a non-default record reaches the fit
    assert (
        FitSettings.from_values(values_with_point()).view() == FitSettings.from_values(fit_values()).view()
    )  # no shard hash change


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda v: v["fit"].update(operating_points=[]), "non-empty list"),
        (lambda v: v["fit"].update(operating_points="x"), "non-empty list"),
        (lambda v: v["fit"].update(operating_points=["x"]), "must be a mapping"),
        (lambda v: v["fit"]["operating_points"][0].update(decision=0), "decision"),
        (lambda v: v["fit"]["operating_points"][0].update(decision=True), "decision"),
        (lambda v: v["fit"]["operating_points"][0].update(decision="245"), "decision"),
        (lambda v: v["fit"]["operating_points"][0].update(source=" "), "source"),
        (lambda v: v["fit"]["operating_points"][0].update(keys=[]), "keys"),
        (lambda v: v["fit"]["operating_points"][0].update(keys=[7]), "dotted key"),
        (lambda v: v["fit"]["operating_points"][0].update(keys=[HEALTH[1], HEALTH[1]]), "listed twice"),
        (lambda v: v["fit"]["operating_points"][0].update(keys=["concepts.health.nope"]), "names no key"),
        (lambda v: v["concepts"]["health"].update(min_coherence=Sentinel("fit_from_gt")), "sentinel"),
        (
            lambda v: v["fit"]["operating_points"].append(
                {"keys": [HEALTH[0]], "decision": 1, "source": "s"}
            ),
            "listed twice",
        ),
    ],
)
def test_a_bad_operating_point_is_refused_naming_the_block(mutate: Any, message: str) -> None:
    values = values_with_point()
    mutate(values)
    with pytest.raises(
        FitConfigError, match=f"fit.operating_points.*{message}|{message}.*fit.operating_points"
    ):
        read_operating_points(values)


JSON_LIKE = st.recursive(
    st.none() | st.booleans() | st.integers(-5, 400) | st.floats(allow_nan=True) | st.text(max_size=12),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=8), inner, max_size=4),
    max_leaves=12,
)


@given(JSON_LIKE)
def test_property_the_reader_returns_points_or_refuses_with_fit_config_error_never_anything_else(
    raw: Any,
) -> None:
    values = fit_values()
    values["concepts"] = {"health": {"min_coherence": 0.9}}
    values["fit"]["operating_points"] = raw
    try:
        got = read_operating_points(values)
    except FitConfigError:
        return
    assert all(isinstance(p, OperatingPoint) and p.decision >= 1 and p.source.strip() for p in got.values())
    assert set(got) <= {"concepts.health.min_coherence"}  # only a key the profile holds can be named


@given(st.lists(st.sampled_from(HEALTH), min_size=1, max_size=2, unique=True))
def test_property_a_value_for_a_recorded_key_is_stripped_and_every_other_value_kept(keys: list[str]) -> None:
    held = {k: OperatingPoint(k, 7, "s") for k in keys}
    every = {HEALTH[0]: 1, HEALTH[1]: 2, "z.z": 3}
    got = apply_operating_points([FitResult("r", FITTED, "x", values=every)], held)[0]
    left = {k: v for k, v in every.items() if k not in keys}
    assert dict(got.values) == left
    assert got.adopted is bool(left)
    assert (got.status == OPERATING_POINT) is (not left)


def health_result(*, status: str = FITTED, extra: dict[str, Any] | None = None) -> FitResult:
    values = {HEALTH[0]: 0.5, HEALTH[1]: 1.0, **(extra or {})} if status == FITTED else {}
    return FitResult(
        "concepts.health",
        status,
        "labelled double",
        values=values,
        curve=({"fraction": 0.5, "m": 1.0},),
        notes=("n",),
    )


def test_an_operating_point_is_never_adopted_and_its_curve_stays_as_evidence() -> None:
    held = read_operating_points(values_with_point())
    got = apply_operating_points([health_result()], held)[0]
    assert got.status == OPERATING_POINT and not got.values and not got.adopted
    assert got.curve == ({"fraction": 0.5, "m": 1.0},) and "decision 245" in got.reason
    assert got.notes[0] == "n" and "T-014-RCA.md line 71" in got.notes[-1] and "1.0" in got.notes[-1]
    assert FitResult.from_json(got.to_json(full=True)).status == OPERATING_POINT  # survives the resume record
    # a result that holds another value keeps it; a result with no value at all, and a profile with no points, are untouched
    mixed = apply_operating_points([health_result(extra={"concepts.health.other": 3})], held)[0]
    assert mixed.status == FITTED and mixed.values == {"concepts.health.other": 3}
    unconfirmed = health_result(status=UNCONFIRMED)
    assert apply_operating_points([unconfirmed], held) == [unconfirmed]
    assert apply_operating_points([health_result()], {})[0].adopted


FITTED_ROUTER_KEYS = ("router.candidate_strong_p_min", "router.absent_p_max", "router.candidate_p_min")


@pytest.mark.parametrize("key", FITTED_ROUTER_KEYS)
def test_a_fitted_key_typed_as_an_operating_point_is_refused_by_the_reader_naming_key_and_reason(
    key: str,
) -> None:
    """F1 (R-004): the key exists and holds a value, but no fit result declares an operating point for it."""
    values = values_with_point()
    values["router"] = {key.split(".")[1]: 0.3}
    values["fit"]["operating_points"] = [{"keys": [key], "decision": 999999, "source": "x"}]
    with pytest.raises(FitConfigError, match=r"fit\.operating_points\[0\]\.keys.*" + key) as err:
        read_operating_points(values)
    assert "no fit result declares one" in str(err.value)
    with pytest.raises(FitConfigError, match="no fit result declares one"):
        FitSettings.from_values(values)  # the same refusal at the fit's start


@pytest.mark.parametrize("key", FITTED_ROUTER_KEYS)
def test_the_point_object_and_the_overlay_merge_refuse_a_fitted_key_too(key: str) -> None:
    with pytest.raises(FitConfigError, match="no fit result declares one"):
        OperatingPoint(key, 1, "s")
    with pytest.raises(FitError, match="no fit result declares one"):
        merge(Previous({}, {}, {}, {}), [], [], None, {key: "operating point of decision 1"})


def test_only_the_health_result_declares_an_operating_point() -> None:
    assert eligible_keys() == frozenset(HEALTH) == frozenset(OPERATING_POINT_KEYS)
    assert all(ineligible_reason(k) is None for k in HEALTH)
    assert all(ineligible_reason(k) is not None for k in FITTED_ROUTER_KEYS)


def test_a_status_with_values_outside_the_adopted_ones_is_still_refused() -> None:
    with pytest.raises(ValueError, match="only a fitted"):
        FitResult("x", OPERATING_POINT, "r", values={"a.b": 1})


def test_merge_releases_a_fitted_value_for_an_operating_point_whatever_ran() -> None:
    previous = Previous(
        {HEALTH[1]: 1.0, "filters.min_side.flag_below": 256},
        {HEALTH[1]: "ev/a.md", "filters.min_side.flag_below": "ev/a.md"},
        {HEALTH[1]: "concepts.health", "filters.min_side.flag_below": "technical.min_side"},
        {"ev/a.md": frozenset({"sc-a"})},
    )
    held = {HEALTH[1]: "operating point of decision 245"}
    out = merge(previous, [], ["ev/b.md"], ["sc-other"], held)  # no experiment ran, other scenarios
    assert set(out.released) == {HEALTH[1]} and "decision 245" in out.released[HEALTH[1]]
    assert dict(out.values) == {
        "filters.min_side.flag_below": 256
    }  # every other key keeps value and evidence
    assert (
        merge(previous, [], ["ev/b.md"], ["sc-other"]).released == {}
    )  # without the record nothing is released


def test_the_overlay_drops_the_fitted_value_of_an_operating_point_and_the_loader_accepts_the_result(
    project: Path, unfitted: Path, caplog: pytest.LogCaptureFixture
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    tech = [*_subset(fitted_results(project), "technical"), health_result()]
    rel = "evidence/fit/r-1/fit_evidence.md"
    previous, _ = check_overlay(overlay, project, tech, [rel], ["sc-a"])
    _write_record(project, "r-1", tech, ["sc-a"])
    write_overlay(overlay, project, tech, [rel], scenarios=["sc-a"], previous=previous)
    assert HEALTH[1] in _bound(overlay)["r-1"]
    # F5: while the overlay lists a recorded key as fitted, the loader says so once, with key, operating point, effective value
    caplog.set_level(logging.WARNING, logger="curation.profile.load")
    caplog.clear()
    assert (
        _loaded(overlay, project)["concepts"]["health"]["min_coherence"] == 1.0
    )  # the fitted value is effective
    texts = [str(r.args[0]) for r in caplog.records if r.name == "curation.profile.load"]  # type: ignore[index]
    assert len(texts) == 1, texts
    assert (
        f"{HEALTH[1]}: operating point 0.9 (decision" in texts[0] and "effective fitted value 1.0" in texts[0]
    )
    assert f"{HEALTH[0]}: operating point 0.4878" in texts[0] and "effective fitted value 0.5" in texts[0]
    # the user then records the health keys as an operating point; a later run (no health result) must release them
    operating = dict.fromkeys(HEALTH, "operating point of decision 245")
    kept = [r for r in tech if r.name != "concepts.health"]
    rel2 = "evidence/fit/r-2/fit_evidence.md"
    previous, merged = check_overlay(overlay, project, kept, [rel2], ["sc-b"], operating)
    _write_record(project, "r-2", kept, ["sc-b"])
    write_overlay(overlay, project, kept, [rel2], scenarios=["sc-b"], previous=previous, operating=operating)
    assert set(merged.released) == set(HEALTH)
    assert not set(HEALTH) & {k for keys in _bound(overlay).values() for k in keys}
    assert ASPECT in {k for keys in _bound(overlay).values() for k in keys}  # an unrelated key stays
    loaded = _loaded(overlay, project)
    assert loaded["concepts"]["health"]["min_coherence"] == 0.9  # the parent's value stands again
    caplog.clear()
    _loaded(overlay, project)
    assert not [
        r for r in caplog.records if r.name == "curation.profile.load"
    ]  # released: nothing shadows it


def test_the_fit_adopts_nothing_for_an_operating_point_when_the_experiment_would_have_fitted_it(
    project: Path, unfitted: Path
) -> None:
    """The two halves together on real technical results: the apply step strips the value, so the overlay never lists it."""
    overlay = unfitted / "curation.dev.fitted.yaml"
    tech = [*_subset(fitted_results(project), "technical"), health_result()]
    held = {k: OperatingPoint(k, 245, "RCA") for k in HEALTH}
    results = apply_operating_points(tech, held)
    assert {r.name: r.status for r in results}["concepts.health"] == OPERATING_POINT
    rel = "evidence/fit/r-1/fit_evidence.md"
    operating = dict.fromkeys(HEALTH, "p")
    previous, _ = check_overlay(overlay, project, results, [rel], ["sc-a"], operating)
    _write_record(project, "r-1", results, ["sc-a"])
    adopted = write_overlay(
        overlay, project, results, [rel], scenarios=["sc-a"], previous=previous, operating=operating
    )
    assert not set(HEALTH) & set(adopted) and ASPECT in adopted


def test_values_are_not_mutated_by_reading_the_points() -> None:
    values = values_with_point()
    before = copy.deepcopy(values)
    read_operating_points(values)
    assert values == before
    assert replace(read_operating_points(values)[HEALTH[0]], decision=1).decision == 1
