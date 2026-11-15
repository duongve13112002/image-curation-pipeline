"""The crop-band fit of experiment A7 (T-CROP, decision 213) on synthetic audit pairs with a known optimum (labelled
doubles, no S4 run): two signals must agree, look-alike distinct images in the envelope are negatives, the test split
confirms, and the evidence stays shallow. Every value is a test value, not a recommendation."""

from __future__ import annotations

import json
from itertools import product
from pathlib import Path

import numpy as np
from hypothesis import given
from hypothesis import strategies as st
from test_fit_cv_evidence import MAX_RECORD_DEPTH, RUN, depth, written

from curation.dedup.clusters import crop_mask
from curation.fit.dedup import (
    CROP,
    KEY_CROP,
    DupData,
    DupPair,
    _all_arrays,
    _best_crop,
    _edges,
    fit_crop,
    fit_dedup,
    fit_near,
)
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED, FitResult
from fit_helpers import fit_settings

INFO = {"scenarios": {"sc-n": "near_duplicates"}}


def pair(split: str, tag: str, i: int, dist: int, cos: float, sem: float | None, positive: bool) -> DupPair:
    return DupPair(f"{split}-{tag}{i}-a", f"{split}-{tag}{i}-b", dist, cos, positive, split, sem)


def split_pairs(split: str, *, lookalike_sem: float = 0.30, lookalikes: int = 15) -> list[DupPair]:
    out = [pair(split, "near", i, 0, 0.99, 0.95, True) for i in range(20)]  # both near signals pass
    # true crop copies: the hash fails (a crop breaks it), SSCD 0.80 to 0.89, semantic 0.88 to 0.97
    out += [pair(split, "crop", i, 40, 0.80 + i * 0.01, 0.88 + i * 0.01, True) for i in range(10)]
    # distinct images of one folder: the SSCD cosine is as high as a crop's but the semantic cosine decides
    out += [
        pair(split, "alike", i, 40, 0.85 + i * 0.002, lookalike_sem + i * 0.001, False)
        for i in range(lookalikes)
    ]
    # the semantic cosine alone is high; the SSCD cosine is low
    out += [pair(split, "sem", i, 40, 0.55 + i * 0.001, 0.95, False) for i in range(15)]
    return out


def world(*, test_lookalike_sem: float = 0.30, test_lookalikes: int = 15, semantic: bool = True) -> DupData:
    pairs = split_pairs("dev") + split_pairs(
        "test", lookalike_sem=test_lookalike_sem, lookalikes=test_lookalikes
    )
    if not semantic:
        pairs = [DupPair(p.a, p.b, p.dist, p.cos, p.positive, p.split) for p in pairs]
    return DupData(
        tuple(pairs),
        {"dev": 33, "test": 33},  # 30 stored true pairs a split and 3 the search never stored
        {"dev": 300, "test": 300},
        {},
        3,
        semantic=semantic,
    )


def fitted(data: DupData | None = None) -> tuple[FitResult, FitResult]:
    d = data or world()
    near = fit_near(d, fit_settings(), INFO)
    assert near.adopted, near.reason
    return near, fit_crop(d, fit_settings(), near, INFO)


def test_the_band_is_fitted_confirmed_and_adds_the_crop_copies_beyond_near() -> None:
    near, r = fitted()
    assert r.name == CROP and r.status == FITTED and r.adopted
    band = r.values[KEY_CROP]
    assert set(band) == {"sscd_cosine_min", "semantic_cosine_min"}
    assert band["sscd_cosine_min"] <= float(near.values["dedup.near_dup.sscd_cosine_min"])  # the profile rule
    assert band["sscd_cosine_min"] <= 0.80 and 0.30 < band["semantic_cosine_min"] <= 0.88
    by_name = {(m.name, m.split): m for m in r.metrics}
    assert by_name[("crop_edge_precision", "dev")].k == 10 and by_name[("crop_edge_precision", "dev")].n == 10
    assert by_name[("true_pairs_merged_by_near_and_crop", "test")].k == 30
    # the unreachable crops, named against the envelope: three true pairs a split were never stored
    assert "dev 3 of 33, test 3 of 33" in r.reason
    assert r.counts["dev_true_pairs_never_stored"] == r.counts["test_true_pairs_never_stored"] == 3
    assert r.counts["dev_true_pairs_in_envelope"] == 30 and r.counts["dev_true_pairs_below_envelope"] == 0


def test_look_alike_distinct_images_in_the_envelope_are_negatives_and_counted_by_signal() -> None:
    _, r = fitted()
    # the SSCD cut alone would admit every look-alike (their cosine is at or above the crop's lowest); the semantic cut
    # alone would admit the 15 semantic-only pairs; both together admit none: the second signal does the work
    assert r.counts["dev_false_pairs_admitted_by_sscd_cut_alone"] >= 15
    assert r.counts["dev_false_pairs_admitted_by_semantic_cut_alone"] >= 15
    assert r.counts["dev_false_pairs_admitted_by_both"] == 0
    assert r.tables["dedup_unlabelled_pairs"] == ()  # no unlabelled pair is inside the fitted band


def test_look_alikes_that_agree_on_both_signals_leave_no_band_that_reaches_the_precision() -> None:
    pairs = [
        pair("dev", "alike", i, 40, 0.90, 0.99, False) for i in range(40)
    ]  # closer than any crop on both
    d = world()
    d = DupData(
        tuple(p for p in d.pairs if not p.a.startswith(("dev-alike", "dev-sem"))) + tuple(pairs),
        d.positives,
        d.contents,
        d.excluded,
        3,
        semantic=True,
    )
    near = fit_near(d, fit_settings(), INFO)
    r = fit_crop(d, fit_settings(), near, INFO)
    assert r.status == NOT_RUN and not r.values and "no band reaches crop-edge precision" in r.reason


def test_a_test_split_with_agreeing_look_alikes_does_not_confirm_the_dev_band() -> None:
    d = world(
        test_lookalike_sem=0.95, test_lookalikes=15
    )  # on test the look-alikes look like crops to both signals
    near = fit_near(d, fit_settings(), INFO)
    r = fit_crop(d, fit_settings(), near, INFO)
    assert r.status == UNCONFIRMED and not r.values and not r.adopted
    assert "test split does not confirm" in r.reason


def test_without_the_semantic_cosine_or_a_fitted_near_or_enough_true_pairs_it_is_not_run() -> None:
    d = world(semantic=False)
    near = fit_near(d, fit_settings(), INFO)
    assert fit_crop(d, fit_settings(), near, INFO).status == NOT_RUN
    assert "no semantic cosine" in fit_crop(d, fit_settings(), near, INFO).reason
    d2 = world()
    unfit = fit_near(
        d2, fit_settings(**{"fit.dup_merge_precision_min": 1.0}), INFO
    )  # near also refused? use a failed one
    broken = FitResult("dedup.near_dup", NOT_RUN, "forced")
    assert "needs a fitted" in fit_crop(d2, fit_settings(), broken, INFO).reason
    few = DupData(d2.pairs, {"dev": 3, "test": 3}, d2.contents, d2.excluded, 3, semantic=True)
    assert "too few" in fit_crop(few, fit_settings(), fit_near(d2, fit_settings(), INFO), INFO).reason
    assert unfit.name == "dedup.near_dup"


def test_fit_dedup_adds_the_crop_result_only_for_an_audit_with_the_semantic_cosine() -> None:
    names_on = [r.name for r in fit_dedup(world(), fit_settings(), INFO)]
    names_off = [r.name for r in fit_dedup(world(semantic=False), fit_settings(), INFO)]
    assert names_on[-1] == CROP and names_on[:-1] == names_off
    assert CROP not in names_off


def test_a_stricter_precision_target_tightens_or_refuses_the_band() -> None:
    loose = fitted()[1].values[KEY_CROP]
    d = world()
    near = fit_near(d, fit_settings(), INFO)
    strict = fit_crop(d, fit_settings(**{"fit.dup_merge_precision_min": 1.0}), near, INFO)
    assert strict.status in (FITTED, NOT_RUN)
    if strict.status == FITTED:
        s = strict.values[KEY_CROP]
        assert (
            s["sscd_cosine_min"] >= loose["sscd_cosine_min"]
            or s["semantic_cosine_min"] >= loose["semantic_cosine_min"]
        )


# ---- independent check of the optimum ----------------------------------------------------------------------------
@given(
    st.lists(
        st.tuples(
            st.integers(0, 60),
            st.floats(0.5, 1.0),
            st.floats(0.0, 1.0),
            st.booleans(),
        ),
        min_size=3,
        max_size=14,
    ),
    st.floats(0.5, 1.0),
    st.floats(0.5, 0.95),
)
def test_the_scan_finds_the_brute_force_optimum(
    rows: list[tuple[int, float, float, bool]], p_min: float, c0: float
) -> None:
    pairs = tuple(
        pair("dev", "r", i, d, round(c, 3), round(s, 3), pos) for i, (d, c, s, pos) in enumerate(rows)
    )
    x = _all_arrays(pairs, "dev")
    near = (6, 0.97)
    best, _ = _best_crop(x, near, p_min, c0)
    near_mask, _ = _edges(x, near)
    inside = {
        min(float(v), near[1]) for v in x.cos if v >= c0
    }  # the envelope is the lowest cut a profile accepts
    cuts = product(sorted(inside), sorted({float(v) for v in x.sem}))
    want: tuple[int, float, float] | None = None
    for lo, s in cuts:
        crop = crop_mask(x.cos, x.sem, near_mask, lo, s)
        n, tp = int(crop.sum()), int((crop & x.pos).sum())
        if tp >= 1 and tp / n >= p_min - 1e-9:
            key = (-tp, -lo, -s)
            if want is None or key < (-want[0], -want[1], -want[2]):
                want = (tp, lo, s)
    if want is None:
        assert best is None
    else:
        assert best is not None and best[0] == want[0] and best[2] == want[1] and best[3] == want[2]
    if best is not None:
        assert (
            c0 <= best[2] <= near[1]
        )  # the fitted SSCD cut is inside the envelope and not tighter than near


# ---- evidence ----------------------------------------------------------------------------------------------------
def test_the_crop_evidence_stays_shallow_and_survives_the_resume_round_trip(project: Path) -> None:
    near, r = fitted()
    results = [near, r]
    _, record = written(project, results)
    assert depth(record) <= MAX_RECORD_DEPTH
    for res in results:
        body = json.loads(json.dumps(res.to_json(full=True)))
        assert FitResult.from_json(body).to_json(full=True) == body
    crop_record = record["results"][1]
    assert crop_record["name"] == CROP and crop_record["counts"]["dev_false_pairs_admitted_by_both"] == 0
    assert RUN in str(project / "evidence" / "fit" / RUN)
    assert np.isfinite(list(crop_record["values"][KEY_CROP].values())).all()
