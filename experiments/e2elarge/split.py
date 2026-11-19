"""Calibration / held-out split by source item: stratified, systematic, seeded (decisions 362-363).

A unit is a source item, or a whole near-duplicate group (members never straddle the sides). Within each stratum the
units are ordered by their edit signature and every k-th is taken for calibration from a seeded offset, so a stratum
of n units gives floor or ceil of `share * n` calibration units and every edit chain is spread over both sides in
proportion. The held-out side is what is left; nothing is fitted on it.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence

from curation.ground_truth.rng import Stream

CALIBRATION, HELD_OUT = "calibration", "held_out"


FIT_LABEL = (
    "fit-split"  # seed label of the second split (calibration side -> dev/test); `split` is the side split's
)
SIDE_LABEL = "split"
DEV, TEST = "dev", "test"


def assign_split(
    units: Sequence[tuple[str, str, tuple[str, ...]]],
    share: float,
    seed: int,
    label: str = SIDE_LABEL,
    names: tuple[str, str] = (CALIBRATION, HELD_OUT),
) -> dict[str, str]:
    """`units` = (unit id, stratum, sort key). Returns unit id -> `names[0]` (`share` of each stratum) | `names[1]`.

    `label` separates the random streams of two splits of the same units (side split, then the calibration side's
    own dev/test split)."""
    if not 0.0 < share < 1.0:
        raise ValueError(f"calibration share must be in (0, 1), got {share}")
    ids = [u[0] for u in units]
    if len(set(ids)) != len(ids):
        raise ValueError("unit ids must be unique")
    strata: dict[str, list[tuple[str, tuple[str, ...]]]] = defaultdict(list)
    for uid, stratum, key in units:
        strata[stratum].append((uid, key))
    out: dict[str, str] = {}
    for stratum in sorted(strata):
        rng = Stream(seed, label, stratum)
        tie = {uid: rng.child("tie", uid).u64() for uid, _ in strata[stratum]}
        ordered = sorted(strata[stratum], key=lambda t: (t[1], tie[t[0]]))
        acc = rng.child("offset").below(1_000_000) / 1_000_000
        for uid, _ in ordered:
            before = math.floor(acc + 1e-12)
            acc += share
            out[uid] = names[0] if math.floor(acc + 1e-12) > before else names[1]
    return out
