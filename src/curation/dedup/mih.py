"""Multi-index hashing: every pair of binary codes within a Hamming radius, exactly, without comparing all pairs.

Method (N134, Norouzi, Punjani and Fleet): the q-bit code is cut into `m` contiguous substrings; one table per
substring maps the substring's value to the nodes that hold it. Two codes within distance r share, in at least one
substring, a value within `r' = r // m` bits (Proposition 1), and with `r = m r' + a` it is enough to probe the first
`a + 1` substrings at radius `r'` and the others at `r' - 1` (Proposition 2; a negative radius skips the table). The
candidates of the probed buckets are then checked against the FULL Hamming distance, so the answer is the exact set
of pairs within r for any `m`; `m` only moves the cost (about `log2 n` bits per substring is the paper's heuristic,
and the profile fits it: `dedup.candidate_search.hash_chunks`).

A query batch is cut so that the candidates it expands never exceed `budget` entries (callers pass `block_rows ** 2`,
the same working-set unit as the exact search); one query with more candidates than that is still answered whole.
"""

from __future__ import annotations

from itertools import combinations
from math import comb

import numpy as np
from numpy.typing import NDArray

U8 = NDArray[np.uint8]
I64 = NDArray[np.int64]
U64 = NDArray[np.uint64]

KEY_BITS = 64  # protocol-bound: a bucket key is one unsigned 64-bit integer
MAX_PROBES = (
    1 << 22
)  # safety-bound: more probe masks per substring than this would exhaust memory; use more chunks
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
    masks = np.zeros(total, dtype=np.uint64)
    n = 1  # masks[0] = 0: the bucket itself
    for i in range(1, radius + 1):
        for bits in combinations(range(width), i):
            value = 0
            for bit in bits:
                value |= 1 << bit
            masks[n] = value
            n += 1
    _mask_cache[(width, radius)] = masks
    return masks


class MultiIndexHash:
    """Tables over `codes` (n rows of bytes); `query` answers radius searches for a set of rows of the same codes."""

    def __init__(self, codes: U8, chunks: int) -> None:
        if codes.ndim != 2 or codes.dtype != np.uint8:
            raise ValueError("codes must be a 2-d uint8 array (one row of bytes per code)")
        self.codes = codes
        self.n = int(codes.shape[0])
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
        ids = np.asarray(ids, dtype=np.int64)
        if radius < 0:
            raise ValueError("radius must be >= 0")
        found_a: list[I64] = []
        found_b: list[I64] = []
        radii = substring_radii(radius, len(self.bounds))
        for z, rz in enumerate(radii):
            if rz < 0:
                continue
            lo_bit, hi_bit = self.bounds[z]
            masks = probe_masks(hi_bit - lo_bit, rz)
            qkeys = self.keys[z][ids]
            probes = qkeys[:, None] ^ masks[None, :]
            lo = np.searchsorted(self.sorted_keys[z], probes, side="left")
            hi = np.searchsorted(self.sorted_keys[z], probes, side="right")
            per_query = (hi - lo).sum(axis=1)
            cum = np.cumsum(per_query)
            start = 0
            while start < len(ids):
                base = int(cum[start - 1]) if start else 0
                stop = max(int(np.searchsorted(cum, base + budget, side="right")), start + 1)
                a, b = self._expand(ids[start:stop], lo[start:stop], hi[start:stop], z)
                keep = a != b
                if only_greater:
                    keep &= b > a
                a, b = a[keep], b[keep]
                if a.size:
                    near = hamming(self.codes[a], self.codes[b]) <= radius
                    found_a.append(a[near])
                    found_b.append(b[near])
                start = stop
        if not found_a:
            empty = np.zeros(0, dtype=np.int64)
            return empty, empty, empty
        a_all, b_all = np.concatenate(found_a), np.concatenate(found_b)
        pair = np.unique(a_all * self.n + b_all)  # the same pair comes back from several substrings
        a_out, b_out = pair // self.n, pair % self.n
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
