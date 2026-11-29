"""Validated settings of S5 (soft flags) and of the representative stage (docs/stages/S5-soft-flags.md).

Every operational value comes from the profile; a missing, mistyped or out-of-range value is refused with its dotted
key (AGENTS.md section 5). A `fit_from_*` sentinel is not refused: the value is `None`, the filter that needs it is
reported `not_run` with the key, and nothing is invented (R-004). Any other sentinel, and a sentinel on a key that
carries none, is refused. Nothing here imports torch."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from curation.gpu_pass.settings import GpuPassConfigError, GpuPassSettings
from curation.profile.enums import ACTIONS, AI_MARKS, NSFW_LEVEL_TARGETS, TEXT_HEAVY_SIGNALS
from curation.profile.sentinels import Sentinel

from .errors import FlagsConfigError

# protocol-bound: the vocabularies of the profile schema (`profile/model.py`); the profile loader refuses anything else,
# the checks below repeat that because a caller can build the values directly.
REPRESENTATIVE_KEYS = ("folder_mode_first", "not_rejected", "resolution", "iqa", "file_bytes")
# protocol-bound (T-030 Part 3): the S2 score signals each election criterion reads (`flags/rep.py` `elect`). A lazy run
# keeps the slot of such a signal in the early pass (`curation.schedule`, rule R2); `not_rejected` reads flags, which
# rule R3 covers. A test runs `elect` on a recording mapping and fails when this table and the code disagree.
CRITERION_SIGNALS: dict[str, tuple[str, ...]] = {
    "folder_mode_first": (),
    "not_rejected": (),
    "resolution": (),
    "iqa": ("iqa",),
    "file_bytes": (),
}
LEVEL_TARGETS = NSFW_LEVEL_TARGETS  # values of `filters.nsfw.level_map`
BLUR_SIGNALS = ("lap_fixed", "iqa")
SOURCE_MODES = ("folder", "free_style")
POSSIBLE_ACTIONS = (
    "flag",
    "review",
)  # a `possible` pair rests on one signal: never an automatic reject (R-001)
UNCERTAIN_ACTIONS = ("flag", "review")

# kind of every fitted key of a filter; `actions` are the flag names the filter may write
_KINDS: dict[str, tuple[dict[str, str], tuple[str, ...]]] = {
    "min_side": ({"flag_below": "int2"}, ("low_quality",)),  # a side is >= 1 px: a cut of 1 flags nothing
    "aspect": (
        {"flag_above": "ratio"},
        ("low_quality",),
    ),  # long over short side is >= 1: a lower cut flags all
    "file_bytes": ({"flag_below": "int1"}, ("low_quality",)),
    "blur": ({"threshold": "share"}, ("blur",)),  # 0 flags nothing and 1 every image: use `enabled`
    "compression": ({"threshold": "share"}, ("over_compressed",)),
    "aesthetic": ({}, ()),
    "watermark": (
        # a cut of 0 on the lowest level would flag every scored image
        {"slight_min": "unit_above_0", "medium_min": "unit", "obvious_min": "unit"},
        ("watermark_slight", "watermark_medium", "watermark_obvious"),
    ),
    # T-008b: a fraction of the image area; 0 would flag every scored image
    "text_heavy": ({"threshold": "unit_above_0"}, ("text_heavy", "screenshot_document")),
    "nsfw": ({"level_map": "level_map"}, ("nsfw_suggestive", "nsfw_explicit")),
    "ai_metadata": ({}, AI_MARKS),
    "ai_detected": ({"threshold": "number"}, ("ai_detected",)),
}
FILTER_NAMES = tuple(_KINDS)


@dataclass(frozen=True, slots=True)
class FilterSettings:
    name: str
    enabled: bool
    thresholds: dict[str, Any]  # fitted keys of the filter; `None` while a `fit_from_*` sentinel
    actions: dict[str, str]  # flag name -> flag | review | reject
    signals: tuple[str, ...] = ()  # blur only
    uncertain: str | None = None  # nsfw only
    reject_requires_two_models: bool | None = None  # nsfw only
    signal: str | None = None  # text_heavy only: the stored score the cut point applies to

    def unfitted(self) -> list[str]:
        return [f"filters.{self.name}.{key}" for key, value in self.thresholds.items() if value is None]


@dataclass(frozen=True, slots=True)
class PossibleBand:
    phash_hamming_max: int
    sscd_cosine_min: float


@dataclass(frozen=True, slots=True)
class FlagsSettings:
    gpu_pass: GpuPassSettings  # the sources and the stage hash of the S2 tables S5 reads
    source_ids: tuple[str, ...]
    source_modes: dict[str, str]  # source id -> folder | free_style
    workers: int  # threads that read the shard tables of one source
    filters: dict[str, FilterSettings]
    possible_band: PossibleBand | None  # None while `dedup.possible_dup_band` is a sentinel
    possible_action: str
    representative_order: tuple[str, ...]
    phash_bits: int  # bounds `possible_dup_band.phash_hamming_max`; a different width is a different run

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> FlagsSettings:
        try:
            gpu = GpuPassSettings.from_values(values)
        except GpuPassConfigError as exc:
            raise FlagsConfigError(str(exc)) from exc
        runtime = _block(values, "runtime")
        raw_workers = _get(runtime, "runtime", "cpu_workers")
        if raw_workers == "auto":
            workers = os.cpu_count() or 1
        elif _is_int(raw_workers) and raw_workers >= 1:
            workers = int(raw_workers)
        else:
            raise FlagsConfigError(
                f"runtime.cpu_workers must be 'auto' or an integer >= 1, got {raw_workers!r}"
            )
        dedup = _block(values, "dedup")
        action = _get(dedup, "dedup", "possible_dup_action")
        if action not in POSSIBLE_ACTIONS:
            raise FlagsConfigError(
                f"dedup.possible_dup_action must be one of {', '.join(POSSIBLE_ACTIONS)}, got {action!r}"
            )
        order = _get(dedup, "dedup", "representative_order")
        if (
            not isinstance(order, list | tuple)
            or not order
            or len(set(order)) != len(order)
            or any(o not in REPRESENTATIVE_KEYS for o in order)
        ):
            raise FlagsConfigError(
                "dedup.representative_order must be a non-empty list of distinct names from "
                f"{', '.join(REPRESENTATIVE_KEYS)}, got {order!r}"
            )
        phash_bits = _get(_block(values, "features"), "features", "phash_bits")
        if not _is_int(phash_bits) or phash_bits < 1:
            raise FlagsConfigError(f"features.phash_bits must be an integer >= 1, got {phash_bits!r}")
        filters_block = _block(values, "filters")
        unknown = sorted(set(filters_block) - set(FILTER_NAMES))
        if unknown:
            raise FlagsConfigError(
                f"filters.{unknown[0]} is not a filter S5 knows ({', '.join(FILTER_NAMES)})"
            )
        return cls(
            gpu_pass=gpu,
            source_ids=gpu.source_ids,
            source_modes=_source_modes(values, gpu.source_ids),
            workers=workers,
            filters={name: _filter(filters_block, name) for name in FILTER_NAMES},
            possible_band=_band(dedup, phash_bits),
            phash_bits=phash_bits,
            possible_action=str(action),
            representative_order=tuple(order),
        )

    @classmethod
    def from_config(cls, config: Any) -> FlagsSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))


def _source_modes(values: Mapping[str, Any], source_ids: tuple[str, ...]) -> dict[str, str]:
    sources = _get(_block(values, "input"), "input", "sources")
    modes: dict[str, str] = {}
    if isinstance(sources, list | tuple):
        for n, item in enumerate(sources):
            if isinstance(item, Mapping) and item.get("id") in source_ids:
                mode = item.get("mode")
                if mode not in SOURCE_MODES:
                    raise FlagsConfigError(
                        f"input.sources[{n}].mode must be one of {', '.join(SOURCE_MODES)}, got {mode!r}"
                    )
                modes[str(item["id"])] = str(mode)
    missing = [s for s in source_ids if s not in modes]
    if missing:
        raise FlagsConfigError(f"input.sources has no mode for source {missing[0]!r}")
    return modes


def _band(dedup: Mapping[str, Any], phash_bits: int) -> PossibleBand | None:
    where = "dedup.possible_dup_band"
    if "possible_dup_band" not in dedup:
        raise FlagsConfigError(f"{where} is missing")
    raw = dedup["possible_dup_band"]
    if _fit(raw, where):
        return None
    if not isinstance(raw, Mapping):
        raise FlagsConfigError(
            f"{where} must be a mapping with phash_hamming_max and sscd_cosine_min, got {raw!r}"
        )
    extra = sorted(set(raw) - {"phash_hamming_max", "sscd_cosine_min"})
    if extra:
        raise FlagsConfigError(f"{where}.{extra[0]} is not a key of the band")
    ham = _get(raw, where, "phash_hamming_max")
    if not _is_int(ham) or ham < 0:
        raise FlagsConfigError(f"{where}.phash_hamming_max must be an integer >= 0, got {ham!r}")
    # a distance never exceeds the hash width: a band that wide puts every possible edge inside it
    if ham >= phash_bits:
        raise FlagsConfigError(
            f"{where}.phash_hamming_max {ham} must be below features.phash_bits ({phash_bits})"
        )
    cos = _get(raw, where, "sscd_cosine_min")
    if not _is_number(cos) or not -1 < cos <= 1:  # -1 would put every possible edge in the band
        raise FlagsConfigError(f"{where}.sscd_cosine_min must be a number in (-1, 1], got {cos!r}")
    return PossibleBand(int(ham), float(cos))


def filter_settings(block: Mapping[str, Any], name: str) -> FilterSettings:
    """`filters.<name>` of a `filters` block, validated (also read by `curation.schedule` under a lazy profile)."""
    return _filter(block, name)


def _filter(block: Mapping[str, Any], name: str) -> FilterSettings:
    where = f"filters.{name}"
    if name not in block:
        raise FlagsConfigError(f"{where} is missing")
    raw = block[name]
    if not isinstance(raw, Mapping):
        raise FlagsConfigError(f"{where} must be a mapping")
    kinds, flag_names = _KINDS[name]
    enabled = _get(raw, where, "enabled")
    if not isinstance(enabled, bool):
        raise FlagsConfigError(f"{where}.enabled must be true or false, got {enabled!r}")
    thresholds: dict[str, Any] = {}
    for key, kind in kinds.items():
        thresholds[key] = _threshold(raw, f"{where}.{key}", key, kind)
    if name == "nsfw":
        thresholds.update(_safe_pair(raw, where))
        cuts = raw.get("nudenet_cuts")
        if not isinstance(cuts, Mapping):
            raise FlagsConfigError(f"{where}.nudenet_cuts must be a mapping")
        thresholds["nudenet_cuts"] = {
            key: _threshold(cuts, f"{where}.nudenet_cuts.{key}", key, "unit")
            for key in ("suggestive", "explicit")
        }
        if all(v is not None for v in thresholds["nudenet_cuts"].values()):
            if thresholds["nudenet_cuts"]["suggestive"] > thresholds["nudenet_cuts"]["explicit"]:
                raise FlagsConfigError(f"{where}.nudenet_cuts.suggestive must not exceed explicit")
    if name == "watermark":
        _require_rising(where, thresholds)
    actions: dict[str, str] = {}
    if flag_names:
        given = _get(raw, where, "actions")
        if not isinstance(given, Mapping):
            raise FlagsConfigError(f"{where}.actions must be a mapping, got {given!r}")
        for flag in flag_names:
            actions[flag] = _action(given, f"{where}.actions.{flag}", flag)
        stray = sorted(set(given) - set(flag_names))
        if stray:
            raise FlagsConfigError(f"{where}.actions.{stray[0]} is not a flag of this filter")
    signals: tuple[str, ...] = ()
    if name == "blur":
        listed = _get(raw, where, "signals")
        if (
            not isinstance(listed, list | tuple)
            or not listed
            or len(set(listed)) != len(listed)
            or any(s not in BLUR_SIGNALS for s in listed)
        ):
            raise FlagsConfigError(
                f"{where}.signals must be a non-empty list of distinct names from {', '.join(BLUR_SIGNALS)}, "
                f"got {listed!r}"
            )
        signals = tuple(listed)
    uncertain: str | None = None
    both: bool | None = None
    if name == "nsfw":
        uncertain = _get(raw, where, "uncertain")
        if uncertain not in UNCERTAIN_ACTIONS:
            raise FlagsConfigError(
                f"{where}.uncertain must be one of {', '.join(UNCERTAIN_ACTIONS)} (a doubtful level is never an "
                f"automatic reject, R-001), got {uncertain!r}"
            )
        both = _get(raw, where, "reject_requires_two_models")
        if not isinstance(both, bool):
            raise FlagsConfigError(f"{where}.reject_requires_two_models must be true or false, got {both!r}")
    signal: str | None = None
    if name == "text_heavy":
        signal = _get(raw, where, "signal")
        if signal not in TEXT_HEAVY_SIGNALS:
            raise FlagsConfigError(
                f"{where}.signal must be one of {', '.join(TEXT_HEAVY_SIGNALS)}, got {signal!r}"
            )
    return FilterSettings(name, enabled, thresholds, actions, signals, uncertain, both, signal)


def _safe_pair(raw: Mapping[str, Any], where: str) -> dict[str, Any]:
    """The optional pair of the NSFW filter (T-NSFWFIT2): the labels that mean "safe" and the cut on their summed
    probability. Both or neither; neither adds no key, so the stage hash of a profile without the pair is unchanged.
    The cut is `None` while a `fit_from_*` sentinel (listed by `unfitted()`)."""
    has_labels, has_cut = "safe_labels" in raw, "safe_probability_max" in raw
    if has_labels != has_cut:
        missing = "safe_probability_max" if has_labels else "safe_labels"
        raise FlagsConfigError(
            f"{where}.{missing} is missing: safe_labels and safe_probability_max go together"
        )
    if not has_labels:
        return {}
    labels = _get(raw, where, "safe_labels")
    if (
        not isinstance(labels, list | tuple)
        or not labels
        or len(set(labels)) != len(labels)
        or any(not isinstance(x, str) or not x for x in labels)
    ):
        raise FlagsConfigError(
            f"{where}.safe_labels must be a non-empty list of distinct names, got {labels!r}"
        )
    cut = _threshold(raw, f"{where}.safe_probability_max", "safe_probability_max", "unit_above_0")
    return {"safe_labels": tuple(labels), "safe_probability_max": cut}


def _require_rising(where: str, cuts: Mapping[str, Any]) -> None:
    """The fitted cut points of the watermark levels rise strictly in the order slight, medium, obvious; a cut point
    still unfitted (`None`) is skipped."""
    previous: tuple[str, float] | None = None
    for key, value in cuts.items():
        if value is None:
            continue
        if previous is not None and not previous[1] < value:
            raise FlagsConfigError(
                f"{where}.{key} ({value}) must be greater than {where}.{previous[0]} ({previous[1]}): "
                "the levels are ordered slight < medium < obvious"
            )
        previous = (key, value)


def _threshold(block: Mapping[str, Any], where: str, key: str, kind: str) -> Any:
    if key not in block:
        raise FlagsConfigError(f"{where} is missing")
    value = block[key]
    if _fit(value, where):
        return None
    if value is None or isinstance(value, Sentinel):
        raise FlagsConfigError(f"{where} must not be {'null' if value is None else value.name!r}")
    if kind in ("int1", "int2"):
        least = int(kind[3:])
        if not _is_int(value) or value < least:
            raise FlagsConfigError(f"{where} must be an integer >= {least}, got {value!r}")
        return int(value)
    if kind == "ratio":  # long side over short side
        if not _is_number(value) or value < 1:
            raise FlagsConfigError(f"{where} must be a number >= 1, got {value!r}")
        return float(value)
    if kind == "share":  # of the run's own scores: 0 and 1 are vacuous
        if not _is_number(value) or not 0 < value < 1:
            raise FlagsConfigError(f"{where} must be a number strictly between 0 and 1, got {value!r}")
        return float(value)
    if kind == "unit_above_0":
        if not _is_number(value) or not 0 < value <= 1:
            raise FlagsConfigError(f"{where} must be a number in (0, 1], got {value!r}")
        return float(value)
    if kind == "number":
        if not _is_number(value):
            raise FlagsConfigError(f"{where} must be a finite number, got {value!r}")
        return float(value)
    if kind == "unit":  # a cut point on a probability
        if not _is_number(value) or not 0 <= value <= 1:
            raise FlagsConfigError(f"{where} must be a number in [0, 1], got {value!r}")
        return float(value)
    if kind == "level_map":
        if not isinstance(value, Mapping) or not value:
            raise FlagsConfigError(
                f"{where} must be a non-empty mapping from level label to target, got {value!r}"
            )
        bad = {k: v for k, v in value.items() if not isinstance(k, str) or v not in LEVEL_TARGETS}
        if bad:
            label, target = next(iter(bad.items()))
            raise FlagsConfigError(
                f"{where}.{label} must be one of {', '.join(LEVEL_TARGETS)}, got {target!r}"
            )
        return dict(value)
    raise AssertionError(kind)  # pragma: no cover - the table above is closed


def _action(block: Mapping[str, Any], where: str, key: str) -> str:
    if key not in block:
        raise FlagsConfigError(f"{where} is missing")
    value = block[key]
    if value not in ACTIONS:
        raise FlagsConfigError(f"{where} must be one of {', '.join(ACTIONS)}, got {value!r}")
    return str(value)


def _fit(value: Any, where: str) -> bool:
    """True for a `fit_from_*` sentinel; any other sentinel is refused."""
    if isinstance(value, Sentinel):
        if value.name.startswith("fit_from_"):
            return True
        raise FlagsConfigError(f"{where} holds the sentinel {value.name!r}; set a real value")
    return False


def _get(block: Mapping[str, Any], where: str, key: str) -> Any:
    if key not in block:
        raise FlagsConfigError(f"{where}.{key} is missing")
    value = block[key]
    if isinstance(value, Sentinel):
        raise FlagsConfigError(f"{where}.{key} still holds the sentinel {value.name!r}; set a real value")
    if value is None:
        raise FlagsConfigError(f"{where}.{key} must not be null")
    return value


def _block(values: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    if key not in values:
        raise FlagsConfigError(f"{key} is missing")
    block = values[key]
    if not isinstance(block, Mapping):
        raise FlagsConfigError(f"{key} must be a mapping")
    return block


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and value == value
        and abs(value) != float("inf")
    )
