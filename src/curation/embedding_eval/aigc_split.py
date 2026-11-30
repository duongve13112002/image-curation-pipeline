"""Deterministic group assignments for the AI-image probe experiment."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class SplitRow:
    group: str
    family: str


def split_groups(
    rows: Sequence[SplitRow], *, seed: int, dev_fraction: float, test_fraction: float, heldout_family: str
) -> list[str]:
    """Keep groups intact and place all examples of the held-out family in test."""
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    fractions = (dev_fraction, test_fraction)
    if any(isinstance(f, bool) or not isinstance(f, (float, int)) or not math.isfinite(f) for f in fractions):
        raise ValueError("fractions must be finite numbers")
    if min(fractions) <= 0 or sum(fractions) >= 1:
        raise ValueError("fractions must be positive and sum to less than one")
    if not isinstance(heldout_family, str) or not heldout_family:
        raise ValueError("heldout_family must be nonempty")
    families: dict[str, set[str]] = {}
    for row in rows:
        if (
            not isinstance(row.group, str)
            or not row.group
            or not isinstance(row.family, str)
            or not row.family
        ):
            raise ValueError("group and family must be nonempty strings")
        families.setdefault(row.group, set()).add(row.family)
    if not any(heldout_family in group for group in families.values()):
        raise ValueError("heldout family is absent")
    assignments: dict[str, str] = {}
    for group, family in families.items():
        if heldout_family in family:
            assignments[group] = "test"
            continue
        # Length-prefix the seed and group to avoid ambiguous encodings (protocol-bound).
        key = f"{seed}:{len(group.encode('utf-8'))}:".encode() + group.encode("utf-8")
        fraction = int.from_bytes(hashlib.sha256(key).digest(), "big") / (1 << 256)
        assignments[group] = (
            "test"
            if fraction < test_fraction
            else "dev"
            if fraction < test_fraction + dev_fraction
            else "train"
        )
    return [assignments[row.group] for row in rows]
