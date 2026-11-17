"""B4 fix round 1b: `reference_nearest`, the nearest other reference centroid of every reference row, computed by worker
tasks (one per S2 reference shard) on the configured device. The device here is a LABELLED DOUBLE (numpy backend, the
gpu path with `idle_probe` and the thread launcher; `Noisy` adds last-bit noise to the device products), never live
evidence of a GPU. Test names stay short: the store keys must stay under the Windows path limit."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_refscore import TOP1, _chain, _s3, _tree

from c_helpers import ThreadLauncher, build_project
from curation.concepts import worker as worker_mod
from curation.concepts.errors import ConceptsError
from curation.concepts.inputs import read_listed_table
from curation.concepts.kernels import NumpyBackend
from curation.concepts.plan import ref_nearest_shard_id, references_shard_id
from curation.concepts.references import CentroidSet, nearest_others, unit_map
from curation.concepts.tables import STAGE_REF_NEAREST, STAGE_REFERENCES

F32_EPS = float(np.finfo(np.float32).eps)


class Noisy(NumpyBackend):
    """A labelled device double: the products differ from the host's in the last float32 bits (two eps at most)."""

    def __init__(self, seed: int) -> None:
        self.rng = np.random.default_rng(seed)

    def unit_cosines(self, units: Any, prepared: Any) -> Any:
        out = super().unit_cosines(units, prepared)
        return (out + self.rng.uniform(-2, 2, size=out.shape) * F32_EPS).astype(np.float32)


def _brute(cset: CentroidSet, rows: list[tuple[int, str]], unit: dict[str, Any]) -> dict[Any, Any]:
    """Every centroid but the own one, exact per pair, a holder of the content without it; ties to the lowest."""
    units, out = cset.units(), {}
    for o, cid in rows:
        v, best = unit[cid], None
        for p, c in enumerate(cset.ords):
            if c == o:
                continue
            held = c in cset.members.get(cid, {})
            val = cset.leave_out(cid, c, v) if held else float((units[p] * v).sum())
            if val is not None and (best is None or val > best[1]):
                best = (c, val)
        out[(o, cid)] = best
    return out


VEC = st.lists(st.integers(-2, 2), min_size=4, max_size=4).filter(any)


@given(
    st.lists(st.tuples(st.integers(0, 4), st.integers(0, 6), VEC), min_size=2, max_size=12),
    st.integers(0, 2**16),
    st.integers(1, 8),
)
def test_kern(refs: list[tuple[int, int, list[int]]], seed: int, block: int) -> None:
    """Ties (small integer vectors), shared content in two concepts, a device with last-bit noise: the answer equals the
    exact brute force, and a held centroid is measured without the content. G2 (T-REFINFO B5): the output is the same
    for every row block (`concepts.run.score_block`) and without blocking."""
    vectors = {f"c{k}": np.asarray(v, np.float64) for _, k, v in refs}  # one vector per content
    unit = unit_map(vectors)
    members: dict[str, dict[int, int]] = {}
    sums: dict[int, Any] = {}
    for o, k, _ in refs:
        cid = f"c{k}"
        if cid in unit:
            members.setdefault(cid, {})[o] = members.get(cid, {}).get(o, 0) + 1
            sums[o] = sums.get(o, 0) + unit[cid]
    ords = tuple(sorted(sums))
    counts = tuple(sum(m.get(o, 0) for m in members.values()) for o in ords)
    cset = CentroidSet(ords, np.stack([sums[o] for o in ords]) if ords else np.zeros((0, 4)), counts, members)
    rows = sorted({(o, f"c{k}") for o, k, _ in refs if f"c{k}" in unit})
    want = _brute(cset, rows, unit)
    for backend in (NumpyBackend(), Noisy(seed)):
        got = nearest_others(cset, rows, unit, backend, backend.prepare_units(cset.units()))
        assert {r: None if g is None else g[0] for r, g in got.items()} == {
            r: None if w is None else w[0] for r, w in want.items()
        }
        for r, g in got.items():
            w = want[r]
            assert (g is None) == (w is None) and (g is None or g[1] == pytest.approx(w[1], abs=1e-12))
        blocked = nearest_others(cset, rows, unit, backend, backend.prepare_units(cset.units()), block)
        assert blocked == got and list(blocked) == rows


def test_blocks(monkeypatch: pytest.MonkeyPatch) -> None:
    """G2: the device product never holds more than `block` contents at once."""
    unit = unit_map({f"c{i}": np.asarray([1.0, i, 0.0, 1.0]) for i in range(7)})
    cset = CentroidSet((0, 1), np.stack([unit["c0"], unit["c1"]]), (1, 1), {"c0": {0: 1}, "c1": {1: 1}})
    rows = [(0, "c0"), (1, "c1")] + [(0, f"c{i}") for i in range(2, 7)]
    seen: list[int] = []
    real = NumpyBackend.unit_cosines
    monkeypatch.setattr(NumpyBackend, "unit_cosines", lambda s, u, p: seen.append(len(u)) or real(s, u, p))
    b = NumpyBackend()
    whole = nearest_others(cset, rows, unit, b, b.prepare_units(cset.units()))
    assert seen == [7]
    seen.clear()
    assert nearest_others(cset, rows, unit, b, b.prepare_units(cset.units()), 3) == whole
    assert seen == [3, 3, 1]


def test_digest() -> None:
    """G4 (T-REFINFO B5): a task digest binds the inputs attempt, so a rewritten inputs shard reruns every task."""
    from types import SimpleNamespace

    from curation.concepts.refnear import task_digest

    ref: Any = SimpleNamespace(job=SimpleNamespace(input_digest="d"), gpu_attempt_id="g", files_digest="f")
    assert task_digest("inputs-1", ref) != task_digest("inputs-2", ref)
    assert task_digest("inputs-1", ref) == task_digest("inputs-1", ref)


def _tables(project: Any, **over: Any) -> list[dict[str, Any]]:
    chain = _chain(project, project.settings(**TOP1, **over))
    assert chain.references is not None
    rows = read_listed_table(project.store, chain.references.references, "references.parquet").to_pylist()
    return sorted(rows, key=lambda r: (r["concept_ordinal"], r["natural_rank"]))


def test_near(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The products run in worker tasks through the backend of the configured compute; `concept_references` is the
    same for cpu with 1 worker, the gpu double, and cpu with 2 workers and another score block."""
    calls: list[bool] = []
    real = worker_mod.run_near_task

    def spy(*a: Any) -> Any:
        before = len(cos)
        out = real(*a)
        # in a worker thread, and the task's products went through the backend (not only `reference_stats`)
        calls.append(threading.current_thread() is threading.main_thread() or len(cos) == before)
        return out

    cos: list[int] = []
    real_cos = NumpyBackend.unit_cosines
    monkeypatch.setattr(worker_mod, "run_near_task", spy)
    monkeypatch.setattr(NumpyBackend, "unit_cosines", lambda s, u, p: cos.append(len(u)) or real_cos(s, u, p))
    variants = [
        {"concepts.run.compute": "cpu", "concepts.run.cpu_processes": 1},
        {"concepts.run.compute": "gpu"},
        {"concepts.run.cpu_processes": 2, "concepts.run.score_block": 1},
    ]
    tables = []
    for name, over in zip("abc", variants, strict=True):
        project = build_project(tmp_path / name, _tree())
        try:
            calls.clear()
            launcher = ThreadLauncher()
            rep = _s3(project, launcher, **TOP1, **over).sources["main"]
            assert STAGE_REF_NEAREST in rep.ran and calls and not any(calls) and cos
            assert {a.compute for a in launcher.started} == {over.get("concepts.run.compute", "cpu")}
            tables.append(_tables(project, **over))
        finally:
            project.store.close()
    assert tables[0] == tables[1] == tables[2]
    assert any(r["nearest_other_ordinal"] is not None for r in tables[0])


def test_resume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An interrupted task leaves the committed inputs shard; the rerun runs only the missing task shards."""
    project = build_project(tmp_path, _tree())
    store = project.store
    try:
        real = worker_mod.run_near_task

        def boom(*a: Any) -> Any:
            raise RuntimeError("test interruption")

        monkeypatch.setattr(worker_mod, "run_near_task", boom)
        with pytest.raises(ConceptsError):
            _s3(project, **TOP1)
        inputs = store.read_state(STAGE_REF_NEAREST, ref_nearest_shard_id("main", "inputs"))
        assert inputs is not None and store.read_state(STAGE_REFERENCES, references_shard_id("main")) is None
        ran: list[str] = []
        monkeypatch.setattr(worker_mod, "run_near_task", lambda *a: ran.append(a[4]) or real(*a))
        rep = _s3(project, **TOP1).sources["main"]
        assert rep.ran[:2] == [STAGE_REF_NEAREST, STAGE_REFERENCES] and ran
        again = store.read_state(STAGE_REF_NEAREST, ref_nearest_shard_id("main", "inputs"))
        assert again is not None and again.attempt_id == inputs.attempt_id  # the inputs shard was not redone
        ran.clear()
        last = _s3(project, **TOP1).sources["main"]
        assert STAGE_REFERENCES in last.done_before and not ran
    finally:
        store.close()
