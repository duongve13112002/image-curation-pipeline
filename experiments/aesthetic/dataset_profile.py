"""Strict dataset-only settings; not a complete experiment profile."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate profile key: {key}")
        result[key] = value
    return result


@dataclass(frozen=True)
class DatasetProfile:
    labels: Path
    seed: int
    tune_count: int


@dataclass(frozen=True)
class AadbProfile:
    labels: Path
    group: str
    score_min: float
    score_max: float


def load_aadb_profile(profile_path: Path, project_root: Path) -> AadbProfile:
    """Strict AADB label settings: the official file, the group name and the declared score range."""
    root = project_root.resolve(strict=True)
    profile = profile_path.resolve(strict=True)
    if not profile.is_relative_to(root):
        raise ValueError("dataset profile escapes project root")
    with profile.open(encoding="utf-8") as stream:
        data = json.load(stream, object_pairs_hook=_unique_object)
    if not isinstance(data, dict) or set(data) != {"labels", "group", "score_min", "score_max"}:
        raise ValueError("AADB profile needs exactly labels, group, score_min and score_max")
    labels, group = data["labels"], data["group"]
    low, high = data["score_min"], data["score_max"]
    if (
        not isinstance(labels, str)
        or not labels
        or "\\" in labels
        or ":" in labels
        or Path(labels).is_absolute()
    ):
        raise ValueError("labels must be a nonempty project-relative path")
    target = (root / labels).resolve()
    if target == root or not target.is_relative_to(root):
        raise ValueError("label path escapes project root")
    if not isinstance(group, str) or not group:
        raise ValueError("group must be a nonempty string")
    if (
        type(low) not in (int, float)
        or type(high) not in (int, float)
        or not math.isfinite(low)
        or not math.isfinite(high)
        or low >= high
    ):
        raise ValueError("score_min and score_max must be finite numbers with min below max")
    return AadbProfile(target, group, float(low), float(high))


def load_dataset_profile(profile_path: Path, project_root: Path) -> DatasetProfile:
    """Load all required keys and confine the label directory to the project."""
    root = project_root.resolve(strict=True)
    profile = profile_path.resolve(strict=True)
    if not profile.is_relative_to(root):
        raise ValueError("dataset profile escapes project root")
    with profile.open(encoding="utf-8") as stream:
        data = json.load(stream, object_pairs_hook=_unique_object)
    if not isinstance(data, dict) or set(data) != {"labels", "seed", "tune_count"}:
        raise ValueError("dataset profile needs exactly labels, seed and tune_count")
    labels, seed, count = data["labels"], data["seed"], data["tune_count"]
    if (
        not isinstance(labels, str)
        or not labels
        or "\\" in labels
        or ":" in labels
        or Path(labels).is_absolute()
    ):
        raise ValueError("labels must be a nonempty project-relative path")
    target = (root / labels).resolve()
    if target == root or not target.is_relative_to(root):
        raise ValueError("label path escapes project root")
    if type(seed) is not int or seed < 0 or type(count) is not int or count <= 0:
        raise ValueError("seed and tune_count must be valid integers")
    return DatasetProfile(target, seed, count)
