"""F-059, R-031: tied exact neighbours must not change with the runtime block size."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from curation.dedup import search
from curation.dedup.clusters import _approximate_medoid
from curation.dedup.corpus import Corpus, RawInputs
from curation.dedup.search import NumpyExact, TorchExact


def test_search_import_origin():
    assert Path(search.__file__).resolve() == Path("src/curation/dedup/search.py").resolve()


def make_corpus(vectors, names):
    n = len(names)
    raw = RawInputs(
        names,
        np.zeros((n, 18), np.uint8),
        np.ones(n, np.int64),
        names,
        names,
        [None] * n,
        [None] * n,
        names,
        np.asarray(vectors, np.float16),
    )
    corpus = Corpus(raw)
    corpus.apply_mean(np.zeros(raw.vectors.shape[1], np.float64), 2)
    return corpus


@pytest.mark.parametrize("seed", range(12))
def test_ann_identical_candidates_use_canonical_score(seed):
    rng = np.random.default_rng(seed)
    q, same, other = rng.normal(size=(3, 384))
    corpus = make_corpus([q, same, same, other], ["q", "a", "z", "other"])
    for order in ([2, 3, 1], [1, 3, 2]):
        by_node = {1: np.float32(0.4), 2: np.float32(0.40000004), 3: np.float32(-0.2)}
        index = search.FaissIndex.__new__(search.FaissIndex)
        index.corpus, index.space = corpus, np.arange(4, dtype=np.int64)
        index.ranks = search._path_ranks(corpus)
        index.index = SimpleNamespace(
            search=lambda *args, by_node=by_node, order=order: (
                np.array([[by_node[n] for n in order]], np.float32),
                np.array([order], np.int64),
            )
        )
        scores, ids = index.search(np.array([0], np.int64), 3)
        assert list(ids[0]) == [1, 2, 3]
        assert scores[0, 0] == scores[0, 1] == by_node[1]


@pytest.mark.parametrize("use_torch", [False, True])
def test_no_duplicate_scores_are_head_block_matmul(use_torch):
    rng = np.random.default_rng(44)
    corpus = make_corpus(rng.normal(size=(7, 384)), [str(i) for i in range(7)])
    queries, space, width = np.array([0, 1], np.int64), np.arange(2, 7, dtype=np.int64), 2
    if use_torch:
        torch = pytest.importorskip("torch", reason="torch is an optional GPU-profile dependency")

        q = torch.from_numpy(corpus.centered(queries))
        raw = np.concatenate(
            [
                (q @ torch.from_numpy(corpus.centered(space[i : i + width])).T).numpy()
                for i in range(0, len(space), width)
            ],
            axis=1,
        )
        engine = TorchExact(corpus, space, width, "cpu")
    else:
        q = corpus.centered(queries)
        raw = np.concatenate(
            [q @ corpus.centered(space[i : i + width]).T for i in range(0, len(space), width)], axis=1
        )
        engine = NumpyExact(corpus, space, width)
    scores, ids = engine.search(queries, len(space))
    for row in range(len(queries)):
        expected = raw[row, [int(np.flatnonzero(space == node)[0]) for node in ids[row]]]
        assert scores[row].tobytes() == expected.tobytes()


@pytest.mark.parametrize("seed", range(12))
@pytest.mark.parametrize("zero", [False, True])
def test_medoid_identity_and_zero_centroid_permutations(seed, zero):
    rng = np.random.default_rng(seed)
    vector = rng.normal(size=384).astype(np.float16)
    vectors = [vector, -vector] if zero else [vector, vector, rng.normal(size=384)]
    names = ["z", "a"] if zero else ["z", "a", "m"]
    corpus = make_corpus(vectors, names)
    nodes = np.arange(len(names), dtype=np.int64)
    for width in (1, len(nodes)):
        forward = _approximate_medoid(corpus, nodes, width)
        backward = _approximate_medoid(corpus, nodes[::-1], width)
        np.testing.assert_array_equal(forward, backward)
        if zero:
            np.testing.assert_array_equal(forward, corpus.centered(np.array([1], np.int64))[0])


@pytest.mark.parametrize("seed", range(12))
@pytest.mark.parametrize("torch", [False, True])
def test_identical_candidates_keep_path_order_across_blocks(seed, torch):
    if torch:
        pytest.importorskip("torch", reason="torch is an optional GPU-profile dependency")
    rng = np.random.default_rng(seed)
    query, same, other = rng.normal(size=(3, 384))
    names = ["query", "a.jpg", "z.jpg", "other"]
    raw = RawInputs(
        names,
        np.zeros((4, 18), np.uint8),
        np.ones(4, np.int64),
        names,
        names,
        [None] * 4,
        [None] * 4,
        names,
        np.array([query, same, same, other], np.float16),
    )
    corpus = Corpus(raw)
    corpus.apply_mean(np.zeros(384, np.float64), 2)
    for order in ([1, 3, 2], [2, 3, 1]):
        for width in (1, 2, 3):
            args = (corpus, np.array(order, np.int64), width)
            engine = TorchExact(*args, "cpu") if torch else NumpyExact(*args)
            scores, nodes = engine.search(np.array([0], np.int64), 3)
            same_nodes = [int(i) for i in nodes[0] if i in (1, 2)]
            assert same_nodes == [1, 2]
            positions = [list(nodes[0]).index(i) for i in (1, 2)]
            assert scores[0, positions[0]] == scores[0, positions[1]]


def test_ties_independent_of_block_size(tmp_path):
    n = 20
    ids = [f"id{i:02}" for i in range(n)]
    raw = RawInputs(
        ids,
        np.zeros((n, 18), np.uint8),
        np.ones(n, np.int64),
        ids,
        ids,
        [None] * n,
        [None] * n,
        ids,
        np.tile(np.array([[1, 0]], np.float16), (n, 1)),
    )
    corpus = Corpus(raw)
    corpus.apply_mean(np.zeros(2, np.float64), 4)
    nodes = np.arange(n, dtype=np.int64)
    a = NumpyExact(corpus, nodes, 4).search(nodes, 3)[1]
    b = NumpyExact(corpus, nodes, 20).search(nodes, 3)[1]
    assert all(set(x) == set(y) for x, y in zip(a, b, strict=True))


def test_medoid_tie_independent_of_input_order(tmp_path):
    ids = ["a", "b"]
    vectors = np.array([[1, 0], [0, 1]], dtype=np.float16)

    def medoid(order):
        names = [ids[i] for i in order]
        raw = RawInputs(
            names,
            np.zeros((2, 18), np.uint8),
            np.ones(2, np.int64),
            names,
            names,
            [None] * 2,
            [None] * 2,
            names,
            vectors[order],
        )
        corpus = Corpus(raw)
        corpus.apply_mean(np.zeros(2, np.float64), 2)
        return _approximate_medoid(corpus, np.arange(2, dtype=np.int64), 2)

    assert np.array_equal(medoid([0, 1]), medoid([1, 0]))
