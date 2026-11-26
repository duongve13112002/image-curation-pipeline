"""T-GPUSTART code fix round 1 (review 2 of `19927504`): S4's bounded VRAM step moves the observation epoch (R2-P3-2);
a worker killed at a start cutoff that had already passed keeps a whole exit window to be reaped (R2-P3-4); the VRAM
probe, the sampler and the worker start in a session of their own on POSIX, so a console Ctrl-C never reaches them
(R2-P3-1). Probes, launchers, process handles and `subprocess.Popen` are labelled TEST DOUBLES; no GPU, no process."""

from __future__ import annotations

import queue
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from curation import cancel, timing
from curation.dedup import vram as vram_mod
from curation.gpu_pass import devices, stdio
from curation.gpu_pass.bounds import WorkerBounds
from curation.gpu_pass.channel import ResultChannel
from curation.gpu_pass.custody import WorkerLane
from curation.gpu_pass.devices import VramReading
from curation.gpu_pass.errors import GpuPassError
from curation.gpu_pass.run import PassReport, Worker, teardown


# ---- R2-P3-2: S4 observes the end of its bounded VRAM step ---------------------------------------------------------
def test_the_s4_vram_step_moves_the_observation_epoch(monkeypatch: pytest.MonkeyPatch) -> None:
    baseline = {0: VramReading(0, 100.0, 1000.0)}

    class Probe:  # TEST DOUBLE of `NvidiaSmiProbe`: back at baseline, each read takes 0.05 s
        allowance_s = 0.5

        def read(self) -> dict[int, VramReading]:
            time.sleep(0.05)
            return dict(baseline)

    monkeypatch.setattr(vram_mod.devices, "device_baseline", lambda gpu, probe, **kw: ((0,), dict(baseline)))
    # test-only values: C 0.3 s, exit window 0.5 s, query 0.5 s, poll 0.05 s
    check = SimpleNamespace(
        before=True, after_must_match_baseline=True, query_timeout_s=0.5, tolerance_mb=1.0, poll_s=0.05
    )
    gpu = SimpleNamespace(vram_check=check, teardown_timeout_s=0.3, worker_exit_timeout_s=0.5)
    settings: Any = SimpleNamespace(compute="gpu", gpu_pass=gpu)
    with cancel.scope():
        cancel.bind_teardown(0.3)
        with vram_mod.vram_guard(settings, Probe()) as record:
            cancel.request("test: stop during the GPU search")
        stop, origin = cancel.first_stop(), cancel.observe_origin()
        assert record.after is not None and not record.error
        assert stop is not None and origin is not None
        assert origin >= stop + 0.03, (origin, stop)  # the VRAM read ran after the stop; the epoch is its end


# ---- R2-P3-4: a start-cutoff kill after an expired stop + C keeps its reap window ---------------------------------
def test_a_worker_killed_at_an_already_passed_start_cutoff_keeps_one_exit_window() -> None:
    gate = threading.Event()

    class HandleDouble:  # TEST DOUBLE of a worker process handle: dies on kill
        pid = 97

        def __init__(self) -> None:
            self.dead = threading.Event()

        def wait(self) -> int:
            self.dead.wait(5)
            return 0

        def poll(self) -> int | None:
            return 0 if self.dead.is_set() else None

        def kill(self) -> None:
            self.dead.set()

    class LauncherDouble:  # TEST DOUBLE of `ProcessLauncher`: the start blocks until the test releases it
        def new_queue(self) -> queue.Queue[Any]:
            return queue.Queue()

        def start(self, args: Any, jobs: Any, result: Any) -> HandleDouble:
            gate.wait(5)
            return HandleDouble()

        def close_queue(self, value: Any) -> None:
            pass

    launcher: Any = LauncherDouble()
    bounds = WorkerBounds(5.0, 5.0, 0.4, 0.1)  # test-only: start 5 s, graceful 5 s, exit 0.4 s, CPU 0.1 s
    results = ResultChannel(queue.Queue(), bounds)
    lane = WorkerLane("review", "scores", 0, launcher)
    with cancel.scope():
        cancel.request("test: an old stop", at=time.monotonic() - 10.0)  # stop + C passed before admission
        try:
            with pytest.raises(GpuPassError, match="during"):
                lane.start(SimpleNamespace, results.raw, bounds)
            killed = time.monotonic()
            assert lane.admitted_at is not None and lane.retire_at is not None
            assert lane.retire_at >= lane.admitted_at + 0.4 - 0.02, (lane.retire_at, lane.admitted_at)
            assert lane.retire_at <= killed + 0.4 + 0.02
            try:
                teardown({0: Worker(lane, lane)}, results, launcher, 5.0, PassReport("probe"))
            except GpuPassError:
                pass  # still in its start at retirement: named unsettled
        finally:
            gate.set()
            lane.release()
            results.retire()


# ---- R2-P3-1: POSIX children start in a session of their own -----------------------------------------------------
@pytest.mark.parametrize(("platform", "expected"), [("linux", True), ("darwin", True), ("win32", False)])
def test_new_session_is_asked_for_off_windows_only(
    monkeypatch: pytest.MonkeyPatch, platform: str, expected: bool
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    assert cancel.new_session() is expected


def test_the_probe_sampler_and_worker_spawns_start_a_new_session_on_posix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `cancel.new_session` is a labelled TEST DOUBLE answering as on POSIX, so the three call sites are checked on the
    # Windows dev machine too (the platform itself stays real: the spawn paths around it differ by platform); the
    # platform rule is the test above, and the win32 process-group flag is T9 in `test_gpustart_fix1b.py`
    seen: list[tuple[str, Any]] = []

    def refuse(argv: Any, **kwargs: Any) -> Any:
        """TEST DOUBLE of subprocess.Popen: records the session request, then fails the start (no process)."""
        seen.append((str(argv[0]), kwargs.get("start_new_session")))
        raise OSError("test: no process is created")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setattr(cancel, "new_session", lambda: True)
    with cancel.scope():
        with pytest.raises(BaseException):  # noqa: B017 - only the recorded call matters
            devices._run(["probe-fixture"], 0.5)
        with pytest.raises(OSError):
            timing._popen(["sampler-fixture"])
        with pytest.raises(OSError):
            stdio.start(None, None, stdio.Channel(), stdio.Channel(), None)  # type: ignore[arg-type]
        # the POSIX branch of the worker start, also on win32 (that branch reads nothing else of the platform)
        real = sys.platform
        monkeypatch.setattr(sys, "platform", "linux")
        try:
            with pytest.raises(OSError):
                stdio.start(None, None, stdio.Channel(), stdio.Channel(), None)  # type: ignore[arg-type]
        finally:
            # before the scope closes: its close reads the platform
            monkeypatch.setattr(sys, "platform", real)
    assert [flag for _, flag in seen] == [True] * 4, seen
