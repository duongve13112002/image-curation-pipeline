"""T-AF-15-D1: `FaissIndex` computes `_path_ranks` once at construction and reuses it across searches."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from numpy.typing import NDArray

import curation.dedup.search as search_mod
from curation.dedup.corpus import Corpus
from curation.dedup.search import FaissIndex, make_searcher
from dd_helpers import DIM, make_raw, settings_of


class FakeIndex:
    """TEST DOUBLE of a faiss index supporting `train`, `add`, and inner-product `search`."""

    def __init__(self) -> None:
        self.is_trained = False
        self.nprobe: int | None = None
        self._vectors: list[NDArray[np.float32]] = []

    def train(self, x: Any) -> None:
        self.is_trained = True

    def add(self, x: Any) -> None:
        self._vectors.append(np.asarray(x, dtype=np.float32).copy())

    def search(self, x: Any, k: int) -> tuple[NDArray[np.float32], NDArray[np.int64]]:
        q = np.asarray(x, dtype=np.float32)
        if not self._vectors:
            return (
                np.full((q.shape[0], k), -np.inf, dtype=np.float32),
                np.full((q.shape[0], k), -1, dtype=np.int64),
            )
        matrix = np.concatenate(self._vectors, axis=0)
        sims = (q @ matrix.T).astype(np.float32)
        kk = min(k, matrix.shape[0])
        order = np.argsort(-sims, axis=1, kind="stable")[:, :kk]
        scores = np.take_along_axis(sims, order, axis=1).astype(np.float32)
        ids = order.astype(np.int64)
        if kk < k:
            pad = k - kk
            scores = np.pad(scores, ((0, 0), (0, pad)), constant_values=-np.inf).astype(np.float32)
            ids = np.pad(ids, ((0, 0), (0, pad)), constant_values=-1).astype(np.int64)
        return scores, ids


class FakeFaiss:
    """TEST DOUBLE of the faiss module on CPU."""

    METRIC_INNER_PRODUCT = 0

    def __init__(self) -> None:
        class ParameterSpace:
            def set_index_parameter(self, index: FakeIndex, name: str, value: int) -> None:
                index.nprobe = value

        self.ParameterSpace = ParameterSpace

    def index_factory(self, dim: int, spec: str, metric: int) -> FakeIndex:
        return FakeIndex()


def corpus_of(n: int) -> Corpus:
    rng = np.random.default_rng(0)
    items = []
    for i in range(n):
        v = rng.standard_normal(DIM).astype(np.float32)
        items.append((f"sha256:{i:03d}", np.zeros(18, dtype=np.uint8) + i % 251, v / np.linalg.norm(v), 1))
    corpus = Corpus(make_raw(items))
    corpus.apply_mean(np.zeros(DIM), 8)
    return corpus


def duplicate_tie_corpus() -> Corpus:
    """Corpus with duplicate descriptors at nodes 1 (`z_dup.jpg`) and 6 (`a_dup.jpg`)."""
    rng = np.random.default_rng(1)
    q_vec = rng.standard_normal(DIM).astype(np.float32)
    q_vec = q_vec / np.linalg.norm(q_vec)
    dup_vec = (q_vec * 0.9 + rng.standard_normal(DIM).astype(np.float32) * 0.1).astype(np.float32)
    dup_vec = dup_vec / np.linalg.norm(dup_vec)

    def other_vec(i: int) -> NDArray[np.float32]:
        v = -q_vec if i == 0 else rng.standard_normal(DIM).astype(np.float32)
        return (v / np.linalg.norm(v)).astype(np.float32)

    items = [
        ("sha256:m_q", np.zeros(18, dtype=np.uint8), q_vec, 1),
        ("sha256:z_dup", np.zeros(18, dtype=np.uint8) + 1, dup_vec, 1),
        ("sha256:b_0", np.zeros(18, dtype=np.uint8) + 2, other_vec(0), 1),
        ("sha256:c_1", np.zeros(18, dtype=np.uint8) + 3, other_vec(1), 1),
        ("sha256:d_2", np.zeros(18, dtype=np.uint8) + 4, other_vec(2), 1),
        ("sha256:e_3", np.zeros(18, dtype=np.uint8) + 5, other_vec(3), 1),
        ("sha256:a_dup", np.zeros(18, dtype=np.uint8) + 6, dup_vec, 1),
        ("sha256:f_4", np.zeros(18, dtype=np.uint8) + 7, other_vec(4), 1),
    ]
    corpus = Corpus(make_raw(items))
    corpus.apply_mean(np.zeros(DIM), 8)
    return corpus


@pytest.fixture
def use_faiss(monkeypatch: pytest.MonkeyPatch) -> Any:
    def install(fake: FakeFaiss) -> FakeFaiss:
        monkeypatch.setitem(sys.modules, "faiss", fake)
        return fake

    return install


def test_faiss_computes_path_ranks_once_per_index(
    root: Path, use_faiss: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_faiss(FakeFaiss())
    corpus = corpus_of(20)
    settings = settings_of(root, **{"dedup.candidate_search.exact_below_occurrences": 0})
    calls = 0
    original = search_mod._path_ranks

    def counting(target: Corpus) -> Any:
        nonlocal calls
        calls += 1
        return original(target)

    monkeypatch.setattr(search_mod, "_path_ranks", counting)
    index = make_searcher(corpus, corpus.ok_nodes, settings)
    assert isinstance(index, FaissIndex)
    assert calls == 1

    index.search(corpus.ok_nodes[:5], 4)
    index.search(corpus.ok_nodes[5:10], 4)
    index.search(corpus.ok_nodes[10:15], 4)
    assert calls == 1


@pytest.mark.parametrize("with_ties", [False, True])
def test_faiss_search_matches_per_call_ranks_and_repeats_identically(
    root: Path, use_faiss: Any, with_ties: bool
) -> None:
    use_faiss(FakeFaiss())
    corpus = duplicate_tie_corpus() if with_ties else corpus_of(20)
    settings = settings_of(root, **{"dedup.candidate_search.exact_below_occurrences": 0})
    index = make_searcher(corpus, corpus.ok_nodes, settings)
    assert isinstance(index, FaissIndex)

    queries = corpus.ok_nodes[:3]
    other_queries = corpus.ok_nodes[3:6]
    scores_before, ids_before = index.search(queries, 4)
    _ = index.search(other_queries, 4)
    scores_after, ids_after = index.search(queries, 4)

    assert scores_before.tobytes() == scores_after.tobytes()
    assert ids_before.tobytes() == ids_after.tobytes()

    if with_ties:
        row0 = ids_before[0].tolist()
        assert row0.index(6) < row0.index(1)

    per_call_index = make_searcher(corpus, corpus.ok_nodes, settings)
    assert isinstance(per_call_index, FaissIndex)
    # Compute ranks freshly via `_path_ranks` before calling `search` and compare byte-for-byte.
    per_call_index.ranks = search_mod._path_ranks(corpus)
    scores_ref, ids_ref = per_call_index.search(queries, 4)
    assert scores_before.tobytes() == scores_ref.tobytes()
    assert ids_before.tobytes() == ids_ref.tobytes()
