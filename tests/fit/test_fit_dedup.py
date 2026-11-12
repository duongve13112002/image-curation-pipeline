"""Near-duplicate fits on synthetic audit pairs with a known optimum (labelled doubles, no S4 run)."""

from __future__ import annotations

from curation.fit.dedup import (
    BAND,
    CLUSTER,
    KEY_BAND,
    KEY_NEAR_C,
    KEY_NEAR_H,
    MEDOID,
    NEAR,
    DupData,
    DupPair,
    fit_band,
    fit_dedup,
    fit_near,
)
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED
from fit_helpers import fit_settings

INFO = {"scenarios": {"sc-n": "near_duplicates"}}


def pair(split: str, tag: str, i: int, dist: int, cos: float, positive: bool) -> DupPair:
    return DupPair(f"{split}-{tag}{i}-a", f"{split}-{tag}{i}-b", dist, cos, positive, split)


def split_pairs(split: str, *, f1: int = 2, t3: bool = True) -> list[DupPair]:
    out = [pair(split, "t1_", i, i % 4, 0.95 + (i % 5) * 0.01, True) for i in range(20)]  # easy true pairs
    out += [pair(split, "t2_", i, 8, 0.80 + i * 0.01, True) for i in range(6)]  # looser true pairs
    if t3:
        out += [
            pair(split, "t3_", i, 14, 0.55 + i * 0.01, True) for i in range(4)
        ]  # only a wide band reaches these
    out += [
        pair(split, "f1_", i, 2, 0.90, False) for i in range(f1)
    ]  # unlabelled pairs inside the near region
    out += [pair(split, "f2_", i, 12, 0.60 + i * 0.0095, False) for i in range(20)]
    return out


def data(*, positives: int = 30, contents: int = 300, test_f1: int = 2, test_t3: bool = True) -> DupData:
    pairs = split_pairs("dev") + split_pairs("test", f1=test_f1, t3=test_t3)
    return DupData(
        tuple(pairs),
        {"dev": positives, "test": positives if test_t3 else positives - 4},
        {"dev": contents, "test": contents},
        {"cross_split": 3, "unlabelled_content": 7},
        3,
    )


def brute_near(pairs: list[DupPair], p_min: float) -> tuple[int, int, float]:
    """Most true pairs merged at precision >= p_min over every observed bound (independent of the fit); ties: tighter."""
    best: tuple[int, int, float] | None = None
    for h in sorted({p.dist for p in pairs}):
        for c in sorted({p.cos for p in pairs}):
            passing = [p for p in pairs if p.dist <= h and p.cos >= c]
            tp = sum(p.positive for p in passing)
            if (
                tp
                and tp / len(passing) >= p_min - 1e-9
                and (best is None or (-tp, h, -c) < (-best[0], best[1], -best[2]))
            ):
                best = (tp, h, c)
    assert best is not None
    return best


def test_near_dup_is_the_loosest_bounds_that_meet_the_precision_target() -> None:
    d = data()
    r = fit_near(d, fit_settings(), INFO)
    tp, h, c = brute_near([p for p in d.pairs if p.split == "dev"], 0.9)
    assert (tp, h) == (26, 8) and c == 0.80  # the six looser true pairs are worth the two unlabelled ones
    assert r.status == FITTED and r.values == {KEY_NEAR_H: h, KEY_NEAR_C: c}
    precision = next(m for m in r.metrics if m.name == "merge_precision" and m.split == "dev")
    assert (precision.k, precision.n) == (26, 28)
    merged = next(m for m in r.metrics if m.name == "true_pairs_merged" and m.split == "test")
    assert (merged.k, merged.n) == (26, 30)
    assert r.counts["excluded_cross_split"] == 3 and r.counts["excluded_unlabelled_content"] == 7


def test_the_precision_target_comes_from_the_profile() -> None:
    d = data()
    strict = fit_near(d, fit_settings(**{"fit.dup_merge_precision_min": 0.99}), INFO)
    assert strict.status == FITTED and strict.values == {
        KEY_NEAR_H: 3,
        KEY_NEAR_C: 0.95,
    }  # only the easy pairs
    assert next(m for m in strict.metrics if m.name == "merge_precision" and m.split == "dev").k == 20


def test_unlabelled_pairs_count_as_false_merges_and_are_exported() -> None:
    r = fit_near(data(), fit_settings(), INFO)
    rows = r.tables["dedup_unlabelled_pairs"]
    assert len(rows) == 4 and {x["why"] for x in rows} == {"near_unlabelled"}  # f1 pairs of both splits
    assert {x["split"] for x in rows} == {"dev", "test"}
    assert all(x["phash_dist"] == 2 and x["sscd_cos"] == 0.90 for x in rows)


def test_ties_go_to_the_tighter_bounds() -> None:
    t1 = [
        p for p in split_pairs("dev") if p.positive and p.dist <= 3
    ]  # all true: every looser bound merges the same pairs
    t1_test = [pair("test", "t1_", i, p.dist, p.cos, True) for i, p in enumerate(t1)]
    d = DupData(tuple(t1 + t1_test), {"dev": 20, "test": 20}, {"dev": 50, "test": 50}, {}, 2)
    r = fit_near(d, fit_settings(), INFO)
    assert r.values == {KEY_NEAR_H: 3, KEY_NEAR_C: 0.95}


def test_too_few_true_pairs_is_not_run_with_the_counts() -> None:
    d = data(positives=3)
    r = fit_near(d, fit_settings(), INFO)
    assert r.status == NOT_RUN and not r.values
    assert "dev 3, test 3" in r.reason and r.counts["minimum_items_per_class"] == 5
    assert fit_near(data(), fit_settings(**{"ground_truth.min_items_per_class": 31}), INFO).status == NOT_RUN
    assert fit_near(data(), fit_settings(**{"ground_truth.min_items_per_class": 30}), INFO).status == FITTED


def test_no_bounds_reaching_the_precision_is_not_run() -> None:
    pairs = tuple(DupPair(p.a, p.b, p.dist, p.cos, False, p.split) for p in data().pairs)
    d = DupData(pairs, {"dev": 30, "test": 30}, {"dev": 300, "test": 300}, {}, 3)
    r = fit_near(d, fit_settings(), INFO)
    assert r.status == NOT_RUN and "no bounds" in r.reason and r.curve


def test_a_test_split_with_many_false_merges_leaves_the_sentinel() -> None:
    r = fit_near(data(test_f1=15), fit_settings(), INFO)  # test precision 26 of 41
    assert r.status == UNCONFIRMED and not r.values and not r.adopted


def test_ci_lower_rule_is_stricter_than_the_point_estimate() -> None:
    r = fit_near(
        data(), fit_settings(**{"fit.confirm": "ci_lower"}), INFO
    )  # 26 of 28: Wilson lower about 0.77
    assert r.status == UNCONFIRMED


def test_pairs_outside_the_envelope_are_ignored() -> None:
    d = data()
    outside = tuple(
        DupPair(f"o{i}-a", f"o{i}-b", 20, 0.99, True, "dev") for i in range(5)
    )  # dist 20 > start 16
    r = fit_near(
        DupData(d.pairs + outside, d.positives, d.contents, d.excluded, d.largest_group), fit_settings(), INFO
    )
    assert r.values == fit_near(d, fit_settings(), INFO).values


def test_the_start_envelope_from_the_profile_bounds_the_search() -> None:
    r = fit_near(data(), fit_settings(**{"dedup.near_dup.start.phash_hamming_max": 4}), INFO)
    assert r.values[KEY_NEAR_H] <= 4 and r.status == FITTED


def test_band_reaches_the_pairs_near_cannot_within_the_review_budget() -> None:
    d = data()
    s = fit_settings()
    near = fit_near(d, s, INFO)
    band = fit_band(d, s, near, INFO)
    assert band.status == FITTED
    assert band.values == {KEY_BAND: {"phash_hamming_max": 14, "sscd_cosine_min": 0.55}}
    covered = next(m for m in band.metrics if m.name == "true_pairs_covered" and m.split == "dev")
    review = next(m for m in band.metrics if m.name == "contents_to_review" and m.split == "dev")
    assert (covered.k, covered.n) == (30, 30) and review.k == 48 and review.n == 300  # 24 non-near pairs
    h_n, c_n = near.values[KEY_NEAR_H], near.values[KEY_NEAR_C]
    assert KEY_BAND in band.values and band.values[KEY_BAND]["phash_hamming_max"] >= h_n
    assert band.values[KEY_BAND]["sscd_cosine_min"] <= c_n


def test_band_is_not_run_when_the_review_budget_cannot_hold_it() -> None:
    d = data(contents=100)  # 20% of 100 contents is 20; the wide band needs 48
    s = fit_settings()
    band = fit_band(d, s, fit_near(d, s, INFO), INFO)
    assert (
        band.status == NOT_RUN
        and "review budget" in band.reason
        and "best coverage within the budget" in band.reason
    )


def test_the_review_budget_and_recall_target_come_from_the_profile() -> None:
    d = data(contents=100)
    roomy = fit_settings(**{"decision.review_budget_fraction": 0.5})
    assert fit_band(d, roomy, fit_near(d, roomy, INFO), INFO).status == FITTED
    lax = fit_settings(**{"decision.recall_target": 0.8})  # near alone covers 26 of 30 = 0.867
    band = fit_band(d, lax, fit_near(d, lax, INFO), INFO)
    assert (
        band.status == FITTED and band.values[KEY_BAND]["phash_hamming_max"] == 8
    )  # nothing to add, no review needed


def test_true_pairs_the_search_never_found_still_count_in_the_recall() -> None:
    d = data(positives=45)  # 15 true pairs per split are not in the audit at all
    s = fit_settings()
    band = fit_band(d, s, fit_near(d, s, INFO), INFO)
    assert band.status == NOT_RUN and "30/45" in band.reason


def test_band_needs_an_adopted_near_dup() -> None:
    d = data(test_f1=15)
    s = fit_settings()
    near = fit_near(d, s, INFO)
    band = fit_band(d, s, near, INFO)
    assert near.status == UNCONFIRMED and band.status == NOT_RUN and "needs a fitted" in band.reason


def test_a_test_split_over_the_review_budget_leaves_the_band_unconfirmed() -> None:
    d = data()
    d = DupData(
        d.pairs, d.positives, {"dev": 300, "test": 100}, d.excluded, d.largest_group
    )  # test: 48 of 100 contents
    s = fit_settings()
    band = fit_band(d, s, fit_near(d, s, INFO), INFO)
    assert band.status == UNCONFIRMED and not band.values and "review share" in band.reason


def test_the_chaining_guard_values_stay_sentinels_with_the_sizes_seen() -> None:
    results = fit_dedup(data(), fit_settings(), INFO)
    assert [r.name for r in results] == [NEAR, BAND, CLUSTER, MEDOID]
    for r in results[2:]:
        assert r.status == NOT_RUN and not r.values and not r.adopted
        assert (
            "largest near-edge component" in r.reason
            and "2 contents" in r.reason
            and "3 contents" in r.reason
        )


def test_the_guard_reason_says_when_near_dup_is_not_adopted() -> None:
    results = fit_dedup(data(positives=3), fit_settings(), INFO)
    assert results[0].status == NOT_RUN
    assert all("not adopted" in r.reason for r in results[2:])


def test_the_review_budget_boundary_is_inclusive() -> None:
    s = fit_settings()  # budget 0.2; the cheapest band that reaches the recall target reviews 42 contents
    exact = data(contents=210)  # 42 / 210 = 0.2: exactly the budget
    assert fit_band(exact, s, fit_near(exact, s, INFO), INFO).status == FITTED
    over = data(contents=209)  # 42 / 209 is just over it
    assert fit_band(over, s, fit_near(over, s, INFO), INFO).status == NOT_RUN
