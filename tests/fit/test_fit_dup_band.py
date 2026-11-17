"""The possible-duplicate band fit follows S5's AND rule (T-DUPBAND round 2, decision 191, which supersedes the OR of
decision 183): a `possible` edge (exactly one near signal passes) is flagged only when the failing signal is also close,
its hash distance within the band's hamming bound AND its cosine at least the band's cosine bound. Synthetic audit
pairs with a known answer (labelled doubles, no S4 or S5 run)."""

from __future__ import annotations

import math

import numpy as np

from curation.dedup.clusters import Thresholds, edge_masks, signal_masks
from curation.fit.dedup import (
    BAND_NOTE,
    KEY_BAND,
    KEY_NEAR_C,
    KEY_NEAR_H,
    NEAR,
    DupData,
    DupPair,
    _all_arrays,
    _contents,
    _edges,
    _flagged,
    _scan_band,
    fit_band,
)
from curation.fit.result import FITTED, NOT_RUN, UNCONFIRMED, FitResult
from curation.flags.filters import in_band
from fit_helpers import fit_settings

INFO = {"scenarios": {"sc-n": "near_duplicates"}}
H_N, C_N = 8, 0.80  # the near bounds every test here starts from (given, not fitted: the band is the subject)
H0, C0 = 16, 0.5  # the search envelope of `fit_settings`
NEAR_FIT = FitResult(NEAR, FITTED, "given", values={KEY_NEAR_H: H_N, KEY_NEAR_C: C_N})


def pair(split: str, tag: str, i: int, dist: int, cos: float, positive: bool) -> DupPair:
    return DupPair(f"{split}-{tag}{i}-a", f"{split}-{tag}{i}-b", dist, cos, positive, split)


def split_pairs(split: str, *, extra: list[DupPair] | None = None) -> list[DupPair]:
    """20 near edges; `possible` edges: 4 true hash-only (cosine 0.70, close), 4 true cosine-only (hash 11, close; one
    exactly on the near cosine bound), 3 false hash-only (cosine 0.55, far), 3 false cosine-only (hash 15, far); 2 true
    pairs that pass neither near signal (no edge). 28 of 30 true pairs are reachable; the best band (11, 0.70) flags
    8 true edges = 16 contents."""
    out = [pair(split, "n", i, i % 4, 0.95, True) for i in range(20)]
    out += [pair(split, "h", i, 5, 0.70, True) for i in range(4)]
    out += [pair(split, "c", i, 11, 0.90 if i else C_N, True) for i in range(4)]
    out += [pair(split, "x", i, 14, 0.55, True) for i in range(2)]
    out += [pair(split, "fh", i, 6, 0.55, False) for i in range(3)]
    out += [pair(split, "fc", i, 15, 0.85, False) for i in range(3)]
    return out + (extra or [])


def data(
    *,
    contents: int = 300,
    test_contents: int | None = None,
    extra: list[DupPair] | None = None,
    dev_positives: int = 30,
) -> DupData:
    pairs = split_pairs("dev", extra=extra) + split_pairs("test")
    return DupData(
        tuple(pairs),
        {"dev": dev_positives, "test": 30},
        {"dev": contents, "test": contents if test_contents is None else test_contents},
        {"cross_split": 0, "unlabelled_content": 0},
        3,
    )


def metric_of(result: FitResult, name: str, split: str) -> tuple[int, int]:
    m = next(m for m in result.metrics if m.name == name and m.split == split)
    return m.k, m.n


def test_the_fit_counts_a_one_close_signal_edge_as_flagged_exactly_when_s5_does() -> None:
    # Fails on round 1's OR fit, which flagged every `possible` edge at every band and answered the near values
    # (8, 0.8) with 28/30 covered and 28 contents to review.
    band = fit_band(data(), fit_settings(), NEAR_FIT, INFO)
    assert band.status == FITTED
    assert band.values == {KEY_BAND: {"phash_hamming_max": 11, "sscd_cosine_min": 0.70}}
    assert metric_of(band, "true_pairs_covered", "dev") == (28, 30)  # 20 near + 4 hash-only + 4 cosine-only
    assert metric_of(band, "contents_to_review", "dev") == (16, 300)  # the 8 true flagged edges, no false one
    assert metric_of(band, "true_pairs_covered", "test") == (28, 30)
    assert metric_of(band, "contents_to_review", "test") == (16, 300)
    assert BAND_NOTE in band.notes


def test_flagged_is_the_and_of_the_two_limits_on_every_kind_of_edge() -> None:
    x = _all_arrays(
        [
            DupPair("a", "b", 2, 0.30, True, "dev"),  # hash close, cosine far (band 3, 0.9): not flagged
            DupPair("c", "d", 20, 0.95, True, "dev"),  # cosine close, hash far: not flagged
            DupPair("e", "f", 2, 0.95, True, "dev"),  # both close: flagged
            DupPair("g", "h", 5, 0.50, True, "dev"),  # neither close
            DupPair("i", "j", 3, 0.90, True, "dev"),  # both exactly on the limits: flagged
            DupPair("k", "l", 4, 0.95, True, "dev"),  # one past the hash limit
            DupPair("m", "n", 2, math.nan, True, "dev"),  # no usable descriptor: never in the band
            DupPair("o", "p", 3, 0.89, True, "dev"),  # one step below the cosine limit
        ],
        "dev",
    )
    possible = np.ones(len(x.dist), dtype=bool)
    got = _flagged(x, possible, (3, 0.90))
    assert got.tolist() == [False, False, True, False, True, False, False, False]
    explicit = [
        bool(d <= 3 and c >= 0.90) for d, c in zip(x.dist.tolist(), x.cos.tolist(), strict=True)
    ]  # S5
    assert got.tolist() == explicit
    assert in_band(possible, x.dist, x.cos, 3, 0.90).tolist() == got.tolist()
    no_edge = np.zeros(len(x.dist), dtype=bool)
    assert not _flagged(x, no_edge, (3, 0.90)).any()  # only `possible` edges are flagged


def test_the_scan_agrees_with_a_brute_force_over_every_candidate_band() -> None:
    d, s = data(), fit_settings()
    dev = _all_arrays(d.pairs, "dev")
    near_mask, possible = _edges(dev, (H_N, C_N))
    cosines = sorted({float(c) for c in dev.cos if C0 <= c <= C_N} | {C_N})
    best = None
    for h_b in range(H_N, H0 + 1):
        for c_b in cosines:
            flagged = np.asarray(
                [  # S5's rule spelt out, independent of `in_band`
                    bool(p and dist <= h_b and cos >= c_b)
                    for p, dist, cos in zip(
                        possible.tolist(), dev.dist.tolist(), dev.cos.tolist(), strict=True
                    )
                ]
            )
            tp = int(((near_mask | flagged) & dev.pos).sum())
            review = len(_contents(dev, flagged))
            if review / 300 <= s.band_false_flag_budget and tp / 30 >= s.recall_target:
                key = (-tp, review, h_b, -c_b)
                best = key if best is None or key < best else best
    assert best == (-28, 16, 11, -0.70)
    got, _, scanned = _scan_band(dev, (H_N, C_N), (H0, C0), 300, 30, s)
    assert got == (28, 16, 11, 0.70) and scanned > 1


def test_pairs_outside_the_envelope_and_without_a_descriptor_are_never_flagged() -> None:
    # a true hash-only pair whose cosine is below the envelope floor (0.5), and a NaN-cosine pair: S5 raises nothing
    # for them under the AND band (the cosine must be close too)
    extra = [pair("dev", "lo", i, 3, 0.20, True) for i in range(3)] + [
        DupPair("nan-a", "nan-b", 3, math.nan, False, "dev")
    ]
    lax = fit_settings(**{"decision.recall_target": 0.8})  # 28 / 33 stays above it
    more = fit_band(data(extra=extra, dev_positives=33), lax, NEAR_FIT, INFO)
    assert more.status == FITTED and more.values == fit_band(data(), lax, NEAR_FIT, INFO).values
    assert metric_of(more, "true_pairs_covered", "dev") == (28, 33)
    assert metric_of(more, "contents_to_review", "dev") == (16, 300)


def test_the_review_budget_boundary_is_inclusive_and_comes_from_the_profile() -> None:
    s = fit_settings()  # budget 0.2; the cheapest band that reaches the recall target reviews 16 contents
    assert fit_band(data(contents=80), s, NEAR_FIT, INFO).status == FITTED  # 16 / 80 = 0.2 exactly
    over = fit_band(data(contents=79), s, NEAR_FIT, INFO)
    assert over.status == NOT_RUN and "best coverage within the budget: 24/30" in over.reason
    roomy = fit_settings(**{"fit.false_flag_budget.possible_dup_band": 0.21})  # non-default override
    assert fit_band(data(contents=79), roomy, NEAR_FIT, INFO).status == FITTED
    # decision 298: the doubt rate is not this fit's budget, so moving it alone changes nothing
    doubt = fit_settings(**{"decision.review_budget_fraction": 0.9})
    assert fit_band(data(contents=79), doubt, NEAR_FIT, INFO).status == NOT_RUN
    health_only = fit_settings(**{"fit.false_flag_budget.folder_health": 0.9})
    assert fit_band(data(contents=79), health_only, NEAR_FIT, INFO).status == NOT_RUN


def test_the_recall_target_comes_from_the_profile_and_unreachable_pairs_are_named() -> None:
    strict = fit_settings(**{"decision.recall_target": 0.95})  # 28 / 30 = 0.933 is below it
    band = fit_band(data(), strict, NEAR_FIT, INFO)
    assert band.status == NOT_RUN and "28/30" in band.reason
    assert "2 true dev pairs pass neither near signal" in band.reason
    assert fit_band(data(), fit_settings(**{"decision.recall_target": 0.9}), NEAR_FIT, INFO).status == FITTED


def test_true_pairs_the_search_never_found_still_count_in_the_recall() -> None:
    d = data()
    d = DupData(d.pairs, {"dev": 45, "test": 45}, d.contents, d.excluded, d.largest_group)
    band = fit_band(d, fit_settings(), NEAR_FIT, INFO)
    assert band.status == NOT_RUN and "28/45" in band.reason


def test_a_test_split_over_the_review_budget_leaves_the_band_unconfirmed() -> None:
    band = fit_band(data(test_contents=50), fit_settings(), NEAR_FIT, INFO)  # test: 16 of 50 contents
    assert band.status == UNCONFIRMED and not band.values and "review share" in band.reason
    assert BAND_NOTE in band.notes


def test_the_band_start_envelope_comes_from_the_profile() -> None:
    # a hamming ceiling of 8 puts the cosine-only edges (hash 11) out of reach: 24/30 is below the 0.9 target
    tight_hash = fit_settings(**{"dedup.near_dup.start.phash_hamming_max": 8})
    band = fit_band(data(), tight_hash, NEAR_FIT, INFO)
    assert band.status == NOT_RUN and "24/30" in band.reason
    # a cosine floor of 0.75 puts the hash-only edges (cosine 0.70) out of reach
    tight_cos = fit_settings(**{"dedup.near_dup.start.sscd_cosine_min": 0.75})
    assert fit_band(data(), tight_cos, NEAR_FIT, INFO).status == NOT_RUN


def test_signal_masks_is_the_one_definition_of_a_passing_signal_in_s4() -> None:
    dist = np.array([3, 3, 9, 9, 8], dtype=np.int16)
    cos = np.array([0.9, 0.5, 0.9, 0.5, math.nan], dtype=np.float32)
    hash_ok, emb_ok = signal_masks(dist, cos, 8, 0.8)
    assert hash_ok.tolist() == [True, True, False, False, True]
    assert emb_ok.tolist() == [True, False, True, False, False]  # NaN never passes
    near, possible = edge_masks(dist, cos, Thresholds(8, 0.8, 100, 0.5))
    assert near.tolist() == (hash_ok & emb_ok).tolist() and possible.tolist() == (hash_ok ^ emb_ok).tolist()
