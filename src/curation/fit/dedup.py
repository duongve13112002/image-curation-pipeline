"""Fits of the near-duplicate values from the S4 audit export (experiment A7; docs/stages/S4-dedup.md).

Truth: two contents are a true near-duplicate pair when they share a `near_dup_group` of the `near_duplicates` scenario
(a copy and its original, or two copies of one original). Every other pair of the audit export is counted as a FALSE
merge, including pairs of two different gold images that really are near-duplicates and that no key row names: that
understates precision (conservative, R-001) and the count is reported, with the unlabelled pairs written to a table for
the agent audit. A pair belongs to a split only when both contents sit on the same side; a pair across sides, or with a
content no key row names, is excluded and counted.

- `dedup.near_dup`: among bounds inside the `start` envelope whose dev merge precision (both signals pass) reaches
  `fit.dup_merge_precision_min`, the one that merges the most true pairs; ties go to the tighter bounds.
- `dedup.possible_dup_band`: bounds at least as loose as the fitted `near_dup` and inside the envelope, whose union with
  the near region covers at least `decision.recall_target` of the true pairs on dev while the number of contents in a
  possible pair that is not near stays within `decision.review_budget_fraction` of the dev contents; among those, the
  loosest (most true pairs covered, then fewest contents to review).
- `dedup.max_cluster_size` and `dedup.medoid_cosine_min` stay sentinels: construction makes small groups, so no chained
  component exists to fit a cap against; the evidence reports the sizes seen.

Both fits are confirmed on the `test` split by `fit.confirm`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from .result import (
    DEV,
    EPS,
    FITTED,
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


@dataclass(frozen=True)
class DupPair:
    a: str
    b: str
    dist: int
    cos: float
    positive: bool
    split: str


@dataclass(frozen=True)
class DupData:
    """The audit pairs in scope, and the denominators the fit needs that the audit cannot give."""

    pairs: tuple[DupPair, ...]
    positives: Mapping[str, int]  # split -> true pairs, found by the search or not
    contents: Mapping[str, int]  # split -> distinct contents named by the key
    excluded: Mapping[str, int]  # {"cross_split": n, "unlabelled_content": n}
    largest_group: int  # contents of the largest construction group


@dataclass(frozen=True)
class _Arrays:
    dist: np.ndarray
    cos: np.ndarray
    pos: np.ndarray
    a: list[str]
    b: list[str]


def _arrays(pairs: Sequence[DupPair], split: str, h0: int, c0: float) -> _Arrays:
    sel = [
        p for p in pairs if p.split == split and p.dist <= h0 and p.cos >= c0
    ]  # inside the search envelope
    return _Arrays(
        np.asarray([p.dist for p in sel], dtype=np.int64),
        np.asarray([p.cos for p in sel], dtype=np.float64),
        np.asarray([p.positive for p in sel], dtype=bool),
        [p.a for p in sel],
        [p.b for p in sel],
    )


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
def _scan_band(
    x: _Arrays,
    near: tuple[int, float],
    start: tuple[int, float],
    n_contents: int,
    positives: int,
    settings: FitSettings,
) -> tuple[tuple[int, int, int, float] | None, int, int]:
    """(best feasible (true pairs covered, contents to review, hamming bound, cosine bound) or None, best coverage under
    the review budget whatever the target, candidates scanned)."""
    h_n, c_n = near
    h0, c0 = start
    budget = settings.review_budget_fraction
    best: tuple[int, int, int, float] | None = None
    best_under_budget, scanned = 0, 0
    bounds = sorted({int(v) for v in x.dist if h_n <= v <= h0} | {h_n})
    for h_b in bounds:
        idx = np.flatnonzero(x.dist <= h_b)
        order = idx[np.argsort(-x.cos[idx], kind="stable")]
        tp = 0
        review: set[str] = set()
        for pos_in_order, i in enumerate(order):
            tp += int(x.pos[i])
            if not (x.dist[i] <= h_n and x.cos[i] >= c_n):  # a pair that is not near is a possible duplicate
                review.update((x.a[i], x.b[i]))
            last = pos_in_order + 1 == len(order) or x.cos[order[pos_in_order + 1]] != x.cos[i]
            c_b = float(x.cos[i])
            if not last or c_b > c_n or c_b < c0:
                continue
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
        "review_budget_fraction": settings.review_budget_fraction,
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
    dev, test = _arrays(data.pairs, DEV, h0, c0), _arrays(data.pairs, TEST, h0, c0)
    p_dev, p_test = data.positives.get(DEV, 0), data.positives.get(TEST, 0)
    best, under_budget, scanned = _scan_band(
        dev, (h_n, c_n), (h0, c0), data.contents.get(DEV, 0), p_dev, settings
    )
    if best is None:
        return not_run(
            BAND,
            f"no bounds inside the envelope cover {settings.recall_target} of the {p_dev} true dev pairs within the "
            f"review budget {settings.review_budget_fraction} of {data.contents.get(DEV, 0)} dev contents "
            f"(best coverage within the budget: {under_budget}/{p_dev}; {scanned} candidates)",
            **base,
        )
    tp, review_n, h_b, c_b = best
    method, conf = settings.interval_method, settings.confidence
    t_region = _region(test, h_b, c_b)
    t_tp = int(np.count_nonzero(t_region & test.pos))
    t_review = {
        v
        for i in np.flatnonzero(t_region & ~((test.dist <= h_n) & (test.cos >= c_n)))
        for v in (test.a[i], test.b[i])
    }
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
        and t_share <= settings.review_budget_fraction + EPS
    )
    detail = (
        f"phash_hamming_max {h_b}, sscd_cosine_min {c_b:.9g} (near: {h_n}, {c_n:.9g}): dev covers {tp}/{p_dev} "
        f"true pairs and {review_n} contents to review; test covers {t_tp}/{p_test} and {len(t_review)} contents to review"
    )
    d_region = _region(dev, h_b, c_b)
    sample = _unlabelled(dev, d_region, DEV, "band_unlabelled") + _unlabelled(
        test, t_region, TEST, "band_unlabelled"
    )
    shared = {**base, "metrics": metrics, "tables": {"dedup_unlabelled_pairs": tuple(sample)}}
    if not confirmed:
        return FitResult(
            BAND,
            UNCONFIRMED,
            f"the test split does not confirm the dev bounds (rule {settings.confirm}, recall target "
            f"{settings.recall_target}, review share {t_share:.4g} against {settings.review_budget_fraction}); {detail}",
            **shared,
        )
    return FitResult(
        BAND, FITTED, detail, values={KEY_BAND: {"phash_hamming_max": h_b, "sscd_cosine_min": c_b}}, **shared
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


def not_fitted_guard(data: DupData, near: FitResult, info: Mapping[str, Any]) -> list[FitResult]:
    """`max_cluster_size` and `medoid_cosine_min` stay sentinels; the reason carries the sizes the data shows."""
    if near.adopted:
        largest = _components(data.pairs, int(near.values[KEY_NEAR_H]), float(near.values[KEY_NEAR_C]))
        seen = (
            f"largest near-edge component at the fitted near_dup bounds: {largest} contents; largest construction "
            f"group: {data.largest_group} contents"
        )
    else:
        seen = f"dedup.near_dup is not adopted (status {near.status}), so no component size is measured"
    out: list[FitResult] = []
    for name in (CLUSTER, MEDOID):
        out.append(
            not_run(
                name,
                "the data cannot support this value: construction makes small groups, so gold has no labelled chained "
                f"cluster to fit a cap or a medoid cut against ({seen}); the sentinel stays",
                data=info,
            )
        )
    return out


def fit_dedup(data: DupData, settings: FitSettings, info: Mapping[str, Any]) -> list[FitResult]:
    near = fit_near(data, settings, info)
    band = fit_band(data, settings, near, info)
    return [near, band, *not_fitted_guard(data, near, info)]


__all__ = ["DupData", "DupPair", "Metric", "fit_band", "fit_dedup", "fit_near", "not_fitted_guard"]
