"""Required, validated settings for the isolated AI-image pilot."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any


@dataclass(frozen=True)
class PilotModel:
    name: str
    identity: str
    pipeline_profile: str


@dataclass(frozen=True)
class PilotConfig:
    models: tuple[PilotModel, ...]
    download_budget_bytes: int
    seed: int
    heldout_family: str
    dev_fraction: float
    test_fraction: float
    dev_fpr_budget: float
    confidence: float
    max_fpr: float
    min_recall: float
    l2: float
    max_iter: int
    tolerance: float
    output_dir: str

    @classmethod
    def from_dict(cls, values: Mapping[str, Any]) -> PilotConfig:
        keys = set(cls.__dataclass_fields__)
        missing = keys - values.keys()
        if missing:
            raise ValueError(f"missing pilot setting: {sorted(missing)[0]}")
        if keys != values.keys():
            raise ValueError("unknown pilot settings")
        raw_models = values["models"]
        if not isinstance(raw_models, list) or not raw_models:
            raise ValueError("models must be a nonempty list")
        models: list[PilotModel] = []
        for model in raw_models:
            if not isinstance(model, dict) or set(model) != {"name", "identity", "pipeline_profile"}:
                raise ValueError("each model needs name, identity and pipeline_profile")
            if any(not isinstance(v, str) or not v.strip() for v in model.values()):
                raise ValueError("model values must be nonempty strings")
            if any(not (c.isascii() and (c.isalnum() or c in "_-")) for c in model["name"]):
                raise ValueError("model name must be a safe run ID component")
            _relative(model["pipeline_profile"], "pipeline_profile")
            models.append(PilotModel(**model))
        if len({m.name for m in models}) != len(models) or len({m.identity for m in models}) != len(models):
            raise ValueError("model names and identities must be distinct")
        for key in ("download_budget_bytes", "max_iter"):
            if type(values[key]) is not int or values[key] <= 0:
                raise ValueError(f"{key} must be a positive integer")
        if type(values["seed"]) is not int or values["seed"] < 0:
            raise ValueError("seed must be a nonnegative integer")
        if not isinstance(values["heldout_family"], str) or not values["heldout_family"].strip():
            raise ValueError("heldout_family must be nonempty")
        for key in (
            "dev_fraction",
            "test_fraction",
            "dev_fpr_budget",
            "confidence",
            "max_fpr",
            "min_recall",
            "l2",
            "tolerance",
        ):
            value = values[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{key} must be finite")
        if not 0 < values["dev_fraction"] < 1 or not 0 < values["test_fraction"] < 1:
            raise ValueError("split fractions must be in (0, 1)")
        if values["dev_fraction"] + values["test_fraction"] >= 1:
            raise ValueError("split fractions must sum to less than one")
        if not 0 < values["confidence"] < 1:
            raise ValueError("confidence must be in (0, 1)")
        for key in ("dev_fpr_budget", "max_fpr", "min_recall"):
            if not 0 <= values[key] <= 1:
                raise ValueError(f"{key} must be in [0, 1]")
        if not 0 < values["max_fpr"] or values["dev_fpr_budget"] > values["max_fpr"]:
            raise ValueError("max_fpr must be positive and dev_fpr_budget must not exceed max_fpr")
        if values["l2"] <= 0 or values["tolerance"] <= 0:
            raise ValueError("l2 and tolerance must be positive")
        _relative(values["output_dir"], "output_dir")
        if not PurePosixPath(values["output_dir"]).is_relative_to(PurePosixPath("runs/t021p")):
            raise ValueError("output_dir must be under runs/t021p")
        return cls(models=tuple(models), **{key: values[key] for key in keys - {"models"}})


def _relative(value: Any, name: str) -> None:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError(f"{name} must be a relative POSIX path")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or ":" in value:
        raise ValueError(f"{name} must be a relative POSIX path")
