"""T-GPUSTART (decisions 520, 521): GPU worker start, graceful exit, reap and VRAM return are bounded by their own
stage keys (`worker_start_timeout_s`, `worker_stop_s`, `worker_exit_timeout_s`), never by the CPU teardown clock
`runtime.teardown_timeout_s`. Timings are scaled: the teardown clock is 0.05 s, the GPU bounds are seconds, the
doubles take 0.2-0.3 s. Every launcher, handle, probe and popen here is a labelled TEST DOUBLE."""

from __future__ import annotations

import dataclasses
import io
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from gpustart_doubles import SLOW_S, ReleaseProbe, SlowHandle

from curation import cancel, timing
from curation.cli import compose
from curation.external import ExternalSnapshot
from curation.gpu_pass import run as run_mod
from curation.gpu_pass import run_gpu_pass
from curation.gpu_pass.bounds import WorkerBounds
from curation.gpu_pass.errors import GpuPassError
from curation.gpu_pass.settings import GpuPassConfigError
from gp_doubles import FaultPlan, factory_for
from gp_helpers import ThreadLauncher, build_decoded, settings_of

TEARDOWN_S = 0.05  # test-only: the CPU teardown clock, shorter than every double below
BOUND_S = 5.0  # test-only: the GPU worker bounds under test


def _settings(root: Path, **overrides: Any) -> Any:
    values: dict[str, Any] = {
        "runtime.teardown_timeout_s": TEARDOWN_S,
        "runtime.vram_check.poll_s": 0.05,
        "gpu_pass.worker_stop_s": BOUND_S,
        "gpu_pass.worker_start_timeout_s": BOUND_S,
        "gpu_pass.worker_exit_timeout_s": BOUND_S,
    }
    values.update(overrides)
    return settings_of(root, **values)


class SlowLauncher(ThreadLauncher):
    """TEST DOUBLE of `ProcessLauncher`: the start takes `start_s`; the worker is the real `worker_main` on a thread
    behind a `SlowHandle`, or no worker at all (`idle`: nothing answers, a stop is recorded in the start)."""

    def __init__(
        self, *, start_s: float = 0.0, probe: ReleaseProbe | None = None, idle: bool = False
    ) -> None:
        super().__init__()
        self.start_s, self.probe, self.idle = start_s, probe, idle
        self.slow: list[SlowHandle] = []

    def start(self, args: Any, jobs: Any, results: Any) -> Any:
        time.sleep(self.start_s)
        if self.idle:
            handle = SlowHandle(None, self.probe)
            cancel.request("test: stop recorded after the worker start")
        else:
            inner: Any = super().start(
                args, jobs, results
            )  # the thread launcher's handle keeps its `_thread`
            handle = SlowHandle(inner._thread, self.probe)
        self.slow.append(handle)
        return handle


def _run(
    root: Path,
    settings: Any,
    launcher: ThreadLauncher,
    probe: Any,
    run_id: str,
    *,
    sampler_factory: Any = None,
) -> Any:
    store, _, _ = build_decoded(root, 2)
    log = root / f"events-{run_id}"
    log.mkdir()
    try:
        with cancel.scope():
            return run_gpu_pass(
                store,
                settings,
                run_id=run_id,
                adapter_factory=factory_for(FaultPlan(str(log))),
                launcher=launcher,
                probe=probe,
                sleep=lambda s: None,
                sampler_factory=sampler_factory,
            )
    finally:
        store.close(run_id)


def test_a_worker_start_slower_than_the_teardown_clock_is_adopted_within_the_start_bound(root: Path) -> None:
    launcher = SlowLauncher(start_s=SLOW_S)
    report = _run(root, _settings(root), launcher, ReleaseProbe(), "slow-start")
    assert not report.failed and report.unsettled == ()
    assert len(launcher.slow) == 1


def test_a_start_past_the_configured_start_bound_is_refused_at_that_cutoff(root: Path) -> None:
    # non-default override observed at the cutoff: the CPU clock is generous, the start key is not
    settings = _settings(
        root, **{"runtime.teardown_timeout_s": BOUND_S, "gpu_pass.worker_start_timeout_s": 0.05}
    )
    with pytest.raises(GpuPassError, match="during worker start"):
        _run(root, settings, SlowLauncher(start_s=SLOW_S), ReleaseProbe(), "start-refused")


def test_a_worker_exiting_after_its_stop_within_worker_stop_s_is_never_killed_and_vram_returns(
    root: Path,
) -> None:
    probe = ReleaseProbe()
    launcher = SlowLauncher(probe=probe)
    report = _run(root, _settings(root), launcher, probe, "graceful")
    assert [h.calls for h in launcher.slow] == [[]]  # graceful exit: no kill
    assert report.unsettled == () and not report.workers_alive
    assert report.vram_error == "" and report.after  # the VRAM came back `SLOW_S` after the exit
    assert probe.reads >= 3  # baseline, at least one busy read, the returned read: the check polled
    # section 5 evidence-only durations: one sample each, in the order of what the doubles take
    d = report.durations
    assert sorted(d) == ["graceful_exit_s", "ready_s", "reap_s", "start_s", "vram_return_s"]
    assert all(len(v) == 1 and v[0] >= 0 for v in d.values()), d
    assert d["graceful_exit_s"][0] >= SLOW_S * 0.9 and d["vram_return_s"][0] >= SLOW_S * 0.5, d


def test_a_vram_return_slower_than_the_exit_bound_is_refused_after_polling(root: Path) -> None:
    # refusal side of the VRAM return window: the exit key ends the poll, the last excess is the error
    probe = ReleaseProbe()
    settings = _settings(root, **{"gpu_pass.worker_exit_timeout_s": SLOW_S / 3})
    with pytest.raises(GpuPassError, match="above the baseline") as caught:
        _run(root, settings, SlowLauncher(probe=probe), probe, "vram-late")
    assert "above the baseline" in caught.value.report.vram_error  # type: ignore[attr-defined]


def test_the_cli_evidence_lines_carry_every_duration_sample() -> None:
    from types import SimpleNamespace

    from curation.cli import outcome

    report = SimpleNamespace(durations={"start_s": [0.25, 1.5], "vram_return_s": [8.125]})
    assert "worker lifecycle durations (s): start_s 0.250 1.500; vram_return_s 8.125" in (
        outcome._evidence_lines(report)
    )


def test_the_pass_gives_the_sampler_the_stage_start_key(root: Path) -> None:
    # non-default override reaches the sampler (`run._make_sampler`); the CPU clock stays the stop clock
    settings = _settings(
        root, **{"gpu_pass.profiling.sample_s": 0.5, "gpu_pass.worker_start_timeout_s": 7.25}
    )
    built = run_mod._make_sampler(
        lambda i, g: timing.UtilizationSampler("smi", i, g), settings, [0], run_mod.PassReport("gpu_pass")
    )
    assert built is not None and (built.start_timeout_s, built.teardown_timeout_s) == (7.25, TEARDOWN_S)


def test_worker_stop_s_is_the_graceful_window_and_a_short_one_kills_inside_the_exit_bound(root: Path) -> None:
    # non-default override of `worker_stop_s`: below the exit time, the worker is killed, then reaped within the exit
    # bound (no unsettled record); before T-GPUSTART the key was capped by the teardown clock and never observable
    probe = ReleaseProbe()
    launcher = SlowLauncher(probe=probe)
    report = _run(root, _settings(root, **{"gpu_pass.worker_stop_s": 0.05}), launcher, probe, "short-stop")
    assert [h.calls for h in launcher.slow] == [["kill"]]
    assert report.unsettled == () and report.vram_error == ""


def test_a_short_exit_bound_reports_the_unreaped_worker(root: Path) -> None:
    # refusal side of `worker_exit_timeout_s`: a reap slower than the key is a named unsettled worker
    settings = _settings(root, **{"gpu_pass.worker_stop_s": 0.05, "gpu_pass.worker_exit_timeout_s": 0.05})
    with pytest.raises(GpuPassError, match="unsettled worker teardown"):
        _run(root, settings, SlowLauncher(probe=ReleaseProbe()), ReleaseProbe(), "short-exit")


def test_after_a_recorded_stop_the_worker_is_killed_and_reaped_within_the_exit_bound(root: Path) -> None:
    probe = ReleaseProbe()
    launcher = SlowLauncher(probe=probe, idle=True)
    with pytest.raises(cancel.Cancelled) as caught:
        _run(root, _settings(root), launcher, probe, "stopped")
    report = caught.value.report  # type: ignore[attr-defined]
    assert [h.calls for h in launcher.slow] == [["kill"]]
    assert report.unsettled == () and not report.workers_alive
    assert report.vram_error == ""  # the return check after a stop reads within the exit bound too


class SlowSpawn:
    """TEST DOUBLE of the sampler child, returned by a popen that takes `SLOW_S` (a loaded Win32 spawn)."""

    def __init__(self) -> None:
        self.stdout: Any = io.StringIO("")
        self.pid = 5151
        self.code: int | None = None
        self.exited = threading.Event()

    def poll(self) -> int | None:
        return self.code

    def terminate(self) -> None:
        self.kill()

    def kill(self) -> None:
        self.code = -9
        self.exited.set()

    def wait(self, timeout: float | None = None) -> int:
        self.exited.wait(BOUND_S)
        return self.code if self.code is not None else -9


def _slow_popen(argv: list[str]) -> SlowSpawn:
    time.sleep(SLOW_S)
    return SlowSpawn()


def test_a_sampler_spawn_slower_than_the_teardown_clock_starts_within_the_stage_start_key() -> None:
    sampler = timing.UtilizationSampler(
        "nvidia-smi", 0.25, [0], popen=_slow_popen, teardown_timeout_s=TEARDOWN_S
    )
    sampler.start_timeout_s = BOUND_S
    with cancel.scope():
        try:
            try:
                sampler.start()
            except cancel.Cancelled as exc:  # a BaseException: failed here, never a session interrupt
                pytest.fail(f"the sampler start was refused: {exc}")
            assert sampler.pid == 5151
        finally:
            sampler.stop(deadline=time.monotonic() + BOUND_S)
            sampler.release()


def test_a_sampler_spawn_past_the_start_key_is_refused() -> None:
    sampler = timing.UtilizationSampler(
        "nvidia-smi", 0.25, [0], popen=_slow_popen, teardown_timeout_s=BOUND_S
    )
    sampler.start_timeout_s = 0.05
    with cancel.scope():
        try:
            with pytest.raises(TimeoutError, match="start timeout"):
                sampler.start()
        finally:
            sampler.stop(deadline=time.monotonic() + BOUND_S)
            sampler.release()


class SlowExitStream:
    """TEST DOUBLE of a sampler stdout pipe: emits lines, waits for `release` on EOF, and closes cleanly."""

    def __init__(self, release: threading.Event, lines: list[str] | None = None) -> None:
        self._release = release
        self._lines = list(lines or ["0, 12, 512\n"])
        self.closed = False

    def __iter__(self) -> SlowExitStream:
        return self

    def __next__(self) -> str:
        if self._lines:
            return self._lines.pop(0)
        self._release.wait(BOUND_S)
        raise StopIteration

    def close(self) -> None:
        self.closed = True


class SlowExitSpawn:
    """TEST DOUBLE of the sampler child whose OS exit and stdout EOF finish `exit_s` after `kill()`."""

    def __init__(self, exit_s: float) -> None:
        self._exit_s = exit_s
        self.done = threading.Event()
        self.stdout: Any = SlowExitStream(self.done)
        self.pid = 5252
        self.code: int | None = None
        self._killing = False

    def poll(self) -> int | None:
        return self.code

    def terminate(self) -> None:
        self.kill()

    def kill(self) -> None:
        if self._killing:
            return
        self._killing = True

        def finish() -> None:
            time.sleep(self._exit_s)
            self.code = 1
            self.done.set()

        threading.Thread(target=finish, name="test-slow-sampler-exit", daemon=True).start()

    def wait(self, timeout: float | None = None) -> int:
        if self.done.wait(timeout):
            return self.code if self.code is not None else 1
        raise subprocess.TimeoutExpired("nvidia-smi", timeout or 0.0)


def _sampler_factory(spawn_fn: Any, *, created: list[timing.UtilizationSampler] | None = None) -> Any:
    def factory(interval_s: float, devices: Any) -> timing.UtilizationSampler:
        sampler = timing.UtilizationSampler("nvidia-smi", interval_s, devices, popen=spawn_fn)
        if created is not None:
            created.append(sampler)
        return sampler

    return factory


def test_the_pass_gives_the_sampler_the_stage_exit_key(root: Path) -> None:
    settings = _settings(root, **{"gpu_pass.profiling.sample_s": 0.5, "gpu_pass.worker_exit_timeout_s": 9.25})
    built = run_mod._make_sampler(
        lambda i, g: timing.UtilizationSampler("smi", i, g), settings, [0], run_mod.PassReport("gpu_pass")
    )
    assert built is not None and (built.exit_timeout_s, built.teardown_timeout_s) == (9.25, TEARDOWN_S)


def test_worker_exit_timeout_sentinel_refused_for_sampler_pass(root: Path) -> None:
    with pytest.raises(GpuPassConfigError, match="worker_exit_timeout_s"):
        _settings(root, **{"gpu_pass.profiling.sample_s": 0.5, "gpu_pass.worker_exit_timeout_s": 0.0})
    unmeasured = dataclasses.replace(
        _settings(root, **{"gpu_pass.profiling.sample_s": 0.5}), worker_exit_timeout_s=None
    )
    with pytest.raises(GpuPassConfigError, match="worker_exit_timeout_s"):
        _ = unmeasured.worker_bounds


def test_a_sampler_exit_slower_than_teardown_clock_settles_within_worker_exit_timeout(root: Path) -> None:
    # cpu_clock (0.25 s) is shorter than sampler exit (0.4 s) + VRAM release (0.3 s); both pause it
    probe = ReleaseProbe()
    created: list[timing.UtilizationSampler] = []
    settings = _settings(
        root,
        **{
            "runtime.teardown_timeout_s": 0.25,
            "gpu_pass.profiling.sample_s": 0.5,
            "gpu_pass.worker_exit_timeout_s": BOUND_S,
        },
    )
    report = _run(
        root,
        settings,
        SlowLauncher(probe=probe),
        probe,
        "sampler-slow-exit",
        sampler_factory=_sampler_factory(lambda _argv: SlowExitSpawn(0.4), created=created),
    )
    assert not report.failed and report.sampler_unsettled == ""
    assert report.sampler_alive_pid is None
    assert not report.sampler_reader_alive and not report.sampler_pipe_open
    assert report.sampler_key != "" and report.timing_key != ""
    assert len(created) == 1 and not created[0].owned


def test_a_sampler_exit_past_worker_exit_timeout_fails_with_exact_cause(root: Path) -> None:
    # generous CPU teardown clock (5.0 s), tight worker_exit_timeout_s (0.05 s): timeout names PID 5252
    spawns: list[SlowExitSpawn] = []

    def spawn(_argv: list[str]) -> SlowExitSpawn:
        child = SlowExitSpawn(0.5)
        spawns.append(child)
        return child

    settings = _settings(
        root,
        **{
            "runtime.teardown_timeout_s": BOUND_S,
            "runtime.vram_check.before": False,
            "runtime.vram_check.after_must_match_baseline": False,
            "gpu_pass.profiling.sample_s": 0.5,
            "gpu_pass.worker_exit_timeout_s": 0.05,
        },
    )
    try:
        with pytest.raises(GpuPassError, match="exit unknown") as caught:
            _run(
                root,
                settings,
                ThreadLauncher(),
                ReleaseProbe(),
                "sampler-exit-timeout",
                sampler_factory=_sampler_factory(spawn),
            )
        report = caught.value.report  # type: ignore[attr-defined]
        assert report.sampler_alive_pid == 5252 and report.sampler_key == ""
    finally:
        for child in spawns:
            child.done.wait(BOUND_S)
        timing.unsettled()


def test_standalone_sampler_stop_after_ctrl_c_keeps_exit_timeout_window() -> None:
    spawn = SlowExitSpawn(0.25)
    sampler = timing.UtilizationSampler(
        "nvidia-smi",
        0.25,
        [0],
        popen=lambda _argv: spawn,
        teardown_timeout_s=TEARDOWN_S,
        start_timeout_s=BOUND_S,
        exit_timeout_s=BOUND_S,
    )
    with cancel.scope():
        try:
            sampler.start()
            cancel.request("test: user interrupt before stop")
            time.sleep(0.08)
            sampler.stop()
            assert sampler.abandoned is None and not sampler.owned
        finally:
            sampler.stop(deadline=time.monotonic() + BOUND_S)
            sampler.release()
            spawn.done.wait(BOUND_S)
            timing.unsettled()


def test_stop_sampler_classifies_consistently_from_sealed_snapshot() -> None:
    snap = ExternalSnapshot(
        name="GPU utilization sampler",
        pid=6161,
        code=None,
        starter=1,
        streams=(("stdout", 11, "reading"),),
        signal_at=None,
        signal_error="",
        signal_entered=None,
        signal_finished=True,
        deadline=1.0,
        observed_at=1.0,
    )

    class _SettledRightAfterSeal:
        pid = 6161
        abandoned = snap
        owned = False
        child_alive = False
        reader_alive = False

        def stop(self, *, deadline: float | None = None) -> None:
            return None

        def release(self) -> None:
            return None

    report = run_mod.PassReport("gpu_pass")
    sampler: Any = _SettledRightAfterSeal()
    run_mod._stop_sampler(sampler, report, deadline=time.monotonic() + BOUND_S)
    store_unused: Any = None
    run_mod._keep_samples(sampler, store_unused, "r1", report, deadline=time.monotonic() + BOUND_S)
    assert report.sampler_alive_pid == 6161
    assert report.sampler_unsettled == snap.text()
    assert not report.sampler_reader_alive and not report.sampler_pipe_open
    assert report.sampler_key == ""


def test_compose_gpu_settles_adds_sampler_exit_budget_when_profiling_enabled(root: Path) -> None:
    off = _settings(root, **{"gpu_pass.profiling.sample_s": None, "gpu_pass.worker_exit_timeout_s": 6.25})
    on = _settings(root, **{"gpu_pass.profiling.sample_s": 0.5, "gpu_pass.worker_exit_timeout_s": 6.25})
    concepts = SimpleNamespace(
        gpu=SimpleNamespace(teardown_timeout_s=0.05, vram_check=SimpleNamespace(query_timeout_s=1.0)),
        run=SimpleNamespace(bounds=lambda _t: WorkerBounds(1.0, 2.0, 3.0, 0.05)),
    )
    dedup = SimpleNamespace(gpu_pass=off, compute="cpu")
    s2_off, _, _ = compose._gpu_settles(off, concepts, dedup)
    s2_on, _, _ = compose._gpu_settles(on, concepts, dedup)
    assert s2_off == off.worker_bounds.settle_after_stop(off.vram_check.query_timeout_s)
    assert s2_on == on.worker_bounds.settle_after_stop(on.vram_check.query_timeout_s) + 6.25
