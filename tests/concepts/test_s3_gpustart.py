"""T-GPUSTART (decisions 520, 521), S3 side (Step 0 section 4, tests 3 and 4): at a normal close an S3 worker that
needs longer than the CPU teardown clock to exit is never killed inside `concepts.run.worker_stop_s`, and the VRAM
return is polled within `concepts.run.worker_exit_timeout_s`. The launcher, handle and probe are labelled TEST
DOUBLES (`gpustart_doubles`); the workers run the real S3 `worker_main` on threads."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from gpustart_doubles import SLOW_S, ReleaseProbe, SlowHandle

from c_helpers import Project, ThreadLauncher, build_project, factory_for
from curation.concepts import run_concepts
from curation.gpu_pass.errors import GpuPassError
from gp_doubles import FaultPlan

TEARDOWN_S = 0.05  # test-only: the CPU teardown clock, shorter than the doubles
BOUND_S = 5.0  # test-only: the GPU worker bounds under test


class SlowS3Launcher(ThreadLauncher):
    """TEST DOUBLE: the real S3 thread worker behind a `SlowHandle` (exit and reap take `SLOW_S`)."""

    def __init__(self, probe: ReleaseProbe) -> None:
        super().__init__()
        self.probe = probe
        self.slow: list[SlowHandle] = []

    def start(self, args: Any, jobs: Any, results: Any) -> Any:
        inner: Any = super().start(args, jobs, results)  # the thread launcher's handle keeps its `_thread`
        handle = SlowHandle(inner._thread, self.probe)
        self.slow.append(handle)
        return handle


def _run(p: Project, probe: ReleaseProbe, **overrides: Any) -> tuple[Any, SlowS3Launcher]:
    values: dict[str, Any] = {
        "concepts.run.compute": "gpu",
        "concepts.run.cpu_processes": 1,
        "runtime.gpus": [0],
        "runtime.teardown_timeout_s": TEARDOWN_S,
        "runtime.vram_check.poll_s": 0.05,
        "concepts.run.worker_stop_s": BOUND_S,
        "concepts.run.worker_start_timeout_s": BOUND_S,
        "concepts.run.worker_exit_timeout_s": BOUND_S,
    }
    values.update(overrides)
    launcher = SlowS3Launcher(probe)
    report = run_concepts(
        p.store,
        p.settings(**values),
        run_id="run-gpustart",
        adapter_factory=factory_for(FaultPlan(str(p.log_dir))),
        backend_name="numpy",
        launcher=launcher,
        probe=probe,
    )
    return report, launcher


def test_s3_normal_close_waits_for_a_slow_exit_and_polls_the_vram_return(root: Path) -> None:
    project = build_project(root)
    probe = ReleaseProbe()
    try:
        report, launcher = _run(project, probe)
    finally:
        project.store.close("run-gpustart")
    assert launcher.slow and all(h.calls == [] for h in launcher.slow)  # graceful exits: no kill
    (execution,) = report.executions
    assert execution.unsettled == () and not execution.workers_alive
    assert execution.vram_error == "" and execution.after  # back `SLOW_S` after the exit: the check polled
    assert execution.durations["vram_return_s"][0] >= SLOW_S * 0.5


def test_s3_vram_return_slower_than_the_exit_bound_is_refused(root: Path) -> None:
    project = build_project(root)
    probe = ReleaseProbe()
    try:
        with pytest.raises(GpuPassError, match="above the baseline"):
            _run(project, probe, **{"concepts.run.worker_exit_timeout_s": SLOW_S / 3})
    finally:
        project.store.close("run-gpustart")
