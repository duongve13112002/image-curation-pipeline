"""Prompt selection and explicit Aesthetics checklist reduction for Q-Judger."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from typing import Any

from PIL import Image

# Upstream Qwen-Image-Bench score_utils.py, Apache-2.0, revision
# 8ab1fb47df2fba7b0cb046770a87f6323b98ecfc: Aesthetics checklist hierarchy.
_AESTHETICS_L3_TO_L2 = {
    "Composition": "Composition",
    "Color Harmony": "Color Harmony",
    "Lighting & Atmosphere": "Lighting",
    "Anatomical Fidelity": "Anatomical Portraiture",
    "Emotional Expression": "Emotional Expression",
    "Style Control": "Style Control",
}


def load_prompt_data(path: Path, sha256: str) -> dict[str, str]:
    """Verify the explicitly pinned upstream prompt asset before using it."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("prompt data must be a regular file")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError("prompt data SHA-256 mismatch")
    data = json.loads(raw)
    keys = {"attribution", "SYSTEM_PROMPT", "USER_PROMPT_TEMPLATE", "AESTHETICS_CHECKLIST"}
    if (
        not isinstance(data, dict)
        or set(data) != keys
        or any(not isinstance(v, str) or not v for v in data.values())
    ):
        raise ValueError("invalid Q-Judger prompt data")
    return dict(data)


def judge_prompt_parts(data: dict[str, str], prompt: str) -> tuple[str, str, str]:
    """Build the upstream system message and text surrounding its image marker."""
    user = data["USER_PROMPT_TEMPLATE"].format(
        prompt=prompt, level1_dim="Aesthetics", format_checklist=data["AESTHETICS_CHECKLIST"]
    )
    if user.count("<image>") != 1:
        raise ValueError("judge template must have exactly one image marker")
    before, after = user.split("<image>")
    return data["SYSTEM_PROMPT"], before, after


def prepare_judge_image(image: Image.Image, *, mode: str, max_side: int) -> Image.Image:
    """Prepare RGB using the upstream square rule or a bounded aspect-preserving rule."""
    if (
        mode not in {"upstream_square_1024", "keep_ratio_max_side"}
        or type(max_side) is not int
        or max_side <= 0
    ):
        raise ValueError("invalid image preparation settings")
    prepared = image.convert("RGB")
    if mode == "upstream_square_1024":
        if max(prepared.size) > 1024:
            prepared = prepared.resize((1024, 1024), Image.Resampling.LANCZOS)
    elif max(prepared.size) > max_side:
        prepared.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    return prepared


def parse_checklist(text: str) -> dict[str, Any] | None:
    """Extract JSON following the last thinking block, as in upstream score_utils."""
    text = text.rsplit("</think>", 1)[-1].strip()
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end < start:
            return None
        try:
            value = json.loads(text[start : end + 1])
        except (ValueError, RecursionError):
            return None
    return value if isinstance(value, dict) else None


def reduce_checklist(score_json: dict[str, Any], settings: QJudgerSettings) -> float | None:
    """Repair L3 placement and average scores per L2, then across L2 groups."""
    if not score_json:
        return None
    result: dict[str, dict[str, Any]] = {}
    first = next(iter(score_json.values()))
    if isinstance(first, dict) and "score" in first:
        entries = ((name, name, item) for name, item in score_json.items())
    else:
        entries = (
            (l2, l3, item)
            for l2, group in score_json.items()
            if isinstance(group, dict)
            for l3, item in group.items()
        )
    for l2, l3, item in entries:
        result.setdefault(_AESTHETICS_L3_TO_L2.get(l3, l2), {})[l3] = item
    mapping = (settings.score_fail, settings.score_pass, settings.score_excel)
    means = []
    for group in result.values():
        scores = []
        for item in group.values():
            raw = item.get("score") if isinstance(item, dict) else item
            if raw is None:
                continue
            try:
                code = int(raw)
                if code < 0 or code >= len(mapping):
                    continue
                scores.append(mapping[code])
            except (TypeError, ValueError, OverflowError):
                continue
        if scores:
            means.append(mean(scores))
    return mean(means) if means else None


@dataclass(frozen=True)
class QJudgerSettings:
    prompt_source: str
    fixed_prompt: str
    score_fail: float
    score_pass: float
    score_excel: float

    def __post_init__(self) -> None:
        if not isinstance(self.prompt_source, str) or self.prompt_source not in {"dataset_label", "fixed"}:
            raise ValueError("unknown Q-Judger prompt source")
        if not isinstance(self.fixed_prompt, str):
            raise ValueError("fixed prompt must be a string")
        if self.prompt_source == "fixed" and not self.fixed_prompt.strip():
            raise ValueError("fixed prompt is required")
        if not all(
            type(v) in (int, float) and math.isfinite(v)
            for v in (self.score_fail, self.score_pass, self.score_excel)
        ):
            raise ValueError("score mappings must be finite")

    def prompt(self, dataset_label: str) -> str:
        if self.prompt_source == "fixed":
            return self.fixed_prompt
        if not isinstance(dataset_label, str) or not dataset_label.strip():
            raise ValueError("dataset label is required")
        return dataset_label

    def reduce_aesthetics(self, outcomes: Sequence[int | None]) -> float | None:
        if not outcomes:
            raise ValueError("the aesthetics checklist is required")
        mapping = (self.score_fail, self.score_pass, self.score_excel)
        scores: list[float] = []
        for outcome in outcomes:
            if outcome is None:
                continue
            if type(outcome) is not int or outcome not in (0, 1, 2):
                raise ValueError("invalid checklist outcome")
            scores.append(mapping[outcome])
        return mean(scores) if scores else None
