"""Disjoint sets over integer nodes, fed by batches of edges (so the edges never have to fit in memory at once).

`parent[x]` is `x` for a root and a strictly smaller index otherwise, so no cycle can form and the root of a set is
always its smallest node, whatever the order of the edges or their batches: the labels are canonical.
`union_batch` finds the roots of a whole batch with numpy, hooks the larger root of each edge onto the smaller one
(`minimum.at`, so several edges hooking the same root keep the smallest) and repeats until every edge of the batch
joins two nodes of one set; each round at least halves the number of roots that still touch an edge of the batch.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

Ints = NDArray[np.int64]


class UnionFind:
    def __init__(self, n: int) -> None:
        if n < 0:
            raise ValueError("n must be >= 0")
        self.parent: Ints = np.arange(n, dtype=np.int64)

    def __len__(self) -> int:
        return int(self.parent.shape[0])

    def find_all(self, nodes: Ints) -> Ints:
        """Roots of `nodes`, compressing the paths walked."""
        parent = self.parent
        cur = np.asarray(nodes, dtype=np.int64)
        while True:
            up = parent[cur]
            if np.array_equal(up, cur):
                break
            cur = parent[up]
        roots = cur
        parent[np.asarray(nodes, dtype=np.int64)] = (
            roots  # compression: every walked node now points at its root
        )
        return roots

    def union_batch(self, a: Ints, b: Ints) -> None:
        """Join `a[i]` and `b[i]` for every i."""
        a = np.asarray(a, dtype=np.int64)
        b = np.asarray(b, dtype=np.int64)
        if a.shape != b.shape:
            raise ValueError("a and b must have the same shape")
        if a.size and (min(int(a.min()), int(b.min())) < 0 or max(int(a.max()), int(b.max())) >= len(self)):
            raise ValueError("an edge names a node outside the set")
        while a.size:
            ra, rb = self.find_all(a), self.find_all(b)
            apart = ra != rb
            if not apart.any():
                return
            a, b, ra, rb = a[apart], b[apart], ra[apart], rb[apart]
            np.minimum.at(self.parent, np.maximum(ra, rb), np.minimum(ra, rb))

    def labels(self) -> Ints:
        """The root (the smallest node) of every node."""
        return self.find_all(np.arange(len(self), dtype=np.int64))
