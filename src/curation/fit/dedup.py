"""Fits of the near-duplicate values from the S4 audit export (experiment A7; docs/stages/S4-dedup.md).

Truth: two contents are a true near-duplicate pair when they share a `near_dup_group` of the `near_duplicates` scenario
(a copy and its original, or two copies of one original). Every other pair of the audit export is counted as a FALSE
merge, including pairs of two different gold images that really are near-duplicates and that no key row names: that
understates precision (conservative, R-001) and the count is reported, with the unlabelled pairs written to a table for
the agent audit. A pair belongs to a split only when both contents sit on the same side; a pair across sides, or with a
content no key row names, is excluded and counted.

- `dedup.near_dup`: among bounds inside the `start` envelope whose dev merge precision (both signals pass) reaches
  `fit.dup_merge_precision_min`, the one that merges the most true pairs; ties go to the tighter bounds.
- `dedup.possible_dup_band`: bounds at least as loose as the fitted `near_dup` and inside the envelope, fitted under the
  rule S5 applies (decision 191): a `possible` edge (one near signal passes) is flagged when the failing signal is also
  close, its hash distance within the band's hamming bound AND its cosine at least the band's cosine bound, over every
  stored pair of the split. The near edges plus the flagged `possible` edges cover at least `decision.recall_target` of
  the true pairs on dev while the contents of the flagged edges stay within `fit.false_flag_budget.possible_dup_band`
  of the dev contents (decision 298: its own budget, not the doubt rate `decision.review_budget_fraction`); among
  those, the most true pairs covered, then fewest contents to review, then the tightest.
- `dedup.crop_copies.band` (T-CROP, decision 213; only when the audit carries the semantic cosine, i.e. the option was on
  when S4 searched): a pair that fails `near_dup` merges when its SSCD cosine AND its main-model embedding cosine reach the
  band. Among cuts drawn from the observed true pairs (SSCD cut at most the near cut), the one that adds the most true
  pairs while the crop edges' own precision reaches `fit.dup_merge_precision_min`; ties go to the tighter cuts. The test
  split confirms the crop-edge precision by `fit.confirm`. Negatives are every other stored pair, same-folder look-alikes
  included. Only pairs whose SSCD cosine reaches the search envelope `dedup.near_dup.start.sscd_cosine_min` give a cut
  (the profile refuses a band cut under it); true pairs under the envelope or never stored are counted apart as
  unreachable.
- `dedup.max_cluster_size` and `dedup.medoid_cosine_min` (T-022b): fitted from the legitimate groups, the contents that
  share a `near_dup_group` (groups of different `near_duplicates` scenarios that share a content are one group, as S4
  merges contents). The guard (`dedup/clusters.py:72-99`) runs only on a near-edge component larger than the cap, i.e.
  one chained to something beyond a legitimate group, and keeps a member whose cosine to the component's approximate
  medoid (always a member of the component, whichever the component's centroid favours) is at least the cut. The cap is
  the largest legitimate group on dev: a legitimate group alone is never suspect. The cut is the smallest cosine
  between two members of one legitimate dev group (the worst case of the medoid being any member of the group), so no
  legitimate dev member is split off while the component's medoid is a member of its group. Remaining limit, stated in
  the evidence: a component chained to strangers can have its medoid outside the group, and gold labels legitimate
  groups only, so no label bounds that case; both values are measured on legitimate groups, the cap is a lower bound
  (the tightest guard the data allows: more components become suspect, safe under R-001 only because a dissolved
  component keeps all its images as singletons) and the cut keeps at least every legitimate member of a group-medoid
  component. A key the data cannot fit (no group, too few groups, no descriptor) stays a sentinel with the counts.

All four fits are confirmed on the `test` split by `fit.confirm`: the two guard values against `decision.recall_target`
(the share of test groups kept whole, the share of test members kept).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from curation.dedup.clusters import crop_mask, signal_masks
from curation.flags.filters import in_band

from .held_pairs import BAND_COSINE, BAND_HAMMING, CROP_COSINE, HeldCuts
from .result import (
    DEV,
    EPS,
    FITTED,
    NOT_RUN,
    TEST,
    UNCONFIRMED,
    FitResult,
    Metric,
    meets,
    metric,
    not_run,
)
from .settings import FitSettings

NEAR = "dedup.near_dup"
BAND = "dedup.possible_dup_band"
CLUSTER = "dedup.max_cluster_size"
MEDOID = "dedup.medoid_cosine_min"
KEY_NEAR_H = "dedup.near_dup.phash_hamming_max"
KEY_NEAR_C = "dedup.near_dup.sscd_cosine_min"
KEY_BAND = "dedup.possible_dup_band"
CROP = "dedup.crop_copies"  # T-CROP (decision 213): fitted only when the audit carries the semantic cosine
KEY_CROP = "dedup.crop_copies.band"


@dataclass(frozen=True)
class DupPair:
    a: str
    b: str
    dist: int
    cos: float
    positive: bool
    split: str
    sem: float | None = (
        None  # T-CROP: cosine of the main-model embeddings; None: not stored or a side has none
    )


@dataclass(frozen=True)
class DupGroup:
    """One legitimate near-duplicate group: the contents of a `near_dup_group` (merged across scenarios that share a
    content), its split, and each member's smallest cosine to any other member of the group (centred SSCD descriptors,
    the S4 guard's own `_cosine_to`: the worst case when the component's medoid is a member of the group); None for a
    member without a usable descriptor."""

    split: str
    members: tuple[str, ...]  # sorted content ids, at least two
    cosines: tuple[float | None, ...]  # aligned with `members`: the smallest cosine to another member


@dataclass(frozen=True)
class DupData:
    """The audit pairs in scope, and the denominators the fit needs that the audit cannot give."""

    pairs: tuple[DupPair, ...]
    positives: Mapping[str, int]  # split -> true pairs, found by the search or not
    contents: Mapping[str, int]  # split -> distinct contents named by the key
    excluded: Mapping[str, int]  # {"cross_split": n, "unlabelled_content": n}
    largest_group: int  # contents of the largest construction group
    groups: tuple[DupGroup, ...] = ()  # the legitimate groups, for the two chaining-guard values
    semantic: bool = (
        False  # T-CROP: the audit carries the semantic cosine (`dedup.crop_copies.enabled` was on)
    )


@dataclass(frozen=True)
class _Arrays:
    dist: np.ndarray
    cos: np.ndarray
    pos: np.ndarray
    a: list[str]
    b: list[str]
    sem: np.ndarray  # NaN where the pair has no semantic cosine


def _pack(sel: Sequence[DupPair]) -> _Arrays:
    return _Arrays(
        np.asarray([p.dist for p in sel], dtype=np.int64),
        np.asarray([p.cos for p in sel], dtype=np.float64),
        np.asarray([p.positive for p in sel], dtype=bool),
        [p.a for p in sel],
        [p.b for p in sel],
        # a float32 cosine can overshoot [-1, 1] by rounding; the profile accepts a cut only inside it, so the fit works on
        # the clipped value (NaN stays NaN)
        np.clip(np.asarray([np.nan if p.sem is None else p.sem for p in sel], dtype=np.float64), -1.0, 1.0),
    )


def _arrays(pairs: Sequence[DupPair], split: str, h0: int, c0: float) -> _Arrays:
    """The pairs of a split inside the search envelope (both signals): the universe of the near-duplicate fit."""
    return _pack([p for p in pairs if p.split == split and p.dist <= h0 and p.cos >= c0])


def _all_arrays(pairs: Sequence[DupPair], split: str) -> _Arrays:
    """Every stored pair of a split, one-channel pairs included: the universe S5 sees (the band fit)."""
    return _pack([p for p in pairs if p.split == split])


def _region(x: _Arrays, h: int, c: float) -> np.ndarray:
    return (x.dist <= h) & (x.cos >= c)


def _base(data: DupData, settings: FitSettings) -> dict[str, Any]:
    return {
        "counts": {
            "dev_true_pairs": data.positives.get(DEV, 0),
            "test_true_pairs": data.positives.get(TEST, 0),
            "dev_pairs_in_scope": sum(1 for p in data.pairs if p.split == DEV),
            "test_pairs_in_scope": sum(1 for p in data.pairs if p.split == TEST),
            "excluded_cross_split": data.excluded.get("cross_split", 0),
            "excluded_unlabelled_content": data.excluded.get("unlabelled_content", 0),
            "minimum_items_per_class": settings.min_items_per_class,
        },
    }


def _too_few(data: DupData, settings: FitSettings) -> str | None:
    dev, test = data.positives.get(DEV, 0), data.positives.get(TEST, 0)
    if min(dev, test) < settings.min_items_per_class:
        return (
            f"too few true near-duplicate pairs: dev {dev}, test {test}, "
            f"minimum ground_truth.min_items_per_class {settings.min_items_per_class}"
        )
    return None


# ---- dedup.near_dup ---------------------------------------------------------------------------------------------
def _best_near(x: _Arrays, p_min: float) -> tuple[tuple[int, int, float] | None, list[dict[str, Any]]]:
    """(best (true pairs merged, hamming, cosine), one curve row per hamming bound)."""
    best: tuple[int, int, float] | None = None
    rows: list[dict[str, Any]] = []
    for h in sorted({int(v) for v in x.dist}):
        m = x.dist <= h
        cos, pos = x.cos[m], x.pos[m]
        order = np.argsort(-cos, kind="stable")
        cos, pos = cos[order], pos[order]
        tp = np.cumsum(pos)
        n_pass = np.arange(1, len(cos) + 1)
        ends = np.flatnonzero(np.append(cos[1:] != cos[:-1], True))  # the last pair of each distinct cosine
        ok = ends[(tp[ends] >= 1) & (tp[ends] / n_pass[ends] >= p_min - EPS)]
        row: dict[str, Any] = {
            "phash_hamming_max": h,
            "best_sscd_cosine_min": None,
            "true_merged": 0,
            "merged": 0,
        }
        if len(ok):
            top = int(tp[ok].max())
            pick = ok[tp[ok] == top][0]  # the first of equal merge counts is the highest cosine: the tightest
            row.update(best_sscd_cosine_min=float(cos[pick]), true_merged=top, merged=int(n_pass[pick]))
            if best is None or (-top, h, -float(cos[pick])) < (-best[0], best[1], -best[2]):
                best = (top, h, float(cos[pick]))
        rows.append(row)
    return best, rows


def fit_near(data: DupData, settings: FitSettings, info: Mapping[str, Any]) -> FitResult:
    target = {
        "dup_merge_precision_min": settings.dup_merge_precision_min,
        "confirm": settings.confirm,
        "start": {
            "phash_hamming_max": settings.start_phash_hamming_max,
            "sscd_cosine_min": settings.start_sscd_cosine_min,
        },
    }
    base = {**_base(data, settings), "target": target, "data": info}
    if (reason := _too_few(data, settings)) is not None:
        return not_run(NEAR, reason, **base)
    h0, c0 = settings.start_phash_hamming_max, settings.start_sscd_cosine_min
    dev, test = _arrays(data.pairs, DEV, h0, c0), _arrays(data.pairs, TEST, h0, c0)
    best, rows = _best_near(dev, settings.dup_merge_precision_min)
    if best is None:
        return not_run(
            NEAR,
            f"no bounds inside the envelope reach merge precision {settings.dup_merge_precision_min} on dev "
            f"({len(dev.dist)} pairs in scope, {data.positives.get(DEV, 0)} true pairs)",
            curve=tuple(rows),
            **base,
        )
    top, h, c = best
    method, conf = settings.interval_method, settings.confidence
    d_pass = _region(dev, h, c)
    t_pass = _region(test, h, c)
    d_tp, d_n = int(np.count_nonzero(d_pass & dev.pos)), int(np.count_nonzero(d_pass))
    t_tp, t_n = int(np.count_nonzero(t_pass & test.pos)), int(np.count_nonzero(t_pass))
    metrics = (
        metric("merge_precision", DEV, d_tp, d_n, method, conf),
        metric("true_pairs_merged", DEV, d_tp, data.positives.get(DEV, 0), method, conf),
        metric("merge_precision", TEST, t_tp, t_n, method, conf),
        metric("true_pairs_merged", TEST, t_tp, data.positives.get(TEST, 0), method, conf),
    )
    confirmed = meets(t_tp, t_n, settings.dup_merge_precision_min, settings.confirm, method, conf)
    detail = (
        f"phash_hamming_max {h}, sscd_cosine_min {c:.9g}: dev precision {d_tp}/{d_n}, true pairs merged "
        f"{d_tp}/{data.positives.get(DEV, 0)}; test precision {t_tp}/{t_n}, true pairs merged "
        f"{t_tp}/{data.positives.get(TEST, 0)}; unlabelled pairs count as false merges"
    )
    unlabelled = _unlabelled(dev, d_pass, DEV, "near_unlabelled") + _unlabelled(
        test, t_pass, TEST, "near_unlabelled"
    )
    shared = {
        **base,
        "metrics": metrics,
        "curve": tuple(rows),
        "tables": {"dedup_unlabelled_pairs": tuple(unlabelled)},
    }
    if not confirmed:
        return FitResult(
            NEAR,
            UNCONFIRMED,
            f"the test split does not confirm the dev bounds (rule {settings.confirm}, precision target "
            f"{settings.dup_merge_precision_min}; an empty set never confirms); {detail}",
            **shared,
        )
    return FitResult(NEAR, FITTED, detail, values={KEY_NEAR_H: h, KEY_NEAR_C: c}, **shared)


def _unlabelled(x: _Arrays, mask: np.ndarray, split: str, why: str) -> list[dict[str, Any]]:
    """Pairs in `mask` that the key does not name as true: the audit sample of false merges counted here."""
    return [
        {
            "a_content_id": x.a[i],
            "b_content_id": x.b[i],
            "phash_dist": int(x.dist[i]),
            "sscd_cos": float(x.cos[i]),
            "split": split,
            "why": why,
        }
        for i in np.flatnonzero(mask & ~x.pos)
    ]


# ---- dedup.possible_dup_band --------------------------------------------------------------------------------------
# What S5 applies (`flags/filters.py` `possible_dup_rows`, decision 191): a `possible` edge (exactly one near signal
# passes) is flagged when the failing signal is also close: its hash distance is within `phash_hamming_max` AND its
# cosine reaches `sscd_cosine_min`. The fit scores the universe S5 sees (every stored pair of the split, not only the
# pairs inside the AND envelope) and counts an edge as flagged through the same `in_band`.
BAND_NOTE = (
    "The band is applied to `possible` edges by an AND of its two limits (S5, decision 191): the signal that failed "
    "the near bounds must also be close. A true pair that passes neither near signal is no edge and no band reaches "
    "it. The same-cluster skip of S5 is not modelled, so the review count is an upper bound (conservative, R-001)."
)


def _edges(x: _Arrays, near: tuple[int, float]) -> tuple[np.ndarray, np.ndarray]:
    """(near, possible) edge masks of the stored pairs: the S4 edge rule (`dedup/clusters.py` `signal_masks`)."""
    hash_ok, emb_ok = signal_masks(x.dist, x.cos, near[0], near[1])
    return hash_ok & emb_ok, hash_ok ^ emb_ok


def _flagged(x: _Arrays, possible: np.ndarray, band: tuple[int, float]) -> np.ndarray:
    """The `possible` edges S5 flags at this band: the same `in_band` call as the stage."""
    return in_band(possible, x.dist, x.cos, band[0], band[1])


def _contents(x: _Arrays, mask: np.ndarray) -> set[str]:
    return {v for i in np.flatnonzero(mask) for v in (x.a[i], x.b[i])}


def _scan_band(
    x: _Arrays,
    near: tuple[int, float],
    start: tuple[int, float],
    n_contents: int,
    positives: int,
    settings: FitSettings,
) -> tuple[tuple[int, int, int, float] | None, int, int]:
    """(best feasible (true pairs covered, contents to review, hamming bound, cosine bound) or None, best coverage under
    the review budget whatever the target, candidates scanned). Covered = the near edges plus the `possible` edges the
    AND band flags (`in_band`); review = the contents of the flagged `possible` edges. Candidates are the load rule's
    region: hamming bounds from the near bound to the envelope, cosine bounds from the near bound down to the
    envelope. For each hamming bound the `possible` edges within it are swept in descending cosine, so every cosine
    bound costs one pass."""
    h_n, c_n = near
    h0, c0 = start
    budget = settings.band_false_flag_budget
    near_mask, possible = _edges(x, near)
    base_tp = int(np.count_nonzero(near_mask & x.pos))
    best: tuple[int, int, int, float] | None = None
    best_under_budget, scanned = 0, 0
    bounds = sorted({int(v) for v in x.dist[possible] if h_n <= v <= h0} | {h_n})
    for h_b in bounds:
        within = in_band(
            possible, x.dist, x.cos, h_b, c0
        )  # the edges any band with this hamming bound can reach
        reach = np.flatnonzero(within)
        reach = reach[np.argsort(-x.cos[reach], kind="stable")]
        tp, review = base_tp, set[str]()
        cuts = sorted({float(x.cos[i]) for i in reach if x.cos[i] < c_n}, reverse=True)
        k = 0
        for c_b in [c_n, *cuts]:  # the cosine limit loosens from the near bound down to the envelope
            while k < len(reach) and x.cos[reach[k]] >= c_b:
                i = reach[k]
                tp += int(x.pos[i])
                review.update((x.a[i], x.b[i]))
                k += 1
            scanned += 1
            share = len(review) / n_contents if n_contents else 0.0
            if share > budget + EPS:
                continue
            best_under_budget = max(best_under_budget, tp)
            if positives and tp / positives >= settings.recall_target - EPS:
                key = (-tp, len(review), h_b, -c_b)
                if best is None or key < (-best[0], best[1], best[2], -best[3]):
                    best = (tp, len(review), h_b, c_b)
    return best, best_under_budget, scanned


def fit_band(data: DupData, settings: FitSettings, near: FitResult, info: Mapping[str, Any]) -> FitResult:
    target = {
        "recall_target": settings.recall_target,
        "false_flag_budget": settings.band_false_flag_budget,
        "confirm": settings.confirm,
    }
    base = {**_base(data, settings), "target": target, "data": info}
    if not near.adopted:
        return not_run(
            BAND, f"needs a fitted and confirmed dedup.near_dup (its status: {near.status})", **base
        )
    if (reason := _too_few(data, settings)) is not None:
        return not_run(BAND, reason, **base)
    h_n, c_n = int(near.values[KEY_NEAR_H]), float(near.values[KEY_NEAR_C])
    h0, c0 = settings.start_phash_hamming_max, settings.start_sscd_cosine_min
    dev, test = _all_arrays(data.pairs, DEV), _all_arrays(data.pairs, TEST)
    p_dev, p_test = data.positives.get(DEV, 0), data.positives.get(TEST, 0)
    best, under_budget, scanned = _scan_band(
        dev, (h_n, c_n), (h0, c0), data.contents.get(DEV, 0), p_dev, settings
    )
    if best is None:
        d_near, d_possible = _edges(dev, (h_n, c_n))
        no_edge = int(np.count_nonzero(~(d_near | d_possible) & dev.pos))
        return not_run(
            BAND,
            f"no bounds inside the envelope cover {settings.recall_target} of the {p_dev} true dev pairs within "
            f"fit.false_flag_budget.possible_dup_band {settings.band_false_flag_budget} of "
            f"{data.contents.get(DEV, 0)} dev contents "
            f"(best coverage within the budget: {under_budget}/{p_dev}; {scanned} candidates; {no_edge} true dev pairs "
            "pass neither near signal, so they are no edge and no band can flag them)",
            notes=(BAND_NOTE,),
            **base,
        )
    tp, review_n, h_b, c_b = best
    method, conf = settings.interval_method, settings.confidence
    t_near, t_possible = _edges(test, (h_n, c_n))
    t_flag = _flagged(test, t_possible, (h_b, c_b))
    t_covered = t_near | t_flag
    t_tp = int(np.count_nonzero(t_covered & test.pos))
    t_review = _contents(test, t_flag)
    n_test_contents = data.contents.get(TEST, 0)
    t_share = len(t_review) / n_test_contents if n_test_contents else 0.0
    metrics = (
        metric("true_pairs_covered", DEV, tp, p_dev, method, conf),
        metric("contents_to_review", DEV, review_n, data.contents.get(DEV, 0), method, conf),
        metric("true_pairs_covered", TEST, t_tp, p_test, method, conf),
        metric("contents_to_review", TEST, len(t_review), n_test_contents, method, conf),
    )
    confirmed = (
        meets(t_tp, p_test, settings.recall_target, settings.confirm, method, conf)
        and t_share <= settings.band_false_flag_budget + EPS
    )
    detail = (
        f"phash_hamming_max {h_b}, sscd_cosine_min {c_b:.9g} (near: {h_n}, {c_n:.9g}; S5 flags a possible edge inside "
        f"both limits): dev covers {tp}/{p_dev} true pairs and {review_n} contents to review; test covers "
        f"{t_tp}/{p_test} and {len(t_review)} contents to review"
    )
    d_near, d_possible = _edges(dev, (h_n, c_n))
    d_covered = d_near | _flagged(dev, d_possible, (h_b, c_b))
    sample = _unlabelled(dev, d_covered, DEV, "band_unlabelled") + _unlabelled(
        test, t_covered, TEST, "band_unlabelled"
    )
    shared = {
        **base,
        "metrics": metrics,
        "notes": (BAND_NOTE,),
        "tables": {"dedup_unlabelled_pairs": tuple(sample)},
    }
    if not confirmed:
        return FitResult(
            BAND,
            UNCONFIRMED,
            f"the test split does not confirm the dev bounds (rule {settings.confirm}, recall target "
            f"{settings.recall_target}, review share {t_share:.4g} against fit.false_flag_budget.possible_dup_band "
            f"{settings.band_false_flag_budget}); {detail}",
            **shared,
        )
    return FitResult(
        BAND, FITTED, detail, values={KEY_BAND: {"phash_hamming_max": h_b, "sscd_cosine_min": c_b}}, **shared
    )


# ---- dedup.crop_copies --------------------------------------------------------------------------------------------
# T-CROP (decision 213). The rule S4 applies (`dedup/clusters.py` `crop_mask`, the same call here): a pair that is not
# `near` merges when its SSCD cosine reaches the band's first cut AND its main-model embedding cosine reaches the second,
# whatever its pHash distance. The truth is the same as for `near_dup` (a shared `near_dup_group`), with no transform
# label, so the band is not crop-specific and no rule about crops is typed: it admits the gold pairs `near` misses.
# Negatives are EVERY other stored pair of the split, so distinct images of one folder (look-alike scenes) that sit inside
# the envelope count as false merges; the evidence counts how many the SSCD cut alone and the semantic cut alone would
# have admitted, so the second signal's work is measured, not assumed.
CROP_NOTE = (
    "The crop band merges a pair that fails `near_dup` when its SSCD cosine AND its main-model embedding cosine both "
    "reach the band (R-001: two signals). Precision is measured on the crop edges alone (the pairs the band adds), "
    "against every stored pair that no key row names as true, so look-alike distinct images count as false merges. A "
    "crop whose SSCD cosine is under the search envelope `dedup.near_dup.start.sscd_cosine_min` gives no cut (the "
    "profile refuses a band cut under it) and stays unreachable; the counts of true pairs in the envelope, under it "
    "and never stored are in the evidence."
)


def _crop_edges(x: _Arrays, near: tuple[int, float], band: tuple[float, float]) -> np.ndarray:
    """The crop edges at these bounds: S4's own `crop_mask`, so the fit and the stage cannot disagree."""
    near_mask, _ = _edges(x, near)
    return crop_mask(x.cos, x.sem, near_mask, band[0], band[1])


def _best_crop(
    x: _Arrays, near: tuple[int, float], p_min: float, c0: float
) -> tuple[tuple[int, int, float, float] | None, int]:
    """(best (true pairs added, edges added, SSCD cut, semantic cut), candidates scanned). Cuts are drawn from the
    observed values of the true pairs the band could add. The candidate range is the range the profile accepts
    (`crop_copies_band_bounds`, `DedupSettings._check`): the SSCD cut lies in `[c0, near cut]` with `c0` the search
    envelope `dedup.near_dup.start.sscd_cosine_min` and above -1 (an open bound), so a pair under the envelope is never
    eligible and never gives a cut; the semantic cut lies in [-1, 1] (`_pack` clips the values) and is never NaN. The best
    adds the most true pairs with the crop edges' own precision at least `p_min`; ties go to the tighter cuts."""
    near_mask, _ = _edges(x, near)
    c_n = near[1]
    with np.errstate(invalid="ignore"):
        inside = (x.cos >= c0) & (x.cos > -1.0)  # NaN compares False
    eligible = ~near_mask & inside & np.isfinite(x.sem)
    positives = np.flatnonzero(eligible & x.pos)
    best: tuple[int, int, float, float] | None = None
    scanned = 0
    for lo in sorted({min(float(x.cos[i]), c_n) for i in positives}, reverse=True):
        pool = np.flatnonzero(eligible & (x.cos >= lo))
        pool = pool[np.argsort(-x.sem[pool], kind="stable")]
        sem = x.sem[pool]
        tp = np.cumsum(x.pos[pool])
        n_pass = np.arange(1, len(pool) + 1)
        ends = np.flatnonzero(
            np.append(sem[1:] != sem[:-1], True)
        )  # the last pair of each distinct semantic cosine
        ok = ends[(tp[ends] >= 1) & (tp[ends] / n_pass[ends] >= p_min - EPS)]
        scanned += len(ends)
        if not len(ok):
            continue
        top = int(tp[ok].max())
        pick = ok[tp[ok] == top][0]  # the first of equal counts is the highest semantic cut: the tightest
        key = (-top, -lo, -float(sem[pick]))
        if best is None or key < (-best[0], -best[2], -best[3]):
            best = (top, int(n_pass[pick]), lo, float(sem[pick]))
    return best, scanned


def fit_crop(data: DupData, settings: FitSettings, near: FitResult, info: Mapping[str, Any]) -> FitResult:
    target = {
        "dup_merge_precision_min": settings.dup_merge_precision_min,
        "confirm": settings.confirm,
        "start": {"sscd_cosine_min": settings.start_sscd_cosine_min},
    }
    base = {**_base(data, settings), "target": target, "data": info, "notes": (CROP_NOTE,)}
    if not data.semantic:
        return not_run(
            CROP,
            "the audit export carries no semantic cosine: run S4 with dedup.crop_copies.enabled true "
            "(the band cannot be fitted on one signal)",
            **base,
        )
    if not near.adopted:
        return not_run(
            CROP, f"needs a fitted and confirmed dedup.near_dup (its status: {near.status})", **base
        )
    if (reason := _too_few(data, settings)) is not None:
        return not_run(CROP, reason, **base)
    near_at = (int(near.values[KEY_NEAR_H]), float(near.values[KEY_NEAR_C]))
    c0 = settings.start_sscd_cosine_min
    dev, test = _all_arrays(data.pairs, DEV), _all_arrays(data.pairs, TEST)
    p_dev, p_test = data.positives.get(DEV, 0), data.positives.get(TEST, 0)
    method, conf = settings.interval_method, settings.confidence
    p_min = settings.dup_merge_precision_min
    # true pairs by where the search left them: inside the envelope (SSCD cosine at least `c0`: the only ones a band
    # can reach), stored under it (found through the hash channel, a band may not go there), or never stored
    stored = {s: int(np.count_nonzero(x.pos)) for s, x in ((DEV, dev), (TEST, test))}
    with np.errstate(invalid="ignore"):
        inside = {s: int(np.count_nonzero(x.pos & (x.cos >= c0))) for s, x in ((DEV, dev), (TEST, test))}
    totals = {DEV: p_dev, TEST: p_test}
    out = {
        f"{s}_true_pairs_{what}": n
        for s in (DEV, TEST)
        for what, n in (
            ("in_envelope", inside[s]),
            ("below_envelope", stored[s] - inside[s]),
            ("never_stored", totals[s] - stored[s]),
        )
    }
    base["counts"] = {**base["counts"], **out}
    unreachable = (
        f"true pairs the band cannot reach (SSCD cosine under the envelope {c0:.9g}, or never stored): dev "
        f"{p_dev - inside[DEV]} of {p_dev}, test {p_test - inside[TEST]} of {p_test}"
    )
    best, scanned = _best_crop(dev, near_at, p_min, c0)
    if best is None:
        return not_run(
            CROP,
            f"no band reaches crop-edge precision {p_min} on dev with at least one true pair added "
            f"({scanned} candidates; {unreachable})",
            **base,
        )
    added, _, lo, sem_cut = best
    band = (lo, sem_cut)
    d_crop, t_crop = _crop_edges(dev, near_at, band), _crop_edges(test, near_at, band)
    d_tp, d_n = int(np.count_nonzero(d_crop & dev.pos)), int(np.count_nonzero(d_crop))
    t_tp, t_n = int(np.count_nonzero(t_crop & test.pos)), int(np.count_nonzero(t_crop))
    d_near, _ = _edges(dev, near_at)
    t_near, _ = _edges(test, near_at)
    near_tp_dev, near_tp_test = (
        int(np.count_nonzero(d_near & dev.pos)),
        int(np.count_nonzero(t_near & test.pos)),
    )
    metrics = (
        metric("crop_edge_precision", DEV, d_tp, d_n, method, conf),
        metric("true_pairs_merged_by_near_and_crop", DEV, near_tp_dev + d_tp, p_dev, method, conf),
        metric("crop_edge_precision", TEST, t_tp, t_n, method, conf),
        metric("true_pairs_merged_by_near_and_crop", TEST, near_tp_test + t_tp, p_test, method, conf),
    )
    # what each signal alone would have admitted at the fitted cuts (dev, pairs not near, no key row names as true):
    # the semantic cut's work is the SSCD-only false pairs it refuses (look-alike scenes in the envelope)
    free = ~d_near & ~dev.pos & np.isfinite(dev.cos)
    with np.errstate(invalid="ignore"):
        by_sscd, by_sem = free & (dev.cos >= lo), free & (dev.sem >= sem_cut)
    counts = {
        **base["counts"],
        "dev_false_pairs_admitted_by_sscd_cut_alone": int(np.count_nonzero(by_sscd)),
        "dev_false_pairs_admitted_by_semantic_cut_alone": int(np.count_nonzero(by_sem)),
        "dev_false_pairs_admitted_by_both": int(np.count_nonzero(by_sscd & by_sem)),
    }
    confirmed = meets(t_tp, t_n, p_min, settings.confirm, method, conf)
    detail = (
        f"sscd_cosine_min {lo:.9g}, semantic_cosine_min {sem_cut:.9g} (near: {near_at[0]}, {near_at[1]:.9g}): dev adds "
        f"{d_tp}/{d_n} true crop edges ({added} true pairs beyond near's {near_tp_dev}); test adds {t_tp}/{t_n}; "
        f"unlabelled pairs count as false merges; {unreachable}"
    )
    sample = _unlabelled(dev, d_crop, DEV, "crop_unlabelled") + _unlabelled(
        test, t_crop, TEST, "crop_unlabelled"
    )
    shared = {
        **base,
        "counts": counts,
        "metrics": metrics,
        "tables": {"dedup_unlabelled_pairs": tuple(sample)},
    }
    if not confirmed:
        return FitResult(
            CROP,
            UNCONFIRMED,
            f"the test split does not confirm the dev band (rule {settings.confirm}, crop-edge precision target "
            f"{p_min}; an empty set never confirms); {detail}",
            **shared,
        )
    return FitResult(
        CROP,
        FITTED,
        detail,
        values={KEY_CROP: {"sscd_cosine_min": lo, "semantic_cosine_min": sem_cut}},
        **shared,
    )


# ---- chaining guard values: not fitted ---------------------------------------------------------------------------
def _components(pairs: Sequence[DupPair], h: int, c: float) -> int:
    """Size (contents) of the largest connected component of the pairs that pass both near bounds."""
    parent: dict[str, str] = {}

    def find(v: str) -> str:
        parent.setdefault(v, v)
        while parent[v] != v:
            parent[v] = parent[parent[v]]
            v = parent[v]
        return v

    for p in pairs:
        if p.dist <= h and p.cos >= c:
            parent[find(p.a)] = find(p.b)
    sizes: dict[str, int] = {}
    for v in list(parent):
        root = find(v)
        sizes[root] = sizes.get(root, 0) + 1
    return max(sizes.values(), default=0)


# ---- chaining guard values: from the legitimate groups -----------------------------------------------------------
CAP_NOTE = (
    "Gold labels legitimate groups only, so this cap is a lower bound taken from them: the tightest guard the data "
    "allows (more components become suspect), safe under R-001 only because a dissolved component keeps all its images "
    "as singletons; no labelled chained component bounds it from above."
)
CUT_NOTE = (
    "The cut is the smallest cosine between two members of one legitimate dev group: it keeps every member while the "
    "component's medoid is a member of its group. A component chained to strangers can have its medoid outside the "
    "group, and gold labels legitimate groups only, so no label bounds that case."
)


def _seen(data: DupData, near: FitResult) -> str:
    """What the audit pairs show next to the groups: the largest near-edge component at the fitted near bounds."""
    if not near.adopted:
        return f"dedup.near_dup is not adopted (status {near.status}), so no component size is measured"
    largest = _components(data.pairs, int(near.values[KEY_NEAR_H]), float(near.values[KEY_NEAR_C]))
    return f"largest near-edge component at the fitted near_dup bounds: {largest} contents"


def _by_split(data: DupData) -> dict[str, list[DupGroup]]:
    return {s: [g for g in data.groups if g.split == s] for s in (DEV, TEST)}


def _histogram(sizes: Sequence[int]) -> dict[str, int]:
    out: dict[str, int] = {}
    for size in sorted(sizes):
        out[str(size)] = out.get(str(size), 0) + 1
    return out


def fit_cluster_cap(
    data: DupData, settings: FitSettings, near: FitResult, info: Mapping[str, Any]
) -> FitResult:
    """`dedup.max_cluster_size`: the largest legitimate group on dev (a legitimate group alone is never suspect)."""
    by = _by_split(data)
    sizes = {s: [len(g.members) for g in by[s]] for s in by}
    base: dict[str, Any] = {
        "target": {
            "recall_target": settings.recall_target,
            "confirm": settings.confirm,
            "unit": "legitimate near-duplicate group (contents sharing a near_dup_group)",
        },
        "counts": {
            "dev_groups": len(by[DEV]),
            "test_groups": len(by[TEST]),
            "dev_group_sizes": _histogram(sizes[DEV]),
            "test_group_sizes": _histogram(sizes[TEST]),
            "minimum_groups_per_split": settings.min_items_per_class,
            "largest_construction_group": data.largest_group,
        },
        "data": info,
    }
    if min(len(by[DEV]), len(by[TEST])) < settings.min_items_per_class:
        return not_run(
            CLUSTER,
            f"too few labelled near-duplicate groups: dev {len(by[DEV])}, test {len(by[TEST])}, minimum "
            f"ground_truth.min_items_per_class {settings.min_items_per_class}; the sentinel stays "
            f"({_seen(data, near)})",
            **base,
        )
    cap = max(sizes[DEV])
    method, conf = settings.interval_method, settings.confidence
    kept = {s: sum(1 for z in sizes[s] if z <= cap) for s in sizes}
    metrics = tuple(metric("groups_kept_whole", s, kept[s], len(sizes[s]), method, conf) for s in (DEV, TEST))
    confirmed = meets(kept[TEST], len(sizes[TEST]), settings.recall_target, settings.confirm, method, conf)
    detail = (
        f"max_cluster_size {cap}: legitimate groups kept whole dev {kept[DEV]}/{len(sizes[DEV])}, test "
        f"{kept[TEST]}/{len(sizes[TEST])}; {_seen(data, near)}"
    )
    shared = {**base, "metrics": metrics, "notes": (CAP_NOTE,)}
    if not confirmed:
        return FitResult(
            CLUSTER,
            UNCONFIRMED,
            f"the test split does not confirm the dev cap (rule {settings.confirm}, target "
            f"{settings.recall_target}); {detail}",
            **shared,
        )
    return FitResult(CLUSTER, FITTED, detail, values={CLUSTER: cap}, **shared)


def fit_medoid_cut(
    data: DupData, settings: FitSettings, near: FitResult, info: Mapping[str, Any]
) -> FitResult:
    """`dedup.medoid_cosine_min`: the smallest cosine between two members of one legitimate dev group, so S4 (which keeps
    a member whose cosine to the component's medoid is at least the value) splits off no legitimate dev member while
    the medoid is a member of its group. The medoid of a component chained to strangers can lie outside the group:
    not bounded by gold (`CUT_NOTE`)."""
    by = _by_split(data)
    cos = {s: [c for g in by[s] for c in g.cosines if c is not None] for s in by}
    with_cos = {s: sum(1 for g in by[s] if sum(c is not None for c in g.cosines) >= 2) for s in by}
    base: dict[str, Any] = {
        "target": {
            "recall_target": settings.recall_target,
            "confirm": settings.confirm,
            "unit": "member of a legitimate near-duplicate group (its smallest cosine to another member)",
        },
        "counts": {
            "dev_groups_with_descriptors": with_cos[DEV],
            "test_groups_with_descriptors": with_cos[TEST],
            "dev_members": len(cos[DEV]),
            "test_members": len(cos[TEST]),
            "members_without_descriptor": sum(1 for g in data.groups for c in g.cosines if c is None),
            "minimum_groups_per_split": settings.min_items_per_class,
        },
        "data": info,
    }
    if any(not math.isfinite(c) for s in cos for c in cos[s]):
        return not_run(
            MEDOID,
            "a member cosine is not finite (a corrupt descriptor reached the fit); the sentinel stays",
            **base,
        )
    if min(with_cos.values()) < settings.min_items_per_class:
        return not_run(
            MEDOID,
            f"too few legitimate groups with at least two usable descriptors: dev {with_cos[DEV]}, test "
            f"{with_cos[TEST]}, minimum ground_truth.min_items_per_class {settings.min_items_per_class}; the "
            f"sentinel stays ({_seen(data, near)})",
            **base,
        )
    cut = min(
        1.0, max(-1.0, min(cos[DEV]))
    )  # a cosine rounds to at most 1; the profile key is a cosine in [-1, 1]
    method, conf = settings.interval_method, settings.confidence
    kept = {s: sum(1 for c in cos[s] if c >= cut) for s in cos}
    metrics = tuple(metric("members_kept", s, kept[s], len(cos[s]), method, conf) for s in (DEV, TEST))
    confirmed = meets(kept[TEST], len(cos[TEST]), settings.recall_target, settings.confirm, method, conf)
    detail = (
        f"medoid_cosine_min {cut:.9g}: legitimate members kept dev {kept[DEV]}/{len(cos[DEV])}, test "
        f"{kept[TEST]}/{len(cos[TEST])}; {_seen(data, near)}"
    )
    shared = {**base, "metrics": metrics, "notes": (CUT_NOTE,)}
    if not confirmed:
        return FitResult(
            MEDOID,
            UNCONFIRMED,
            f"the test split does not confirm the dev cut (rule {settings.confirm}, target "
            f"{settings.recall_target}); {detail}",
            **shared,
        )
    return FitResult(MEDOID, FITTED, detail, values={MEDOID: cut}, **shared)


def keep_near_ordered(results: list[FitResult], held: HeldCuts | None) -> list[FitResult]:
    """T-HELDPAIRS (decision 314): the near cut is not adopted next to a held band it would be looser than. The band
    (`possible_dup_band_bounds`: hamming bound not below the near's, cosine bound not above it) and the crop band
    (`crop_copies_band_bounds`: SSCD cut not above the near's cosine) are fitted against this run's near; a partner this run
    does not adopt stays in the merged overlay, where the reload checks it against the new near. Both rules accept equality.
    A near that cannot sit on the right side of a held partner (or a partner that cannot be read) is `not_run` naming both
    keys, with no clamp; a band or crop of this run fitted for that near is then `not_run` too (the old near would stay).
    Nothing held, or nothing that clashes: `results` comes back unchanged, but for a note on the near naming what held."""
    near = next((r for r in results if r.name == NEAR), None)
    if held is None or near is None or not near.adopted:
        return results
    taken = {r.name for r in results if r.adopted}
    h_n, c_n = int(near.values[KEY_NEAR_H]), float(near.values[KEY_NEAR_C])
    # (held partner key, near key, near value, the held value is on the wrong side of it)
    checks: list[tuple[str, str, float, Callable[[float], bool]]] = []
    if BAND not in taken:
        checks.append((BAND_HAMMING, KEY_NEAR_H, h_n, lambda v: v < h_n))
        checks.append((BAND_COSINE, KEY_NEAR_C, c_n, lambda v: v > c_n))
    if CROP not in taken:
        checks.append((CROP_COSINE, KEY_NEAR_C, c_n, lambda v: v > c_n))
    clashes: list[str] = []
    checked: list[str] = []
    for key, near_key, near_value, wrong in checks:
        if (problem := held.problem(key)) is not None:
            clashes.append(f"{key} cannot be read from the overlay ({problem})")
        elif (value := held.value(key)) is not None:
            text = f"the held {key} {value:.9g} against the new {near_key} {near_value:.9g}"
            (clashes if wrong(value) else checked).append(text)
    if not clashes:
        if not checked:
            return results
        note = "checked against the held partner (the overlay keeps it): " + "; ".join(checked)
        return [replace(r, notes=(*r.notes, note)) if r.name == NEAR else r for r in results]
    why = "; ".join(clashes)
    out: list[FitResult] = []
    for r in results:
        if r.name == NEAR:
            out.append(
                replace(
                    r,
                    status=NOT_RUN,
                    values={},
                    reason=(
                        f"{why}: the profile rules possible_dup_band_bounds and crop_copies_band_bounds refuse a near cut "
                        f"looser than a held partner, so dedup.near_dup is not adopted (fitted: {r.reason})"
                    ),
                )
            )
        elif r.name in (BAND, CROP) and r.adopted:
            out.append(
                replace(
                    r,
                    status=NOT_RUN,
                    values={},
                    reason=(
                        f"{NEAR} is not adopted ({why}); {r.name} was fitted for that near and the overlay would keep the "
                        f"old one, so it is not adopted either (fitted: {r.reason})"
                    ),
                )
            )
        else:
            out.append(r)
    return out


def fit_dedup(
    data: DupData, settings: FitSettings, info: Mapping[str, Any], held: HeldCuts | None = None
) -> list[FitResult]:
    """`held`: the dedup cuts the overlay holds (`held_pairs.held_dedup`); `None` holds nothing."""
    near = fit_near(data, settings, info)
    band = fit_band(data, settings, near, info)
    results = [
        near,
        band,
        fit_cluster_cap(data, settings, near, info),
        fit_medoid_cut(data, settings, near, info),
    ]
    if data.semantic:  # the crop band exists only for an audit that carries the semantic cosine (option on)
        results.append(fit_crop(data, settings, near, info))
    return keep_near_ordered(results, held)


__all__ = [
    "DupData",
    "DupGroup",
    "DupPair",
    "Metric",
    "fit_band",
    "fit_cluster_cap",
    "fit_crop",
    "fit_dedup",
    "fit_medoid_cut",
    "fit_near",
    "keep_near_ordered",
]
