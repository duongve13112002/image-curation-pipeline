"""Folder prototypes: per concept, the SUM of the image vectors of its distinct contents (float64) and their count. The
prototype of a folder is a direction, so the sum is enough; the leave-one-out cosine of an image subtracts the image
itself (`kernels.leave_one_out_cosine`). A content that appears twice in a folder (identical files, or the same file in
two decode shards) counts once, otherwise subtracting "itself" would leave its twin in the prototype.

Two passes, both reading shards concurrently: the first collects the distinct (concept, content) pairs from the
`files` rows and the embedded content ids (no vectors), the second adds the vectors of the pairs that are the first
occurrence of their key. Memory is 20 bytes per (concept, occurrence) for the first pass and `C x d` float64 for the
sums; neither assumes a dataset size (R-037), both grow with the data and are stated in the docs."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

from curation.storage import Storage

from .inputs import ShardRef, content_key, read_embeddings, read_files_rows

PAIR_DTYPE = np.dtype(
    [("o", "<i4"), ("k", "S16")]
)  # protocol-bound: concept ordinal and 128 bits of the content id


def _shard_pairs(
    store: Storage, ref: ShardRef, folder_to_ordinal: Mapping[str, int], dim: int
) -> tuple[np.ndarray, list[str]]:
    """The (ordinal, content key) pairs of one shard whose content has an embedding in it, and those content ids."""
    cids, _x = read_embeddings(store, ref, dim)
    embedded = set(cids)
    table = read_files_rows(store, ref)
    ords: list[int] = []
    keys: list[bytes] = []
    contents: list[str] = []
    for cid, folder, status in zip(
        table["content_id"].to_pylist(), table["folder"].to_pylist(), table["status"].to_pylist(), strict=True
    ):
        if status == "ok" and cid in embedded and folder in folder_to_ordinal:
            ords.append(folder_to_ordinal[folder])
            keys.append(content_key(cid))
            contents.append(cid)
    pairs = np.empty(len(ords), PAIR_DTYPE)
    pairs["o"] = ords
    pairs["k"] = keys
    return pairs, contents


def build_prototypes(
    store: Storage,
    refs: Sequence[ShardRef],
    folder_to_ordinal: Mapping[str, int],
    n_concepts: int,
    dim: int,
) -> tuple[np.ndarray, np.ndarray]:
    """(sums `(C, dim)` float64, counts `(C,)` int64) over the distinct contents of every concept."""
    first = store.map_reads(lambda r: _shard_pairs(store, r, folder_to_ordinal, dim), list(refs))
    sizes = [len(p) for p, _ in first]
    total = sum(sizes)
    sums = np.zeros((n_concepts, dim), np.float64)
    counts = np.zeros(n_concepts, np.int64)
    if total == 0:
        return sums, counts
    everything = np.concatenate([p for p, _ in first])
    _, first_index = np.unique(everything, return_index=True)  # the first occurrence of every distinct pair
    canonical = np.zeros(total, bool)
    canonical[first_index] = True
    counts += np.bincount(everything["o"][canonical], minlength=n_concepts).astype(np.int64)
    offsets = np.cumsum([0, *sizes])
    masks = [canonical[offsets[i] : offsets[i + 1]] for i in range(len(refs))]

    def partial(item: tuple[ShardRef, np.ndarray, np.ndarray, list[str]]) -> tuple[np.ndarray, np.ndarray]:
        ref, pairs, mask, contents = item
        if not mask.any():
            return np.zeros(0, np.int32), np.zeros((0, dim))
        cids, x = read_embeddings(store, ref, dim)
        row_of = {c: i for i, c in enumerate(cids)}
        rows = np.asarray([row_of[c] for c, keep in zip(contents, mask, strict=True) if keep], dtype=np.int64)
        ords = pairs["o"][mask]
        order = np.argsort(ords, kind="stable")
        ords, rows = ords[order], rows[order]
        uniq, starts = np.unique(ords, return_index=True)
        return uniq.astype(np.int32), np.add.reduceat(x[rows].astype(np.float64), starts, axis=0)

    items = [(ref, first[i][0], masks[i], first[i][1]) for i, ref in enumerate(refs)]
    for uniq, part in store.map_reads(partial, items):
        if len(uniq):
            sums[uniq] += part
    return sums, counts
