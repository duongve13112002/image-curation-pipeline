"""The blur, compression and watermark fits on labels from provenance (T-SYNTH, decision 221; R-004, R-007, R-001).

A synthetic or benchmark label set has a positive rate set by how it was built, not by a crawl, so its raw precision
and its raw flagged share do not transfer (F3 of T-022). Every number here is therefore computed twice: raw, and
re-weighted so that the labelled positives carry `fit.label_sources.assumed_prevalence.<defect>` of the weight and the
negatives the rest (importance weights per split: positives `pi / P`, negatives `(1 - pi) / N`). The cut or share is
chosen on the re-weighted dev precision and confirmed on the test split. The interval of a re-weighted precision uses
the raw number of flagged images as its sample size (an approximation, labelled so in the report). A synthetic set
may also not match the crawl's distribution (one font, straight text, Gaussian or linear blur): the report says so.

`silver` stays as it was: when it decides, the existing fit in `soft.py` runs unchanged. The other listed sources are
cross-checks: the decisive value is evaluated on their test split and reported, never pooled into one set.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, cast

from .intervals import interval
from .label_sources import LabelSources
from .result import DEV, EPS, FITTED, TEST, UNCONFIRMED, FitResult, Metric, metric, not_run
from .soft import (
    STRENGTH_SUFFIX,
    WATERMARK_LEVELS,
    WATERMARK_ORDER,
    SoftData,
    SoftImage,
    _target_dict,
    entry_indices,
    fit_blur,
    fit_compression,
    fit_watermark,
    gold_guard,
    on,
)
from .soft_settings import SoftSettings

SHARE_FITS = {
    "blur": ("blur", "blur"),
    "compression": ("compression", "compression"),
}  # defect -> (flag, field)
Point = tuple[float, bool, float]  # score, positive for the flag, weight


@dataclass(frozen=True)
class WRow:
    cut: float
    flagged: int
    positives: int
    w_flagged: float
    w_positives: float

    @property
    def precision(self) -> float | None:
        return self.w_positives / self.w_flagged if self.w_flagged > 0 else None


def weighted_curve(points: Sequence[Point]) -> list[WRow]:
    """Every observed score as a cut, loosest (lowest) first: raw and weighted flagged and positive counts."""
    ordered = sorted(points, key=lambda p: -p[0])
    rows: list[WRow] = []
    flagged = positives = 0
    w_flagged = w_positives = 0.0
    i = 0
    while i < len(ordered):
        value = ordered[i][0]
        while i < len(ordered) and ordered[i][0] == value:
            flagged += 1
            positives += ordered[i][1]
            w_flagged += ordered[i][2]
            w_positives += ordered[i][2] if ordered[i][1] else 0.0
            i += 1
        rows.append(WRow(value, flagged, positives, w_flagged, w_positives))
    rows.reverse()
    return rows


def at_weighted_cut(points: Sequence[Point], cut: float) -> WRow:
    hit = [p for p in points if p[0] >= cut]
    return WRow(
        cut,
        len(hit),
        sum(1 for p in hit if p[1]),
        sum(p[2] for p in hit),
        sum(p[2] for p in hit if p[1]),
    )


def class_weights(positive: Sequence[bool], prevalence: float) -> tuple[float, float]:
    """(positive weight, negative weight) so that the positives carry `prevalence` of a total weight of one."""
    pos = sum(positive)
    return prevalence / pos, (1 - prevalence) / (len(positive) - pos)


def reaches_weighted(row: WRow, target: float) -> bool:
    p = row.precision
    return p is not None and p >= target - EPS


def _confirm(row: WRow, target: float, s: SoftSettings) -> bool:
    """`fit.confirm` on the re-weighted precision: the point estimate, or the lower bound of the interval whose sample
    size is the raw flagged count and whose successes are the weighted precision times that count (approximation)."""
    p = row.precision
    if p is None or row.flagged == 0:
        return False
    if s.confirm == "point_estimate":
        return p >= target - EPS
    low, _ = interval(cast("int", p * row.flagged), row.flagged, s.interval_method, s.confidence)
    return low >= target - EPS


def _row_json(row: WRow | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "flagged": row.flagged,
        "positive": row.positives,
        "raw_precision": None if row.flagged == 0 else row.positives / row.flagged,
        "weighted_flagged_share": row.w_flagged,
        "weighted_precision": row.precision,
    }


def _sizes(images: Sequence[SoftImage], field: str, wanted: Sequence[str]) -> list[int]:
    pos = sum(1 for i in images if i.labels[field] in wanted)
    return [pos, len(images) - pos]


def _small(sizes: Mapping[str, Sequence[int]], settings: SoftSettings, positive: Sequence[str]) -> str | None:
    for split in (DEV, TEST):
        pos, neg = sizes[split]
        if pos < settings.min_items_per_class or neg < settings.min_items_per_class:
            return (
                f"{split}: {pos} positive ({'+'.join(positive)}) and {neg} other labelled images, minimum "
                f"ground_truth.min_items_per_class {settings.min_items_per_class} for each class"
            )
    return None


def _recall_by_strength(
    images: Sequence[SoftImage], field: str, wanted: Sequence[str], flagged_ids: set[str]
) -> dict[str, list[int]]:
    """Per strength (the op and its parameters, from provenance): [flagged, positives] among positives of the split."""
    out: dict[str, list[int]] = {}
    for i in images:
        strength = i.labels.get(field + STRENGTH_SUFFIX)
        if strength is None or i.labels[field] not in wanted:
            continue
        cell = out.setdefault(strength, [0, 0])
        cell[1] += 1
        cell[0] += i.content_id in flagged_ids
    return dict(sorted(out.items()))


def _negatives_flagged(row: WRow) -> int:
    return row.flagged - row.positives


# ---- blur and compression: a share of the run's own scores ----------------------------------------------------------
def _share_population(data: SoftData, split: str, field: str, signals: Sequence[str]) -> list[SoftImage]:
    return [
        i
        for i in on(data.images, split)
        if i.labels.get(field) is not None and all(s in i.values for s in signals)
    ]


def _share_points(
    imgs: Sequence[SoftImage], signals: Sequence[str], field: str, positive: Sequence[str], prevalence: float
) -> tuple[list[Point], list[int], list[bool]]:
    """Points on `score = -entry` (flagged at share k means entry <= k), the entries and the class flags."""
    entries = entry_indices([[i.values[s] for i in imgs] for s in signals])
    is_pos = [i.labels[field] in positive for i in imgs]
    wp, wn = class_weights(is_pos, prevalence)
    return [(-float(e), p, wp if p else wn) for e, p in zip(entries, is_pos, strict=True)], entries, is_pos


def _share_row_at(rows: Sequence[WRow], n: int, share: float) -> WRow | None:
    """The loosest row of a share curve (cut = -k, 1 <= k <= n - 1) whose weighted share does not exceed `share`."""
    for r in rows:
        if 1 <= -r.cut <= n - 1 and r.w_flagged <= share + EPS:
            return r
    return None


def fit_share_source(
    defect: str,
    settings: SoftSettings,
    labels: LabelSources,
    source: str,
    data: SoftData,
    info: Mapping[str, Any],
) -> FitResult:
    """`filters.blur.threshold` or `filters.compression.threshold` from a synthetic or benchmark label set."""
    flag, field = SHARE_FITS[defect]
    name = f"soft.{defect}"
    signals: tuple[str, ...] = settings.blur_signals if defect == "blur" else ("bytes_per_pixel",)
    common: dict[str, Any] = {"target": _target_dict(settings, (flag,)), "data": info}
    if not settings.enabled[defect]:
        return not_run(name, f"filters.{defect}.enabled is false: nothing to fit", **common)
    pi = labels.prevalence[defect]
    if pi is None:
        return not_run(
            name,
            f"fit.label_sources.assumed_prevalence.{defect} is a sentinel: the share of a {source} label set depends on "
            "its construction, so no value is written until the crawl's prevalence is set from an experiment (F3)",
            **common,
        )
    positive = settings.positive_levels[defect]
    pops = {s: _share_population(data, s, field, signals) for s in (DEV, TEST)}
    sizes = {s: _sizes(pops[s], field, positive) for s in pops}
    counts: dict[str, Any] = {
        "label_source": source,
        "class_sizes": sizes,
        "positive_levels": list(positive),
        "assumed_prevalence": pi,
    }
    small = _small(sizes, settings, positive)
    if small:
        return not_run(name, f"{source} labels: {small}", counts=counts, **common)
    pts: dict[str, list[Point]] = {}
    for s in (DEV, TEST):
        pts[s] = _share_points(pops[s], signals, field, positive, pi)[0]
    n = {s: len(pops[s]) for s in pops}
    dev_rows = [r for r in weighted_curve(pts[DEV]) if 1 <= -r.cut <= n[DEV] - 1]
    chosen = next((r for r in dev_rows if reaches_weighted(r, settings.precision_min[flag])), None)
    if chosen is None:
        return not_run(
            name,
            f"no share reaches the re-weighted precision {settings.precision_min[flag]} "
            f"(fit.precision_min.{flag}) on dev at prevalence {pi}",
            counts=counts,
            **common,
        )
    share = chosen.w_flagged
    test_row = _share_row_at(weighted_curve(pts[TEST]), n[TEST], share)
    counts["dev"], counts["test"] = _row_json(chosen), _row_json(test_row)
    counts["share_basis"] = (
        "the weighted share of the labelled images flagged; the population is the images labelled for this field"
    )
    metrics: tuple[Metric, ...] = (
        metric(
            f"{flag}_precision",
            DEV,
            chosen.positives,
            chosen.flagged,
            settings.interval_method,
            settings.confidence,
        ),
        *(
            (
                metric(
                    f"{flag}_precision",
                    TEST,
                    test_row.positives,
                    test_row.flagged,
                    settings.interval_method,
                    settings.confidence,
                ),
            )
            if test_row is not None
            else ()
        ),
    )
    notes = _caveats(source, "share", pi)
    shared: dict[str, Any] = {**common, "counts": counts, "metrics": metrics, "notes": notes}
    refused: str | None = None
    for split, row in (
        (DEV, chosen),
        (TEST, test_row),
    ):  # R-001: a clean image is the one that must not be lost
        if row is not None:
            refused = refused or gold_guard(_negatives_flagged(row), sizes[split][1], flag, settings, split)
    if refused:
        return not_run(name, f"{source} labels: {refused}", **shared)
    detail = f"{source} labels, share {share:.6g} (re-weighted to prevalence {pi}); dev {_fmt(chosen)}"
    if test_row is None or not _confirm(test_row, settings.precision_min[flag], settings):
        why = "no test rank fits the share" if test_row is None else f"test {_fmt(test_row)}"
        return FitResult(
            name,
            UNCONFIRMED,
            f"the test split does not confirm {detail}; {why}; rule {settings.confirm}, "
            f"target {settings.precision_min[flag]}",
            **shared,
        )
    return FitResult(
        name,
        FITTED,
        f"{detail}; test {_fmt(test_row)}",
        values={f"filters.{defect}.threshold": share},
        **shared,
    )


def _fmt(row: WRow) -> str:
    p = row.precision
    return f"{row.positives}/{row.flagged} raw, re-weighted precision {'n/a' if p is None else f'{p:.4f}'}"


def _caveats(source: str, kind: str, pi: float | None) -> tuple[str, ...]:
    out = [
        f"labels come from provenance ({source}), not from a teacher model: no scorer is measured on its own family's labels",
        "the positive rate of a constructed label set is set by its construction (F3 of T-022): raw precision and the "
        f"raw flagged share do not transfer to a crawl; numbers marked re-weighted use assumed prevalence {pi}",
        "the interval of a re-weighted precision uses the raw flagged count as its sample size (approximation)",
    ]
    if source == "synthetic":
        out.append(
            "synthetic positives may not match the crawl distribution (one default font, straight text, Gaussian or "
            "linear blur, the negative is the same gold image untouched, positives are lossless PNG copies)"
        )
    if source == "benchmark":
        out.append(
            "benchmark labels are the benchmark's classes, not a graded severity; its images (camera, size, subject) differ "
            "from the crawl, so the head may separate by domain"
        )
    if kind == "share":
        out.append(
            "the value is a SHARE of the run's own scores, not a score cut (S5 `lowest_fraction`): it transfers to a "
            "crawl only if the crawl's defect prevalence is the assumed one"
        )
    return tuple(out)


# ---- watermark: three score cuts --------------------------------------------------------------------------------------
def fit_watermark_source(
    settings: SoftSettings,
    labels: LabelSources,
    source: str,
    data: SoftData,
    info: Mapping[str, Any],
) -> FitResult:
    """`filters.watermark.{slight_min, medium_min, obvious_min}`: cuts chosen top-down on the re-weighted dev precision
    of the band S5 emits (`cut <= score < next level's cut`), confirmed on test."""
    name, field = "soft.watermark", "watermark"
    flags = [f for f, _, _ in WATERMARK_LEVELS]
    common: dict[str, Any] = {"target": _target_dict(settings, flags), "data": info}
    if not settings.enabled["watermark"]:
        return not_run(name, "filters.watermark.enabled is false: nothing to fit", **common)
    pi = labels.prevalence["watermark"]
    if pi is None:
        return not_run(
            name,
            f"fit.label_sources.assumed_prevalence.watermark is a sentinel: precision of a {source} label set depends "
            "on its construction, so no cut is written until the crawl's prevalence is set from an experiment (F3)",
            **common,
        )
    rank = {level: r for r, level in enumerate(WATERMARK_ORDER)}
    pops = {
        s: [i for i in on(data.images, s) if i.labels.get(field) is not None and "watermark_p" in i.values]
        for s in (DEV, TEST)
    }
    present = tuple(v for v in WATERMARK_ORDER if v != WATERMARK_ORDER[0])
    sizes = {s: _sizes(pops[s], field, present) for s in pops}
    counts: dict[str, Any] = {
        "label_source": source,
        "class_sizes": sizes,
        "assumed_prevalence": pi,
        "levels": {},
    }
    small = _small(sizes, settings, present)
    if small:
        return not_run(name, f"{source} labels: {small}", counts=counts, **common)
    # weights follow the presence classes (a watermark of any level vs none), so a level's implied prevalence is pi times
    # that level's share among the positives
    weights = {s: class_weights([i.labels[field] in present for i in pops[s]], pi) for s in pops}
    upper = math.inf
    cuts: dict[str, float] = {}
    rows_dev: dict[str, WRow] = {}
    rows_test: dict[str, WRow] = {}
    notes = _caveats(source, "cut", pi)
    for flag, _key, level in reversed(WATERMARK_LEVELS):
        wanted = tuple(v for v in WATERMARK_ORDER if rank[v] >= level)
        pts: dict[str, list[Point]] = {}
        for s in (DEV, TEST):
            wp, wn = weights[s]
            pts[s] = [
                (i.values["watermark_p"], i.labels[field] in wanted, wp if i.labels[field] in present else wn)
                for i in pops[s]
                if i.values["watermark_p"] < upper
            ]
        counts["levels"][flag] = {
            s: [sum(1 for p in pts[s] if p[1]), sum(1 for p in pts[s] if not p[1])] for s in (DEV, TEST)
        }
        curve = weighted_curve(pts[DEV])
        chosen = next((r for r in curve if reaches_weighted(r, settings.precision_min[flag])), None)
        if chosen is None:
            return not_run(
                name,
                f"{flag}: no cut reaches the re-weighted precision {settings.precision_min[flag]} on dev at prevalence {pi}",
                counts=counts,
                notes=notes,
                **common,
            )
        rows_dev[flag] = chosen
        rows_test[flag] = at_weighted_cut(pts[TEST], chosen.cut)
        cuts[flag] = chosen.cut
        counts["levels"][flag]["dev_row"] = _row_json(chosen)
        counts["levels"][flag]["test_row"] = _row_json(rows_test[flag])
        upper = chosen.cut
    metrics = tuple(
        m
        for flag in flags
        for m in (
            metric(
                f"{flag}_precision",
                DEV,
                rows_dev[flag].positives,
                rows_dev[flag].flagged,
                settings.interval_method,
                settings.confidence,
            ),
            metric(
                f"{flag}_precision",
                TEST,
                rows_test[flag].positives,
                rows_test[flag].flagged,
                settings.interval_method,
                settings.confidence,
            ),
        )
    )
    shared: dict[str, Any] = {**common, "counts": counts, "metrics": metrics, "notes": notes}
    for flag in flags:
        for split, row in ((DEV, rows_dev[flag]), (TEST, rows_test[flag])):
            refused = gold_guard(_negatives_flagged(row), sizes[split][1], flag, settings, split)
            if refused:
                return not_run(name, f"{source} labels: {refused}", **shared)
    unconfirmed = [f for f in flags if not _confirm(rows_test[f], settings.precision_min[f], settings)]
    if unconfirmed:
        return FitResult(
            name,
            UNCONFIRMED,
            f"the test split does not confirm {unconfirmed} on {source} labels; rule {settings.confirm}",
            **shared,
        )
    values = {f"filters.watermark.{key}": cuts[flag] for flag, key, _ in WATERMARK_LEVELS}
    return FitResult(
        name,
        FITTED,
        f"{source} labels, cuts chosen top-down on the re-weighted dev precision at prevalence {pi}",
        values=values,
        **shared,
    )


# ---- the entry points `run_experiments` calls ---------------------------------------------------------------------------
def fit_with_sources(
    defect: str,
    settings: SoftSettings,
    labels: LabelSources,
    sources: Mapping[str, SoftData],
    info: Mapping[str, Any],
) -> FitResult:
    """The fit of one defect: the decisive source chooses the value; every other listed source reports the value's test
    counts. A silver decision is the unchanged silver fit."""
    decisive = labels.decisive[defect]
    if decisive not in sources:
        flags = [f for f, _, _ in WATERMARK_LEVELS] if defect == "watermark" else [defect]
        return not_run(
            f"soft.{defect}",
            f"the decisive source `{decisive}` (fit.label_sources.decisive.{defect}) has no labels in this run: "
            "give its scenario or source with --scenario, --benchmark-source or --silver-run",
            target=_target_dict(settings, flags),
            data=info,
            counts={"label_sources": {n: {"available": n in sources} for n in labels.sources}},
        )
    data = sources[decisive]
    if decisive == "silver":
        fit = {"blur": fit_blur, "compression": fit_compression, "watermark": fit_watermark}[defect]
        result = fit(settings, data, info)
    elif defect == "watermark":
        result = fit_watermark_source(settings, labels, decisive, data, info)
    else:
        result = fit_share_source(defect, settings, labels, decisive, data, info)
    report: dict[str, Any] = {
        decisive: {"role": "decisive", "status": result.status, "labelled": _labelled(data, defect)}
    }
    for name in labels.sources:
        if name == decisive:
            continue
        if name not in sources:
            report[name] = {
                "role": "cross_check",
                "evaluated": False,
                "reason": "no labels of this class in this run",
            }
            continue
        report[name] = _cross_check(defect, settings, labels, name, sources[name], result)
    return replace(result, counts={**result.counts, "label_sources": report})


def _labelled(data: SoftData, defect: str) -> dict[str, list[int]]:
    return {s: [sum(1 for i in on(data.images, s) if i.labels.get(defect) is not None)] for s in (DEV, TEST)}


def _cross_check(
    defect: str,
    settings: SoftSettings,
    labels: LabelSources,
    source: str,
    data: SoftData,
    decisive: FitResult,
) -> dict[str, Any]:
    """The decisive value applied to another source's test split (counts and precision; no value is chosen here)."""
    out: dict[str, Any] = {"role": "cross_check", "labelled": _labelled(data, defect)}
    if not decisive.values:
        out["evaluated"] = False
        out["reason"] = f"the decisive fit wrote no value ({decisive.status})"
        return out
    pi = labels.prevalence[defect] if source != "silver" else None
    if defect == "watermark":
        out["levels"] = _cross_cuts(settings, source, data, decisive.values, pi)
    else:
        out["test"] = _cross_share(defect, settings, data, decisive.values[f"filters.{defect}.threshold"], pi)
    out["evaluated"] = True
    out["assumed_prevalence"] = pi
    return out


def _cross_share(
    defect: str, settings: SoftSettings, data: SoftData, share: float, pi: float | None
) -> dict[str, Any] | None:
    flag, field = SHARE_FITS[defect]
    signals: tuple[str, ...] = settings.blur_signals if defect == "blur" else ("bytes_per_pixel",)
    imgs = _share_population(data, TEST, field, signals)
    positive = settings.positive_levels[defect]
    if (
        not imgs
        or not any(i.labels[field] in positive for i in imgs)
        or all(i.labels[field] in positive for i in imgs)
    ):
        return None
    entries = entry_indices([[i.values[s] for i in imgs] for s in signals])
    is_pos = [i.labels[field] in positive for i in imgs]
    if pi is None:  # the source's own prevalence: flag the first floor(share * n) ranks, as S5 does
        k = math.floor(share * len(imgs))
        flagged = [e <= k for e in entries]
        row = WRow(
            -float(k), sum(flagged), sum(f and p for f, p in zip(flagged, is_pos, strict=True)), 0.0, 0.0
        )
        out = _row_json(row) or {}
        out["weighted_flagged_share"] = None
        out["weighted_precision"] = None
        flagged_ids = {i.content_id for i, f in zip(imgs, flagged, strict=True) if f}
    else:
        pts, _, _ = _share_points(imgs, signals, field, positive, pi)
        row_w = _share_row_at(weighted_curve(pts), len(imgs), share)
        out = _row_json(row_w) or {}
        k = 0 if row_w is None else int(-row_w.cut)
        flagged_ids = {i.content_id for i, e in zip(imgs, entries, strict=True) if e <= k}
    out["recall_by_strength"] = _recall_by_strength(imgs, field, positive, flagged_ids)
    return out


def _cross_cuts(
    settings: SoftSettings, source: str, data: SoftData, values: Mapping[str, Any], pi: float | None
) -> dict[str, Any]:
    field = "watermark"
    rank = {level: r for r, level in enumerate(WATERMARK_ORDER)}
    present = tuple(v for v in WATERMARK_ORDER if v != WATERMARK_ORDER[0])
    imgs = [i for i in on(data.images, TEST) if i.labels.get(field) is not None and "watermark_p" in i.values]
    out: dict[str, Any] = {}
    if (
        not imgs
        or all(i.labels[field] in present for i in imgs)
        or not any(i.labels[field] in present for i in imgs)
    ):
        return out
    wp, wn = class_weights([i.labels[field] in present for i in imgs], pi) if pi is not None else (1.0, 1.0)
    upper = math.inf
    for flag, key, level in reversed(WATERMARK_LEVELS):
        cut = values[f"filters.watermark.{key}"]
        wanted = tuple(v for v in WATERMARK_ORDER if rank[v] >= level)
        band = [i for i in imgs if cut <= i.values["watermark_p"] < upper]
        pts = [
            (i.values["watermark_p"], i.labels[field] in wanted, (wp if i.labels[field] in present else wn))
            for i in imgs
            if i.values["watermark_p"] < upper
        ]
        row = _row_json(at_weighted_cut(pts, cut)) or {}
        if pi is None:
            row["weighted_flagged_share"] = row["weighted_precision"] = None
        row["recall_by_strength"] = _recall_by_strength(imgs, field, wanted, {i.content_id for i in band})
        out[flag] = row
        upper = cut
    return out
