"""Fits of the technical flags `filters.min_side`, `filters.aspect` and `filters.file_bytes` on kept gold images.

Gold images are hand-sorted training images, so none of them is "too small" or "too extreme": a flag cut can only cost
recall here, never show a flagged image is bad. The experiment therefore bounds how aggressive a cut may be (R-001):

    cap   = the most aggressive cut on `dev` that flags at most (1 - decision.recall_target) of the kept gold images
    value = the less aggressive of `cap` and the `start` of the filter (N005, N028 to N030)

When `cap` lies beyond `start` the value is the `start` and the status is `start_retained` ("not contradicted by gold",
weaker than "fitted"). The `test` split confirms the value by `fit.confirm`. The aspect is folded to max(w/h, h/w):
S0 stores width / height, so a tall image would otherwise never exceed `flag_above`.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .result import DEV, EPS, FITTED, START_RETAINED, TEST, UNCONFIRMED, FitResult, meets, metric, not_run
from .settings import CutSettings, FitSettings


@dataclass(frozen=True)
class GoldImage:
    """A kept gold image that decoded (`files.status` ok): the three facts the technical filters read."""

    split: str
    min_side: int
    aspect: float  # folded: max(width / height, height / width)
    size_bytes: int


def fold_aspect(width: int, height: int) -> float:
    if width < 1 or height < 1:
        raise ValueError(f"image sides must be positive, got {width}x{height}")
    return max(width / height, height / width)


@dataclass(frozen=True)
class _Spec:
    name: str
    key: str
    below: bool  # True: the flag is `x < cut`; False: `x > cut`
    integer: bool
    cfg: CutSettings
    unit: str


def _flagged(sorted_x: Sequence[float], cut: float, below: bool) -> int:
    return bisect_left(sorted_x, cut) if below else len(sorted_x) - bisect_right(sorted_x, cut)


def _fit_cut(
    spec: _Spec, dev: list[float], test: list[float], settings: FitSettings, data: Mapping[str, Any]
) -> FitResult:
    name = f"technical.{spec.name}"
    counts = {"dev": len(dev), "test": len(test), "minimum_items_per_class": settings.min_items_per_class}
    allowed_share = 1 - settings.recall_target
    target = {
        "recall_target": settings.recall_target,
        "allowed_flagged_share": allowed_share,
        "confirm": settings.confirm,
        "start": spec.cfg.start,
    }
    common: dict[str, Any] = {"target": target, "counts": counts, "data": data}
    if not spec.cfg.enabled:
        return not_run(name, f"filters.{spec.name}.enabled is false: nothing to fit", **common)
    low = min(len(dev), len(test))
    if low < settings.min_items_per_class:
        return not_run(
            name,
            f"too few kept gold images: dev {len(dev)}, test {len(test)}, "
            f"minimum ground_truth.min_items_per_class {settings.min_items_per_class}",
            **common,
        )
    dev_s, test_s = sorted(dev), sorted(test)
    allowed = min(math.floor(allowed_share * len(dev) + EPS), len(dev) - 1)
    # `cap`: with x sorted so that the images the filter reaches first come first, the (allowed + 1)-th one is the first
    # that may not be flagged; every cut at or beyond it flags at most `allowed` images
    cap = dev_s[allowed] if spec.below else dev_s[len(dev_s) - 1 - allowed]
    start = spec.cfg.start
    if spec.below:
        value = min(start, cap)
        retained = cap >= start
    else:
        value = max(start, cap)
        retained = cap <= start
    if spec.integer:
        value = int(value)
    dev_flag = _flagged(dev_s, value, spec.below)
    test_flag = _flagged(test_s, value, spec.below)
    method, conf = settings.interval_method, settings.confidence
    metrics = (
        metric(f"{spec.name}_retained", DEV, len(dev) - dev_flag, len(dev), method, conf),
        metric(f"{spec.name}_retained", TEST, len(test) - test_flag, len(test), method, conf),
    )
    curve = tuple(
        {
            "cut": float(c),
            "dev_flagged": _flagged(dev_s, c, spec.below),
            "dev_flagged_share": _flagged(dev_s, c, spec.below) / len(dev),
            "test_flagged": _flagged(test_s, c, spec.below),
            "test_flagged_share": _flagged(test_s, c, spec.below) / len(test),
        }
        for c in sorted(set(dev_s))
    )
    confirmed = meets(
        len(test) - test_flag, len(test), settings.recall_target, settings.confirm, method, conf
    )
    shared: dict[str, Any] = {
        "target": target,
        "counts": counts,
        "data": data,
        "metrics": metrics,
        "curve": curve,
    }
    detail = (
        f"cap {cap} {spec.unit} on dev ({allowed} of {len(dev)} images may be flagged), start {start}; "
        f"flagged at {value}: dev {dev_flag}/{len(dev)}, test {test_flag}/{len(test)}"
    )
    if not confirmed:
        return FitResult(
            name,
            UNCONFIRMED,
            f"the test split does not confirm {value}: {len(test) - test_flag} of {len(test)} kept gold images "
            f"retained, rule {settings.confirm}, target {settings.recall_target}; {detail}",
            **shared,
        )
    if retained:
        return FitResult(
            name,
            START_RETAINED,
            f"not contradicted by gold: at the start value {value} gold flags no more than the allowed share; {detail}",
            values={spec.key: value},
            **shared,
        )
    return FitResult(
        name,
        FITTED,
        f"gold bounds the cut below the start value; {detail}",
        values={spec.key: value},
        **shared,
    )


def fit_technical(
    images: Sequence[GoldImage], settings: FitSettings, data: Mapping[str, Any]
) -> list[FitResult]:
    """The three technical fits, in the order min_side, aspect, file_bytes."""
    by_split: dict[str, list[GoldImage]] = {DEV: [], TEST: []}
    for image in images:
        by_split[image.split].append(image)
    specs = (
        (
            _Spec("min_side", "filters.min_side.flag_below", True, True, settings.min_side, "px"),
            lambda i: float(i.min_side),
        ),
        (
            _Spec("aspect", "filters.aspect.flag_above", False, False, settings.aspect, "ratio"),
            lambda i: i.aspect,
        ),
        (
            _Spec("file_bytes", "filters.file_bytes.flag_below", True, True, settings.file_bytes, "bytes"),
            lambda i: float(i.size_bytes),
        ),
    )
    return [
        _fit_cut(
            spec,
            [pick(i) for i in by_split[DEV]],
            [pick(i) for i in by_split[TEST]],
            settings,
            data,
        )
        for spec, pick in specs
    ]
