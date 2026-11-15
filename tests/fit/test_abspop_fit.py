"""T-ABSPOP: `router.absent_p_max` and its joint check are cut on the own pairs S6 applies them to (roles `own` and
`own_wrong_folder`), never on candidate rows, and capped below the own-population present cut. Labelled doubles: crafted
probabilities on plain `PairRow`s (the head is not fitted here), plus the real fit on the seeded world for the folds scope."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
import pytest
from cal_helpers import cal_settings, router_world
from cv_helpers import cv_settings, fit_settings_for_cv, grouped_world

from curation.fit import cv as cv_module
from curation.fit.cal_cuts import recall_cut
from curation.fit.cv import fit_router_folds
from curation.fit.pairs import CONCEPT_HEAD, PairRow
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED, FitResult, not_run
from curation.fit.router import NAMES, AbsentCuts, _absent, absent_cuts, fit_router, own_present_limit
from curation.fit.run import RULE_REVISIONS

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
    rows: Sequence[PairRow], p: np.ndarray, present: FitResult = NO_PRESENT, **overrides: Any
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
