"""Routing is indexed on both sides of the cutoff and enters resume identity."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from curation.concepts.refscores import ReferenceSearch, ReferenceSet
from curation.concepts.settings import ReferenceAnnSettings
from curation.concepts.tree import neighbors
from curation.concepts.tree.plan import pairs_stage_hash
from curation.concepts.tree.settings import SearchSettings, TreeSettings


def test_tree_route_changes_stage_identity_and_uses_index(monkeypatch: pytest.MonkeyPatch) -> None:
    search = SearchSettings("faiss", 5, 3, "IVF2,Flat", 1, 4)
    tree = TreeSettings(1, ("parent", "child"), "role", False, search, 2, 2, 0)
    settings: Any = SimpleNamespace(text=SimpleNamespace(identity=lambda: {}))
    seen: list[bool] = []

    def indexed(vectors: Any, k: int, config: Any, *, bounded_queries: bool = False) -> Any:
        seen.append(bounded_queries)
        return np.zeros((len(vectors), k)), np.zeros((len(vectors), k), dtype=np.int64)

    monkeypatch.setattr(neighbors, "approximate_neighbors", indexed)
    vec = np.eye(4, dtype=np.float32)
    low = neighbors.find_neighbors(vec, tree)[2]
    other = replace(tree, search=replace(search, exact_below_concepts=3))
    high = neighbors.find_neighbors(vec, other)[2]
    assert seen == [True, False]
    assert low != high
    assert pairs_stage_hash(settings, tree, 4) != pairs_stage_hash(settings, other, 4)


def test_reference_route_changes_identity_and_calls_index(monkeypatch: pytest.MonkeyPatch) -> None:
    refs = ReferenceSet.build([0, 1], [0, 0], ["r0", "r1"], np.eye(2), 2)
    ann = ReferenceAnnSettings(1, 3, "IVF2,Flat", 1, 2)
    seen: list[int] = []

    def indexed(self: ReferenceSearch, xs: Any, ids: Any, block: int) -> list[np.ndarray]:
        seen.append(block)
        return [np.array([0], dtype=np.int64) for _ in ids]

    monkeypatch.setattr(ReferenceSearch, "_faiss", indexed)
    ReferenceSearch(refs, ann).nearest(np.eye(2), ["i0", "i1"], 4)
    changed = replace(ann, exact_below_references=1)
    ReferenceSearch(refs, changed).nearest(np.eye(2), ["i0", "i1"], 4)
    assert seen == [3, 4]
    assert ann.engine_name(2) != changed.engine_name(2)


def test_single_reference_needs_no_index_and_excludes_own_content(monkeypatch: pytest.MonkeyPatch) -> None:
    refs = ReferenceSet.build([0], [0], ["r0"], np.ones((1, 2)), 2)
    ann = ReferenceAnnSettings(1, 3, "IVF2,Flat", 1, 2)

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("a single reference requires no search")

    monkeypatch.setattr(ReferenceSearch, "_faiss", forbidden)
    result = ReferenceSearch(refs, ann).nearest(np.ones((2, 2)), ["r0", "other"], 4)
    assert [row.tolist() for row in result] == [[], [0]]


def test_tree_configured_batch_width_reaches_index(monkeypatch: pytest.MonkeyPatch) -> None:
    batches: list[int] = []

    class Index:
        is_trained = True

        def add(self, vectors: Any) -> None:
            pass

        def search(self, vectors: Any, k: int) -> Any:
            batches.append(len(vectors))
            return np.zeros((len(vectors), k)), np.zeros((len(vectors), k), dtype=np.int64)

    class Parameters:
        def set_index_parameter(self, index: Any, name: str, value: int) -> None:
            pass

    faiss: Any = SimpleNamespace(
        index_factory=lambda *args: Index(), METRIC_INNER_PRODUCT=0, ParameterSpace=Parameters
    )
    monkeypatch.setattr(neighbors, "_import_faiss", lambda: faiss)
    vectors = np.eye(4, dtype=np.float32)
    search = SearchSettings("faiss", 3, 2, "IVF2,Flat", 1, 4)
    neighbors.approximate_neighbors(vectors, 1, search, bounded_queries=True)
    assert batches == [2, 2]
    batches.clear()
    neighbors.approximate_neighbors(vectors, 1, replace(search, block_rows=4), bounded_queries=True)
    assert batches == [3, 1]


@pytest.mark.parametrize("field,value", [("index_factory", "IVF4,Flat"), ("nprobe", 2), ("train_rows", 6)])
def test_reference_index_overrides_reach_identity(field: str, value: Any) -> None:
    ann = ReferenceAnnSettings(1, 3, "IVF2,Flat", 1, 4)
    assert replace(ann, **{field: value}).engine_name(2) != ann.engine_name(2)


def test_reference_neighbor_override_changes_result_count(monkeypatch: pytest.MonkeyPatch) -> None:
    refs = ReferenceSet.build([0, 1, 2], [0, 0, 0], ["r0", "r1", "r2"], np.eye(3), 3)
    ann = ReferenceAnnSettings(1, 4, "IVF2,Flat", 1, 4)

    def indexed(self: ReferenceSearch, xs: Any, ids: Any, block: int) -> list[np.ndarray]:
        return [np.arange(3, dtype=np.int64) for _ in ids]

    monkeypatch.setattr(ReferenceSearch, "_faiss", indexed)
    one = ReferenceSearch(refs, ann).nearest(np.ones((1, 3)), ["image"], 3)
    two = ReferenceSearch(refs, replace(ann, neighbors=2)).nearest(np.ones((1, 3)), ["image"], 3)
    assert len(one[0]) == 1 and len(two[0]) == 2
