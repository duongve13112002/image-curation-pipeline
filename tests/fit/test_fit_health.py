"""Folder-health fit: separating clean from mixed folders on dev, confirmed on test, with folder-level minimums, the
review budget, the refusal of a boundary value and intervals taken on split groups (T-HEALTHFIT). Labelled doubles only."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.fit.errors import FitInputError
from curation.fit.health import (
    EDGE_VALUE,
    KEY_FRACTION,
    KEY_MIN,
    REVIEW_BUDGET,
    FolderItem,
    _effective,
    _metric,
    _shares,
    fit_health,
)
from curation.fit.intervals import interval
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED
from fit_helpers import fit_settings

N = 20
CLEAN = (1, 1, 2, 1, 3, 1, 2, 1, 1, 2)  # own ranks of ten images among 20 concepts
STRAY = tuple(
    list(CLEAN[:9]) + [19]
)  # one image the model ranks last: share 0.9 inside any fraction below 0.95
MIXED = (1, 2, 9, 12, 15, 18, 20, 7, 13, 16)  # half the images do not belong
DATA = {"scenarios": {"sc-a": "gold_baseline", "sc-b": "merged_folders"}}


def item(split: str, name: str, mixed: bool, ranks: tuple[int, ...], group: str | None = None) -> FolderItem:
    return FolderItem(
        "sc-b" if mixed else "sc-a", name, split, mixed, N, ranks, (group or f"g-{split}-{name}",)
    )


def folders(
    split: str,
    n_clean: int,
    n_mixed: int,
    *,
    clean: tuple[int, ...] = CLEAN,
    mixed: tuple[int, ...] = MIXED,
    strays: int = 2,
    tag: str = "",
) -> list[FolderItem]:
    """`strays` of the clean folders hold one badly ranked image (so a gate at 1.0 costs clean folders: the clean
    target binds); the rest are as `clean`. Every folder is its own split group."""
    stray = tuple(list(clean[:-1]) + [19])
    out = [item(split, f"{tag}c{i}", False, stray if i < strays else clean) for i in range(n_clean)]
    out += [item(split, f"{tag}m{i}", True, mixed) for i in range(n_mixed)]
    return out


def s3_share(ranks: tuple[int, ...], n: int, fraction: float) -> float:
    """The share S3 computes (`concepts/health.py`: rank <= fraction * n_concepts), written again for the test."""
    return sum(1 for r in ranks if r <= fraction * n) / len(ranks)


def brute_best_flagged(items: list[FolderItem], recall: float, budget: float = 1.0) -> int:
    """Most mixed folders flagged by any setting that keeps `recall` of the clean ones healthy and sends at most
    `budget` of them to review (independent search)."""
    clean = [i for i in items if not i.mixed]
    mixed = [i for i in items if i.mixed]
    best = 0
    for f in sorted({r / i.n_concepts for i in items for r in i.ranks}):
        for m in [0.0] + sorted({s3_share(i.ranks, i.n_concepts, f) for i in items}):
            ok = sum(1 for i in clean if s3_share(i.ranks, i.n_concepts, f) >= m)
            if ok / len(clean) >= recall - 1e-9 and 1 - ok / len(clean) <= budget + 1e-9:
                best = max(best, sum(1 for i in mixed if s3_share(i.ranks, i.n_concepts, f) < m))
    return best


def test_a_separable_set_is_fitted_and_confirmed_with_intervals() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 4)
    r = fit_health(items, fit_settings(), DATA)
    assert r.status == FITTED and set(r.values) == {KEY_FRACTION, KEY_MIN}
    f, m = r.values[KEY_FRACTION], r.values[KEY_MIN]
    assert 0 < f <= 1 and 0 <= m < 1  # an interior value: never the largest candidate
    dev = [i for i in items if i.split == "dev"]
    clean_ok = sum(1 for i in dev if not i.mixed and s3_share(i.ranks, N, f) >= m)
    flagged = sum(1 for i in dev if i.mixed and s3_share(i.ranks, N, f) < m)
    assert clean_ok >= 9 and flagged == brute_best_flagged(dev, 0.9) == 4  # all four mixed folders are found
    m_dev_mixed = next(x for x in r.metrics if x.name == "mixed_folders_flagged" and x.split == "dev")
    assert (m_dev_mixed.k, m_dev_mixed.n) == (4, 4) and m_dev_mixed.lower < 1.0
    assert r.counts["dev_clean"] == 10 and r.counts["test_mixed"] == 4


def test_equal_detection_prefers_the_setting_that_keeps_more_clean_folders_healthy() -> None:
    # one stray of ten: a gate at 1.0 meets the 0.9 target with 9 healthy and flags the same four mixed folders as a
    # gate at 0.9 with 10 healthy; the second one wins (and is not a boundary value)
    items = folders("dev", 10, 4, strays=1) + folders("test", 10, 4, strays=1)
    r = fit_health(items, fit_settings(), DATA)
    assert r.status == FITTED
    dev_clean = next(x for x in r.metrics if x.name == "clean_folders_healthy" and x.split == "dev")
    assert (dev_clean.k, dev_clean.n) == (10, 10)


def test_ties_go_to_the_higher_clean_share_then_an_interior_setting_then_the_smaller_fraction() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 4)
    r = fit_health(items, fit_settings(), DATA)
    f, m = r.values[KEY_FRACTION], r.values[KEY_MIN]
    dev_clean = next(x for x in r.metrics if x.name == "clean_folders_healthy" and x.split == "dev").k
    flagged = next(x for x in r.metrics if x.name == "mixed_folders_flagged" and x.split == "dev").k
    top: dict[float, float] = {}
    plateau: dict[float, bool] = {}
    for c in r.curve:
        fr = c["coherence_rank_fraction"]
        top[fr] = max(top.get(fr, 0.0), c["min_coherence"])
        plateau[fr] = plateau.get(fr, True) and c["dev_clean_healthy"] == 10
    best = [
        c
        for c in r.curve
        if c["meets_clean_target"] and c["within_review_budget"] and c["dev_mixed_flagged"] == flagged
    ]
    assert flagged == max(c["dev_mixed_flagged"] for c in r.curve if c["meets_clean_target"])
    assert dev_clean == max(c["dev_clean_healthy"] for c in best)  # the higher clean share first
    interior = [
        c
        for c in best
        if c["dev_clean_healthy"] == dev_clean
        and c["min_coherence"] < top[c["coherence_rank_fraction"]]
        and not plateau[c["coherence_rank_fraction"]]
    ]
    assert interior and f == min(c["coherence_rank_fraction"] for c in interior)  # then the smaller fraction
    # the last tie-break, the smaller `min_coherence`, only separates settings of one fraction with equal counts; every
    # share candidate is a folder's share, so such a pair cannot exist and no test can tell that key apart (equivalent)
    assert 0 <= m < top[f]


def test_the_chosen_setting_is_the_most_detecting_one_the_clean_target_allows() -> None:
    items = folders("dev", 10, 5) + folders("dev", 1, 0, strays=1, tag="s") + folders("test", 10, 5)
    r = fit_health(items, fit_settings(), DATA)
    dev = [i for i in items if i.split == "dev"]
    got = next(x for x in r.metrics if x.name == "mixed_folders_flagged" and x.split == "dev").k
    assert got == brute_best_flagged(dev, 0.9)


def test_below_the_folder_minimum_is_not_run_with_the_counts() -> None:
    items = folders("dev", 10, 1) + folders("test", 10, 4)
    r = fit_health(items, fit_settings(), DATA)
    assert r.status == NOT_RUN and not r.values
    assert r.counts["dev_mixed"] == 1 and r.counts["minimum_folders_per_class"] == 2
    assert "dev mixed 1" in r.reason and "test clean 10" in r.reason


def test_the_folder_minimum_comes_from_the_profile() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 4)
    assert fit_health(items, fit_settings(), DATA).status == FITTED
    assert fit_health(items, fit_settings(**{"fit.min_folders_per_class": 5}), DATA).status == NOT_RUN


def test_a_test_split_with_too_few_mixed_folders_is_not_run() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 1)
    assert fit_health(items, fit_settings(), DATA).status == NOT_RUN


def test_no_setting_that_flags_a_mixed_folder_is_not_run() -> None:
    items = folders("dev", 10, 4, mixed=CLEAN) + folders(
        "test", 10, 4
    )  # mixed folders look exactly like clean ones
    r = fit_health(items, fit_settings(), DATA)
    assert r.status == NOT_RUN and "flags a mixed one" in r.reason and r.curve


def test_a_test_split_that_looks_different_leaves_the_sentinel() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 4, mixed=CLEAN)  # nothing to detect on test
    r = fit_health(items, fit_settings(), DATA)
    assert r.status == UNCONFIRMED and not r.values and "does not confirm" in r.reason


def test_clean_folders_ranked_badly_on_test_are_unconfirmed() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 4, clean=MIXED)
    r = fit_health(items, fit_settings(), DATA)
    assert r.status == UNCONFIRMED and "does not confirm" in r.reason


def test_ci_lower_rule_is_stricter_than_the_point_estimate() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 4)
    strict = fit_settings(**{"fit.confirm": "ci_lower"})  # 10 of 10 clean healthy: Wilson lower 0.72 < 0.9
    r = fit_health(items, strict, DATA)
    assert r.status == UNCONFIRMED and "does not confirm" in r.reason


def test_shares_use_the_rank_test_of_s3_even_where_float_division_rounds() -> None:
    trap = next(
        (r, n) for n in range(2, 200) for r in range(1, n + 1) if (r / n) * n < r
    )  # rank / n times n falls just below the rank
    r, n = trap
    share = _shares([(np.asarray([r], dtype=np.float64), n)], r / n)[0]
    assert share == s3_share((r,), n, r / n) == 0.0


def test_a_rank_on_the_boundary_counts_as_inside_like_s3() -> None:
    folders_rf = [(np.asarray([5, 6, 20], dtype=np.float64), 20)]
    assert s3_share((5, 6, 20), 20, 0.25) == _shares(folders_rf, 0.25)[0] == 1 / 3  # 5 <= 0.25 * 20, 6 is out
    assert _shares(folders_rf, 0.3)[0] == 2 / 3


# ---- T-HEALTHFIT: boundary value, review budget, groups ----------------------------------------------------------
def test_fit_health_refuses_min_coherence_at_domain_maximum() -> None:
    # two mixed folders look like the clean strays: only a gate at 1.0 flags them, and 8 of 10 clean folders healthy
    # still meets the 0.7 target within the 0.2 budget, so the objective runs to the top candidate
    r = fit_health(_near_world(), fit_settings(**{"decision.recall_target": 0.7}), DATA)
    assert r.status == UNCONFIRMED and not r.values  # the sentinel stays
    flagged = next(x for x in r.metrics if x.name == "mixed_folders_flagged" and x.split == "dev")
    assert (flagged.k, flagged.n) == (
        6,
        6,
    )  # the boundary setting does detect them: that is why it is refused
    assert r.reason.startswith(EDGE_VALUE) and "largest candidate" in r.reason
    assert r.curve and r.metrics  # the curve and the numbers go to the evidence


def test_fit_health_plateau_all_clean_perfect_is_not_a_fit() -> None:
    items = folders("dev", 10, 4, strays=0) + folders(
        "test", 10, 4, strays=0
    )  # gold is hand-sorted: share 1.0
    r = fit_health(items, fit_settings(), DATA)
    assert r.status == UNCONFIRMED and not r.values and r.reason.startswith(EDGE_VALUE)
    chosen = next(x for x in r.metrics if x.name == "clean_folders_healthy" and x.split == "dev")
    assert chosen.k == chosen.n == 10  # the clean target never bound


def test_the_curve_prints_both_shares_and_the_budget_flag() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 4)
    row = next(
        c
        for c in fit_health(items, fit_settings(), DATA).curve
        if c["dev_clean_healthy"] == 8 and c["dev_mixed_flagged"] > 0
    )
    assert row["dev_clean_false_flag_share"] == pytest.approx(0.2)  # A: clean folders sent to review
    assert row["dev_flagged_share_all_folders"] == pytest.approx((row["dev_mixed_flagged"] + 2) / 14)  # B
    assert row["within_review_budget"] is True  # the fixture budget is 0.2


def _near_world() -> list[FolderItem]:
    """Two clean strays (0.9) and two mixed folders that look like them: only a gate at 1.0 flags those, at the price
    of the strays."""
    out: list[FolderItem] = []
    for s in ("dev", "test"):
        out += folders(s, 10, 4)
        out += [item(s, f"near{i}", True, STRAY) for i in range(2)]
    return out


def test_fit_health_respects_its_own_false_flag_budget() -> None:
    items = _near_world()
    loose = {"decision.recall_target": 0.7, "fit.false_flag_budget.folder_health": 0.2}
    at_top = fit_health(
        items, fit_settings(**loose), DATA
    )  # the budget admits 1.0: the top candidate, refused
    assert at_top.status == UNCONFIRMED and at_top.reason.startswith(EDGE_VALUE)
    tight = fit_settings(**{**loose, "fit.false_flag_budget.folder_health": 0.05})  # non-default override
    r = fit_health(items, tight, DATA)
    assert r.status == FITTED and 0 <= r.values[KEY_MIN] < 1
    dev_clean = next(x for x in r.metrics if x.name == "clean_folders_healthy" and x.split == "dev")
    assert (dev_clean.n - dev_clean.k) / dev_clean.n <= 0.05
    dev = [i for i in items if i.split == "dev"]
    got = next(x for x in r.metrics if x.name == "mixed_folders_flagged" and x.split == "dev").k
    assert got == brute_best_flagged(dev, 0.7, 0.05) == 4  # the two near folders stay unflagged


def test_the_doubt_rate_and_the_band_budget_do_not_move_the_health_fit() -> None:
    # decision 298: only `fit.false_flag_budget.folder_health` binds this fit; the same tight case as above
    items, base = _near_world(), {"decision.recall_target": 0.7, "fit.false_flag_budget.folder_health": 0.05}
    want = fit_health(items, fit_settings(**base), DATA)
    for other in ({"decision.review_budget_fraction": 1.0}, {"fit.false_flag_budget.possible_dup_band": 1.0}):
        got = fit_health(items, fit_settings(**{**base, **other}), DATA)
        assert (got.status, got.values, got.curve) == (want.status, want.values, want.curve)


def test_no_setting_within_the_review_budget_is_unconfirmed_with_the_curve() -> None:
    items = [
        i for i in _near_world() if not i.folder.startswith("m")
    ]  # the only mixed folders look like clean strays
    zero = fit_settings(**{"decision.recall_target": 0.7, "fit.false_flag_budget.folder_health": 0.0})
    r = fit_health(items, zero, DATA)
    assert r.status == UNCONFIRMED and not r.values and r.reason.startswith(REVIEW_BUDGET) and r.curve
    assert fit_health(items, fit_settings(**{"decision.recall_target": 0.7}), DATA).reason.startswith(
        EDGE_VALUE
    )


def test_fit_health_intervals_group_scenario_copies_of_one_folder() -> None:
    copies = [
        item(s, f"{k}-{i}", False, CLEAN if i else STRAY, group=f"gold{k}")
        for s in ("dev", "test")
        for k in range(2)
        for i in range(5)  # two gold folders, five scenario copies each
    ] + [item(s, f"mixed{i}", True, MIXED) for s in ("dev", "test") for i in range(4)]
    r = fit_health(copies, fit_settings(), DATA)
    assert r.counts["dev_clean"] == 10 and r.counts["dev_clean_groups"] == 2
    assert r.counts["dev_mixed"] == 4 and r.counts["dev_mixed_groups"] == 4
    m = next(x for x in r.metrics if x.name == "clean_folders_healthy" and x.split == "dev")
    ke, ne = round(m.k * 2 / m.n), 2
    assert (m.lower, m.upper) == interval(
        ke, ne, "wilson", 0.95
    )  # resampled on 2 gold folders, not on 10 folders
    assert m.upper - m.lower > interval(m.k, m.n, "wilson", 0.95)[1] - interval(m.k, m.n, "wilson", 0.95)[0]
    independent = [
        item(s, f"{k}-{i}", False, CLEAN, group=f"{s}{k}{i}")
        for s in ("dev", "test")
        for k in range(2)
        for i in range(5)
    ]
    again = fit_health(independent + [i for i in copies if i.mixed], fit_settings(), DATA)
    assert again.counts["dev_clean_groups"] == 10


def test_a_folder_with_two_groups_joins_them_into_one_unit() -> None:
    a = item("dev", "a", False, CLEAN, group="ga")
    b = item("dev", "b", False, CLEAN, group="gb")
    merged = FolderItem(
        "sc-b", "ab", "dev", True, N, MIXED, ("ga", "gb")
    )  # a merged folder carries both parts
    t = [item("test", f"t{i}", i > 1, CLEAN) for i in range(4)]
    r = fit_health([a, b, merged, item("dev", "m2", True, MIXED, "gm")] + t, fit_settings(), DATA)
    # ga and gb are one component (the merged folder carries both): one clean unit; the merged folder and gm: two mixed
    assert r.counts["dev_clean"] == 2 and r.counts["dev_clean_groups"] == 1
    assert r.counts["dev_mixed"] == 2 and r.counts["dev_mixed_groups"] == 2


def test_a_folder_without_a_split_group_is_refused() -> None:
    items = folders("dev", 10, 4) + folders("test", 10, 4)
    items[0] = FolderItem("sc-a", "c0", "dev", False, N, CLEAN, ())
    with pytest.raises(FitInputError, match="no split group"):
        fit_health(items, fit_settings(), DATA)


@st.composite
def _worlds(draw: st.DrawFn) -> list[FolderItem]:
    n_concepts = draw(st.integers(2, 8))
    out: list[FolderItem] = []
    for side in ("dev", "test"):
        for i in range(draw(st.integers(2, 7))):
            mixed = draw(st.booleans())
            ranks = tuple(draw(st.lists(st.integers(1, n_concepts), min_size=1, max_size=6)))
            out.append(
                FolderItem(
                    "sc", f"{side}{i}", side, mixed, n_concepts, ranks, (f"g{draw(st.integers(0, 4))}{side}",)
                )
            )
    return out


@given(
    items=_worlds(),
    budget=st.sampled_from([0.0, 0.05, 0.2, 0.5, 1.0]),
    recall=st.sampled_from([0.5, 0.8, 0.9, 1.0]),
)
def test_for_any_ranks_the_chosen_setting_never_exceeds_the_review_budget(
    items: list[FolderItem], budget: float, recall: float
) -> None:
    s = fit_settings(**{"fit.false_flag_budget.folder_health": budget, "decision.recall_target": recall})
    r = fit_health(items, s, DATA)
    for row in r.curve:
        assert row["within_review_budget"] == (row["dev_clean_false_flag_share"] <= budget + 1e-9)
    dev = [m for m in r.metrics if m.name == "clean_folders_healthy" and m.split == "dev"]
    for m in dev:  # a chosen setting exists whenever the metric does
        assert (m.n - m.k) / m.n <= budget + 1e-9
    if r.values:
        assert dev and r.status == FITTED
        # a fitted value was confirmed on the held-out split under the same budget (fix round 1)
        test = next(m for m in r.metrics if m.name == "clean_folders_healthy" and m.split == "test")
        assert (test.n - test.k) / test.n <= budget + 1e-9


def test_the_test_split_confirms_the_review_budget_too() -> None:
    # the reviewer's probe (fix round 1): a valid non-default profile where 1 - recall_target exceeds the budget
    stray2 = tuple(
        list(CLEAN[:8]) + [19, 19]
    )  # two images ranked last: share 0.8 inside any fraction below 0.95
    test_clean = [item("test", f"c{i}", False, stray2 if i < 3 else CLEAN) for i in range(10)]
    items = folders("dev", 10, 4, strays=1) + test_clean + [i for i in folders("test", 0, 4)]
    probe = {"decision.recall_target": 0.5, "fit.false_flag_budget.folder_health": 0.05}
    r = fit_health(items, fit_settings(**probe), DATA)
    assert (
        r.status == UNCONFIRMED and not r.values
    )  # dev is within the budget, test sends 3 of 10 clean folders
    assert (
        "does not confirm" in r.reason and "0.3 against fit.false_flag_budget.folder_health 0.05" in r.reason
    )
    test = next(x for x in r.metrics if x.name == "clean_folders_healthy" and x.split == "test")
    assert (test.n - test.k) / test.n == pytest.approx(0.3)
    # the same data under a budget that admits 0.3 is confirmed: the budget is what refuses it
    loose = {"decision.recall_target": 0.5, "fit.false_flag_budget.folder_health": 0.3}
    assert fit_health(items, fit_settings(**loose), DATA).status == FITTED


def test_the_edge_reason_names_the_case_that_fired() -> None:
    edge = fit_health(_near_world(), fit_settings(**{"decision.recall_target": 0.7}), DATA)
    assert "largest candidate" in edge.reason and "never bound" not in edge.reason  # the target did bind here
    plateau = fit_health(
        folders("dev", 10, 4, strays=0) + folders("test", 10, 4, strays=0), fit_settings(), DATA
    )
    assert "never bound" in plateau.reason


def test_a_rate_that_is_not_perfect_never_becomes_perfect_on_the_groups() -> None:
    assert _effective(169, 170, 20) == (19, 20)  # plain rounding gives 20 of 20
    assert _effective(1, 170, 20) == (1, 20)  # and a rare success stays one, not zero
    assert _effective(170, 170, 20) == (20, 20) and _effective(0, 170, 20) == (0, 20)
    assert _effective(1, 2, 1) == (0, 1)  # one unit with a partial rate counts as no success
    assert _effective(0, 0, 0) == (0, 0)
    m = _metric("m", "dev", 169, 170, 20, "wilson", 0.95)
    assert (m.lower, m.upper) == interval(
        19, 20, "wilson", 0.95
    ) and m.upper < 1.0  # not a perfect rate's interval
