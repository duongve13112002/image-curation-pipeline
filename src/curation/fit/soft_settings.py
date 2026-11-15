"""Validated settings of the silver-label fits (T-022a piece 2): `filters.blur`, `filters.compression`,
`filters.watermark`, `filters.nsfw` and the `fit.*` keys that say what each fit must reach.

Same contract as `settings.py`: validated again from a plain mapping so an explicit value can be passed, a missing or
sentinel value is refused with its dotted key, nothing has a default (AGENTS.md section 5). The targets come from the
profile; no number here decides a fit.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .cv_settings import refuse_folds
from .errors import FitConfigError
from .intervals import METHODS
from .settings import (
    CONFIRM_RULES,
    _bad,
    _block,
    _bool,
    _get,
    _int,
    _number,
    _text_in,
)

# protocol-bound: the flags whose precision target `fit.precision_min` holds, in the order the report lists them
PRECISION_FLAGS = (
    "blur",
    "compression",
    "watermark_slight",
    "watermark_medium",
    "watermark_obvious",
    "nsfw_suggestive",
    "nsfw_explicit",
)
# protocol-bound: the flag each filter's action table names (`filters.<name>.actions.<flag>`)
ACTION_OF = {
    "blur": ("blur", "blur"),
    "compression": ("compression", "over_compressed"),
    "watermark_slight": ("watermark", "watermark_slight"),
    "watermark_medium": ("watermark", "watermark_medium"),
    "watermark_obvious": ("watermark", "watermark_obvious"),
    "nsfw_suggestive": ("nsfw", "nsfw_suggestive"),
    "nsfw_explicit": ("nsfw", "nsfw_explicit"),
}
TEACHER_LEVELS = ("neutral", "low", "medium", "high")  # protocol-bound: `teacher_label.v0` nsfw_level
TEACHER_TARGETS = ("none", "nsfw_suggestive", "nsfw_explicit")
DEFECT_LEVELS = (
    "mild",
    "severe",
)  # protocol-bound: the non-`none` values of `teacher_label.v0` blur and compression
BLUR_SIGNALS = ("lap_fixed", "iqa")  # protocol-bound: `filters.blur.signals`
REJECT = "reject"  # protocol-bound: the action value of contracts/README.md#enums


@dataclass(frozen=True)
class SoftSettings:
    recall_target: float
    interval_method: str
    confidence: float
    min_items_per_class: int
    confirm: str
    precision_min: Mapping[str, float]
    positive_levels: Mapping[
        str, tuple[str, ...]
    ]  # blur / compression -> teacher levels that count as the defect
    teacher_levels: Mapping[str, str]  # teacher nsfw level -> none | nsfw_suggestive | nsfw_explicit
    enabled: Mapping[str, bool]  # blur / compression / watermark / nsfw
    actions: Mapping[str, str]  # precision flag -> action of its filter
    blur_signals: tuple[str, ...]
    families: Mapping[str, str]
    # T-NSFWFIT2: the labels of the NSFW model that mean "safe" (`filters.nsfw.safe_labels`); None when the profile has
    # no pair, then the safe-probability cut is not fitted and the view (so every stage hash) is unchanged
    nsfw_safe_labels: tuple[str, ...] | None = None

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> SoftSettings:
        decision = _block(values, "", "decision")
        truth = _block(values, "", "ground_truth")
        intervals = _block(truth, "ground_truth", "intervals")
        silver = _block(truth, "ground_truth", "silver")
        fit = _block(values, "", "fit")
        refuse_folds(fit, "blur, compression, watermark and NSFW")
        filters = _block(values, "", "filters")
        precision = _block(fit, "fit", "precision_min")
        positive = _block(fit, "fit", "positive_levels")
        teacher = _block(_block(fit, "fit", "nsfw"), "fit.nsfw", "teacher_levels")
        method = _text_in(intervals, "ground_truth.intervals", "method", METHODS)
        levels: dict[str, tuple[str, ...]] = {}
        for name in ("blur", "compression"):
            raw = _get(positive, "fit.positive_levels", name)
            if (
                not isinstance(raw, list | tuple)
                or not raw
                or len(set(raw)) != len(raw)
                or any(item not in DEFECT_LEVELS for item in raw)
            ):
                raise _bad(
                    f"fit.positive_levels.{name}",
                    f"must be a non-empty list of distinct values of {list(DEFECT_LEVELS)}, got {raw!r}",
                )
            levels[name] = tuple(raw)
        enabled = {}
        actions: dict[str, str] = {}
        signals_raw: Any = None
        for name in ("blur", "compression", "watermark", "nsfw"):
            block = _block(filters, "filters", name)
            enabled[name] = _bool(block, f"filters.{name}", "enabled")
            if name == "blur":
                signals_raw = _get(block, "filters.blur", "signals")
        if (
            not isinstance(signals_raw, list | tuple)
            or not signals_raw
            or len(set(signals_raw)) != len(signals_raw)
            or any(s not in BLUR_SIGNALS for s in signals_raw)
        ):
            raise _bad(
                "filters.blur.signals",
                f"must be a non-empty list of distinct values of {list(BLUR_SIGNALS)}, got {signals_raw!r}",
            )
        for flag, (filter_name, action_name) in ACTION_OF.items():
            table = _block(_block(filters, "filters", filter_name), f"filters.{filter_name}", "actions")
            actions[flag] = str(_get(table, f"filters.{filter_name}.actions", action_name))
        families = _get(silver, "ground_truth.silver", "families")
        if not isinstance(families, Mapping) or not all(
            isinstance(k, str) and isinstance(v, str) and v for k, v in families.items()
        ):
            raise _bad("ground_truth.silver.families", "must map model ids to non-empty family names")
        safe_labels = _safe_labels(_block(filters, "filters", "nsfw"))
        return cls(
            recall_target=_number(
                decision, "decision", "recall_target", lambda v: 0 < v <= 1, "a number in (0, 1]"
            ),
            interval_method=method,
            confidence=_number(
                intervals, "ground_truth.intervals", "confidence", lambda v: 0 < v < 1, "a number in (0, 1)"
            ),
            min_items_per_class=_int(truth, "ground_truth", "min_items_per_class", 1),
            confirm=_text_in(fit, "fit", "confirm", CONFIRM_RULES),
            precision_min={
                flag: _number(
                    precision, "fit.precision_min", flag, lambda v: 0 < v <= 1, "a number in (0, 1]"
                )
                for flag in PRECISION_FLAGS
            },
            positive_levels=levels,
            teacher_levels={
                level: _text_in(teacher, "fit.nsfw.teacher_levels", level, TEACHER_TARGETS)
                for level in TEACHER_LEVELS
            },
            enabled=enabled,
            actions=actions,
            blur_signals=tuple(signals_raw),
            families=dict(families),
            nsfw_safe_labels=safe_labels,
        )

    @classmethod
    def from_config(cls, config: Any) -> SoftSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))

    def view(self) -> dict[str, Any]:
        """Every value that changes a soft fit result (hashed into the stage hash of each fit shard)."""
        view: dict[str, Any] = {
            "recall_target": self.recall_target,
            "interval": [self.interval_method, self.confidence],
            "min_items_per_class": self.min_items_per_class,
            "confirm": self.confirm,
            "precision_min": dict(self.precision_min),
            "positive_levels": {k: list(v) for k, v in self.positive_levels.items()},
            "teacher_levels": dict(self.teacher_levels),
            "enabled": dict(self.enabled),
            "actions": dict(self.actions),
            "blur_signals": list(self.blur_signals),
        }
        if self.nsfw_safe_labels is not None:  # only when set: a profile without the pair keeps its hash
            view["nsfw_safe_labels"] = list(self.nsfw_safe_labels)
        return view

    def rejects(self, flag: str) -> bool:
        """Whether the profile's action for this flag is `reject` (then the R-001 gold guard applies)."""
        return self.actions[flag] == REJECT


def _safe_labels(nsfw: Mapping[str, Any]) -> tuple[str, ...] | None:
    """`filters.nsfw.safe_labels` when the profile has the pair (T-NSFWFIT2), else None. The pair is validated again here
    because the fit reads a plain mapping: a list of distinct non-empty names, and its cut beside it."""
    if "safe_labels" not in nsfw and "safe_probability_max" not in nsfw:
        return None
    if "safe_labels" not in nsfw or "safe_probability_max" not in nsfw:
        missing = "safe_probability_max" if "safe_labels" in nsfw else "safe_labels"
        raise _bad(f"filters.nsfw.{missing}", "is missing: safe_labels and safe_probability_max go together")
    raw = nsfw["safe_labels"]
    if (
        not isinstance(raw, list | tuple)
        or not raw
        or len(set(raw)) != len(raw)
        or any(not isinstance(x, str) or not x for x in raw)
    ):
        raise _bad("filters.nsfw.safe_labels", f"must be a non-empty list of distinct names, got {raw!r}")
    return tuple(raw)


def require_known(flag: str) -> str:
    if flag not in PRECISION_FLAGS:
        raise FitConfigError(f"unknown precision flag {flag!r}; known: {list(PRECISION_FLAGS)}")
    return flag
