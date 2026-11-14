"""Counting replicated rows once (T-FITCV, `fit.replicated_rows: once`).

Every scenario of the calibration store replays the same gold images, so one (image, concept) pair appears once per
scenario (the diagnosis of T-022d found 322 test false positives to be 93 distinct pairs). `collapse` keeps the first row,
in scenario-id order, of every (head, role, content, concept) and reports how many rows went and how many kept pairs had
copies whose features differ: the scores of one pair can differ between scenarios (another concept set changes the rank),
so the dropped copies are not always identical, and the report says how often.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from .pairs import PairRow

EXAMPLES = (
    10  # protocol-bound: how many differing pairs the evidence lists by name (a report length, not a result)
)


def _key(r: PairRow) -> tuple[str, str, str, str]:
    # `concept_key` carries the keywords, the keyword position and the rank among same-keyword concepts of the scenario
    # (`pairs.concept_key_of`), so two distinct concepts of one scenario are never one pair
    return (r.head, r.role, r.content_id, r.concept_key)


def _same(a: PairRow, b: PairRow) -> bool:
    if a.label != b.label or len(a.features) != len(b.features):
        return False
    return all(
        (math.isnan(x) and math.isnan(y)) or x == y for x, y in zip(a.features, b.features, strict=True)
    )


def collapse(rows: Sequence[PairRow]) -> tuple[list[PairRow], dict[str, Any]]:
    """The rows with one row per pair, in the input order of their first occurrence, and a plain report."""
    ordered = sorted(range(len(rows)), key=lambda i: (rows[i].scenario, i))
    first: dict[tuple[str, str, str, str], int] = {}
    differing: dict[tuple[str, str, str, str], int] = {}
    copies = 0
    for i in ordered:
        key = _key(rows[i])
        if key not in first:
            first[key] = i
            continue
        copies += 1
        if key not in differing and not _same(rows[first[key]], rows[i]):
            differing[key] = i
    kept = sorted(first.values())
    report: dict[str, Any] = {
        "rows_before": len(rows),
        "rows_after": len(kept),
        "pairs": len(first),
        "pairs_with_differing_features": len(differing),
        "examples": [
            {"head": k[0], "role": k[1], "content_id": k[2], "concept": k[3]}
            for k in sorted(differing)[:EXAMPLES]
        ],
    }
    assert report["rows_before"] - report["rows_after"] == copies
    return [rows[i] for i in kept], report
