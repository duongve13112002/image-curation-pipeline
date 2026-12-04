"""The dev/test split of the gold folders (docs/stages/G-ground-truth.md, Split).

`keyword_components`: folders that share a keyword (after the configured folding) are one connected component
(union-find over a keyword index: a hash map from keyword to its first folder, never all pairs); whole components go
to `dev` or `test` by a seeded shuffle that approaches `dev_fraction` by image count. `per_folder`: every folder is
its own unit, so a keyword may sit on both sides. The assignment depends only on the base seed, the strategy, the
fraction and the gold structure, so it is the same for every scenario and a copy inherits its original's side.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .rng import Stream

DEV, TEST = "dev", "test"  # protocol-bound: the `split` enum of labels_gt


@dataclass(frozen=True)
class FolderUnit:
    """What the split needs of a folder: its name, comparable keywords and image count."""

    name: str
    folds: frozenset[str]
    n_images: int
    content_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class SplitResult:
    side: Mapping[str, str]  # folder name -> dev | test
    group: Mapping[str, str]  # folder name -> split_group id
    components: Mapping[str, tuple[str, ...]]  # group id -> member folder names
    strategy: str
    # SHA-256 of the pinned-split file the assignment kept (T-020b); None: no pin
    pin_digest: str | None = None

    def image_share(self, units: Sequence[FolderUnit]) -> dict[str, int]:
        out = {DEV: 0, TEST: 0}
        for u in units:
            out[self.side[u.name]] += u.n_images
        return out


def _group_id(prefix: str, members: Sequence[str]) -> str:
    digest = hashlib.sha256("\0".join(sorted(members)).encode("utf-8", errors="surrogatepass")).hexdigest()
    return f"{prefix}-{digest[:12]}"


def components_of(
    units: Sequence[FolderUnit], *, keywords: bool = True, content: bool = True
) -> list[list[str]]:
    """Connected components of folders linked by a shared keyword; each sorted, the list sorted by first member."""
    parent = {u.name: u.name for u in units}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first_with: dict[str, str] = {}
    for u in sorted(units, key=lambda u: u.name):
        for fold in sorted(u.folds if keywords else ()):
            other = first_with.setdefault(fold, u.name)
            if other != u.name:
                ra, rb = find(other), find(u.name)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
    first_content: dict[str, str] = {}
    for u in sorted(units, key=lambda u: u.name):
        for identity in sorted(u.content_ids if content else ()):
            other = first_content.setdefault(identity, u.name)
            ra, rb = find(other), find(u.name)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
    groups: dict[str, list[str]] = {}
    for u in units:
        groups.setdefault(find(u.name), []).append(u.name)
    return sorted((sorted(g) for g in groups.values()), key=lambda g: g[0])


class PinError(ValueError):
    """A pinned side the current gold set cannot keep (a pinned folder is gone, or a new folder links two pinned
    folders of different sides into one keyword component, which would leak a keyword across the split)."""


def assign_split(
    units: Sequence[FolderUnit],
    strategy: str,
    dev_fraction: float,
    stream: Stream,
    pinned: Mapping[str, str] | None = None,
) -> SplitResult:
    """Assign every folder to a side; both sides get at least one unit when there are two or more units.

    `pinned` (T-020b) maps folder names to the side an earlier split gave them: a block holding a pinned folder keeps
    that side, and only the other blocks are shuffled, filling toward `dev_fraction` of all images. With no pin the
    assignment is exactly the one before T-020b."""
    if strategy == "keyword_components":
        blocks = components_of(units)
        prefix = "kc"
    else:
        blocks = components_of(units, keywords=False)
        prefix = "f"
    weight = {u.name: u.n_images for u in units}
    total = sum(weight.values())
    target = dev_fraction * total
    fixed: list[tuple[list[str], str]] = []
    free = blocks
    if pinned:
        missing = sorted(set(pinned) - set(weight))
        if missing:
            raise PinError(f"pinned folders are not in the gold set: {missing[:10]}")
        free = []
        for block in blocks:
            got = {pinned[n] for n in block if n in pinned}
            if len(got) > 1:
                raise PinError(
                    f"one {strategy} block joins pinned folders of both sides (shared keyword or content would cross the "
                    f"split): {sorted(n for n in block if n in pinned)[:10]}"
                )
            if got:
                fixed.append((block, got.pop()))
            else:
                free.append(block)
    order = stream.shuffled(free)
    dev_images = sum(weight[n] for block, s in fixed for n in block if s == DEV)
    sides: list[str] = []
    for block in order:
        size = sum(weight[n] for n in block)
        take_dev = abs(dev_images + size - target) <= abs(dev_images - target)
        sides.append(DEV if take_dev else TEST)
        if take_dev:
            dev_images += size
    every = [s for _, s in fixed] + sides
    # keep both sides non-empty: flip the last free unit
    if len(every) >= 2 and len(set(every)) == 1 and order:
        sides[-1] = TEST if sides[-1] == DEV else DEV
    side: dict[str, str] = {}
    group: dict[str, str] = {}
    components: dict[str, tuple[str, ...]] = {}
    placed = [*fixed, *zip(order, sides, strict=True)]
    for block, block_side in placed:
        gid = _group_id(prefix, block)
        components[gid] = tuple(block)
        for n in block:
            side[n], group[n] = block_side, gid
    return SplitResult(side, group, components, strategy)
