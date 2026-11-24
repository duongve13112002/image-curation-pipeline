"""Deterministic fold assignment and negative sampling of the probe (T-032). Pure functions of the content ids, the
S4 cluster ids and `concepts.probe.seed`: the same on every machine, worker count and device (decision 92).

Cross-fitting (R-005): every member of one near-duplicate cluster lands in the same fold, so an image is never scored
by a model trained on its own near-duplicate. Negatives are drawn without all pairs (R-032): one seeded permutation of
the source's contents, walked from a per-concept seeded offset, so a concept costs about `negatives_per_concept` steps
plus the members it skips, never a pass over every image."""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Mapping, Sequence


def _hash(*parts: str) -> bytes:
    """Length-prefixed SHA-256 of strings (so ('a', 'bc') and ('ab', 'c') differ)."""
    h = hashlib.sha256()
    for part in parts:
        raw = part.encode("utf-8", errors="surrogatepass")
        h.update(len(raw).to_bytes(8, "big"))
        h.update(raw)
    return h.digest()


def fold_of(group: str, seed: int, folds: int) -> int:
    """The fold of a cluster (`group`: its S4 cluster id, or the content id of a content without one)."""
    if folds < 2:
        raise ValueError("a cross-fit needs at least 2 folds")
    return int.from_bytes(_hash("probe-fold", str(seed), group)[:8], "big") % folds


def permutation(contents: Collection[str], seed: int) -> list[str]:
    """The seeded order the negatives are drawn in (ties cannot occur: the hash is of distinct ids, ids break ties)."""
    return sorted(contents, key=lambda c: (_hash("probe-order", str(seed), c), c))


def negatives(
    concept_key: str,
    order: Sequence[str],
    excluded: Collection[str],
    excluded_groups: Collection[str],
    group_of: Mapping[str, str],
    seed: int,
    count: int,
) -> list[str]:
    """Up to `count` negatives of one concept: contents of `order` that are not `excluded` (the concept's members) and
    whose cluster is not one of `excluded_groups` (a near-duplicate of a member is never its negative: it would teach
    the probe that the member's own image is off-topic, R-001). The walk starts at a seeded offset of `concept_key`
    and stops after one round, so a concept that owns almost every content gets fewer negatives, never a repeat."""
    n = len(order)
    if n == 0 or count <= 0:
        return []
    start = int.from_bytes(_hash("probe-start", str(seed), concept_key)[:8], "big") % n
    out: list[str] = []
    for step in range(n):
        c = order[(start + step) % n]
        if c in excluded or group_of.get(c, c) in excluded_groups:
            continue
        out.append(c)
        if len(out) == count:
            break
    return out


# protocol-bound: the salt of the hard-negative walk's start, so it never starts where the random walk did
HARD_SALT = "hard:"


def hard_negatives(
    concept_key: str,
    hard_order: Sequence[str],
    excluded: Collection[str],
    excluded_groups: Collection[str],
    group_of: Mapping[str, str],
    seed: int,
    count: int,
) -> list[str]:
    """Up to `count` hard negatives of one concept (T-032X, decision 473 arm a): the same walk as `negatives` over
    `hard_order`, the members of the concept's nearest other concepts in the seeded permutation order. `excluded`
    holds the concept's members and the random negatives already drawn, so no content is listed twice."""
    return negatives(HARD_SALT + concept_key, hard_order, excluded, excluded_groups, group_of, seed, count)
