"""T-GPUSTART fix round 1 (decisions 415, 520, 521, 531; R-031, R-040): one ordered clock chain from the stop.

A wait between a stop and the process exit is cut only by the clock that owns the work it waits for: the kill clocks
keep the raw first stop (`cancel.stop_cutoff`), the observation clocks of the evidence writes read the process-wide
observation epoch (`cancel.observe_cutoff`), and `WorkerBounds.settle_after_stop()` = 3C + 2E + Q bounds the stage.
Every launcher, handle, probe and runner here is a labelled TEST DOUBLE; no GPU, no subprocess, no network."""

from __future__ import annotations

import queue
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from gpustart_doubles import ReleaseProbe
from hypothesis import given
from hypothesis import strategies as st
from test_gpustart import SlowLauncher, _run, _settings

from curation import cancel
from curation.cli.rows import committed_rows
from curation.gpu_pass import VramNotReturned, run_gpu_pass
from curation.gpu_pass import run as run_mod
from curation.gpu_pass.bounds import WorkerBounds
from curation.gpu_pass.channel import ResultChannel
from curation.gpu_pass.custody import WorkerLane
from curation.gpu_pass.devices import NvidiaSmiProbe, VramReading, check_returned
from curation.gpu_pass.errors import GpuPassError
from curation.gpu_pass.plan import STAGE
from curation.gpu_pass.run import PassReport, Worker, teardown
from curation.storage import Storage, StorageSettings
from curation.storage.pool import Unsettled
from gp_doubles import FaultPlan, factory_for
from gp_helpers import build_decoded
from stage_helpers import storage_block

BUSY, FREE = "0, 5000, 8000\n", "0, 100, 8000\n"  # test-only: one device above and at its baseline
BASE = {0: VramReading(0, 100.0, 8000.0)}


class ReleasingRunner:
    """TEST DOUBLE of the `nvidia-smi` runner: busy until `free_after` seconds from its creation, then the baseline.
    Records (offset, timeout) of every read."""

    def __init__(self, free_after: float) -> None:
        self.began = time.monotonic()
        self.free_after = free_after
        self.reads: list[tuple[float, float]] = []

    def __call__(self, argv: list[str], timeout: float) -> str:
        offset = time.monotonic() - self.began
        self.reads.append((offset, timeout))
        return FREE if offset >= self.free_after else BUSY


# ---- cancel: kill clock and observation clock ----------------------------------------------------------------------
def test_request_takes_the_terminal_instant_as_the_first_stop() -> None:
    # D2-3: compose passes `at=terminal_at`, so the stage's kill clock and the wave cutoff share one anchor
    with cancel.scope():
        at = time.monotonic() - 1.0
        cancel.request("test", at=at)
        assert cancel.first_stop() == at


def test_the_observation_epoch_moves_observe_cutoff_one_way_and_never_the_kill_clock() -> None:
    # T13b: another stage's epoch never lengthens a graceful or start cutoff; the epoch is reset per command
    with cancel.scope():
        assert cancel.observe_cutoff(1.0) is None
        cancel.observe()
        assert cancel.observe_cutoff(1.0) is None  # no stop: no observation cutoff
    with cancel.scope():
        stop = time.monotonic() - 10.0
        cancel.request("test", at=stop)
        assert cancel.observe_cutoff(1.0) == pytest.approx(stop + 1.0)
        cancel.observe(at=stop + 5.0)
        assert cancel.observe_cutoff(1.0) == pytest.approx(stop + 6.0)
        cancel.observe(at=stop + 2.0)  # one-way: an older instant never moves it back
        assert cancel.observe_cutoff(1.0) == pytest.approx(stop + 6.0)
        assert cancel.stop_cutoff(1.0) == pytest.approx(stop + 1.0)
        assert WorkerBounds(9.0, 9.0, 9.0, 1.0).graceful_cutoff(stop) == pytest.approx(stop + 1.0)
    with cancel.scope():
        cancel.request("test", at=stop)
        assert cancel.observe_cutoff(1.0) == pytest.approx(stop + 1.0)


# ---- the stage bound -----------------------------------------------------------------------------------------------
def test_settle_after_stop_is_three_cpu_clocks_two_exit_windows_and_the_last_query() -> None:
    # non-default values of every term (C 0.3, E 0.7, Q 5.0)
    assert WorkerBounds(1.0, 2.0, 0.7, 0.3).settle_after_stop(5.0) == pytest.approx(3 * 0.3 + 2 * 0.7 + 5.0)


@given(
    c=st.floats(0.01, 50.0),
    e=st.floats(0.01, 50.0),
    q=st.floats(0.01, 50.0),
    stop_s=st.floats(0.01, 100.0),
    entry=st.floats(-50.0, 50.0),
)
def test_every_link_of_the_chain_ends_by_the_stage_bound_and_a_full_chain_is_tight(
    c: float, e: float, q: float, stop_s: float, entry: float
) -> None:
    # the chain of section 4c: graceful (<= C) -> reap (E) -> VRAM poll (E) -> last read (Q) + its reap (C) -> tail (C)
    bounds = WorkerBounds(1.0, stop_s, e, c)
    with cancel.scope():
        stop = time.monotonic()
        cancel.request("property", at=stop)
        graceful = bounds.graceful_cutoff(stop + entry)
        reaped = graceful + e
        polled = reaped + e
        tail = polled + q + c + c
        settle = stop + bounds.settle_after_stop(q)
        assert graceful <= stop + c + 1e-9 and tail <= settle + 1e-6
        if entry >= 0 and stop_s >= c:
            assert tail == pytest.approx(settle)  # every link to its limit reaches the bound: no spare C


# ---- W5: the VRAM return poll (F1, F2, D2-2) -----------------------------------------------------------------------
def test_vram_back_in_the_tail_of_the_window_is_read_at_the_deadline() -> None:
    # T1 (F1): window 0.5 s, pause 0.4 s, VRAM back at 0.45 s: the old last read at 0.4 s missed it
    runner = ReleasingRunner(0.45)
    probe = NvidiaSmiProbe(1.0, runner, executable="smi")
    with cancel.scope():
        got = check_returned(probe, BASE, 1.0, deadline=runner.began + 0.5, poll_s=0.4)
    assert got[0].used_mb == 100.0
    assert 0.48 <= runner.reads[-1][0] < 0.7  # at the deadline, never one full pause past it


def test_an_exit_key_below_poll_s_reads_at_its_deadline_with_the_query_allowance() -> None:
    # T2 (F2, D2-2): exit window 0.05 s below the pause 0.2 s; the read at the deadline gets the query timeout
    # (`runtime.vram_check.query_timeout_s`), never a zero budget (`DeviceUnavailable`)
    # busy on the first read whenever it lands (a loaded machine may start it late), back from the second read on
    runner = ReleasingRunner(99.0)
    first = runner.__call__

    def once_busy(argv: list[str], timeout: float) -> str:
        return BUSY if first(argv, timeout) == BUSY and len(runner.reads) == 1 else FREE

    probe = NvidiaSmiProbe(1.5, once_busy, executable="smi", teardown_s=0.1)
    report = PassReport("gpu_pass")
    with cancel.scope():
        run_mod.check_vram_returned(report, probe, BASE, 1.0, deadline=runner.began + 0.05, poll_s=0.2)
    assert report.after[0].used_mb == 100.0 and report.vram_error == ""
    assert len(runner.reads) == 2 and runner.reads[-1][0] >= 0.04
    assert runner.reads[-1][1] > 1.0  # the last read has the query allowance, not what is left of the window


def test_vram_still_above_at_the_deadline_is_refused() -> None:
    runner = ReleasingRunner(99.0)
    probe = NvidiaSmiProbe(1.0, runner, executable="smi")
    with cancel.scope(), pytest.raises(VramNotReturned):
        check_returned(probe, BASE, 1.0, deadline=runner.began + 0.1, poll_s=0.04)
    assert runner.reads[-1][0] >= 0.09


# ---- W2: the graceful cutoff after a stop that arrives during it ---------------------------------------------------
def test_a_stop_during_the_graceful_window_kills_at_stop_plus_the_cpu_clock(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # T5: graceful window 5 s, the worker exits SLOW_S after its stop message; a stop 0.05 s into the window kills it
    # at stop + C (0.05 s), before its own exit
    original = run_mod._finish_stage

    def stop_soon(*args: Any) -> None:
        threading.Timer(0.05, cancel.request, ("test: stop during the graceful window",)).start()
        original(*args)

    monkeypatch.setattr(run_mod, "_finish_stage", stop_soon)
    probe = ReleaseProbe()
    launcher = SlowLauncher(probe=probe)
    try:
        _run(root, _settings(root), launcher, probe, "graceful-stop")
    except (cancel.Cancelled, GpuPassError):
        pass
    assert [h.calls for h in launcher.slow] == [["kill"]]


# ---- W3, W4: the start-cutoff kill and its reap window (F4c, R2-6) -------------------------------------------------
def test_a_worker_killed_at_its_start_cutoff_retires_one_exit_window_later_and_teardown_ends_there() -> None:
    gate = threading.Event()

    class HandleDouble:  # TEST DOUBLE of a worker process handle: dies on kill
        pid = 98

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
    bounds = WorkerBounds(0.1, 5.0, 0.4, 5.0)  # test-only: start 0.1 s, graceful 5 s, exit 0.4 s, CPU 5 s
    results = ResultChannel(queue.Queue(), bounds)
    lane = WorkerLane("review", "scores", 0, launcher)
    with cancel.scope():
        try:
            with pytest.raises(GpuPassError, match="during"):
                lane.start(SimpleNamespace, results.raw, bounds)
            killed = time.monotonic()
            assert lane.admitted_at is not None and lane.retire_at is not None
            # T14: the kill at the start cutoff keeps one exit window to reap, from the kill (code fix round 1)
            assert lane.admitted_at + 0.1 + 0.4 - 0.02 <= lane.retire_at <= killed + 0.4 + 0.02
            began = time.monotonic()
            try:
                teardown({0: Worker(lane, lane)}, results, launcher, 5.0, PassReport("probe"))
            except GpuPassError:
                pass  # still in its start at retirement: named unsettled
            # T6: the reap wait ends at the lane's `retire_at`, never graceful (5 s) + exit
            assert time.monotonic() - began < 2.0
        finally:
            gate.set()
            lane.release()
            results.retire()


# ---- R2-5: the reads table names every reader of the exit key and the VRAM pause -----------------------------------
def test_the_exit_key_is_read_by_s2_and_s4_and_the_vram_pause_by_s2_s3_s4() -> None:
    from curation.profile.reads import readers

    assert {"S2", "S4"} <= readers("gpu_pass.worker_exit_timeout_s", {})
    assert {"S2", "S3", "S4"} <= readers("runtime.vram_check.poll_s", {})


def test_the_s4_settle_bound_follows_its_vram_check() -> None:
    # T16 (D2-6): 3C + E + Q with a GPU return check, else 2C (non-default values)
    from curation.dedup.vram import settle_after_stop

    check = SimpleNamespace(before=True, after_must_match_baseline=True, query_timeout_s=4.0)
    gpu = SimpleNamespace(vram_check=check, teardown_timeout_s=0.25, worker_exit_timeout_s=1.5)
    settings: Any = SimpleNamespace(compute="gpu", gpu_pass=gpu)
    assert settle_after_stop(settings) == pytest.approx(3 * 0.25 + 1.5 + 4.0)
    settings.compute = "cpu"
    assert settle_after_stop(settings) == pytest.approx(2 * 0.25)


# ---- W11: an evidence write after a bounded settle (C1, D2-1)------------------------------------------------------
def test_the_pass_timing_after_a_settle_past_stop_plus_c_is_written_through_the_real_pool(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # T13: the shards are committed, then a stop is recorded at the settle entry, anchored `backdate_s` earlier (D2-3
    # `at`: compose passes the terminal instant of another stage), so its stop + C has already expired; the worker is
    # reaped SLOW_S after its kill and the VRAM is back SLOW_S later, and the bounded steps observe the epoch there.
    # Then the run summary's committed-rows read (`cli.rows.committed_rows`, as compose's `describe` after a GPU step)
    # runs through the real read `BoundedPool` of the real store (no storage double): its owner wait must be capped
    # at epoch + C, never at the expired stop + C (W11, `pool.py` `observe_cutoff`). The pass timing write itself goes
    # to the backend writer directly (no pool) under the CPU clock of the teardown (W8); it is checked too.
    # test-only: C, and how far the stop's anchor lies before the settle entry
    teardown_s, backdate_s = 1.0, 1.5
    original = run_mod._finish_stage

    def stop_first(*args: Any) -> None:
        cancel.request("test: stop at the settle entry", at=time.monotonic() - backdate_s)
        original(*args)

    monkeypatch.setattr(run_mod, "_finish_stage", stop_first)
    probe = ReleaseProbe()
    settings = _settings(root, **{"runtime.teardown_timeout_s": teardown_s})
    decoded, _, _ = build_decoded(root, 2)  # the decode pass under its helper's 5 s clock
    decoded.close("run-1")
    # one command clock, as in production (`runtime.teardown_timeout_s` binds the store and the stage): the store's
    # pools get the stage's C, so the expired stop + C is inside this test's reach
    store = Storage.open(
        StorageSettings.from_values(storage_block(root), teardown_timeout_s=teardown_s, resume=True),
        root,
        "run-1",
    )
    log = root / "events-timing-after-settle"
    log.mkdir()
    report: Any = None
    launcher = SlowLauncher(probe=probe)
    try:
        with cancel.scope():
            try:
                report = run_gpu_pass(
                    store,
                    settings,
                    run_id="timing-after-settle",
                    adapter_factory=factory_for(FaultPlan(str(log))),
                    launcher=launcher,
                    probe=probe,
                    sleep=lambda s: None,
                )
            except (cancel.Cancelled, GpuPassError) as exc:
                carrier: Any = exc  # the pass report rides on the raised error; neither class declares it
                report = carrier.report
            stop, origin = cancel.first_stop(), cancel.observe_origin()
            assert stop is not None and origin is not None
            began = time.monotonic()
            # the precondition of W11: the read starts after the expired stop + C, from an epoch it may still use
            assert began > stop + teardown_s and origin > stop + teardown_s, (began - stop, origin - stop)
            try:
                rows = committed_rows(store, [STAGE])
            except Unsettled as exc:
                pytest.fail(f"{exc}: the read began {began - origin:.3f} s after the epoch, C {teardown_s} s")
    finally:
        launcher.release_workers()  # the worker thread of the stopped pass still holds a store of its own
        store.close("timing-after-settle")
    assert report.shards and report.vram_error == ""
    assert rows.shards == len(report.shards) and rows.rows > 0, rows
    assert report.timing_key, report.timing_note
