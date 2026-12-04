"""PF-007, R-037: pair encoding must preserve node IDs beyond signed int64 products."""

from types import SimpleNamespace
from typing import Any

import numpy as np
import pyarrow as pa
import pytest

from curation.dedup import audit, run
from curation.dedup.mih import MultiIndexHash
from curation.dedup.pairs import compute_block
from curation.dedup.tables import CENTER_STAGE, CENTERING_FILE, NODES_FILE


def test_audit_sparse_large_ids_keep_order_and_channels(monkeypatch: pytest.MonkeyPatch) -> None:
    n = 4_000_000_000
    pairs = pa.table(
        {
            "a": [n - 2, 0, n - 2],
            "b": [n - 1, 1, n - 1],
            "phash_dist": [2, 1, 9],
            "sscd_cos": [0.8, 0.9, 0.1],
            "via": [1, 1, 2],
        }
    )

    class Nodes:
        def take(self, indexes: Any) -> pa.Table:
            ids = indexes.to_pylist()
            return pa.table(
                {
                    "content_id": [str(i) for i in ids],
                    "first_source_id": ["s"] * len(ids),
                    "first_relative_path": [str(i) for i in ids],
                    "n_occurrences": [1] * len(ids),
                    "thumb_shard": ["t"] * len(ids),
                    "thumb_offset": ids,
                }
            )

    center = SimpleNamespace(attempt_id="c")
    state = SimpleNamespace(input_digest="digest", stage_hash="hash")

    class Store:
        def read_state(self, stage: Any, shard: Any) -> Any:
            return center if stage == CENTER_STAGE else state

        def read_table(self, obj: Any, key: Any) -> Any:
            if key == CENTERING_FILE:
                return pa.table({"nodes": [n], "searchable": [0]})
            return Nodes() if key == NODES_FILE else pairs

    monkeypatch.setattr(audit, "key_of", lambda obj, key: key)
    monkeypatch.setattr(audit, "digest_of", lambda *args: "digest")
    monkeypatch.setattr(audit, "pairs_hash", lambda *args, **kwargs: "hash")
    monkeypatch.setattr(audit, "is_approximate", lambda *args: False)
    settings: Any = SimpleNamespace(block_rows=n, crop_enabled=False)
    result = audit.read_audit(Store(), settings).to_pydict()  # type: ignore[arg-type]
    assert result["a_content_id"] == ["0", str(n - 2)]
    assert result["b_content_id"] == ["1", str(n - 1)]
    assert result["via"] == [1, 3]
    assert result["phash_dist"] == [1, 2]


def test_large_node_ids_do_not_overflow() -> None:
    n = 4_000_000_000
    a, b = n - 2, n - 1

    # test double: sparse virtual corpus avoids allocating billions of descriptors.
    class SparseArray:
        def __getitem__(self, indexes: Any) -> Any:
            indexes = np.asarray(indexes)
            assert np.all((indexes >= 0) & (indexes < n)), indexes
            return np.ones(indexes.shape, dtype=np.int64)

    class SparseHashes(SparseArray):
        def __getitem__(self, indexes: Any) -> Any:
            indexes = np.asarray(indexes)
            assert np.all((indexes >= 0) & (indexes < n)), indexes
            return np.zeros((*indexes.shape, 1), dtype=np.uint8)

    # test double: supply an already discovered pair to the real pair merger.
    class HashIndex:
        def query_capped(self, *args: Any, **kwargs: Any) -> Any:
            return np.array([a], dtype=np.int64), np.array([b], dtype=np.int64), None, 0

    corpus: Any = SimpleNamespace(n=n, status=SparseArray(), phash=SparseHashes())
    settings: Any = SimpleNamespace(block_rows=2, start_phash_hamming_max=1, hash_k=1, crop_enabled=False)
    index: Any = HashIndex()
    result = compute_block(corpus, np.array([a], np.int64), index, None, settings)
    assert (result.a.tolist(), result.b.tolist()) == ([a], [b])


def test_hash_batch_large_ids_matches_ordered_pair_set(monkeypatch: pytest.MonkeyPatch) -> None:
    n = 4_000_000_000
    a = np.array([n - 2, n - 2, n - 1], dtype=np.int64)
    b = np.array([n - 1, n - 1, n - 2], dtype=np.int64)

    class SparseHashes:
        def __getitem__(self, indexes: Any) -> Any:
            return np.zeros((len(indexes), 1), dtype=np.uint8)

    index: Any = object.__new__(MultiIndexHash)
    index.n = n
    index.codes = SparseHashes()
    monkeypatch.setattr(index, "_ranges", lambda *args: (None, None))
    monkeypatch.setattr(index, "_expand", lambda *args: (a, b))
    got = index._batch(np.array([n - 2]), [(0, np.array([0], dtype=np.uint64))], 0, False)
    assert list(zip(got[0], got[1], strict=True)) == sorted(set(zip(a, b, strict=True)))


def test_cross_shard_large_pair_dedup_keeps_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    n = 4_000_000_000

    class Column:
        def __init__(self, data: Any) -> None:
            self.data = np.asarray(data)

        def to_numpy(self, **kwargs: Any) -> Any:
            return self.data

    class Store:
        def read_table(self, state: Any, key: Any) -> Any:
            return {
                name: Column(values)
                for name, values in {
                    "a": [n - 2, n - 2, 0],
                    "b": [n - 1, n - 1, 1],
                    "phash_dist": [0, 0, 0],
                    "sscd_cos": [1.0, 1.0, 1.0],
                    "via": [1, 2, 1],
                }.items()
            }

        def read_listed(self, state: Any, key: Any) -> bytes:
            return b'{"saturated":0,"hash_saturated":0,"queries":1,"hash_queries":1,"engine":"test"}'

    class Union:
        def __init__(self, nodes: int) -> None:
            pass

        def union_batch(self, a: Any, b: Any) -> None:
            pass

        def labels(self) -> Any:
            return np.array([], dtype=np.int64)

    monkeypatch.setattr(run, "UnionFind", Union)
    monkeypatch.setattr(run, "key_of", lambda *args: "key")
    monkeypatch.setattr(
        run, "edge_masks", lambda d, c, t: (np.ones(len(d), dtype=bool), np.zeros(len(d), dtype=bool))
    )
    monkeypatch.setattr(run, "crop_mask", lambda c, s, near, *args: np.zeros(len(c), dtype=bool))
    worker: Any = object.__new__(run._Run)
    worker.s = SimpleNamespace(crop_enabled=False)
    worker.store = Store()
    worker.pair_states = [object()]
    thresholds: Any = SimpleNamespace(crop_sscd_cosine_min=None, crop_semantic_cosine_min=None)
    a, b, _, _, via, *_ = worker._read_pairs(n, thresholds)
    assert (a.tolist(), b.tolist(), via.tolist()) == ([0, n - 2], [1, n - 1], [1, 3])
