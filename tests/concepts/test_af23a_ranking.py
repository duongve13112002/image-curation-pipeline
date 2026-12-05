"""Parity with the original stable full sort, including ties and padding."""

import numpy as np
import pyarrow as pa
import pytest

from curation.concepts.compute import _list_column
from curation.concepts.kernels import NumpyBackend, TorchBackend, _features_from_sorted


def test_partial_rank_matches_stable_full_sort():
    backend = NumpyBackend()
    scores = np.array([[3, 1, 3, 2, 1], [1, 1, 1, 1, 1], [0, -1, 2, 2, 4]], dtype=np.float32)
    cols = np.array([[0, 1, 2, 4, -1], [4, 1, 0, 3, -1], [3, 2, 4, 0, -1]])
    order = np.argsort(-scores, axis=1, kind="stable")
    for k in (0, 1, 3, 5):
        expected = _features_from_sorted(order, np.take_along_axis(scores, order, axis=1), cols, k)
        actual = backend.rank_features(np.eye(3, dtype=np.float32), [scores.T], cols, k)
        for observed, old in zip(
            (actual.topk_idx, actual.topk_val, actual.col_val, actual.col_pos, actual.col_next),
            expected,
            strict=True,
        ):
            np.testing.assert_equal(observed, old)


def test_torch_partial_rank_matches_stable_full_sort_and_only_sorts_selected(monkeypatch):
    torch = pytest.importorskip("torch")
    backend = TorchBackend("cpu")
    scores = np.array([[3, 1, 3, 2, 1], [1, 1, 1, 1, 1]], dtype=np.float32)
    cols = np.array([[0, 1, 2, 4, -1], [4, 1, 0, 3, -1]])
    order = np.argsort(-scores, axis=1, kind="stable")
    sizes = []
    original = torch.sort

    def counted(values, *args, **kwargs):
        sizes.append(values.shape[-1])
        return original(values, *args, **kwargs)

    monkeypatch.setattr(torch, "sort", counted)
    expected = _features_from_sorted(order, np.take_along_axis(scores, order, axis=1), cols, 3)
    actual = backend.rank_features(np.eye(2, dtype=np.float32), backend.prepare([scores.T]), cols, 3)
    assert sizes == [3]
    for observed, old in zip(
        (actual.topk_idx, actual.topk_val, actual.col_val, actual.col_pos, actual.col_next),
        expected,
        strict=True,
    ):
        np.testing.assert_equal(observed, old)


def test_batched_nullable_lists_match_serial_conversion():
    values = np.array([1.0, np.nan, -2.0, np.nan], dtype=np.float32)
    counts = np.array([2, 0, 2])
    actual = _list_column(values, counts, pa.float32(), nullable=True).to_pylist()
    expected = [[1.0, None], [], [-2.0, None]]
    assert actual == expected
