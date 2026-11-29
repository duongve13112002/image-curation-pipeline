"""T-GPUSTART fix round 1, part 2: the waits of the chain that the first build left untested (T7, T8, T13c, T15) and
the spawn structure of R2-3 (T9).

T7 and T8 start a real CPU child (this interpreter sleeping, never nvidia-smi); T13c and T15 use labelled in-process
doubles. T9 is structural only: it cannot show that a console Ctrl-C does not reach a child (the live check is the GPU
smoke t07)."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

import pytest

from curation import cancel, timing
from curation.concepts import schedule as schedule_mod
from curation.gpu_pass import devices, stdio
from curation.storage import layer as layer_mod
from curation.teardown import wait_ended

C = 0.2  # test-only: the CPU clock (`runtime.teardown_timeout_s`)
# test-only: a CPU child that never answers; the base interpreter, so the kill reaches the sleeping process itself
# (a Windows venv `python.exe` is a redirector that starts a second process)
SLEEPER = [getattr(sys, "_base_executable", sys.executable), "-c", "import time; time.sleep(5)"]


def _past_stop() -> None:
    """A stop recorded one second ago: stop + C has expired before the wait starts."""
    cancel.request("test: an earlier stop", at=time.monotonic() - 1.0)


# ---- T7 (W7, R2-2): the sampler's explicit deadline is the owner's, never re-clamped to stop + C ------------------
def test_the_sampler_stopped_after_an_expired_stop_plus_c_is_reaped_within_its_deadline() -> None:
    started: list[subprocess.Popen[str]] = []

    def spawn(argv: list[str]) -> Any:
        env = os.environ.copy()
        executable = sys.executable
        if sys.platform == "win32":
            executable = getattr(sys, "_base_executable", executable)
            env["__PYVENV_LAUNCHER__"] = sys.executable
        proc = subprocess.Popen(  # noqa: S603 - fixture interpreter, no shell
            [executable, "-B", "-c", "import time;print('0,1,2',flush=True);time.sleep(5)"],
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )
        started.append(proc)
        return proc

    sampler = timing.UtilizationSampler("cpu-fixture", 0.25, [0], popen=spawn, teardown_timeout_s=C)
    try:
        with cancel.scope():
            sampler.start()
            _past_stop()
            sampler.stop(deadline=time.monotonic() + 2.0)
        assert sampler.abandoned is None  # reaped: exit code seen, stdout closed
        (proc,) = started
        assert proc.poll() is not None
    finally:
        for proc in started:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)


# ---- T8 (W6, D2-4): a killed VRAM query is reaped within C from its kill, never from an expired stop + C ----------
def test_a_killed_vram_query_is_reaped_within_c_of_its_kill_after_an_expired_stop() -> None:
    before = len(devices._owned)
    with cancel.scope():
        _past_stop()
        with pytest.raises(subprocess.TimeoutExpired):
            devices._run(SLEEPER, 0.1, teardown_s=C)
    assert len(devices._owned) == before  # sealed settled: nothing is left in custody


# ---- T13c (W13, D2-1): `Storage.close` after the observation epoch ------------------------------------------------
class _Pool:
    """TEST DOUBLE of a read or write pool: records the fence deadline it was given."""

    def __init__(self, fences: list[float]) -> None:
        self.fences = fences

    def fence(self, deadline: float) -> None:
        self.fences.append(deadline)

    def wait_released(self) -> None:
        pass

    def close(self) -> None:
        pass


def test_storage_close_after_the_epoch_is_fenced_from_the_epoch_not_the_expired_stop() -> None:
    fences: list[float] = []
    layer = layer_mod.Storage.__new__(layer_mod.Storage)
    layer.settings = SimpleNamespace(teardown_timeout_s=C)  # type: ignore[assignment]
    layer._authority = SimpleNamespace(close=lambda: None, abandon=lambda: None)  # type: ignore[assignment]
    layer._close_deadline = None
    layer._close_error = None
    layer._close_done = threading.Event()
    layer._leases = 0
    layer.read_pool = _Pool(fences)  # type: ignore[assignment]
    layer.write_pool = _Pool(fences)  # type: ignore[assignment]
    layer.backend = _Pool(fences)  # type: ignore[assignment]
    with cancel.scope():
        _past_stop()
        cancel.observe()  # a bounded GPU settle ended now
        entered = time.monotonic()
        layer.close()
    assert len(fences) == 2 and all(f >= entered for f in fences), (fences, entered)


# ---- T15 (D2-6): `wait_parents` wakes at the last parent end, also after the scheduler closed --------------------
def test_the_parent_wait_returns_at_the_parent_end_of_a_closed_scheduler() -> None:
    sched: Any = schedule_mod._Scheduler.__new__(schedule_mod._Scheduler)
    sched.lock = threading.Lock()
    sched.closed = True  # teardown has begun: `_wake` posts nothing
    order = (0, 1)  # test-only: (source index, phase index)
    sched.nodes = {order: SimpleNamespace(finish=None)}
    authority = SimpleNamespace(claim=lambda *a: nullcontext(), session="s")
    sched.ex = SimpleNamespace(store=SimpleNamespace(lease=nullcontext, authority=authority))
    step = schedule_mod.ParentStep(order, "finish")
    out: dict[str, Any] = {}

    def waiter() -> None:
        # the heartbeat is longer than the whole test: only a notification ends the wait in time
        out["ok"] = wait_ended([step], poll_s=30.0, deadline=time.monotonic() + 3.0)
        out["at"] = time.monotonic()

    thread = threading.Thread(target=waiter, daemon=True)
    with cancel.scope():
        thread.start()
        time.sleep(0.1)
        sched._call(step)
        ended = time.monotonic()
        thread.join(5)
    assert out.get("ok") is True and out["at"] - ended < cancel.POLL_S + 0.5, (out, ended)


# ---- T9 (R2-3), structural: every GPU-stage child is spawned out of the console's Ctrl-C ------------------------
def test_the_linux_guard_ignores_sigint_before_it_execs() -> None:
    guard = cancel._PDEATHSIG_GUARD
    assert guard.index("signal.SIG_IGN") < guard.index("os.execv")


def test_the_worker_script_ignores_sigint_before_its_package_import() -> None:
    text = open(stdio.__file__, encoding="utf-8").read()  # noqa: SIM115 - read once
    guard, package = "signal.signal(signal.SIGINT, signal.SIG_IGN)", "from curation import cancel"
    assert text.index(guard) < text.index(package)


def test_the_probe_sampler_and_worker_spawns_pass_the_new_group_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, int]] = []

    def refuse(argv: Any, **kwargs: Any) -> Any:
        """TEST DOUBLE of subprocess.Popen: records the flags, then fails the start (no process is created)."""
        # an absent `creationflags` is Popen's default 0 (POSIX spawns may omit it; T-CIFIX-1129)
        seen.append((str(argv[0]), int(kwargs.get("creationflags", 0))))
        raise OSError("test: no process is created")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    with cancel.scope():
        with pytest.raises(BaseException):  # noqa: B017 - only the recorded call matters
            devices._run(["probe-fixture"], 0.5)
        with pytest.raises(OSError):
            timing._popen(["sampler-fixture"])
        with pytest.raises(OSError):
            stdio.start(None, None, stdio.Channel(), stdio.Channel(), None)  # type: ignore[arg-type]
    expected = 0
    if sys.platform == "win32":  # the constant exists on Windows only; mypy checks one branch per platform
        expected = subprocess.CREATE_NEW_PROCESS_GROUP
    assert [flags for _, flags in seen] == [expected] * 3, seen
