"""The NSFW fits on a benchmark label set (T-NSFWFIT, decision 228; R-004, R-007, R-009, R-001).

A benchmark such as UnsafeBench labels an image `none` or `nsfw_suggestive`, where the second class means "at least
suggestive" (suggestive or explicit): a binary safety label cannot show the split between the two, and the importer
refuses a rule that names `nsfw_explicit`. So this module can fit only what that label supports:

* `filters.nsfw.safe_probability_max` (T-NSFWFIT2, only for a profile with `filters.nsfw.safe_labels`): the loosest cut on
  the `nsfw_level` model's summed safe probability whose re-weighted precision for "at least suggestive" reaches the
  target on dev, confirmed on test. S5 reads it (a promote-only rule); the prevalence stays a sentinel until a run sets it.
* `filters.nsfw.nudenet_cuts.suggestive`: the loosest NudeNet cut whose re-weighted precision for "at least suggestive"
  reaches `fit.precision_min.nsfw_suggestive` on dev, confirmed on test (`fit.confirm`). S5 does not read it (evidence
  only). The explicit cut stays `not_run`.
* the level map: evidence only. Per label of the NSFW model, the share of its images in each benchmark class on each
  split, raw and re-weighted. Nothing is written: a map needs the suggestive/explicit split, which only a teacher's levels
  (a silver run) can show.

The positive rate of a benchmark is its construction, so every precision is re-weighted to
`fit.label_sources.assumed_prevalence.nsfw`; while that is a sentinel the fit is `not_run` (F3 of T-022). The benchmark is
a test set: its images (UnsafeBench: LAION-5B photographs and Lexica AI art) differ from a crawl. R-009: nothing here is
a hash screening; the NSFW model flags and review judges.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, cast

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
SAFE_P = "soft.nsfw_safe_probability"  # protocol-bound: the experiment name of the safe-probability cut (T-NSFWFIT2)
SAFE_KEY = "filters.nsfw.safe_probability_max"  # protocol-bound: the profile key that fit may write
SAFE_LABELS_KEY = "filters.nsfw.safe_labels"  # protocol-bound: written beside it (the pair loads whole)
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
    experiments = [(LEVEL_MAP, _level_map), (NUDENET, _nudenet)]
    if (
        settings.nsfw_safe_labels is not None
    ):  # only a profile with the pair asks for the third; others keep two results
        experiments.append((SAFE_P, _safe_probability))
    for name, fit in experiments:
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
    why_explicit = f"{EXPLICIT}: not fitted, a binary benchmark label cannot show the explicit class (nudenet_cuts.explicit stays not_run)"
    # S5 does not read `nudenet_cuts` (T-008c wrote the key, no rule uses it): the cut is evidence for a later reader
    note = (
        "the positive class is 'at least suggestive' (UnsafeBench `Sexual`+`Unsafe`): a NudeNet body-part detector can miss "
        "such an image (`counts.recall` shows how many of the benchmark's positives the cut flags); S5 does not read it (the key `filters.nsfw.nudenet_cuts` has no "
        "reader yet), and the profile refuses a suggestive cut above the explicit cut, so check that order before adopting"
    )
    return _fit_cut(
        settings,
        labels,
        data,
        common,
        Cut(
            NUDENET,
            CUT_KEY,
            lambda i: i.values[SIGNAL] if SIGNAL in i.values else None,
            lambda score: score,
            tail=why_explicit,
            notes=(note, why_explicit),
        ),
    )


def _safe_probability(
    settings: SoftSettings, labels: LabelSources, data: SoftData, common: Mapping[str, Any]
) -> FitResult:
    safe = settings.nsfw_safe_labels
    assert safe is not None  # the caller runs this fit only when the profile has the pair
    stored = data.nsfw_labels
    if stored is None:
        return _not_fitted(
            SAFE_P, "no labelled image has an `nsfw_level` score (gpu_pass.heads.nsfw_level)", common
        )
    if not set(safe) <= set(stored):
        return _not_fitted(
            SAFE_P,
            f"filters.nsfw.safe_labels {list(safe)} is not within the labels the model stores {list(stored)}",
            common,
        )
    at = [stored.index(lab) for lab in safe]

    def score(image: SoftImage) -> float | None:
        # a lower summed safe probability is more positive, so the curve runs on its negative: `score >= -cut` is S5's `safe_p <= cut`
        return None if image.nsfw_p is None else -sum(image.nsfw_p[k] for k in at)

    note = (
        "the cut is on the summed probability of safe_labels, read by S5 as `safe_p <= cut`; it promotes a `review` or "
        "`none` row to nsfw_suggestive and never lowers one, never writes nsfw_explicit and never rejects alone; the "
        "precision here is over every benchmark image, whatever `level_map` already says of it; `counts.recall` is the "
        "share of the benchmark's positives the cut flags (evidence, not a target: R-001 prefers a cut that flags little)"
    )
    return _fit_cut(
        settings,
        labels,
        data,
        common,
        Cut(
            SAFE_P, SAFE_KEY, score, lambda s: -s, tail="", notes=(note,), also={SAFE_LABELS_KEY: list(safe)}
        ),
    )


@dataclass(frozen=True)
class Cut:
    """One cut fit on the benchmark class: `score` is the signal the curve runs on (higher flags, None = not scored) and
    `to_value` turns the chosen score into the profile value (the two differ when a lower value flags)."""

    name: str
    key: str
    score: Callable[[SoftImage], float | None]
    to_value: Callable[[float], float]
    tail: str
    notes: tuple[str, ...]
    # keys written together with the cut: the profile loads the safe-probability pair only whole, and the cut is valid
    # only for the labels it was fitted on, so the fit records them beside it
    also: Mapping[str, Any] = field(default_factory=dict)


def _fit_cut(
    settings: SoftSettings, labels: LabelSources, data: SoftData, common: Mapping[str, Any], cut: Cut
) -> FitResult:
    name, tail = cut.name, cut.tail
    pi = labels.prevalence["nsfw"]

    def more(reason: str) -> str:
        return f"{reason}; {tail}" if tail else reason

    if pi is None:
        return _not_fitted(name, more(_prevalence_reason("precision")), common)
    pops = {s: [i for i in _population(data, s, None) if cut.score(i) is not None] for s in (DEV, TEST)}
    sizes = {s: _sizes(pops[s], FIELD, POSITIVE) for s in pops}
    counts: dict[str, Any] = {
        "label_source": "benchmark",
        "class_sizes": sizes,
        "assumed_prevalence": pi,
        "positive_class": POSITIVE_TARGET,
    }
    small = _small(sizes, settings, POSITIVE)
    if small:
        return _not_fitted(name, more(f"{SUGGESTIVE}: benchmark labels: {small}"), common, counts=counts)
    points = {}
    for split in (DEV, TEST):
        wp, wn = class_weights([i.labels[FIELD] in POSITIVE for i in pops[split]], pi)
        points[split] = [
            (
                cast("float", cut.score(i)),
                i.labels[FIELD] in POSITIVE,
                wp if i.labels[FIELD] in POSITIVE else wn,
            )
            for i in pops[split]
        ]
    target = settings.precision_min[SUGGESTIVE]
    chosen = next((r for r in weighted_curve(points[DEV]) if reaches_weighted(r, target)), None)
    if chosen is None:
        return _not_fitted(
            name,
            more(
                f"{SUGGESTIVE}: no cut reaches the re-weighted precision {target} (fit.precision_min.{SUGGESTIVE}) on dev at "
                f"prevalence {pi}"
            ),
            common,
            counts=counts,
            notes=_caveats("benchmark", "cut", pi),
        )
    value = cut.to_value(chosen.cut)
    test_row = at_weighted_cut(points[TEST], chosen.cut)
    counts["dev"], counts["test"] = _row_json(chosen), _row_json(test_row)
    counts["recall"] = {  # the share of the benchmark's positives the cut flags (evidence, not a target)
        DEV: chosen.positives / sizes[DEV][0],
        TEST: test_row.positives / sizes[TEST][0],
    }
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
    notes = (*_caveats("benchmark", "cut", pi), *cut.notes)
    shared: dict[str, Any] = {**common, "counts": counts, "metrics": metrics, "notes": notes}
    for split, row in ((DEV, chosen), (TEST, test_row)):  # R-001: the none-labelled images must not be lost
        refused = gold_guard(_negatives_flagged(row), sizes[split][1], SUGGESTIVE, settings, split)
        if refused:
            return not_run(name, f"benchmark labels: {refused}", **shared)
    if not 0 < value <= 1:
        return not_run(
            name,
            f"{SUGGESTIVE}: the loosest cut is {value:.6g}, outside (0, 1], which the profile refuses (a cut at 0 would "
            "flag every scored image)",
            **shared,
        )
    detail = f"benchmark labels, cut {value:.6g} (re-weighted to prevalence {pi}); dev {_fmt(chosen)}"
    if not _confirm(test_row, target, settings):
        return FitResult(
            name,
            UNCONFIRMED,
            f"the test split does not confirm {detail}; test {_fmt(test_row)}; rule {settings.confirm}, target {target}",
            **shared,
        )
    return FitResult(
        name, FITTED, f"{detail}; test {_fmt(test_row)}", values={cut.key: value, **cut.also}, **shared
    )


__all__ = ["CUT_KEY", "SAFE_KEY", "SAFE_P", "fit_nsfw_benchmark"]
