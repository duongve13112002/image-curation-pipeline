"""Canonical concept pairs from the neighbour lists: one row per unordered pair {a, b}, stored with a < b (the concept
ordinal), whichever side found it. A pair found from both sides is asked once (PM answer 2, T-010)."""

from __future__ import annotations

import numpy as np
import pyarrow as pa

from .neighbors import F32, I64, NO_NODE

PAIRS_SCHEMA = pa.schema(
    [
        pa.field("a", pa.int32(), nullable=False),  # the lower concept ordinal
        pa.field("b", pa.int32(), nullable=False),
        pa.field("cosine", pa.float32(), nullable=False),  # exact, recomputed from the unit text vectors
        pa.field("rank_a", pa.int32()),  # 1-based rank of b among a's neighbours; null when a did not find b
        pa.field("rank_b", pa.int32()),  # 1-based rank of a among b's neighbours; null when b did not find a
        pa.field("stage_hash", pa.string(), nullable=False),
    ]
)


def canonical_pairs(vectors: F32, ids: I64, stage_hash: str, chunk_rows: int) -> pa.Table:
    """The pair table of `ids` (shape (C, k), best neighbour first, `NO_NODE` padding). `chunk_rows` bounds how many
    pairs are rescored at once."""
    n, k = ids.shape
    rows = np.repeat(np.arange(n, dtype=np.int64), k)
    cols = ids.reshape(-1)
    ranks = np.tile(np.arange(1, k + 1, dtype=np.int32), n)
    keep = cols != NO_NODE
    rows, cols, ranks = rows[keep], cols[keep], ranks[keep]
    lo, hi = np.minimum(rows, cols), np.maximum(rows, cols)
    from_lower = rows == lo  # the finder is the lower ordinal: it is `a`, and it ranked `b`
    key = lo * n + hi  # sorts like (a, b)
    unique, inverse = np.unique(key, return_inverse=True)
    m = len(unique)
    rank_a = np.zeros(m, dtype=np.int32)
    rank_b = np.zeros(m, dtype=np.int32)  # 0: not found from that side
    rank_a[inverse[from_lower]] = ranks[from_lower]
    rank_b[inverse[~from_lower]] = ranks[~from_lower]
    a, b = unique // max(n, 1), unique % max(n, 1)
    cosine = np.empty(m, dtype=np.float32)
    step = max(1, chunk_rows)
    for start in range(0, m, step):
        sl = slice(start, start + step)
        cosine[sl] = np.einsum("pd,pd->p", vectors[a[sl]], vectors[b[sl]])
    return pa.table(
        {
            "a": pa.array(a, pa.int32()),
            "b": pa.array(b, pa.int32()),
            "cosine": pa.array(cosine, pa.float32()),
            "rank_a": pa.array(rank_a, pa.int32(), mask=rank_a == 0),
            "rank_b": pa.array(rank_b, pa.int32(), mask=rank_b == 0),
            "stage_hash": [stage_hash] * m,
        },
        schema=PAIRS_SCHEMA,
    )
