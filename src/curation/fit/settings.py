"""Validated settings of the `fit` mode: the `fit` block, the operating points of `decision`, the interval method of
`ground_truth.intervals`, the class-size minimum, and the `start` values that bound each fit (R-035, R-036).

The profile loader validates the same keys (src/curation/profile/model.py); this module validates again from a plain
mapping so a caller can pass explicit values and a missing, sentinel or out-of-range value is refused before any table
is read. Nothing here has a default (AGENTS.md section 5). A target is read from the profile, never from source.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from curation.decode.settings import detect_cpu_workers
from curation.profile.waits import local_interval

from .errors import FitConfigError
from .intervals import METHODS
from .label_sources import LabelSources
from .operating import OperatingPoint, read_operating_points

CONFIRM_RULES = ("point_estimate", "ci_lower")  # protocol-bound: the two rules the `fit.confirm` key names
SCOPE_TEST, SCOPE_FOLDS = "test_split", "folds"
CONFIRM_SCOPES = (SCOPE_TEST, SCOPE_FOLDS)  # protocol-bound: the values of `fit.confirm_scope` (T-FITCV)


def _bad(path: str, message: str) -> FitConfigError:
    return FitConfigError(f"{path}: {message}")


def _block(parent: Mapping[str, Any], path: str, key: str) -> Mapping[str, Any]:
    if not isinstance(parent, Mapping) or key not in parent:
        raise _bad(f"{path}.{key}" if path else key, "missing")
    value = parent[key]
    if not isinstance(value, Mapping):
        raise _bad(f"{path}.{key}" if path else key, f"must be a mapping, got {type(value).__name__}")
    return value


def _get(block: Mapping[str, Any], path: str, key: str) -> Any:
    if key not in block:
        raise _bad(f"{path}.{key}", "missing")
    value = block[key]
    if type(value).__name__ == "Sentinel":
        raise _bad(
            f"{path}.{key}",
            f"is still the sentinel {getattr(value, 'name', '?')!r}; the fit mode needs a value here (set it in the profile)",
        )
    return value


def pool_limits(values: Mapping[str, Any]) -> tuple[float, float]:
    fit = _block(values, "", "fit")
    runtime = _block(values, "", "runtime")
    return (
        local_interval(_get(fit, "fit", "timeout_s"), "fit.timeout_s", FitConfigError),
        local_interval(
            _get(runtime, "runtime", "teardown_timeout_s"), "runtime.teardown_timeout_s", FitConfigError
        ),
    )


def _is_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _int(block: Mapping[str, Any], path: str, key: str, lo: int) -> int:
    value = _get(block, path, key)
    if isinstance(value, bool) or not isinstance(value, int) or value < lo:
        raise _bad(f"{path}.{key}", f"must be an integer >= {lo}, got {value!r}")
    return value


def _number(
    block: Mapping[str, Any], path: str, key: str, check: Callable[[float], bool], text: str
) -> float:
    value = _get(block, path, key)
    if not _is_number(value) or not check(float(value)):
        raise _bad(f"{path}.{key}", f"must be {text}, got {value!r}")
    return float(value)


def _bool(block: Mapping[str, Any], path: str, key: str) -> bool:
    value = _get(block, path, key)
    if not isinstance(value, bool):
        raise _bad(f"{path}.{key}", f"must be true or false, got {value!r}")
    return value


def _text_in(block: Mapping[str, Any], path: str, key: str, options: tuple[str, ...]) -> str:
    value = _get(block, path, key)
    if not isinstance(value, str) or value not in options:
        raise _bad(f"{path}.{key}", f"must be one of {list(options)}, got {value!r}")
    return value


def _relative_dir(block: Mapping[str, Any], path: str, key: str) -> str:
    value = _get(block, path, key)
    if (
        not isinstance(value, str)
        or not value
        or value.startswith(("/", "\\"))
        or ":" in value
        or "\\" in value
    ):
        raise _bad(f"{path}.{key}", f"must be a relative path written with '/', got {value!r}")
    if ".." in value.split("/"):
        raise _bad(f"{path}.{key}", f"must stay below the project root, got {value!r}")
    return value


@dataclass(frozen=True)
class CutSettings:
    """One technical filter: whether it is enabled and its `start` (the bound the fitted cut may not exceed)."""

    enabled: bool
    start: float


@dataclass(frozen=True)
class FitSettings:
    workers: int
    timeout_s: float
    teardown_timeout_s: float
    recall_target: float
    # decision 291's doubt rate (S8, S9): read only for the evidence header text, never by a fit and not in `view()`
    review_budget_fraction: float
    # decision 298: each fit's own budget (`fit.false_flag_budget.*`), never the doubt rate above
    band_false_flag_budget: float
    health_false_flag_budget: float
    interval_method: str
    confidence: float
    min_items_per_class: int
    min_folders_per_class: int
    dup_merge_precision_min: float
    confirm: str
    confirm_scope: str  # read so a run without the router fit can refuse `folds`; not part of `view()` (no result changes)
    report_root: str
    evidence_root: str
    min_side: CutSettings
    aspect: CutSettings
    file_bytes: CutSettings
    start_phash_hamming_max: int
    start_sscd_cosine_min: float
    # T-SYNTH: the label classes of the blur, compression and watermark fits; None = silver only (absent block). Not part
    # of `view()`: the per-source fits hash `LabelSources.view()` themselves
    label_sources: LabelSources | None = None
    # T-CANDKEYS (decision 245): keys the user chose; the fit never adopts them and releases a fitted value the overlay
    # holds. Not part of `view()`: it acts after the experiments, on their results, so no cached shard changes
    operating_points: Mapping[str, OperatingPoint] = field(default_factory=dict)

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> FitSettings:
        decision = _block(values, "", "decision")
        truth = _block(values, "", "ground_truth")
        intervals = _block(truth, "ground_truth", "intervals")
        fit = _block(values, "", "fit")
        filters = _block(values, "", "filters")
        dedup = _block(values, "", "dedup")
        near_start = _block(_block(dedup, "dedup", "near_dup"), "dedup.near_dup", "start")
        false_flag = _block(fit, "fit", "false_flag_budget")

        def budget(key: str) -> float:
            return _number(
                false_flag, "fit.false_flag_budget", key, lambda v: 0 <= v <= 1, "a number in [0, 1]"
            )

        def cut(name: str, lo: float) -> CutSettings:
            block = _block(filters, "filters", name)
            where = f"filters.{name}"
            return CutSettings(
                _bool(block, where, "enabled"),
                _number(block, where, "start", lambda v: v >= lo and (lo > 0 or v > 0), f"a number >= {lo}"),
            )

        timeout_s, teardown_timeout_s = pool_limits(values)
        runtime = _block(values, "", "runtime")
        workers = (
            detect_cpu_workers()
            if runtime.get("cpu_workers") == "auto"
            else _int(runtime, "runtime", "cpu_workers", 1)
        )
        return cls(
            workers=workers,
            timeout_s=timeout_s,
            teardown_timeout_s=teardown_timeout_s,
            label_sources=LabelSources.from_values(values),
            operating_points=read_operating_points(values),
            recall_target=_number(
                decision, "decision", "recall_target", lambda v: 0 < v <= 1, "a number in (0, 1]"
            ),
            review_budget_fraction=_number(
                decision, "decision", "review_budget_fraction", lambda v: 0 <= v <= 1, "a number in [0, 1]"
            ),
            band_false_flag_budget=budget("possible_dup_band"),
            health_false_flag_budget=budget("folder_health"),
            interval_method=_text_in(intervals, "ground_truth.intervals", "method", METHODS),
            confidence=_number(
                intervals, "ground_truth.intervals", "confidence", lambda v: 0 < v < 1, "a number in (0, 1)"
            ),
            min_items_per_class=_int(truth, "ground_truth", "min_items_per_class", 1),
            min_folders_per_class=_int(fit, "fit", "min_folders_per_class", 1),
            dup_merge_precision_min=_number(
                fit, "fit", "dup_merge_precision_min", lambda v: 0 < v <= 1, "a number in (0, 1]"
            ),
            confirm=_text_in(fit, "fit", "confirm", CONFIRM_RULES),
            confirm_scope=_text_in(fit, "fit", "confirm_scope", CONFIRM_SCOPES)
            if "confirm_scope" in fit
            else SCOPE_TEST,
            report_root=_relative_dir(fit, "fit", "report_root"),
            evidence_root=_relative_dir(fit, "fit", "evidence_root"),
            min_side=cut("min_side", 1),
            aspect=cut("aspect", 0),
            file_bytes=cut("file_bytes", 1),
            start_phash_hamming_max=_int(near_start, "dedup.near_dup.start", "phash_hamming_max", 0),
            start_sscd_cosine_min=_number(
                near_start,
                "dedup.near_dup.start",
                "sscd_cosine_min",
                lambda v: -1 <= v <= 1,
                "a number in [-1, 1]",
            ),
        )

    @classmethod
    def from_config(cls, config: Any) -> FitSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))

    def view(self) -> dict[str, Any]:
        """Every value that changes a fit result (hashed into the stage hash of each fit shard)."""
        return {
            "recall_target": self.recall_target,
            "false_flag_budget": {
                "possible_dup_band": self.band_false_flag_budget,
                "folder_health": self.health_false_flag_budget,
            },
            "interval": [self.interval_method, self.confidence],
            "min_items_per_class": self.min_items_per_class,
            "min_folders_per_class": self.min_folders_per_class,
            "dup_merge_precision_min": self.dup_merge_precision_min,
            "confirm": self.confirm,
            "starts": {
                "min_side": [self.min_side.enabled, self.min_side.start],
                "aspect": [self.aspect.enabled, self.aspect.start],
                "file_bytes": [self.file_bytes.enabled, self.file_bytes.start],
                "near_dup": [self.start_phash_hamming_max, self.start_sscd_cosine_min],
            },
        }
