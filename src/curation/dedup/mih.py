"""Multi-index hashing: every pair of binary codes within a Hamming radius, exactly, without comparing all pairs.

Method (N134, Norouzi, Punjani and Fleet): the q-bit code is cut into `m` contiguous substrings; one table per
substring maps the substring's value to the nodes that hold it. Two codes within distance r share, in at least one
substring, a value within `r' = r // m` bits (Proposition 1), and with `r = m r' + a` it is enough to probe the first
`a + 1` substrings at radius `r'` and the others at `r' - 1` (Proposition 2; a negative radius skips the table). The
candidates of the probed buckets are then checked against the FULL Hamming distance, so the answer is the exact set
of pairs within r for any `m`; `m` only moves the cost (about `log2 n` bits per substring is the paper's heuristic,
and the profile fits it: `dedup.candidate_search.hash_chunks`).

Working set (T-011 fix round 1). `budget` is a number of array entries (callers pass `block_rows ** 2`, the same unit
as the exact search). The probe arrays of `len(ids) x masks` entries are cut to at most `budget` entries (one query is never split,
so a query whose mask table alone exceeds `budget` holds that table, at most `MAX_PROBES` entries); the
candidates of a sub-batch are cut to at most `budget` entries as well, except that one query is never split: a query
answered alone holds at most one bucket run per table, so at most `n` entries, whatever its bucket sizes. With `cap`
set, the answer keeps the `cap` nearest neighbours of every query (ties: the supplied rank, otherwise node), so the output is at most
`len(ids) * cap` pairs. The TIME of a query still grows with the sizes of the buckets it touches (a cap needs every
candidate verified to know which are nearest); only memory and output are bounded.
"""

from __future__ import annotations

from math import comb

import numpy as np
from numpy.typing import NDArray

U8 = NDArray[np.uint8]
I64 = NDArray[np.int64]
U64 = NDArray[np.uint64]

KEY_BITS = 64  # protocol-bound: a bucket key is one unsigned 64-bit integer
MAX_PROBES = (
    1 << 22
)  # safety-bound: the mask table of one substring (8 bytes a mask, 32 MiB at this size); use more chunks above it
_ROW_CHUNK = 1 << 16  # rows unpacked at once while building the keys (a memory unit, not a result)


def hamming(a: U8, b: U8) -> I64:
    """Hamming distance of the byte rows `a` and `b` (broadcasting, last axis = bytes)."""
    out: I64 = np.bitwise_count(a ^ b).sum(axis=-1, dtype=np.int64)
    return out


def chunk_bounds(bits: int, m: int) -> list[tuple[int, int]]:
    """`m` contiguous bit ranges covering `bits`, sizes differing by at most one (the longer ones first)."""
    if not 1 <= m <= bits:
        raise ValueError(f"hash_chunks must be between 1 and the code width {bits}, got {m}")
    base, extra = divmod(bits, m)
    out, lo = [], 0
    for z in range(m):
        hi = lo + base + (1 if z < extra else 0)
        out.append((lo, hi))
        lo = hi
    if max(hi - lo for lo, hi in out) > KEY_BITS:
        raise ValueError(f"{m} chunks of {bits} bits are longer than {KEY_BITS} bits")
    return out


def substring_radii(radius: int, m: int) -> list[int]:
    """Search radius of each substring table (Proposition 2); -1 means the table is not probed."""
    r1, a = divmod(radius, m)
    return [r1 if z <= a else r1 - 1 for z in range(m)]


_mask_cache: dict[tuple[int, int], U64] = {}


def probe_masks(width: int, radius: int) -> U64:
    """Every XOR mask of `width` bits with at most `radius` set bits (the buckets within `radius` of a key)."""
    cached = _mask_cache.get((width, radius))
    if cached is not None:
        return cached
    total = sum(comb(width, i) for i in range(radius + 1))
    if total > MAX_PROBES:
        raise ValueError(
            f"{total} probes per substring (width {width}, radius {radius}) exceed {MAX_PROBES}: raise hash_chunks"
        )
    # level i holds the masks with i set bits; a child adds a bit above its parent's highest bit, so each mask is
    # generated once, and every level is built with `width` array operations instead of a Python loop per mask
    level = np.zeros(1, dtype=np.uint64)  # masks[0] = 0: the bucket itself
    highest = np.full(1, -1, dtype=np.int64)
    levels = [level]
    for _ in range(radius):
        children, tops = [], []
        for bit in range(width):
            parents = highest < bit
            if parents.any():
                children.append(level[parents] | (np.uint64(1) << np.uint64(bit)))
                tops.append(np.full(int(parents.sum()), bit, dtype=np.int64))
        if not children:
            break
        level, highest = np.concatenate(children), np.concatenate(tops)
        levels.append(level)
    masks = np.concatenate(levels)
    _mask_cache[(width, radius)] = masks
    return masks


def _nearest(a: I64, b: I64, dist: I64, cap: int, tie_ranks: I64 | None) -> tuple[I64, I64, I64, int]:
    """Keep at most `cap` pairs per query `a`: the smallest distance first, then tie rank (or node). Also returns how
    many queries had more than `cap` pairs."""
    order = np.lexsort((b if tie_ranks is None else tie_ranks[b], dist, a))
    a, b, dist = a[order], b[order], dist[order]
    first = np.flatnonzero(np.r_[True, a[1:] != a[:-1]])
    sizes = np.diff(np.r_[first, len(a)])
    rank = np.arange(len(a)) - np.repeat(first, sizes)
    keep = rank < cap
    return a[keep], b[keep], dist[keep], int((sizes > cap).sum())


class MultiIndexHash:
    """Tables over `codes` (n rows of bytes); `query` answers radius searches for a set of rows of the same codes."""

    def __init__(self, codes: U8, chunks: int, *, tie_ranks: I64 | None = None) -> None:
        if codes.ndim != 2 or codes.dtype != np.uint8:
            raise ValueError("codes must be a 2-d uint8 array (one row of bytes per code)")
        self.codes = codes
        self.n = int(codes.shape[0])
        if tie_ranks is not None and (len(tie_ranks) != self.n or len(np.unique(tie_ranks)) != self.n):
            raise ValueError("tie_ranks must contain one unique rank per node")
        self.tie_ranks = tie_ranks
        self.bits = int(codes.shape[1]) * 8
        self.bounds = chunk_bounds(self.bits, chunks)
        self.keys = np.zeros((len(self.bounds), self.n), dtype=np.uint64)
        for start in range(0, self.n, _ROW_CHUNK):
            bits = np.unpackbits(codes[start : start + _ROW_CHUNK], axis=1).astype(np.uint64)
            for z, (lo, hi) in enumerate(self.bounds):
                shifts = np.arange(hi - lo, dtype=np.uint64)
                self.keys[z, start : start + _ROW_CHUNK] = (bits[:, lo:hi] << shifts).sum(
                    axis=1, dtype=np.uint64
                )
        self.order = [np.argsort(self.keys[z], kind="stable") for z in range(len(self.bounds))]
        self.sorted_keys = [self.keys[z][self.order[z]] for z in range(len(self.bounds))]

    def query(
        self, ids: I64, radius: int, *, budget: int, only_greater: bool = False
    ) -> tuple[I64, I64, I64]:
        """(a, b, distance) of every pair with `a` in `ids`, `b` any other row and Hamming distance <= `radius`.
        `only_greater` keeps b > a (a symmetric search finds the other half from the other side)."""
        a, b, dist, _ = self._search(ids, radius, budget, only_greater, None)
        return a, b, dist

    def query_capped(
        self, ids: I64, radius: int, *, budget: int, cap: int, only_greater: bool = False
    ) -> tuple[I64, I64, I64, int]:
        """Like `query`, but each query keeps only its `cap` nearest neighbours (smaller Hamming distance first, ties
        by supplied rank or, without ranks, by node). The last value counts queries above the cap."""
        if cap < 1:
            raise ValueError("cap must be >= 1")
        return self._search(ids, radius, budget, only_greater, cap)

    def _search(
        self, ids: I64, radius: int, budget: int, only_greater: bool, cap: int | None
    ) -> tuple[I64, I64, I64, int]:
        ids = np.asarray(ids, dtype=np.int64)
        if radius < 0:
            raise ValueError("radius must be >= 0")
        if budget < 1:
            raise ValueError("budget must be >= 1")
        tables = [
            (z, probe_masks(self.bounds[z][1] - self.bounds[z][0], rz))
            for z, rz in enumerate(substring_radii(radius, len(self.bounds)))
            if rz >= 0
        ]
        out_a: list[I64] = []
        out_b: list[I64] = []
        saturated = 0
        widest = max(len(masks) for _, masks in tables)
        rows = max(1, budget // widest)  # the probe arrays (len(ids) x masks entries) stay within the budget
        for first in range(0, len(ids), rows):
            part = ids[first : first + rows]
            total = np.zeros(len(part), dtype=np.int64)  # candidates of each query over all tables
            for z, masks in tables:
                lo, hi = self._ranges(z, part, masks)
                total += (hi - lo).sum(axis=1)
            cum = np.cumsum(total)
            start = 0
            while start < len(part):
                base = int(cum[start - 1]) if start else 0
                stop = max(int(np.searchsorted(cum, base + budget, side="right")), start + 1)
                a, b, dist = self._batch(part[start:stop], tables, radius, only_greater)
                if cap is not None and a.size:
                    a, b, dist, over = _nearest(a, b, dist, cap, self.tie_ranks)
                    saturated += over
                out_a.append(a)
                out_b.append(b)
                start = stop
        if not out_a:
            empty = np.zeros(0, dtype=np.int64)
            return empty, empty, empty, 0
        a_all, b_all = np.concatenate(out_a), np.concatenate(out_b)
        return a_all, b_all, hamming(self.codes[a_all], self.codes[b_all]), saturated

    def _ranges(self, z: int, ids: I64, masks: U64) -> tuple[I64, I64]:
        probes = self.keys[z][ids][:, None] ^ masks[None, :]
        return (
            np.searchsorted(self.sorted_keys[z], probes, side="left"),
            np.searchsorted(self.sorted_keys[z], probes, side="right"),
        )

    def _batch(
        self, ids: I64, tables: list[tuple[int, U64]], radius: int, only_greater: bool
    ) -> tuple[I64, I64, I64]:
        """Every verified pair of the queries `ids`, each pair once (several tables find the same pair)."""
        found = np.zeros(0, dtype=np.int64)  # pair keys a * n + b, sorted and unique
        for z, masks in tables:
            lo, hi = self._ranges(z, ids, masks)
            a, b = self._expand(ids, lo, hi, z)
            keep = a != b
            if only_greater:
                keep &= b > a
            a, b = a[keep], b[keep]
            if a.size:
                near = hamming(self.codes[a], self.codes[b]) <= radius
                found = np.unique(np.concatenate([found, a[near] * self.n + b[near]]))
        a_out, b_out = found // self.n, found % self.n
        return a_out, b_out, hamming(self.codes[a_out], self.codes[b_out])

    def _expand(self, ids: I64, lo: I64, hi: I64, z: int) -> tuple[I64, I64]:
        """The (query, bucket member) pairs of the probed ranges `lo:hi` of table z."""
        counts = (hi - lo).reshape(-1)
        total = int(counts.sum())
        if total == 0:
            empty = np.zeros(0, dtype=np.int64)
            return empty, empty
        rows = np.repeat(np.arange(len(ids)), hi.shape[1])  # the query of every flattened probe
        offsets = np.cumsum(counts) - counts
        position = np.repeat(lo.reshape(-1) - offsets, counts) + np.arange(total)
        return np.repeat(ids[rows], counts), self.order[z][position]
