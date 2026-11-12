"""Helpers of the silver-label fit tests (test-only code): explicit settings values and synthetic asked images.

Every number is a test value, not a recommendation. The images are labelled doubles of the join of the silver tables to the
S0/S1/S2 tables: no stage ran, no model was called.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from curation.fit.soft import SoftData, SoftImage
from curation.fit.soft_settings import PRECISION_FLAGS, SoftSettings

LEVELS = {"neutral": "none", "low": "none", "medium": "nsfw_suggestive", "high": "nsfw_explicit"}


def soft_values(**overrides: Any) -> dict[str, Any]:
    """The blocks `SoftSettings.from_values` reads; `overrides` maps dotted keys to values."""
    values: dict[str, Any] = {
        "decision": {"recall_target": 0.9},
        "ground_truth": {
            "intervals": {"method": "wilson", "confidence": 0.95},
            "min_items_per_class": 5,
            "silver": {"max_images": None, "chunk_images": 4, "families": {}},
        },
        "fit": {
            "confirm": "point_estimate",
            "precision_min": {flag: 0.9 for flag in PRECISION_FLAGS},
            "positive_levels": {"blur": ["severe"], "compression": ["severe"]},
            "nsfw": {"teacher_levels": dict(LEVELS)},
        },
        "filters": {
            "blur": {"enabled": True, "signals": ["lap_fixed", "iqa"], "actions": {"blur": "flag"}},
            "compression": {"enabled": True, "actions": {"over_compressed": "flag"}},
            "watermark": {
                "enabled": True,
                "actions": {
                    "watermark_slight": "flag",
                    "watermark_medium": "flag",
                    "watermark_obvious": "flag",
                },
            },
            "nsfw": {"enabled": True, "actions": {"nsfw_suggestive": "flag", "nsfw_explicit": "reject"}},
        },
    }
    for dotted, value in overrides.items():
        cur: Any = values
        *parents, leaf = dotted.split(".")
        for part in parents:
            cur = cur[part]
        cur[leaf] = value
    return values


def soft_settings(**overrides: Any) -> SoftSettings:
    return SoftSettings.from_values(soft_values(**overrides))


def values_minus(values: dict[str, Any], dotted: str) -> dict[str, Any]:
    out = copy.deepcopy(values)
    cur: Any = out
    *parents, leaf = dotted.split(".")
    for part in parents:
        cur = cur[part]
    del cur[leaf]
    return out


def values_set(values: dict[str, Any], dotted: str, value: Any) -> dict[str, Any]:
    out = copy.deepcopy(values)
    cur: Any = out
    *parents, leaf = dotted.split(".")
    for part in parents:
        cur = cur[part]
    cur[leaf] = value
    return out


def image(
    split: str,
    name: str,
    *,
    scores: Mapping[str, float] | None = None,
    nsfw_label: str | None = None,
    **labels: str,
) -> SoftImage:
    return SoftImage(split, f"c-{split}-{name}", dict(scores or {}), nsfw_label, dict(labels))


def data(images: Sequence[SoftImage], nsfw_labels: tuple[str, ...] | None = None) -> SoftData:
    return SoftData(tuple(images), nsfw_labels, {})
