"""CPU controls for the pass teardown deadline and the device polling clock."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast

import pytest

from curation import timing
from curation.gpu_pass import devices
from curation.gpu_pass import run as gpu
from curation.gpu_pass.errors import DeviceBusy, DeviceUnavailable
from curation.storage import Storage


@pytest.mark.parametrize("held", ["stdout", "stderr"])
def test_probe_seals_both_pipe_identities_before_releasing_a_held_reader(
    monkeypatch: pytest.MonkeyPatch, held: str
) -> None:
    entered, release = threading.Event(), threading.Event()
    closed = {name: threading.Event() for name in ("stdout", "stderr")}
    original = subprocess.Popen
    started: list[subprocess.Popen[str]] = []

    class Pipe:
        def __init__(self, stream: Any, name: str) -> None:
            self.stream, self.name = stream, name

        def read(self) -> str:
            if self.name == held:
                entered.set()
                assert release.wait(5)
            return str(self.stream.read())

        def close(self) -> None:
            self.stream.close()
            closed[self.name].set()

    def spawn(*args: Any, **kwargs: Any) -> Any:
        proc = original(*args, **kwargs)
        started.append(proc)
        for name in closed:
            setattr(proc, name, Pipe(getattr(proc, name), name))
        return proc

    monkeypatch.setattr(subprocess, "Popen", spawn)
    try:
        with pytest.raises(subprocess.TimeoutExpired) as caught:
            devices._run([sys.executable, "-B", "-c", "print('0,1,2')"], 0.5)
        assert entered.is_set()
        peer = "stdout" if held == "stderr" else "stderr"
        assert closed[peer].is_set() and not closed[held].is_set()
        notes = " ".join(caught.value.__notes__)
        assert f"{held}=reading" in notes and f"{peer}=closed" in notes
        assert f"pid {started[0].pid}" in notes
    finally:
        release.set()
        for proc in started:
            proc.wait(timeout=5)
    assert closed[held].wait(2)


def test_sampler_signal_and_status_own_one_real_cpu_child() -> None:
    started: list[subprocess.Popen[str]] = []

    def spawn(argv: list[str]) -> Any:
        env = os.environ.copy()
        executable = sys.executable
        if sys.platform == "win32":
            executable = getattr(sys, "_base_executable", executable)
            env["__PYVENV_LAUNCHER__"] = sys.executable
        proc = subprocess.Popen(  # noqa: S603 - fixture interpreter, no shell
            [executable, "-B", "-c", "import time;print('0,87,1024',flush=True);time.sleep(10)"],
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )
        started.append(proc)
        return proc

    sampler = timing.UtilizationSampler("cpu-fixture", 0.25, [0], popen=spawn, teardown_timeout_s=2)
    try:
        sampler.start()
        deadline = time.monotonic() + 2
        while not sampler.rows and time.monotonic() < deadline:
            time.sleep(0.01)
        sampler.stop(deadline=deadline)
        assert sampler.rows[0][1:] == (0, 87.0, 1024.0)
        (proc,) = started
        assert sampler.pid == proc.pid and proc.poll() is not None
        assert proc.stdout is not None and proc.stdout.closed
        first = sampler._sealed
        assert first is not None and first.signal_at is not None and first.code is not None
        sampler.stop()
        assert sampler._sealed is first
    finally:
        for proc in started:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)


def test_busy_device_wait_ends_at_the_availability_deadline() -> None:
    ticks = [0.0]
    sleeps = []

    class Busy:
        allowance_s = 0.0  # test-only: the `VramProbe` member (the former `read_allowance` fallback)

        def read(self) -> dict[int, devices.VramReading]:
            return {0: devices.VramReading(0, 1024, 1024)}

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        ticks[0] += seconds

    with pytest.raises(DeviceBusy):
        devices.wait_for_free(Busy(), (0,), 1, 0.25, 2, clock=lambda: ticks[0], sleep=sleep)
    assert sleeps == [0.25]


def test_timing_sink_keeps_its_lease_and_cannot_change_the_sealed_report(monkeypatch: Any) -> None:
    entered, release, released, returned = (threading.Event() for _ in range(4))
    report = gpu.PassReport("fixture")

    class Store:
        @contextmanager
        def lease(self) -> Iterator[None]:
            try:
                yield
            finally:
                released.set()

    def sink(*args: Any) -> tuple[str, str]:
        entered.set()
        assert release.wait(5)
        return "late-key", ""

    monkeypatch.setattr(gpu, "record_pass", sink)

    def caller() -> None:
        try:
            gpu.write_pass_timing(
                cast(Storage, Store()), "gpu_pass", "fixture", report, deadline=time.monotonic() + 0.3
            )
        finally:
            returned.set()

    thread = threading.Thread(target=caller, daemon=True)
    thread.start()
    try:
        assert entered.wait(1)
        assert returned.wait(1)
        assert not released.is_set()
        assert report.timing_key == "" and "cutoff" in report.timing_note
        sealed = report.timing_note
    finally:
        release.set()
        thread.join(5)
    assert released.wait(1)
    assert report.timing_key == "" and report.timing_note == sealed


@pytest.mark.parametrize("operation", ["discovery", "availability", "sampler construction"])
def test_preflight_cutoff_while_operation_is_held(operation: str) -> None:
    from types import SimpleNamespace

    entered, release, finished = (threading.Event() for _ in range(3))

    def held(*args: Any) -> None:
        entered.set()
        try:
            assert release.wait(5)
        finally:
            finished.set()

    calls = 0

    class Probe:
        allowance_s = 0.0  # test-only: the `VramProbe` member (the former `read_allowance` fallback)

        def read(self) -> dict[int, devices.VramReading]:
            nonlocal calls
            calls += 1
            if operation == "discovery" or calls == 2:
                held()
            return {0: devices.VramReading(0, 4096, 1024)}

    settings: Any = SimpleNamespace(
        gpus=(0,),
        vram_check=SimpleNamespace(before=True, query_timeout_s=0.2, wait_timeout_s=0.2, poll_s=0.1),
        vram_budget_gb=1.0,
        teardown_timeout_s=0.2,
        profiling_sample_s=0.1,
    )
    report = gpu.PassReport("fixture")
    try:
        if operation == "sampler construction":
            assert gpu._make_sampler(held, settings, [0], report) is None
            assert "cutoff" in report.sampler_note
        else:
            with pytest.raises(DeviceUnavailable, match="cutoff"):
                devices.device_baseline(settings, Probe(), sleep=time.sleep, clock=time.monotonic)
        assert entered.is_set() and not finished.is_set()
    finally:
        release.set()
    assert finished.wait(1)
