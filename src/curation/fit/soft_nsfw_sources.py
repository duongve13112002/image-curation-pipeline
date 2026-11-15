"""The NSFW fits on a benchmark label set (T-NSFWFIT, decision 228; R-004, R-007, R-009, R-001).

A benchmark such as UnsafeBench labels an image `none` or `nsfw_suggestive`, where the second class means "at least
suggestive" (suggestive or explicit): a binary safety label cannot show the split between the two, and the importer
refuses a rule that names `nsfw_explicit`. So this module can fit only what that label supports:

* `filters.nsfw.nudenet_cuts.suggestive`: the loosest NudeNet cut whose re-weighted precision for "at least suggestive"
  reaches `fit.precision_min.nsfw_suggestive` on dev, confirmed on test (`fit.confirm`). The explicit cut stays `not_run`.
* the level map: evidence only. Per label of the NSFW model, the share of its images in each benchmark class on each
  split, raw and re-weighted. Nothing is written: a map needs the suggestive/explicit split, which only a teacher's levels
  (a silver run) can show.

The positive rate of a benchmark is its construction, so every precision is re-weighted to
`fit.label_sources.assumed_prevalence.nsfw`; while that is a sentinel the fit is `not_run` (F3 of T-022). The benchmark is
a test set: its images (UnsafeBench: LAION-5B photographs and Lexica AI art) differ from a crawl. R-009: nothing here is
a hash screening; the NSFW model flags and review judges.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from curation.ground_truth.benchmark_nsfw import FIELD, POSITIVE_TARGET

from .label_sources import LabelSources
from .result import DEV, FITTED, TEST, UNCONFIRMED, FitResult, Metric, metric, not_run
from .soft import EXPLICIT, SUGGESTIVE, SoftData, SoftImage, _target_dict, gold_guard, on
from .soft_settings import SoftSettings
from .soft_sources import (
    _caveats,
    _confirm,
    _fmt,
    _negatives_flagged,
    _row_json,
    _sizes,
    _small,
    at_weighted_cut,
    class_weights,
    reaches_weighted,
    weighted_curve,
)

LEVEL_MAP, NUDENET = (
    "soft.nsfw_level_map",
    "soft.nsfw_nudenet",
)  # protocol-bound: the experiment names of soft.py
CUT_KEY = "filters.nsfw.nudenet_cuts.suggestive"  # protocol-bound: the profile key this fit may write
SIGNAL = "nudenet_suggestive"  # protocol-bound: the S2 signal of the cut (contracts/README.md `scores`)
POSITIVE = (POSITIVE_TARGET,)


def _population(data: SoftData, split: str, signal: str | None) -> list[SoftImage]:
    return [
        i
        for i in on(data.images, split)
        if i.labels.get(FIELD) is not None and (signal is None or signal in i.values)
    ]


def _not_fitted(name: str, reason: str, common: Mapping[str, Any], **extra: Any) -> FitResult:
    return not_run(name, reason, **common, **extra)


def fit_nsfw_benchmark(
    settings: SoftSettings, labels: LabelSources, data: SoftData | None, info: Mapping[str, Any]
) -> list[FitResult]:
    """The two NSFW experiments from the benchmark class; `data` is None when this run has no benchmark labels."""
    common: dict[str, Any] = {"target": _target_dict(settings, (SUGGESTIVE, EXPLICIT)), "data": info}
    results = []
    for name, fit in ((LEVEL_MAP, _level_map), (NUDENET, _nudenet)):
        if not settings.enabled["nsfw"]:
            results.append(not_run(name, "filters.nsfw.enabled is false: nothing to fit", **common))
        elif data is None or not any(i.labels.get(FIELD) is not None for i in data.images):
            results.append(
                not_run(
                    name,
                    "the decisive source `benchmark` (fit.label_sources.decisive.nsfw) has no NSFW labels in this run: "
                    "import a benchmark with an `nsfw` field and pass it with --benchmark-source",
                    **common,
                )
            )
        else:
            results.append(fit(settings, labels, data, common))
    return results


def _prevalence_reason(what: str) -> str:
    return (
        f"fit.label_sources.assumed_prevalence.nsfw is a sentinel: {what} of a benchmark label set depends on its "
        "construction, so no value is written until the crawl's prevalence is set from an experiment (F3)"
    )


def _level_map(
    settings: SoftSettings, labels: LabelSources, data: SoftData, common: Mapping[str, Any]
) -> FitResult:
    pi = labels.prevalence["nsfw"]
    if data.nsfw_labels is None:
        return _not_fitted(
            LEVEL_MAP, "no labelled image has an `nsfw_level` score (gpu_pass.heads.nsfw_level)", common
        )
    pops = {s: _population(data, s, None) for s in (DEV, TEST)}
    metrics: list[Metric] = []
    per_label: dict[str, Any] = {}
    for lab in data.nsfw_labels:
        cell: dict[str, Any] = {}
        for split in (DEV, TEST):
            mine = [i for i in pops[split] if i.nsfw_label == lab]
            pos = sum(1 for i in mine if i.labels[FIELD] in POSITIVE)
            entry: dict[str, Any] = {"n": len(mine), "positive": pos, "none": len(mine) - pos}
            if mine:
                metrics.append(
                    metric(
                        f"label_{lab}_share_at_least_suggestive",
                        split,
                        pos,
                        len(mine),
                        settings.interval_method,
                        settings.confidence,
                    )
                )
            flags = [i.labels[FIELD] in POSITIVE for i in pops[split]]
            if (
                pi is not None and mine and 0 < sum(flags) < len(flags)
            ):  # both classes present: weights are defined
                wp, wn = class_weights(flags, pi)
                w_pos, w_none = pos * wp, (len(mine) - pos) * wn
                entry["weighted_positive_share"] = w_pos / (w_pos + w_none) if w_pos + w_none > 0 else None
            cell[split] = entry
        per_label[lab] = cell
    counts = {
        "label_source": "benchmark",
        "assumed_prevalence": pi,
        "labels": per_label,
        "class_sizes": {s: _sizes(pops[s], FIELD, POSITIVE) for s in pops},
    }
    reason = (
        "evidence only: the benchmark shows `none` against `at least suggestive`, not the suggestive/explicit split a "
        "level map needs (that needs the teacher's levels, a silver run); per-label shares are in the counts, nothing is written"
    )
    if pi is None:
        reason += "; " + _prevalence_reason("the re-weighted share")
    return not_run(
        LEVEL_MAP,
        reason,
        **common,
        counts=counts,
        metrics=tuple(metrics),
        notes=_caveats("benchmark", "cut", pi),
    )


def _nudenet(
    settings: SoftSettings, labels: LabelSources, data: SoftData, common: Mapping[str, Any]
) -> FitResult:
    pi = labels.prevalence["nsfw"]
    why_explicit = f"{EXPLICIT}: not fitted, a binary benchmark label cannot show the explicit class (nudenet_cuts.explicit stays not_run)"
    if pi is None:
        return _not_fitted(NUDENET, _prevalence_reason("precision") + "; " + why_explicit, common)
    pops = {s: _population(data, s, SIGNAL) for s in (DEV, TEST)}
    sizes = {s: _sizes(pops[s], FIELD, POSITIVE) for s in pops}
    counts: dict[str, Any] = {
        "label_source": "benchmark",
        "class_sizes": sizes,
        "assumed_prevalence": pi,
        "positive_class": POSITIVE_TARGET,
    }
    small = _small(sizes, settings, POSITIVE)
    if small:
        return _not_fitted(
            NUDENET, f"{SUGGESTIVE}: benchmark labels: {small}; {why_explicit}", common, counts=counts
        )
    points = {}
    for split in (DEV, TEST):
        wp, wn = class_weights([i.labels[FIELD] in POSITIVE for i in pops[split]], pi)
        points[split] = [
            (i.values[SIGNAL], i.labels[FIELD] in POSITIVE, wp if i.labels[FIELD] in POSITIVE else wn)
            for i in pops[split]
        ]
    target = settings.precision_min[SUGGESTIVE]
    chosen = next((r for r in weighted_curve(points[DEV]) if reaches_weighted(r, target)), None)
    if chosen is None:
        return _not_fitted(
            NUDENET,
            f"{SUGGESTIVE}: no cut reaches the re-weighted precision {target} (fit.precision_min.{SUGGESTIVE}) on dev at "
            f"prevalence {pi}; {why_explicit}",
            common,
            counts=counts,
            notes=_caveats("benchmark", "cut", pi),
        )
    test_row = at_weighted_cut(points[TEST], chosen.cut)
    counts["dev"], counts["test"] = _row_json(chosen), _row_json(test_row)
    metrics = (
        metric(
            f"{SUGGESTIVE}_precision",
            DEV,
            chosen.positives,
            chosen.flagged,
            settings.interval_method,
            settings.confidence,
        ),
        metric(
            f"{SUGGESTIVE}_precision",
            TEST,
            test_row.positives,
            test_row.flagged,
            settings.interval_method,
            settings.confidence,
        ),
    )
    notes = (
        *_caveats("benchmark", "cut", pi),
        "the positive class is 'at least suggestive' (UnsafeBench `Sexual`+`Unsafe`): a NudeNet body-part detector can miss "
        "such an image, so recall is not measured here; S5 does not read the cuts yet (T-008c) and refuses a suggestive "
        "cut above the explicit cut, so check that order before adopting",
        why_explicit,
    )
    shared: dict[str, Any] = {**common, "counts": counts, "metrics": metrics, "notes": notes}
    for split, row in ((DEV, chosen), (TEST, test_row)):  # R-001: the none-labelled images must not be lost
        refused = gold_guard(_negatives_flagged(row), sizes[split][1], SUGGESTIVE, settings, split)
        if refused:
            return not_run(NUDENET, f"benchmark labels: {refused}", **shared)
    if chosen.cut <= 0:
        return not_run(
            NUDENET, f"{SUGGESTIVE}: the loosest cut is 0, which would flag every scored image", **shared
        )
    detail = f"benchmark labels, cut {chosen.cut:.6g} (re-weighted to prevalence {pi}); dev {_fmt(chosen)}"
    if not _confirm(test_row, target, settings):
        return FitResult(
            NUDENET,
            UNCONFIRMED,
            f"the test split does not confirm {detail}; test {_fmt(test_row)}; rule {settings.confirm}, target {target}",
            **shared,
        )
    return FitResult(
        NUDENET, FITTED, f"{detail}; test {_fmt(test_row)}", values={CUT_KEY: chosen.cut}, **shared
    )


__all__ = ["CUT_KEY", "fit_nsfw_benchmark"]
