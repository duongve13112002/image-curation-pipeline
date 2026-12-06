"""T-ABSPOP: `router.absent_p_max` and its joint check are cut on the own pairs S6 applies them to (roles `own` and
`own_wrong_folder`), never on candidate rows, and capped below the own-population present cut. Labelled doubles: crafted
probabilities on plain `PairRow`s (the head is not fitted here), plus the real fit on the seeded world for the folds scope."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from cal_helpers import cal_settings, cal_values, router_world
from cv_helpers import SerialPool, cv_settings, fit_settings_for_cv, grouped_world
from test_fit_merge import _fit, _loaded

from curation.fit import cv as cv_module
from curation.fit import router as router_module
from curation.fit import run as run_module
from curation.fit.cal_cuts import recall_cut
from curation.fit.cal_settings import CalSettings, overlay_view
from curation.fit.cv import fit_router_folds
from curation.fit.overlay import Previous, merge
from curation.fit.pairs import CONCEPT_HEAD, PairRow
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED, FitResult, not_run
from curation.fit.router import (
    NAMES,
    AbsentCuts,
    _absent,
    absent_cuts,
    fit_router,
    keep_bands_ordered,
    own_present_limit,
)
from curation.fit.run import RULE_REVISIONS
from curation.profile.sentinels import Sentinel

INFO = {"embedding_model_id": "emb-1"}
NO_PRESENT = not_run(NAMES[1], "present_p_min is a sentinel here")  # the sentinel stays: nothing adopted


def row(split: str, role: str, i: int, proto: float | None, label: bool) -> PairRow:
    return PairRow("s", f"{split}-{role}-{i}", split, CONCEPT_HEAD, role, 0, None, (0.0,), proto, label)


def own_world(
    *, wrong: int = 20, wrong_proto: bool = True, test_low_proto_present_low_p: bool | int = False
) -> tuple[list[PairRow], np.ndarray]:
    """Per split: 40 present own pairs (p 0.30..0.69, prototype 0.50..0.89) and `wrong` own-wrong-folder pairs (p 0..0.38,
    prototype 0.30..0.49). Recall 0.9 allows 4 lost present pairs; precision 0.9. Dev cut of the own present limit: 0.31."""
    rows: list[PairRow] = []
    p: list[float] = []
    for split in ("dev", "test"):
        for i in range(40):
            # `True` = 6 present test pairs with a low p and a low prototype; an int sets how many
            low_test = split == "test" and i < (
                6 if test_low_proto_present_low_p is True else test_low_proto_present_low_p
            )
            rows.append(row(split, "own", i, (0.4 if low_test else 0.5) + 0.01 * i, True))
            p.append((250 + 10 * i if low_test else 300 + 10 * i) / 1000)
        for j in range(wrong):
            rows.append(row(split, "own_wrong_folder", j, 0.3 + 0.01 * j if wrong_proto else None, False))
            p.append(20 * j / 1000)
    return rows, np.array(p)


def candidates(n: int = 300) -> tuple[list[PairRow], np.ndarray]:
    """Candidate rows that would drag a cut fitted on every row: many present ones at a tiny p, absent ones everywhere."""
    rows: list[PairRow] = []
    p: list[float] = []
    for split in ("dev", "test"):
        for i in range(n):
            present = i % 3 == 0
            rows.append(row(split, "candidate", i, None, present))
            p.append(0.001 if present else (i % 100) / 100)
    return rows, np.array(p)


def cuts(
    rows: Sequence[PairRow], p: np.ndarray, present: FitResult = NO_PRESENT, /, **overrides: Any
) -> AbsentCuts:
    got = absent_cuts(cal_settings(vlm=False, **overrides), rows, p, present)
    assert isinstance(got, AbsentCuts), got
    return got


def test_the_absent_p_cut_is_the_recall_rule_on_the_own_pairs_below_the_own_present_cut() -> None:
    rows, p = own_world()
    got = cuts(rows, p)
    assert got.limit == 0.31 and got.limit_source == "own-population dev present cut"
    # independent oracle: the highest own dev value strictly below the limit that loses at most floor(0.1 * 40) present pairs
    dev_own = [(float(v), r.label) for r, v in zip(rows, p, strict=True) if r.split == "dev"]
    below = sorted({v for v, _ in dev_own if v < 0.31})
    ok = [c for c in below if sum(1 for v, y in dev_own if y and v <= c) <= 4]
    assert got.p_cut.value == max(ok) == 0.3
    assert got.p_cut.dev_kept == (39, 40) and got.p_cut.confirmed


def test_candidate_rows_cannot_move_the_absent_cut_or_the_joint_check() -> None:
    rows, p = own_world()
    plain = cuts(rows, p)
    extra_rows, extra_p = candidates()
    mixed = cuts([*rows, *extra_rows], np.concatenate([p, extra_p]))
    assert (mixed.p_cut.value, mixed.c_cut.value, mixed.limit) == (
        plain.p_cut.value,
        plain.c_cut.value,
        plain.limit,
    )
    assert mixed.joint == plain.joint and mixed.signals == plain.signals
    assert mixed.dev == plain.dev and mixed.test == plain.test


def test_the_joint_check_counts_present_losses_with_the_own_p_cut() -> None:
    rows, p = own_world()
    got = cuts(rows, p)
    expected = {
        split: (
            sum(
                1
                for r, v in zip(rows, p, strict=True)
                if r.split == split
                and r.role == "own"
                and v <= got.p_cut.value
                and (r.proto or 0) <= got.c_cut.value
            ),
            40,
        )
        for split in ("dev", "test")
    }
    assert got.joint == expected == {"dev": (1, 40), "test": (1, 40)}
    assert got.c_cut.value == 0.53  # unchanged population: present own pairs that have a prototype cosine


def test_the_joint_check_refuses_when_the_own_p_cut_and_the_prototype_lose_too_many_together() -> None:
    """Six test present pairs have a low p AND a low prototype: the own p cut (0.30) catches them with the prototype cut
    (0.53) and the joint loss (6 > 4) fails on test. A cut fitted on candidate rows would have sat below them and passed."""
    rows, p = own_world(test_low_proto_present_low_p=True)
    got = cuts(rows, p)
    assert got.joint["test"][0] > 4 >= got.joint["dev"][0]
    res = _absent(cal_settings(vlm=False), rows, p, NO_PRESENT)
    assert res.status == NOT_RUN and "together lose too many present items" in res.reason


def test_a_joint_loss_equal_to_the_allowed_count_passes_and_one_more_refuses() -> None:
    rows, p = own_world(test_low_proto_present_low_p=4)
    assert cuts(rows, p).joint["test"] == (4, 40)
    res = _absent(cal_settings(vlm=False), rows, p, NO_PRESENT)
    assert res.status == FITTED, res.reason  # floor(0.1 * 40) = 4 present pairs may be lost together
    rows5, p5 = own_world(test_low_proto_present_low_p=5)
    assert _absent(cal_settings(vlm=False), rows5, p5, NO_PRESENT).status == NOT_RUN


def test_the_prototype_cut_keeps_its_own_population_even_with_a_wrong_folder_prototype_in_between() -> None:
    rows, p = own_world()
    extra = [row(split, "own_wrong_folder", 500, 0.535, False) for split in ("dev", "test")]
    got = cuts([*rows, *extra], np.concatenate([p, np.full(2, 0.01)]))
    assert got.c_cut.value == 0.53 == cuts(rows, p).c_cut.value  # 0.535 is not a present-pair prototype value


def test_a_limit_at_the_lowest_observed_value_leaves_no_cut_and_says_so() -> None:
    rows, p = own_world(wrong=5)
    got = absent_cuts(cal_settings(vlm=False, **{"router.precision_target": 0.85}), rows, p, NO_PRESENT)
    assert isinstance(got, str) and got.startswith("absent_p_max: no observed dev value below the limit")


def test_the_absent_cut_is_capped_by_an_adopted_present_cut_and_never_above_the_own_one() -> None:
    rows, p = own_world()
    lower = FitResult(NAMES[1], FITTED, "adopted", values={"router.present_p_min": 0.2})
    got = cuts(rows, p, lower)
    assert (got.limit, got.limit_source) == (0.2, "adopted router.present_p_min")
    assert got.p_cut.value == 0.18 < 0.2
    higher = FitResult(NAMES[1], FITTED, "adopted", values={"router.present_p_min": 0.9})
    assert cuts(rows, p, higher).limit == 0.31  # an adopted cut above the own one never loosens the cap


def test_absent_is_measured_while_present_stays_a_sentinel_or_unconfirmed() -> None:
    rows, p = own_world()
    for present in (NO_PRESENT, FitResult(NAMES[1], UNCONFIRMED, "test precision misses the target")):
        res = _absent(cal_settings(vlm=False), rows, p, present)
        assert res.status == FITTED and res.values["router.absent_p_max"] == 0.3, present.status
        assert res.values["router.absent_proto_cos_max"] == 0.53


def test_no_dev_cut_reaching_the_precision_target_refuses_with_the_reason() -> None:
    rows, p = own_world()
    high = [
        row(split, "own_wrong_folder", 100 + k, 0.4, False) for split in ("dev", "test") for k in range(10)
    ]
    got = absent_cuts(
        cal_settings(vlm=False), [*rows, *high], np.concatenate([p, np.full(20, 0.99)]), NO_PRESENT
    )
    assert isinstance(got, str) and "reaches router.precision_target" in got
    assert own_present_limit(cal_settings(vlm=False), [(0.1, True), (0.9, False)]) is None


def test_too_few_own_absent_pairs_refuse_naming_the_cut() -> None:
    rows, p = own_world(wrong=3)
    got = absent_cuts(cal_settings(vlm=False), rows, p, NO_PRESENT)
    assert isinstance(got, str) and got.startswith("absent_p_max, dev: 40 present and 3 absent")


def test_a_wrong_folder_pair_without_a_prototype_stays_in_the_p_points_and_is_not_caught_by_it() -> None:
    rows, p = own_world()
    plain = cuts(rows, p)
    no_proto_rows, no_proto_p = own_world(wrong_proto=False)
    got = cuts(no_proto_rows, no_proto_p)
    assert (got.p_cut.value, got.c_cut.value, got.dev) == (plain.p_cut.value, plain.c_cut.value, plain.dev)
    assert plain.signals["dev"]["caught_by_p"] == 16 and plain.signals["dev"]["caught_by_both"] == 16
    assert got.signals["dev"]["caught_by_p"] == 16 and got.signals["dev"]["caught_by_both"] == 0
    assert got.signals["dev"]["caught_by_prototype"] == 0


def test_the_signal_counts_report_whether_p_separates_anything_under_the_cap() -> None:
    rows, p = own_world()
    dev = cuts(rows, p).signals["dev"]
    assert dev == {
        "own_pairs": 60,
        "absent_pairs": 20,
        "caught_by_p": 16,  # wrong-folder pairs with p <= 0.30
        "caught_by_prototype": 20,  # their prototypes (0.30..0.49) are all <= 0.53
        "caught_by_both": 16,
        "between_cut_and_limit": 0,  # nothing lies strictly between 0.30 and 0.31: p alone is vacuous there
        "between_present": 0,
        "between_absent": 0,
    }
    lower = FitResult(NAMES[1], FITTED, "adopted", values={"router.present_p_min": 0.2})
    # p cut 0.18 under cap 0.2: no pair lies strictly between them, 10 wrong-folder pairs have p <= 0.18
    narrow = cuts(rows, p, lower).signals["dev"]
    assert narrow["between_cut_and_limit"] == 0 and narrow["caught_by_p"] == 10


def test_the_note_of_the_result_names_the_population_cap_and_signal_counts() -> None:
    rows, p = own_world()
    res = _absent(cal_settings(vlm=False), rows, p, NO_PRESENT)
    text = " ".join(res.notes)
    assert "candidate rows excluded" in text and "own-population dev present cut" in text
    assert "caught_by_prototype" in text and "own, own_wrong_folder" in text


def test_the_router_fit_reports_the_own_population_absent_cut_on_the_seeded_world() -> None:
    results = {r.name: r for r in fit_router(cal_settings(vlm=False), router_world(), INFO)}
    absent = results["router.absent"]
    assert absent.status == FITTED and 0 < absent.values["router.absent_p_max"] < 1
    assert any("candidate rows excluded" in n for n in absent.notes)
    # the bands do not overlap: below the adopted present cut as before
    assert absent.values["router.absent_p_max"] < results["router.present"].values["router.present_p_min"]


def test_the_router_fit_applies_the_band_order_guard_to_its_results(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fix round 1: `fit_router` itself runs `keep_bands_ordered` on what it fitted and returns its output (labelled double:
    the guard is replaced by a marker; the guard's own rules are tested above)."""
    seen: list[list[str]] = []

    def marker(s: Any, results: list[FitResult]) -> list[FitResult]:
        seen.append([r.name for r in results])
        return [not_run(r.name, "guard-marker") for r in results]

    monkeypatch.setattr(router_module, "keep_bands_ordered", marker)
    got = fit_router(cal_settings(vlm=False), router_world(), INFO)
    assert seen and NAMES[1] in seen[0] and NAMES[2] in seen[0]
    assert all(r.status == NOT_RUN and r.reason == "guard-marker" for r in got)


def test_the_rule_revision_is_bumped_so_a_resume_never_replays_the_all_row_cut() -> None:
    assert RULE_REVISIONS["router"] >= 4


def test_the_folds_scope_hands_each_fold_its_own_present_result_to_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[FitResult] = []
    real = cv_module._absent

    def spy(s: Any, concept: Any, p: Any, present: FitResult) -> FitResult:
        seen.append(present)
        return real(s, concept, p, present)

    monkeypatch.setattr(cv_module, "_absent", spy)
    monkeypatch.setattr(cv_module, "ProcessPool", SerialPool)
    s = fit_settings_for_cv(**{"fit.calibration.ece_max": 1.0})
    fit_router_folds(s, grouped_world(), INFO, cv_settings(3, 2))
    assert seen and all(r.name == NAMES[1] for r in seen)
    assert any(r.status != NOT_RUN for r in seen)  # a fold's own present result, not a placeholder


def test_the_folds_scope_needs_no_confirmed_present_for_absent() -> None:
    s = fit_settings_for_cv(**{"fit.calibration.ece_max": 1.0, "router.precision_target": 0.99})
    got = {r.name: r for r in fit_router_folds(s, grouped_world(), INFO, cv_settings(3, 2))}
    assert got[NAMES[1]].status != FITTED and not got[NAMES[1]].values  # the present cut is not adopted here
    assert "capped below it" not in got[NAMES[2]].reason  # the old gate text is gone
    assert got[NAMES[2]].status != NOT_RUN or "present" not in got[NAMES[2]].reason


def test_a_fit_2_shaped_population_keeps_the_own_cut_independent_of_the_candidate_mass() -> None:
    """The fit-2 row shape: ~6000 present own pairs, ~300 wrong-folder own pairs and a mass of candidate rows (97% absent)
    that is about 19 times the own rows. Scaled down 1:20 with the same mix; the cut must equal the own-only cut."""
    rng = np.random.default_rng(7)
    rows: list[PairRow] = []
    p: list[float] = []
    for split in ("dev", "test"):
        for i in range(300):  # present own pairs: p high with a lower tail
            rows.append(row(split, "own", i, float(rng.uniform(0.4, 0.95)), True))
            p.append(float(np.clip(rng.beta(8, 1.5), 0, 1)))
        for j in range(15):  # wrong-folder own pairs: p spread low to mid
            rows.append(row(split, "own_wrong_folder", j, float(rng.uniform(0.2, 0.6)), False))
            p.append(float(rng.beta(1.2, 3)))
        for k in range(5700):  # candidates, 97% absent, p near zero
            present = k % 33 == 0
            rows.append(row(split, "candidate", k, None, present))
            p.append(float(rng.beta(0.3, 12)))
    arr = np.array(p)
    own_idx = [i for i, r in enumerate(rows) if r.role != "candidate"]
    strict = {"router.precision_target": 0.99}  # 0.9 would make the loosest own cut the lowest observed value
    only_own = cuts([rows[i] for i in own_idx], arr[own_idx], **strict)
    full = cuts(rows, arr, **strict)
    assert full.p_cut.value == only_own.p_cut.value and full.joint == only_own.joint
    # the all-row cut the old fit took sits far lower (candidates dominate) and is what must no longer be returned
    all_dev = [(float(v), r.label) for r, v in zip(rows, arr, strict=True) if r.split == "dev"]
    all_test = [(float(v), r.label) for r, v in zip(rows, arr, strict=True) if r.split == "test"]
    old = recall_cut(all_dev, all_test, below=True, s=cal_settings(vlm=False, **strict), limit=full.limit)
    assert old.value != full.p_cut.value


# ---- fix round 1 (review F1, F3) --------------------------------------------------------------------------------------------
HELD = "router.present_p_min"


def test_the_cap_is_computed_from_dev_points_only() -> None:
    """Review F3 (mutant x1: the cap computed on test points survived): in this world the test own pairs have a different
    loosest precision cut than dev, so a cap read from them would move the limit."""
    rows, p = own_world()
    shifted = p.copy()
    for i, r in enumerate(rows):
        if r.split == "test" and r.role == "own_wrong_folder":
            shifted[i] = 0.30 + 0.012 * int(
                r.content_id.rsplit("-", 1)[1]
            )  # wrong-folder test pairs overlap the present ones
    s = cal_settings(vlm=False)
    test_points = [(float(v), r.label) for r, v in zip(rows, shifted, strict=True) if r.split == "test"]
    assert own_present_limit(s, test_points) != 0.31  # the world discriminates dev from test
    got = cuts(rows, shifted)
    assert got.limit == 0.31 and got.limit_source == "own-population dev present cut"


def test_a_present_cut_held_by_the_profile_caps_the_absent_cut_like_an_adopted_one() -> None:
    rows, p = own_world()
    got = cuts(rows, p, **{HELD: 0.25})
    assert (got.limit, got.limit_source) == (0.25, "router.present_p_min held by the overlay")
    assert got.p_cut.value == 0.24 < 0.25  # the largest observed dev p strictly below the held cut
    for held in (
        0.9,
        Sentinel("fit_from_gt"),
    ):  # a looser held cut, or no held number at all: the own cut stays
        assert cuts(rows, p, **{HELD: held}).limit == 0.31


def test_the_probe_a_held_present_cut_survives_the_merge_and_absent_stays_below_it() -> None:
    """Review F1 probe: scenario A adopted present_p_min 0.25; this run (scenario B) does not adopt present. The merge keeps
    the old key, so the absent value it writes must be below it, or `router_bands` refuses the reload (it was 0.3)."""
    rows, p = own_world()
    absent = _absent(cal_settings(vlm=False, **{HELD: 0.25}), rows, p, NO_PRESENT)
    assert absent.adopted, absent.reason
    old = "evidence/fit/old/fit_evidence.md"
    previous = Previous(
        values={HELD: 0.25},
        source={HELD: old},
        owner={HELD: NAMES[1]},
        scope={old: frozenset({"scenario-A"})},
    )
    merged = merge(previous, [NO_PRESENT, absent], ["evidence/fit/new/fit_evidence.md"], ["scenario-B"])
    assert merged.values[HELD] == 0.25
    assert merged.values["router.absent_p_max"] < merged.values[HELD]


def test_a_held_present_cut_that_cannot_be_read_refuses_absent_with_the_reason() -> None:
    rows, p = own_world()
    for bad in ("oops", 1.5, 0, True):
        got = absent_cuts(cal_settings(vlm=False, **{HELD: bad}), rows, p, NO_PRESENT)
        assert isinstance(got, str) and "router.present_p_min is held as" in got and "no present bound" in got
        assert _absent(cal_settings(vlm=False, **{HELD: bad}), rows, p, NO_PRESENT).status == NOT_RUN


def test_the_folds_scope_caps_every_fold_by_the_held_present_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[AbsentCuts | str] = []
    real = router_module.absent_cuts

    def spy(s: Any, concept: Any, p: Any, present: FitResult) -> AbsentCuts | str:
        got = real(s, concept, p, present)
        seen.append(got)
        return got

    monkeypatch.setattr(router_module, "absent_cuts", spy)
    monkeypatch.setattr(cv_module, "ProcessPool", SerialPool)
    held = 0.1
    s = fit_settings_for_cv(**{"fit.calibration.ece_max": 1.0, HELD: held})
    fit_router_folds(s, grouped_world(), INFO, cv_settings(3, 2))
    found = [g for g in seen if isinstance(g, AbsentCuts)]
    assert len(seen) == 4 and found  # three folds and the shipped refit
    assert all(g.limit <= held and g.p_cut.value < held for g in found)
    assert any(g.limit_source == "router.present_p_min held by the overlay" for g in found)


def result(name: str, adopted: bool, **values: float) -> FitResult:
    return FitResult(name, FITTED, "crafted", values=values) if adopted else not_run(name, "crafted")


def ordered(present: FitResult, absent: FitResult, **overrides: Any) -> dict[str, FitResult]:
    s = cal_settings(vlm=False, **overrides)
    got = keep_bands_ordered(s, [not_run(NAMES[0], "x"), present, absent])
    return {r.name: r for r in got}


def test_a_new_present_cut_at_or_below_a_held_absent_cut_is_not_adopted() -> None:
    new_present = result(NAMES[1], True, **{HELD: 0.5})
    no_absent = result(NAMES[2], False)
    held = "router.absent_p_max"
    assert ordered(new_present, no_absent, **{held: 0.6})[NAMES[1]].status == NOT_RUN
    equal = ordered(new_present, no_absent, **{held: 0.5})[
        NAMES[1]
    ]  # equal is an overlap: `absent < present` is strict
    assert equal.status == NOT_RUN and "not above router.absent_p_max 0.5" in equal.reason
    assert ordered(new_present, no_absent, **{held: 0.4})[NAMES[1]].adopted
    assert ordered(new_present, no_absent, **{held: Sentinel("fit_from_gt")})[NAMES[1]].adopted
    unreadable = ordered(new_present, no_absent, **{held: "oops"})[NAMES[1]]
    assert unreadable.status == NOT_RUN and "router.absent_p_max is held as" in unreadable.reason


def test_an_absent_cut_not_below_a_held_present_cut_is_not_adopted_and_a_replaced_pair_is_left_alone() -> (
    None
):
    new_absent = result(NAMES[2], True, **{"router.absent_p_max": 0.3})
    no_present = result(NAMES[1], False)
    assert ordered(no_present, new_absent, **{HELD: 0.3})[NAMES[2]].status == NOT_RUN
    assert ordered(no_present, new_absent, **{HELD: 0.31})[NAMES[2]].adopted
    both = ordered(
        result(NAMES[1], True, **{HELD: 0.5}), new_absent, **{HELD: 0.1, "router.absent_p_max": 0.9}
    )
    assert (
        both[NAMES[1]].adopted and both[NAMES[2]].adopted
    )  # this run replaces both keys: the held ones are gone
    nothing = ordered(no_present, result(NAMES[2], False), **{HELD: 0.1})
    assert nothing[NAMES[1]].status == nothing[NAMES[2]].status == NOT_RUN


# ---- fix round 2 (re-review R1, R2): the held cuts are the values the overlay reload checks --------------------------------
ABSENT_KEY = "router.absent_p_max"


def overlay_holding(configs: Path, name: str, key: str, value: float) -> tuple[Path, Path]:
    """The dev overlay of a temporary project after an earlier fit adopted `key` (the real merge, reload and loader rule);
    the profile of the tests below does not extend it."""
    project = configs.parent
    overlay = configs / "curation.dev.fitted.yaml"
    _fit(overlay, project, "r-1", [result(name, True, **{key: value})], ["sc-a"])
    return project, overlay


def test_a_present_cut_held_only_in_the_overlay_bounds_absent_and_the_reload_accepts(configs: Path) -> None:
    project, overlay = overlay_holding(configs, NAMES[1], HELD, 0.25)
    profile = cal_values()  # a `--profile` that does not hold the key and does not extend the overlay
    assert (
        CalSettings.from_values(profile, router=True, vlm=False).held_present_p_min is None
    )  # the file alone
    s = CalSettings.from_values(profile, router=True, vlm=False, held=overlay_view(overlay, project))
    assert s.held_present_p_min == 0.25
    rows, p = own_world()
    got = absent_cuts(s, rows, p, NO_PRESENT)
    assert isinstance(got, AbsentCuts) and got.limit == 0.25 and got.p_cut.value < 0.25
    _fit(overlay, project, "r-2", [result(NAMES[2], True, **{ABSENT_KEY: got.p_cut.value})], ["sc-a"])
    loaded = _loaded(
        overlay, project
    )  # `router_bands` runs on this reload: it refuses an absent cut at or above 0.25
    assert loaded["router"]["absent_p_max"] < loaded["router"]["present_p_min"] == 0.25


def test_an_absent_cut_held_only_in_the_overlay_keeps_a_new_present_cut_above_it(configs: Path) -> None:
    project, overlay = overlay_holding(configs, NAMES[2], ABSENT_KEY, 0.4)
    profile = cal_values()
    assert CalSettings.from_values(profile, router=True, vlm=False).held_absent_p_max is None
    s = CalSettings.from_values(profile, router=True, vlm=False, held=overlay_view(overlay, project))
    assert s.held_absent_p_max == 0.4
    no_absent = result(NAMES[2], False)
    for new, adopted in ((0.4, False), (0.3, False), (0.45, True)):
        got = keep_bands_ordered(
            s, [not_run(NAMES[0], "x"), result(NAMES[1], True, **{HELD: new}), no_absent]
        )
        assert got[1].adopted is adopted
    _fit(overlay, project, "r-2", [result(NAMES[1], True, **{HELD: 0.45})], ["sc-a"])
    assert _loaded(overlay, project)["router"]["present_p_min"] == 0.45


def test_an_overlay_that_does_not_load_gives_the_reason_and_both_cuts_refuse(configs: Path) -> None:
    project = configs.parent
    broken = configs / "broken.yaml"
    broken.write_text("extends: missing.yaml\n", encoding="utf-8")
    view = overlay_view(broken, project)
    assert isinstance(view, str) and "does not load" in view
    s = CalSettings.from_values(cal_values(), router=True, vlm=False, held=view)
    rows, p = own_world()
    assert "does not load" in str(absent_cuts(s, rows, p, NO_PRESENT))
    new_present = result(NAMES[1], True, **{HELD: 0.5})
    kept = keep_bands_ordered(s, [not_run(NAMES[0], "x"), new_present, result(NAMES[2], False)])
    assert kept[1].status == NOT_RUN and "does not load" in kept[1].reason


def test_run_fit_hands_the_router_fit_the_overlay_view_not_the_profile_file(
    configs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Wiring through the real `run_fit` entry: the input loaders are labelled doubles that stop the run once the settings
    are built."""
    project, overlay = overlay_holding(configs, NAMES[1], HELD, 0.25)
    profile = SimpleNamespace(
        values=cal_values()
    )  # labelled double: the fit-ready profile file, no held key in it
    seen: list[CalSettings] = []

    class Stop(Exception):
        pass

    def stop(*args: Any, **kwargs: Any) -> None:
        seen.append(args[4])
        raise Stop

    monkeypatch.setattr(run_module, "load_inputs", lambda *a, **k: SimpleNamespace(info={}, cal=None))
    monkeypatch.setattr(run_module, "load_cal_inputs", stop)
    with pytest.raises(Stop):
        run_module.run_fit(
            None,  # type: ignore[arg-type]
            profile,
            SimpleNamespace(confirm_scope="test_split"),  # type: ignore[arg-type]
            ["sc-a"],
            project_root=project,
            run_id="r-2",
            overlay=overlay,
            router=True,
        )
    assert seen[0].held_present_p_min == 0.25
