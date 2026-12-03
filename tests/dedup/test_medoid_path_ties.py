from pathlib import Path

import numpy as np
import pytest

from curation.dedup import clusters
from curation.dedup.clusters import _approximate_medoid
from curation.dedup.corpus import Corpus, RawInputs
from curation.dedup.errors import DedupInputError
from curation.dedup.mih import MultiIndexHash
from curation.dedup.search import NumpyExact, TorchExact


@pytest.mark.parametrize("vectors", [[[1, 0], [0, 1]], [[1, 0], [-1, 0]]])
@pytest.mark.parametrize("block_rows", [1, 2])
def test_medoid_tie_uses_smallest_occurrence_path(vectors, block_rows):
    assert Path(clusters.__file__).resolve() == Path("src/curation/dedup/clusters.py").resolve()
    names = ["a", "b"]
    raw = RawInputs(
        names,
        np.zeros((2, 18), np.uint8),
        np.ones(2, np.int64),
        names,
        ["z", "a"],
        [None, None],
        [None, None],
        names,
        np.asarray(vectors, np.float16),
        min_path=["a", "z"],
    )
    corpus = Corpus(raw)
    corpus.apply_mean(np.zeros(2, np.float64), block_rows)
    for nodes in ([0, 1], [1, 0]):
        selected = _approximate_medoid(corpus, np.asarray(nodes, np.int64), block_rows)
        np.testing.assert_array_equal(selected, np.array(vectors[0], np.float32))


def test_custom_provider_with_multiple_occurrences_needs_minimum_paths():
    raw = RawInputs(
        ["id"],
        np.zeros((1, 18), np.uint8),
        np.array([2]),
        ["s"],
        ["z"],
        [None],
        [None],
        ["id"],
        np.array([[1, 0]], np.float16),
    )
    with pytest.raises(DedupInputError, match="minimum occurrence paths"):
        Corpus(raw)


@pytest.mark.parametrize("engine", ["numpy", "torch"])
def test_equal_neighbors_choose_paths_independent_of_input_order(engine):
    if engine == "torch":
        pytest.importorskip("torch", reason="torch is an optional GPU-profile dependency")
    names = ["z", "a", "m"]
    raw = RawInputs(
        names,
        np.zeros((3, 18), np.uint8),
        np.ones(3, np.int64),
        names,
        names,
        [None] * 3,
        [None] * 3,
        names,
        np.tile([[1, 0]], (3, 1)).astype(np.float16),
    )
    corpus = Corpus(raw)
    corpus.apply_mean(np.zeros(2, np.float64), 2)
    for nodes in ([0, 1, 2], [2, 1, 0]):
        space = np.array(nodes, dtype=np.int64)
        search = NumpyExact(corpus, space, 2) if engine == "numpy" else TorchExact(corpus, space, 2, "cpu")
        _, ids = search.search(np.array([0], dtype=np.int64), 2)
        assert [names[i] for i in ids[0]] == ["a", "m"]


def test_capped_hash_ties_follow_path_rank_when_nodes_permute():
    for names in (["z", "a", "m"], ["m", "z", "a"]):
        ranks = np.array([sorted(names).index(name) for name in names], dtype=np.int64)
        index = MultiIndexHash(np.zeros((3, 2), np.uint8), 2, tie_ranks=ranks)
        query = np.array([names.index("z")], dtype=np.int64)
        _, neighbors, _, _ = index.query_capped(query, 0, budget=10, cap=1)
        assert [names[i] for i in neighbors] == ["a"]
