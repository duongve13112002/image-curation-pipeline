"""Folds over whole split groups (T-FITCV, `fit.confirm_scope: folds`).

A group is the answer key's `split_group`, a keyword component of gold folders: folders that share a keyword are one group,
so a keyword never sits in a training fold and in the fold that is scored. The builder is a pure function of the group
weights, the fold count and the seed: groups are shuffled by a seeded stream, then handed heaviest first to the currently
lightest fold (ties to the lowest index), so the folds balance by image count and every group lands in exactly one fold.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence

from curation.ground_truth.rng import Stream

from .errors import FitInputError

FOLD_STREAM = "fit.folds"  # protocol-bound: the label that separates this stream from the gold split's draws


def build_folds(weights: Mapping[str, int], k: int, seed: int) -> dict[str, int]:
    """Group id -> fold index in `range(k)`. `weights` is the unique image count of each group."""
    if k < 2:
        raise FitInputError(f"fit.folds.k must be at least 2, got {k}")
    if len(weights) < k:
        raise FitInputError(
            f"fit.folds.k is {k} but the labelled rows hold only {len(weights)} split group(s) "
            f"({sorted(weights)[:10]}): a fold needs at least one whole group"
        )
    bad = sorted(g for g, w in weights.items() if w < 1 or not g)
    if bad:
        raise FitInputError(f"every split group needs a name and a positive weight, got {bad[:10]}")
    names = sorted(weights)
    order = Stream(seed, FOLD_STREAM).shuffled(names)
    order.sort(key=lambda g: -weights[g])  # stable: the seeded order decides between equal weights
    load = [0] * k
    fold_of: dict[str, int] = {}
    for group in order:
        target = min(range(k), key=lambda f: (load[f], f))
        fold_of[group] = target
        load[target] += weights[group]
    return fold_of


def assignment_digest(fold_of: Mapping[str, int]) -> str:
    """The identity of one assignment, recorded in the evidence: a changed seed, strategy or gold set changes it."""
    blob = json.dumps(sorted(fold_of.items()), ensure_ascii=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()


def groups_of_fold(fold_of: Mapping[str, int], k: int) -> list[list[str]]:
    return [sorted(g for g, f in fold_of.items() if f == i) for i in range(k)]


def weights_of(rows: Sequence[tuple[str, str]]) -> dict[str, int]:
    """(group, content id) pairs -> unique contents per group. A row without a group is refused: a fold cannot place it."""
    seen: dict[str, set[str]] = {}
    for group, content in rows:
        if not group:
            raise FitInputError(
                f"image {content!r} has no split group: the labelled rows come from a build that wrote no `split_group`, "
                "so fit.confirm_scope: folds cannot keep a keyword component whole"
            )
        seen.setdefault(group, set()).add(content)
    return {g: len(c) for g, c in seen.items()}
