"""Corpus centering of the SSCD descriptors (decision 120, N002): subtract the mean descriptor of the whole corpus and
L2-normalise again. S2 stores the L2-normalised raw descriptor in float16; every dot product here runs in float32 from
those values (the float16 collapse of decision 132 was in the model, not in storage), and the mean accumulates in
float64 over blocks, so its value does not depend on the block size."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

F16 = NDArray[np.float16]
F32 = NDArray[np.float32]
F64 = NDArray[np.float64]

# safety-bound: a descriptor within one float32 epsilon of the corpus mean has no direction left after centering;
# dividing by its norm would amplify rounding noise, so it is treated as having no embedding (counted and reported)
DEGENERATE_NORM = float(np.finfo(np.float32).eps)


def corpus_mean(vectors: F16, block_rows: int) -> F64:
    """Mean of the rows of `vectors`, summed in float64 block by block. Refuses an empty matrix."""
    if vectors.ndim != 2 or vectors.shape[0] == 0:
        raise ValueError("the corpus has no descriptor to average")
    total = np.zeros(vectors.shape[1], dtype=np.float64)
    for lo in range(0, vectors.shape[0], block_rows):
        total += vectors[lo : lo + block_rows].astype(np.float64).sum(axis=0)
    mean: F64 = total / vectors.shape[0]
    return mean


def centered_norms(vectors: F16, mean: F32, block_rows: int) -> F32:
    """Norm of every row after subtracting `mean` (before re-normalising)."""
    out = np.empty(vectors.shape[0], dtype=np.float32)
    for lo in range(0, vectors.shape[0], block_rows):
        out[lo : lo + block_rows] = np.linalg.norm(
            vectors[lo : lo + block_rows].astype(np.float32) - mean, axis=1
        )
    return out


def center_normalise(block: F16, mean: F32) -> F32:
    """`(x - mean) / |x - mean|` for each row, in float32; a degenerate row gives zeros, never NaN."""
    x = block.astype(np.float32) - mean
    norm = np.linalg.norm(x, axis=1, keepdims=True)
    safe = np.where(norm > DEGENERATE_NORM, norm, np.float32(1.0))
    out: F32 = np.where(norm > DEGENERATE_NORM, x / safe, np.float32(0.0)).astype(np.float32)
    return out
