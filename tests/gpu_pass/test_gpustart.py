"""T-GPUSTART (decisions 520, 521): GPU worker start, graceful exit, reap and VRAM return are bounded by their own
stage keys (`worker_start_timeout_s`, `worker_stop_s`, `worker_exit_timeout_s`), never by the CPU teardown clock
`runtime.teardown_timeout_s`. Timings are scaled: the teardown clock is 0.05 s, the GPU bounds are seconds, the
doubles take 0.2-0.3 s. Every launcher, handle, probe and popen here is a labelled TEST DOUBLE."""

from __future__ import annotations

import io
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from gpustart_doubles import SLOW_S, ReleaseProbe, SlowHandle

from curation import cancel, timing
from curation.gpu_pass import run as run_mod
from curation.gpu_pass import run_gpu_pass
from curation.gpu_pass.errors import GpuPassError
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


def _run(root: Path, settings: Any, launcher: SlowLauncher, probe: Any, run_id: str) -> Any:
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
            with pytest.raises(cancel.Cancelled, match="start unsettled"):
                sampler.start()
        finally:
            sampler.stop(deadline=time.monotonic() + BOUND_S)
            sampler.release()
