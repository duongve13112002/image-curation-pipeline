"""The numeric core of S3 on tiny matrices that a person can check: cosine scores by hand, deterministic ranks and ties,
the exact median and MAD against `numpy.median` (a property test: the result never depends on how the columns are cut
into blocks), z-scores with a zero MAD, the leave-one-out prototype, and the torch backend against the numpy one."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.concepts.kernels import (
    NumpyBackend,
    exact_median_mad,
    leave_one_out_cosine,
    make_backend,
    z_scores,
)


def _unit(rng: np.random.Generator, n: int, d: int) -> np.ndarray:
    v = rng.normal(size=(n, d)).astype(np.float32)
    return np.asarray(v / np.linalg.norm(v, axis=1, keepdims=True), dtype=np.float32)


def test_scores_are_the_hand_computed_cosines() -> None:
    x = np.array([[1, 0, 0], [0, 1, 0]], np.float32)
    concepts = np.array([[1, 0, 0], [0.6, 0.8, 0], [0, 0, 1]], np.float32)
    backend = NumpyBackend()
    s = backend.scores(x, backend.prepare([concepts]))
    assert np.allclose(s, [[1.0, 0.6, 0.0], [0.0, 0.8, 0.0]])
    assert s.dtype == np.float32


def test_max_pooling_takes_the_best_of_the_query_matrices() -> None:
    x = np.array([[1, 0]], np.float32)
    a = np.array([[0.0, 1.0], [0.5, 0.0]], np.float32)
    b = np.array([[1.0, 0.0], [0.1, 0.0]], np.float32)
    backend = NumpyBackend()
    assert backend.scores(x, backend.prepare([a, b])).tolist() == [[1.0, 0.5]]


def test_rank_features_by_hand_with_a_tie_and_k_larger_than_the_concept_count() -> None:
    # scores 0.9 0.5 0.9 0.1: the tie keeps the lower column first; positions: c0=0 c2=1 c1=2 c3=3
    x = np.array([[1.0, 0.0]], np.float32)
    concepts = np.array([[0.9, 0], [0.5, 0], [0.9, 0], [0.1, 0]], np.float32)
    backend = NumpyBackend()
    feats = backend.rank_features(x, backend.prepare([concepts]), np.array([[1, 3, -1]], np.int32), k=10)
    assert feats.topk_idx.tolist() == [[0, 2, 1, 3]]  # k shrinks to the concept count
    assert np.allclose(feats.topk_val, [[0.9, 0.9, 0.5, 0.1]])
    assert feats.col_pos.tolist() == [[2, 3, -1]]
    assert np.allclose(feats.col_val[0, :2], [0.5, 0.1])
    assert np.isnan(feats.col_val[0, 2])  # the padding column
    assert np.isclose(feats.col_next[0, 0], 0.1)  # the next concept after column 1 in the order is column 3
    assert np.isnan(feats.col_next[0, 1])  # column 3 is last: no next, null in the table


def test_rank_features_match_a_brute_force_reference() -> None:
    rng = np.random.default_rng(3)
    x, concepts = _unit(rng, 9, 6), _unit(rng, 7, 6)
    backend = NumpyBackend()
    cols = rng.integers(0, 7, size=(9, 2)).astype(np.int32)
    feats = backend.rank_features(x, backend.prepare([concepts]), cols, k=3)
    s = x @ concepts.T
    for i in range(9):
        order = sorted(range(7), key=lambda j: (-s[i, j], j))
        assert feats.topk_idx[i].tolist() == order[:3]
        for m in range(2):
            j = int(cols[i, m])
            assert feats.col_pos[i, m] == order.index(j)


@given(
    st.integers(1, 40),
    st.integers(1, 9),
    st.integers(0, 10_000),
)
def test_exact_median_mad_equal_numpy_and_do_not_depend_on_the_block_cut(n: int, c: int, seed: int) -> None:
    rng = np.random.default_rng(seed)
    scores = rng.normal(size=(c, n)).astype(np.float32)
    scores[:, ::3] = scores[:, :1]  # repeated values: ties and an even count both occur
    expect_med = np.median(scores, axis=1)
    expect_mad = np.median(np.abs(scores - expect_med[:, None]), axis=1)
    med, mad = exact_median_mad(scores.copy())
    assert np.array_equal(med, expect_med.astype(np.float64))
    assert np.allclose(mad, expect_mad, rtol=0, atol=1e-7)
    for width in (1, 2, c):  # the same answer however the columns are cut into blocks
        parts = [exact_median_mad(scores[lo : lo + width].copy()) for lo in range(0, c, width)]
        assert np.array_equal(np.concatenate([p[0] for p in parts]), med)
        assert np.array_equal(np.concatenate([p[1] for p in parts]), mad)


def test_exact_median_of_an_even_count_is_the_mean_of_the_middle_two() -> None:
    med, mad = exact_median_mad(np.array([[1.0, 2.0, 4.0, 10.0]], np.float32))
    assert med.tolist() == [3.0]
    assert mad.tolist() == [1.5]  # deviations 2 1 1 7 -> median of (1, 1, 2, 7) = 1.5


def test_exact_median_refuses_an_empty_image_axis() -> None:
    with pytest.raises(ValueError, match="at least one image"):
        exact_median_mad(np.zeros((2, 0), np.float32))


def test_z_scores_use_the_mad_scale_and_are_null_for_a_zero_mad() -> None:
    z = z_scores(np.array([[3.0, 5.0]]), np.array([[1.0, 1.0]]), np.array([[2.0, 0.0]]), 1.5)
    assert np.isclose(z[0, 0], (3.0 - 1.0) / (1.5 * 2.0))
    assert np.isnan(z[0, 1])  # no scale: null, never an infinity
    assert z.dtype == np.float32


def test_leave_one_out_is_null_for_a_one_content_folder_and_exact_otherwise() -> None:
    x = np.array([[1, 0], [1, 0]], np.float32)
    sums = np.array([[1, 0], [2, 1]], np.float64)  # folder A holds only x; folder B holds x and (1, 1)
    counts = np.array([1, 2])
    cos = leave_one_out_cosine(x, sums, counts)
    assert np.isnan(cos[0])  # no other image: null, never 0 or 1
    assert np.isclose(cos[1], 1.0 / np.sqrt(2.0))  # x against the prototype (1, 1) of the rest


def test_leave_one_out_removes_the_image_itself_from_the_prototype() -> None:
    rng = np.random.default_rng(5)
    members = _unit(rng, 4, 8)
    total = members.astype(np.float64).sum(axis=0)
    got = leave_one_out_cosine(members[:1], total[None, :], np.array([4]))
    rest = members[1:].astype(np.float64).sum(axis=0)
    expect = float(members[0] @ rest / (np.linalg.norm(members[0]) * np.linalg.norm(rest)))
    assert np.isclose(got[0], expect, atol=1e-6)


def test_make_backend_refuses_an_unknown_name() -> None:
    with pytest.raises(ValueError, match="unknown backend"):
        make_backend("cuda-magic", "cpu")


def test_torch_backend_agrees_with_numpy_on_the_cpu() -> None:
    pytest.importorskip("torch")
    rng = np.random.default_rng(11)
    x, a, b = _unit(rng, 12, 16), _unit(rng, 10, 16), _unit(rng, 10, 16)
    a[3] = a[2]  # a tie on every image
    cols = rng.integers(0, 10, size=(12, 3)).astype(np.int32)
    cols[0, 2] = -1
    np_b, t_b = NumpyBackend(), make_backend("torch", "cpu")
    f_np = np_b.rank_features(x, np_b.prepare([a, b]), cols, 4)
    f_t = t_b.rank_features(x, t_b.prepare([a, b]), cols, 4)
    assert np.array_equal(f_np.topk_idx, f_t.topk_idx)
    assert np.allclose(f_np.topk_val, f_t.topk_val, atol=1e-6)
    assert np.array_equal(f_np.col_pos, f_t.col_pos)
    assert np.allclose(f_np.col_val, f_t.col_val, atol=1e-6, equal_nan=True)
    assert np.allclose(f_np.col_next, f_t.col_next, atol=1e-6, equal_nan=True)
    assert np.allclose(np_b.scores(x, np_b.prepare([a, b])), t_b.scores(x, t_b.prepare([a, b])), atol=1e-6)


def test_unit_cosines() -> None:
    """`reference_stats` (T-REFINFO B4 fix round 1): float64 products rounded to float32, on numpy and on torch (cpu
    here; the device path is the same call); both equal the float64 host product rounded once."""
    rng = np.random.default_rng(5)
    u = rng.normal(size=(9, 16))
    u /= np.linalg.norm(u, axis=1, keepdims=True)
    c = rng.normal(size=(4, 16))
    c /= np.linalg.norm(c, axis=1, keepdims=True)
    want = (u @ c.T).astype(np.float32)
    np_b = NumpyBackend()
    got = np_b.unit_cosines(u, np_b.prepare_units(c))
    assert got.dtype == np.float32 and np.array_equal(got, want)
    pytest.importorskip("torch")
    t_b = make_backend("torch", "cpu")
    assert np.allclose(t_b.unit_cosines(u, t_b.prepare_units(c)), want, atol=float(np.finfo(np.float32).eps))
