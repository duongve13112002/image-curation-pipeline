"""PF-003, R-033: ranking a small top-k must not sort every candidate."""

import numpy as np

from curation.concepts.kernels import NumpyBackend


def test_ranking_avoids_full_sort(tmp_path, monkeypatch):
    backend = NumpyBackend()
    original = np.argsort
    sizes = []

    def observed(a, *args, **kwargs):
        sizes.append(a.shape[-1])
        return original(a, *args, **kwargs)

    monkeypatch.setattr(np, "argsort", observed)
    result = backend.rank_features(
        np.array([[1.0]], np.float32),
        backend.prepare([np.arange(100, dtype=np.float32).reshape(-1, 1)]),
        np.array([[0]]),
        2,
    )
    assert result.topk_idx.tolist() == [[99, 98]]
    assert not sizes or max(sizes) < 100
