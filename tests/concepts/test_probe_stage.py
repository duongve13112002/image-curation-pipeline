"""T-032 probe stage end to end on the tiny S3 tree (decoded by the real S0/S1 pass, embedded by S2 with LABELLED DOUBLES,
never live evidence of a model): the plan and blocks on the S3 scheduler with thread workers, the out-of-fold logits S6
reads, resume per shard, a stale input refused, and the GPU path. The GPU path is a LABELLED DOUBLE: the scheduler runs
with `compute: gpu` on a fixed idle-GPU probe (`idle_probe`), and the torch solver is pointed at the host (`cpu`) instead
of `cuda:0`; a real GPU smoke is `not_run` unless the PM authorizes a GPU job. S4 clusters are a fixed map (test seam).
Test names stay short: the store keys must stay under the Windows path limit."""

from __future__ import annotations

import threading
from collections import Counter
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest
from probe_values import probe_values

from c_helpers import ThreadLauncher, build_project, factory_for, idle_probe
from curation.concepts.inputs import read_listed_table
from curation.concepts.run import run_concepts
from curation.probe import reader as reader_mod
from curation.probe import run as run_mod
from curation.probe import stage as stage_mod
from curation.probe.errors import ProbeConfigError, ProbeStale
from curation.probe.reader import ProbeScores
from curation.probe.settings import ProbeSettings
from curation.probe.solver import TorchSolver
from curation.probe.tables import FILE_MODELS, STAGE_BLOCK, STAGE_PLAN
from gp_doubles import FaultPlan

NO_DEDUP = cast(Any, None)  # S4 is replaced by the fixed cluster map below (test seam)


@pytest.fixture
def project(root: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    p = build_project(root)
    run_concepts(
        p.store,
        p.settings(),
        run_id="r1",
        adapter_factory=factory_for(FaultPlan(str(p.log_dir))),
        backend_name="numpy",
        launcher=ThreadLauncher(),
        probe=idle_probe(),
        sleep=lambda s: None,
    )

    def fixed(store: object, dedup: object) -> tuple[dict[str, Any], str]:
        return {}, "clusters-1"

    monkeypatch.setattr(run_mod, "cluster_map", fixed)
    monkeypatch.setattr(
        reader_mod, "current_clusters", lambda store, dedup: SimpleNamespace(attempt_id="clusters-1")
    )
    return p


def _states(p: Any, stage: str) -> list[Any]:
    """The committed state files of one probe stage (the posix layout `registry/state/<stage>/<shard>.json`)."""
    return sorted((p.root / "data" / "registry" / "state" / stage).glob("*.json"))


def _shard(path: Any) -> str:
    return str(path.stem)


def _probe(**kw: Any) -> ProbeSettings:
    return ProbeSettings.from_values({"concepts": {"probe": probe_values(enabled=True, **kw)}})


def _run(p: Any, probe: ProbeSettings, **kw: Any) -> Any:
    return run_mod.run_probe(
        p.store,
        p.settings(),
        probe,
        NO_DEDUP,
        run_id="r1",
        launcher=ThreadLauncher(),
        vram_probe=idle_probe(),
        sleep=lambda s: None,
        **kw,
    )


def test_probe_scores_every_positive_out_of_fold_and_resumes(project: Any) -> None:
    probe = _probe()
    rep = _run(project, probe)
    src = next(iter(rep.sources.values()))
    assert src["plan_written"] == 1 and src["blocks_queued"] == -(-src["concepts"] // probe.concept_block)
    logits = ProbeScores(project.store, project.settings(), probe, NO_DEDUP).logits("main")
    assert logits and all(v is None or np.isfinite(v) for v in logits.values())
    # the one-image folder has no training positive in its only fold: a null logit, never a made-up score
    assert any(v is None for v in logits.values()) and any(v is not None for v in logits.values())
    again = next(iter(_run(project, probe).sources.values()))
    assert (
        again["plan_resumed"] == 1
        and again["blocks_queued"] == 0
        and again["blocks_resumed"] == src["blocks_queued"]
    )
    # one block's state deleted: only that shard runs again (resume per shard)
    _states(project, STAGE_BLOCK)[0].unlink()
    third = next(iter(_run(project, probe).sources.values()))
    assert third["blocks_queued"] == 1 and third["plan_resumed"] == 1
    assert ProbeScores(project.store, project.settings(), probe, NO_DEDUP).logits("main") == logits


def test_two_workers_share_one_s2_read_per_shard(project: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    reads: Counter[str] = Counter()
    original_read = stage_mod.read_embeddings
    original_load = stage_mod.ProbePopulationCache.load_shared
    barrier = threading.Barrier(2, timeout=15)
    seen: set[int] = set()
    lock = threading.Lock()

    def read(store: Any, ref: Any, dim: int) -> Any:
        reads[ref.job.shard_id] += 1
        return original_read(store, ref, dim)

    def load(cache: Any, store: Any, state: Any, task: Any) -> None:
        ident = threading.get_ident()
        with lock:
            first = ident not in seen
            seen.add(ident)
        if first:
            barrier.wait()
        original_load(cache, store, state, task)

    monkeypatch.setattr(stage_mod, "read_embeddings", read)
    monkeypatch.setattr(stage_mod.ProbePopulationCache, "load_shared", load)
    result = _run(project, _probe(cpu_processes=2, concept_block=1))
    assert next(iter(result.sources.values()))["blocks_queued"] >= 2
    assert len(seen) == 2
    assert reads and set(reads.values()) == {1}


def test_reader_refuses_scores_of_other_settings(project: Any) -> None:
    _run(project, _probe())
    with pytest.raises(ProbeStale, match="rerun|python -m curation score"):
        ProbeScores(project.store, project.settings(), _probe(seed=9), NO_DEDUP).logits("main")


def test_disabled_probe_refuses_to_run(project: Any) -> None:
    with pytest.raises(ProbeConfigError, match="enabled is false"):
        _run(project, ProbeSettings.from_values({"concepts": {"probe": probe_values()}}))


def test_gpu_path_matches_cpu_path(project: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("torch")
    cpu = _probe()
    _run(project, cpu)
    want = ProbeScores(project.store, project.settings(), cpu, NO_DEDUP).logits("main")
    for stage in (STAGE_PLAN, STAGE_BLOCK):
        for path in _states(project, stage):
            path.unlink()
    devices: list[str] = []

    def host_torch(backend: str, device: str, precision: str) -> TorchSolver:
        devices.append(f"{backend}:{device}")
        return TorchSolver("cpu", precision)  # LABELLED DOUBLE: the GPU worker's torch path on the host

    monkeypatch.setattr(stage_mod, "make_solver", host_torch)
    gpu = _probe(compute="gpu")
    assert gpu.view() == cpu.view()  # the device is not a result: same stage hash, same plan
    _run(project, gpu)
    assert devices and set(devices) == {"torch:cuda:0"}
    got = ProbeScores(project.store, project.settings(), gpu, NO_DEDUP).logits("main")
    assert got.keys() == want.keys()
    diffs = [abs(got[k] - want[k]) for k in want if want[k] is not None]  # type: ignore[operator]
    assert all(got[k] is None for k in want if want[k] is None)
    assert max(diffs) <= 1e-6, f"GPU-path logits differ from the CPU path by {max(diffs):.3g}"


def test_models_table_records_convergence(project: Any) -> None:
    probe = _probe()
    _run(project, probe)
    state = project.store.read_state(STAGE_BLOCK, _shard(_states(project, STAGE_BLOCK)[0]))
    t = read_listed_table(project.store, state, FILE_MODELS).to_pylist()
    fitted = [r for r in t if r["fitted"]]
    assert fitted and all(r["iterations"] >= 1 and r["max_grad"] < probe.tolerance for r in fitted)
