"""T-032 probe units: fold assignment and negative sampling (Hypothesis properties), the batched solver (convergence,
refusals, a cross-check against the project's Newton logistic) and the CPU-GPU parity of the solver. The GPU side is a
LABELLED DOUBLE: `TorchSolver("cpu")` runs the torch code path on the host, never live evidence of a GPU; a real GPU
smoke is `not_run` unless the PM authorizes a GPU job. Every number is a test value."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.fit.calibration import fit_logistic, predict_logistic
from curation.probe.errors import ProbeNotConverged
from curation.probe.folds import fold_of, negatives, permutation
from curation.probe.settings import ProbeSettings
from curation.probe.solver import NumpySolver, TorchSolver
from curation.probe.stage import batch_targets, block_models, build_plan

ids = st.text(alphabet="abcdef0123456789", min_size=1, max_size=6)


def _settings(**kw: object) -> ProbeSettings:
    base: dict[str, object] = dict(
        enabled=True,
        compute="cpu",
        cpu_processes=1,
        precision="float64",
        folds=3,
        min_positives=1,
        negatives_per_concept=4,
        l2=0.05,
        max_iter=5000,
        tolerance=1e-7,
        seed=7,
        concept_block=2,
        calibrator_artifact="probe_calibrator.json",
        population_cache_max_bytes=1000000,
    )
    base.update(kw)
    return ProbeSettings(**base)  # type: ignore[arg-type]


@given(group=ids, seed=st.integers(0, 1000), folds=st.integers(2, 9))
def test_fold_range_and_determinism(group: str, seed: int, folds: int) -> None:
    f = fold_of(group, seed, folds)
    assert 0 <= f < folds and f == fold_of(group, seed, folds)


def test_fold_refuses_one_fold() -> None:
    with pytest.raises(ValueError, match="at least 2"):
        fold_of("g", 0, 1)


@given(
    pool=st.sets(ids, min_size=1, max_size=40),
    data=st.data(),
    seed=st.integers(0, 50),
    count=st.integers(0, 50),
)
def test_negatives_properties(pool: set[str], data: st.DataObject, seed: int, count: int) -> None:
    members = data.draw(st.sets(st.sampled_from(sorted(pool)), max_size=len(pool)))
    group_of = {c: data.draw(st.sampled_from(["g1", "g2", "g3", c])) for c in pool}
    groups = {group_of[c] for c in members}
    order = permutation(pool, seed)
    got = negatives("folder", order, members, groups, group_of, seed, count)
    assert len(got) == len(set(got)) <= count
    assert not set(got) & members  # a member is never its own concept's negative
    assert all(group_of[c] not in groups for c in got)  # nor a near-duplicate of a member (R-001)
    eligible = [c for c in pool if c not in members and group_of[c] not in groups]
    assert len(got) == min(count, len(eligible))  # the walk finds every eligible content before it stops
    assert got == negatives("folder", order, members, groups, group_of, seed, count)  # deterministic


def test_plan_folds_follow_clusters_and_exclude_twins() -> None:
    members = {0: {"a1", "a2", "a3"}, 1: {"b1", "b2"}}
    cluster = {"a1": "k", "a2": "k", "b2": "k2", "b1": "k"}  # b1 is a near-duplicate of a1 and a2
    p = _settings(negatives_per_concept=10)
    t = build_plan(members, (("A", 0), ("B", 1)), cluster, p, "h").to_pylist()
    pos0 = {r["content_id"]: r["fold"] for r in t if r["concept_ordinal"] == 0 and r["positive"]}
    assert pos0["a1"] == pos0["a2"]  # one cluster, one fold
    neg0 = {r["content_id"] for r in t if r["concept_ordinal"] == 0 and not r["positive"]}
    neg1 = {r["content_id"] for r in t if r["concept_ordinal"] == 1 and not r["positive"]}
    assert neg0 == {"b2"}  # b1 shares cluster k with a1/a2: never a negative of A
    assert neg1 == {"a3"}  # a1, a2 share cluster k with b1: never negatives of B
    assert all(r["fold"] is None for r in t if not r["positive"])


def test_block_models_and_targets() -> None:
    plan = [
        {"concept_ordinal": 0, "content_id": "a", "positive": True, "fold": 0},
        {"concept_ordinal": 0, "content_id": "b", "positive": True, "fold": 1},
        {"concept_ordinal": 0, "content_id": "c", "positive": True, "fold": 1},
        {"concept_ordinal": 0, "content_id": "n", "positive": False, "fold": None},
    ]
    rows = {"a": 0, "b": 1, "c": 2, "n": 3}
    models = block_models(plan, [0], rows, _settings(folds=2, min_positives=2))
    assert [(m.fold, m.train_pos, m.fitted) for m in models] == [(0, (1, 2), True), (1, (0,), False)]
    y, s = batch_targets(models, 4)
    assert y.tolist() == [[0, 1, 1, 0]] and np.allclose(s.sum(axis=1), 1.0) and s[0, 1] == s[0, 2] == 0.25


def _fixture(
    n: int = 120, d: int = 16, m: int = 3, seed: int = 0
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    x = rng.normal(size=(n, d))
    x /= np.linalg.norm(x, axis=1)[:, None]
    y = np.stack([(x[:, k] + 0.3 * rng.normal(size=n) > 0).astype(float) for k in range(m)])
    s = np.where(y > 0, 0.5 / y.sum(axis=1, keepdims=True), 0.5 / (n - y.sum(axis=1, keepdims=True)))
    return x, y, s


def test_solver_matches_newton_logistic() -> None:
    """Uniform weights 1/n with ridge l2 is the Newton problem with ridge n * l2 (sum versus mean loss)."""
    x, y, _ = _fixture(m=1)
    n, l2 = x.shape[0], 0.05
    s = np.full((1, n), 1.0 / n)
    fit = NumpySolver("float64").fit(x, y, s, l2=l2, max_iter=20000, tolerance=1e-10)
    ref = fit_logistic(x, y[0] > 0, l2=n * l2, max_iter=100, tolerance=1e-12)
    assert np.allclose(fit.coef[0], ref.coef, atol=1e-6) and abs(fit.intercept[0] - ref.intercept) < 1e-6
    ours = 0.5 * (1 + np.tanh(0.5 * (x @ fit.coef[0] + fit.intercept[0])))
    assert np.allclose(ours, predict_logistic(ref, x), atol=1e-6)


def test_solver_refusals_and_non_convergence() -> None:
    x, y, s = _fixture()
    solver = NumpySolver("float64")
    with pytest.raises(ValueError, match="unit vectors"):
        solver.fit(x * 2, y, s, l2=0.1, max_iter=10, tolerance=1e-6)
    with pytest.raises(ValueError, match="above 0"):
        solver.fit(x, y, s, l2=0.0, max_iter=10, tolerance=1e-6)
    with pytest.raises(ProbeNotConverged, match="max_iter"):
        solver.fit(x, y, s, l2=1e-4, max_iter=3, tolerance=1e-12)


@pytest.mark.parametrize("precision,tol,atol", [("float64", 1e-9, 1e-7), ("float32", 1e-5, 2e-3)])
def test_cpu_gpu_parity_with_device_double(precision: str, tol: float, atol: float) -> None:
    """The torch path (device double: `cpu`) against numpy on one tiny batch; the tolerance is the measured bound."""
    pytest.importorskip("torch")
    x, y, s = _fixture()
    a = NumpySolver(precision).fit(x, y, s, l2=0.05, max_iter=20000, tolerance=tol)
    b = TorchSolver("cpu", precision).fit(x, y, s, l2=0.05, max_iter=20000, tolerance=tol)
    diff = float(np.max(np.abs(a.coef - b.coef)))
    assert diff <= atol, f"max coefficient difference {diff:.3g} above {atol}"
    assert abs(a.iterations - b.iterations) <= max(2, a.iterations // 50)
    assert b.peak_mb is None  # no CUDA device: no peak is claimed
