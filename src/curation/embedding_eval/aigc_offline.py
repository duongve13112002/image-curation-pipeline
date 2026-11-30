"""Offline primitives for planning the AI-image pilot; no model is loaded here."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from curation.fit.intervals import interval


@dataclass(frozen=True)
class FilePlan:
    url: str
    revision: str
    licence: str
    filename: str
    size: int
    sha256: str


def plan_fetch(files: Sequence[FilePlan], budget_bytes: int) -> int:
    """Validate pinned artifacts and return their total transfer size without performing I/O."""
    if type(budget_bytes) is not int or budget_bytes <= 0 or not files:
        raise ValueError("positive budget and at least one file are required")
    seen: set[str] = set()
    total = 0
    for item in files:
        url = urlsplit(item.url)
        name = PurePosixPath(item.filename)
        if (
            url.scheme != "https"
            or not url.netloc
            or url.username is not None
            or url.password is not None
            or not item.revision
            or not item.licence
            or name.name != item.filename
            or item.filename in ("", ".", "..")
            or any(c in item.filename for c in '\\:*?"<>|')
            or type(item.size) is not int
            or item.size <= 0
            or len(item.sha256) != 64
            or any(c not in "0123456789abcdef" for c in item.sha256)
        ):
            raise ValueError("invalid pinned file plan")
        if item.filename in seen:
            raise ValueError("duplicate file target")
        seen.add(item.filename)
        total += item.size
        if total > budget_bytes:
            raise ValueError("download budget exceeded")
    return total


def wilson_outcome(
    false_positives: int,
    real_count: int,
    true_positives: int,
    positive_count: int,
    *,
    confidence: float,
    max_fpr: float,
    min_recall: float,
) -> dict[str, float | bool]:
    """Evaluate fixed, previously selected operating point against Wilson-bound criteria."""
    for name, value in (("max_fpr", max_fpr), ("min_recall", min_recall), ("confidence", confidence)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{name} must be finite")
    if not 0 < confidence < 1 or not 0 <= max_fpr <= 1 or not 0 <= min_recall <= 1:
        raise ValueError("invalid confidence or bounds")
    for successes, count in ((false_positives, real_count), (true_positives, positive_count)):
        if type(successes) is not int or type(count) is not int or not 0 <= successes <= count:
            raise ValueError("counts must be nonnegative integers with successes at most count")
    fpr_upper = interval(false_positives, real_count, "wilson", confidence)[1]
    recall_lower = interval(true_positives, positive_count, "wilson", confidence)[0]
    return {
        "fpr_upper": fpr_upper,
        "recall_lower": recall_lower,
        "passed": bool(real_count and positive_count and fpr_upper <= max_fpr and recall_lower >= min_recall),
    }
