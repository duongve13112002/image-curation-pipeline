"""F-024, GPU budget rule: a high peak in an earlier model group must fail the shard."""

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation.decode import read_index
from curation.decode.opencv_guard import load_opencv, opencv_pixel_limit
from curation.gpu_pass import GpuPassError, run_gpu_pass
from curation.gpu_pass.host import ModelHost

for sub in ("stages", "gpu_pass"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / sub))

from gp_doubles import DoubleAdapter, FaultPlan, make_adapter  # noqa: E402
from gp_helpers import IDLE_GPU, FixedProbe, ThreadLauncher, build_decoded, run_pass, settings_of  # noqa: E402
from stage_helpers import MAX_IMAGE_PIXELS  # noqa: E402


def test_earlier_group_peak_over_budget_refuses_commit(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    load_opencv(opencv_pixel_limit(MAX_IMAGE_PIXELS), enforce=False)
    root = tmp_path_factory.mktemp("g") / "p"
    root.mkdir()
    store, _, _ = build_decoded(root, 1)
    settings = settings_of(root, **{"runtime.vram_budget_gb": 1})
    log = root / "events"
    log.mkdir()
    plan = FaultPlan(str(log))

    # TEST DOUBLE: an early group's peak exceeds the budget, the last group's does not.
    original_use = ModelHost.use
    group_count = 0

    def use(host: ModelHost, group: Any) -> Any:
        nonlocal group_count
        adapters = original_use(host, group)
        group_count += 1
        host.last_load_peak_mb = 2000.0 if group_count == 1 else 100.0
        return adapters

    monkeypatch.setattr(ModelHost, "use", use)
    monkeypatch.setattr(ModelHost, "peak_vram_mb", lambda host: 2000.0 if group_count == 1 else 100.0)

    try:
        with pytest.raises(GpuPassError, match="above runtime.vram_budget_gb"):
            run_gpu_pass(
                store,
                settings,
                run_id="run-h",
                adapter_factory=lambda spec: make_adapter(plan, spec),
                launcher=ThreadLauncher(),
                probe=FixedProbe(IDLE_GPU),
                sleep=lambda s: None,
            )
        assert all(store.read_state("gpu_pass", e.shard_id) is None for e in read_index(store, "main"))
        assert group_count > 1
    finally:
        store.close()


def test_job_peak_reset_targets_the_host_device(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # TEST DOUBLE: reset calls are recorded without initializing CUDA.
    calls: list[str] = []
    cuda = SimpleNamespace(is_initialized=lambda: True, reset_peak_memory_stats=calls.append)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=cuda, device=lambda value: value))
    host = ModelHost(lambda spec: None, tmp_path, "model-store", "cuda:2")  # type: ignore[arg-type,return-value]
    host.reset_job_peak()
    host.reset_job_peak()
    assert calls == ["cuda:2", "cuda:2"]


def test_reused_worker_reports_each_shards_own_peak(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    # TEST DOUBLES: reset and allocator peaks are synthetic and no GPU is accessed.
    root = tmp_path_factory.mktemp("g") / "p"
    root.mkdir()
    store, _, _ = build_decoded(root, 8)
    settings = settings_of(root)
    log = root / "events"
    log.mkdir()
    plan = FaultPlan(str(log))
    generation = [0]

    def reset(host: ModelHost) -> None:
        generation[0] += 1

    class PeakAdapter(DoubleAdapter):
        def peak_vram_mb(self) -> float:
            return 900.0 if generation[0] == 1 else 100.0

    monkeypatch.setattr(ModelHost, "reset_job_peak", reset)
    report = run_pass(store, settings, plan, factory=lambda spec: PeakAdapter(spec, plan))
    assert generation[0] == 2
    assert [result.peak_vram_mb for result in sorted(report.shards, key=lambda result: result.position)] == [
        900.0,
        100.0,
    ]
    store.close()
