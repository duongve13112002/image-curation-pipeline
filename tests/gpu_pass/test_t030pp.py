"""T-030PP: P-2 (can a stage lose a started GPU worker: evidence), N-2 (a probe left owned is named in every later
VRAM read result), N-3 (a sampler child that survives its kill stays owned by the process and is retried), N-4 (a
sampler line whose utilization nvidia-smi did not report keeps its memory sample). CPU only; the children are
labelled doubles, except the two real spawned processes of P-2."""

from __future__ import annotations

import errno
import io
import multiprocessing
import os
import pickle
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

import pytest

from curation import cancel, teardown, timing
from curation.gpu_pass import devices
from curation.gpu_pass import run as run_mod
from curation.gpu_pass.devices import VramReading
from curation.gpu_pass.errors import DeviceBusy, DeviceUnavailable, GpuPassError, VramNotReturned
from curation.gpu_pass.launch import ProcessLauncher, end_of_stream

WAIT_S = 60.0  # test-only: the bound of every wait of a test


@pytest.fixture(autouse=True)
def _nothing_owned() -> Iterator[None]:
    yield
    devices._owned.clear()
    timing._CLOSES.records.clear()


# ---- P-2 ----------------------------------------------------------------------------------------------------------
def sleep_entry(args: Any, jobs: Any, results: Any) -> None:
    """Worker entry of the P-2 test (module level: a spawned child imports it): a CPU child that never answers."""
    time.sleep(120)


class ClosingProcess(multiprocessing.get_context("spawn").Process):  # type: ignore[misc]
    """TEST DOUBLE (module level: the spawned child unpickles it): a real spawned process whose start returns with
    child admission closed, as when the forced exit of a third Ctrl-C arrives while the start is in flight."""

    def start(self) -> None:
        super().start()
        cancel.children.close()


def test_p2_a_worker_started_while_admission_closed_is_killed_and_stays_named_by_the_registry() -> None:
    """The one error between `proc.start()` and the return of the handle is `slot.adopt` refusing (the forced exit
    closed child admission while the start was in flight). The caller never gets the handle, yet the worker is not
    lost: `adopt` killed it and read its exit code, and the registry entry keeps the handle."""
    launcher = ProcessLauncher(entry=sleep_entry)
    launcher._ctx = SimpleNamespace(Process=ClosingProcess)  # type: ignore[assignment]
    with cancel.scope():
        try:
            with pytest.raises(cancel.Cancelled, match="closed child admission; killed"):
                launcher.start(None, None, None)
            entries = [c for c in cancel.children.snapshot() if c.kind == "worker"]
            assert len(entries) == 1 and entries[0].handle is not None
            assert entries[0].exit_code() is not None  # killed and reaped by the starter, by handle
        finally:
            for child in cancel.children.snapshot():
                if child.handle is not None and child.exit_code() is None:
                    child.handle.kill()
                    child.handle.join(WAIT_S)


@pytest.mark.skipif(sys.platform != "win32", reason="win32 spawn creates the process before it pickles")
def test_p2_a_start_that_fails_after_the_os_process_exists_leaves_a_child_that_ends_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`multiprocessing` on win32 calls `CreateProcess` before it pickles the process object, so an argument that
    cannot be pickled makes `start` raise with an OS process that no handle names. That child never receives its
    bootstrap data, so it never runs the worker entry and exits by itself (measured here: the wait below)."""
    if sys.platform == "win32":
        import _winapi

        # test-only: win32 access rights for a wait and an exit code
        synchronize, query_limited = 0x00100000, 0x1000
        created: list[tuple[int, int]] = []
        real = _winapi.CreateProcess

        def recording(*args: Any) -> Any:
            answer = real(*args)
            created.append((answer[2], _winapi.OpenProcess(synchronize | query_limited, False, answer[2])))
            return answer

        monkeypatch.setattr(_winapi, "CreateProcess", recording)  # the module `popen_spawn_win32` calls
        launcher = ProcessLauncher(entry=sleep_entry)
        with pytest.raises(AttributeError, match="local object"):
            launcher.start(lambda: None, None, None)  # a lambda cannot be pickled
        monkeypatch.undo()
        assert len(created) == 1  # the OS process existed when `start` raised
        pid, handle = created[0]
        try:
            began = time.monotonic()
            ended = _winapi.WaitForSingleObject(handle, int(WAIT_S * 1000)) == _winapi.WAIT_OBJECT_0
            print(f"P-2 orphan pid {pid} ended by itself: {ended}, after {time.monotonic() - began:.2f} s")
            if not ended:  # test cleanup, by the recorded handle only
                _winapi.TerminateProcess(_winapi.OpenProcess(0x0001, False, pid), 1)
            assert ended and _winapi.GetExitCodeProcess(handle) != 0  # it never ran the entry
        finally:
            _winapi.CloseHandle(handle)


# ---- N-2 ----------------------------------------------------------------------------------------------------------
class NeverExits:
    """TEST DOUBLE of a probe child that survives its kill."""

    pid = 777

    def __init__(self) -> None:
        self.kills = 0
        self.code: int | None = None

    def kill(self) -> None:
        self.kills += 1

    def poll(self) -> int | None:
        return self.code

    def wait(self, timeout: float | None = None) -> int:
        if self.code is None:
            raise subprocess.TimeoutExpired("nvidia-smi", timeout or 0.0)
        return self.code


def _leave_a_probe_owned() -> teardown.ProcessEnd:
    end = teardown.ProcessEnd(NeverExits())
    devices._owned.append(end)
    return end


GOOD = "0, 100, 8000\n"  # test-only: one device, 100 MiB used of 8000


@pytest.mark.parametrize("case", ["timeout", "os error", "exit code", "parse"])
def test_n2_every_later_failing_read_names_the_probe_still_owned(case: str) -> None:
    _leave_a_probe_owned()

    def runner(argv: list[str], timeout_s: float) -> str:
        if case == "timeout":
            raise subprocess.TimeoutExpired(argv, timeout_s)
        if case == "os error":
            raise OSError("no such executable")
        if case == "exit code":
            raise DeviceUnavailable("nvidia-smi exited with 9: boom")
        return "not, a, reading\n"

    probe = devices.NvidiaSmiProbe(1.0, runner=runner, executable="nvidia-smi")
    for _ in range(2):  # not only the first read after the probe was left
        with pytest.raises(DeviceUnavailable, match="VRAM probe pid 777 was not seen to exit") as caught:
            probe.read()
        assert str(caught.value).count("pid 777") == 1  # named once per result


def test_n2_a_later_read_that_succeeds_names_the_owned_probe_in_the_report() -> None:
    _leave_a_probe_owned()
    probe = devices.NvidiaSmiProbe(1.0, runner=lambda argv, t: GOOD, executable="nvidia-smi")
    baseline = {0: VramReading(0, 100.0, 8000.0)}
    report = run_mod.PassReport("hash")
    for _ in range(2):
        run_mod.check_vram_returned(report, probe, baseline, 10.0)
    assert report.vram_error == "" and report.after == baseline
    named = [line for line in report.secondary if "VRAM probe pid 777" in line]
    assert len(named) == 1  # every result names it; the report keeps one line


def test_n2_a_vram_mismatch_names_the_owned_probe_in_the_vram_error() -> None:
    _leave_a_probe_owned()
    probe = devices.NvidiaSmiProbe(1.0, runner=lambda argv, t: "0, 900, 8000\n", executable="nvidia-smi")
    report = run_mod.PassReport("hash")
    with pytest.raises(VramNotReturned):
        run_mod.check_vram_returned(report, probe, {0: VramReading(0, 100.0, 8000.0)}, 10.0)
    assert "above the baseline" in report.vram_error and "VRAM probe pid 777" in report.vram_error


def test_n2_nothing_is_added_when_no_probe_is_owned() -> None:
    probe = devices.NvidiaSmiProbe(1.0, runner=lambda argv, t: GOOD, executable="nvidia-smi")
    report = run_mod.PassReport("hash")
    run_mod.check_vram_returned(report, probe, {0: VramReading(0, 100.0, 8000.0)}, 10.0)
    assert report.secondary == [] and devices.unsettled_notes() == []


# ---- N-3, N-4 -----------------------------------------------------------------------------------------------------
class Smi:
    """TEST DOUBLE of the sampler child: canned lines, then end of stream. `survives`: terminate and kill do not
    end it until the test sets `code`."""

    def __init__(self, lines: list[str], *, pid: int = 4343, survives: bool = False) -> None:
        self.stdout: Any = io.StringIO("".join(lines))
        self.pid, self.survives = pid, survives
        self.code: int | None = None
        self.kills = 0

    def poll(self) -> int | None:
        return self.code

    def terminate(self) -> None:
        if not self.survives:
            self.code = 1

    def kill(self) -> None:
        self.kills += 1

    def wait(self, timeout: float | None = None) -> int:
        if self.code is None:
            raise subprocess.TimeoutExpired("nvidia-smi", timeout or 0.0)
        return self.code


def _sampler(proc: Smi) -> timing.UtilizationSampler:
    return timing.UtilizationSampler("nvidia-smi", 0.25, [0], popen=lambda argv: proc, clock=lambda: 7.0)


def test_n3_a_sampler_child_that_survives_its_kill_stays_owned_by_the_process_and_is_retried() -> None:
    survivor = Smi([], survives=True)
    sampler = _sampler(survivor)
    sampler.start()
    for _ in range(timing.SAMPLER_STOP_TRIES):
        with pytest.raises(subprocess.TimeoutExpired):
            sampler.stop()
    assert sampler.owned and sampler.child_alive
    owned = timing.unsettled()
    # one record, also after several stops
    assert [end.pid for end in owned] == [4343] and owned[0].code is None
    kills = survivor.kills
    del sampler  # the pass and its sampler object are gone: the process still owns the child

    following = Smi(["0, 1, 2\n"], pid=4444)
    second = _sampler(following)
    second.start()  # the next sampler start tries again to end it
    assert survivor.kills == kills + 1 and [end.pid for end in timing.unsettled()] == [4343]
    second.stop()
    assert not second.owned

    survivor.code = -9  # the kill finally took
    third = _sampler(Smi([], pid=4545))
    third.start()
    third.stop()
    assert timing.unsettled() == []  # seen to exit: the record left the owner


# Raw stdout lines of `nvidia-smi --query-gpu=index,utilization.gpu,memory.used --format=csv,noheader,nounits --id=0
# -lms=100`, recorded on the dev machine on 2026-11-22 (driver 616.92, RTX 5070 Laptop GPU; docs/note/N207): 26 of 29
# lines in 4 s had the second form. The third line is the same form with a non-zero memory value.
RECORDED = ["0, 0, 0\r\n", "0, [Unknown Error], 0\r\n", "0, [Unknown Error], 512\r\n"]
# test-only: lines with no sample
NO_SAMPLE = ["[N/A], 1, 2\n", "0, [N/A], [N/A]\n", "0, 5\n", "0, 5, 6, 7\n", "\n"]


def test_n4_a_line_whose_utilization_was_not_reported_keeps_its_memory_sample() -> None:
    proc = Smi([*RECORDED, *NO_SAMPLE])
    sampler = _sampler(proc)
    sampler.start()
    sampler.stop()
    assert sampler.rows == [(7.0, 0, 0.0, 0.0), (7.0, 0, None, 0.0), (7.0, 0, None, 512.0)]
    assert sampler.bad_lines == len(NO_SAMPLE) and sampler.unavailable == 2  # the skipped count is kept
    table = sampler.table()
    assert table.num_rows == 3 and table["utilization_pct"].null_count == 2
    assert table["memory_used_mb"].to_pylist() == [0.0, 0.0, 512.0]


def test_n4_the_pass_report_counts_skipped_lines_and_unreported_values_apart() -> None:
    proc = Smi([*RECORDED, *NO_SAMPLE])
    sampler = _sampler(proc)
    sampler.start()
    sampler.stop()
    notes = run_mod.sampler_line_notes(sampler)
    assert len(notes) == 2 and "skipped" in notes[0]
    assert notes[0].startswith(f"{len(NO_SAMPLE)} sampler line(s)")
    assert notes[1].startswith("2 sampler value(s)") and "null" in notes[1]


# ---- review 1: R3 (one record owns child, reader and pipe) --------------------------------------------------------
class HeldStream:
    """TEST DOUBLE of the sampler's stdout: the read blocks until the test releases it (the writer is still
    alive), then the stream ends. Counts its closes."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.closes = 0

    def __iter__(self) -> HeldStream:
        return self

    def __next__(self) -> str:
        self.release.wait(WAIT_S)
        raise StopIteration

    def close(self) -> None:
        self.closes += 1


class Survivor(Smi):
    """TEST DOUBLE: a sampler child that survives terminate and every kill until the test sets `code`. `eof_on_kill`:
    the kill that takes also ends the stream, as the exit of a real child does."""

    def __init__(self, *, eof_on_kill: bool) -> None:
        super().__init__([], pid=801, survives=True)
        self.stdout = HeldStream()
        self.eof_on_kill = eof_on_kill

    def kill(self) -> None:
        super().kill()
        if self.code is not None and self.eof_on_kill:
            self.stdout.release.set()


def _a_sampler_left_with_a_live_child_and_a_blocked_reader(
    monkeypatch: pytest.MonkeyPatch, *, eof_on_kill: bool
) -> tuple[Survivor, teardown.ProcessEnd]:
    monkeypatch.setattr(timing, "SAMPLER_STOP_S", 0.01)  # test-only: the bound of each stop
    survivor = Survivor(eof_on_kill=eof_on_kill)
    sampler = _sampler(survivor)
    sampler.start()
    for _ in range(timing.SAMPLER_STOP_TRIES):
        with pytest.raises(subprocess.TimeoutExpired):
            sampler.stop()
    owned = timing.unsettled()
    assert survivor.kills == 4 and [end.pid for end in owned] == [801]  # the numbers of the review's probe
    del sampler  # the failed pass returned: only the process-scope record is left
    return survivor, owned[0]


def test_r3_a_retry_that_reaps_the_child_keeps_the_reader_and_the_pipe_owned_until_both_are_done(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 1, R3, end of stream after the retry's bound: the next sampler's start reaps the child (kill 5).
    Before the fix its record left the owner there, with the reader still reading and 0 pipe closes."""
    survivor, end = _a_sampler_left_with_a_live_child_and_a_blocked_reader(monkeypatch, eof_on_kill=False)
    survivor.code = -9  # the next kill takes
    second = _sampler(Smi([], pid=4444))
    second.start()
    second.stop()
    assert survivor.kills == 5 and survivor.stdout.closes == 0
    assert [e.pid for e in timing.unsettled()] == [801] and not end.settled  # still owned: reader and pipe
    assert end.code == -9 and end.reader is not None and not end.reader.settled
    survivor.stdout.release.set()  # the stream ends after the retry's bound
    assert end.reader.ended.wait(WAIT_S)
    # the pipe is closed by an attempt only
    assert survivor.stdout.closes == 0 and [e.pid for e in timing.unsettled()] == [801]
    third = _sampler(Smi([], pid=4545))
    third.start()  # the next start attempts the record again: the reader ended, so the pipe is closed
    third.stop()
    assert end.closing is not None and end.closing.ended.wait(WAIT_S)
    assert survivor.stdout.closes == 1 and timing.unsettled() == [] and end.settled


def test_r3_a_stream_that_ends_at_the_retrys_kill_is_closed_by_the_same_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 1, R3, late end of stream: the kill that takes ends the stream; the record that reaped the child waits
    for the reader and closes the pipe (before the fix: 0 closes, no record)."""
    survivor, end = _a_sampler_left_with_a_live_child_and_a_blocked_reader(monkeypatch, eof_on_kill=True)
    survivor.code = -9
    second = _sampler(Smi([], pid=4444))
    second.start()
    second.stop()
    deadline = time.monotonic() + WAIT_S
    while timing.unsettled() and time.monotonic() < deadline:
        # the reader ended after the retry's one poll interval, or the close after it: the next attempt settles
        timing._CLOSES.retry(0.0, 0.05, "test")
    assert survivor.stdout.closes == 1 and timing.unsettled() == [] and end.settled


def test_r3_the_pipe_is_never_closed_under_a_reader_that_still_reads() -> None:
    blocked = HeldStream()
    reader = teardown.Body("r3-reader", lambda: next(blocked, None))
    end = teardown.ProcessEnd(SimpleNamespace(pid=802), (blocked,), code=0, reader=reader)
    reader.start()
    try:
        assert end.attempt(0.0, 0.05) == [] and blocked.closes == 0 and not end.settled
    finally:
        blocked.release.set()
    assert reader.ended.wait(WAIT_S) and end.attempt(0.0, WAIT_S) == []
    assert blocked.closes == 1 and end.settled


# ---- review 1: R4 (the late-message read cannot hold the teardown) -------------------------------------------------
R4_S = 20.0  # test-only: the bound of a teardown that must not block (its own bounds below sum to under 1 s)
STOP_S = 0.05  # test-only: `worker_stop_s`


class TornQueue:
    """TEST DOUBLE of the result queue holding a message cut short: `get_nowait` blocks like the frame read of a
    process queue until this process's write end (`_writer`) is closed, then meets the end of the stream.
    `ends=False`: another holder keeps the pipe open (no end of stream until the test releases it).
    `error`: what the read raises instead of the end of file inside a message; `blocks=False`: at once.
    `close_error`: what the close of the write end raises, after its effect (the end of the stream, if `ends`)."""

    def __init__(
        self,
        *,
        ends: bool = True,
        error: BaseException | None = None,
        blocks: bool = True,
        close_error: BaseException | None = None,
    ) -> None:
        self.eof = threading.Event()
        self.closed = self.writer_closes = 0
        self.ends, self.blocks, self.close_error = ends, blocks, close_error
        self.error = OSError("got end of file during message") if error is None else error
        self._writer = SimpleNamespace(close=self._close_writer)

    def _close_writer(self) -> None:
        self.writer_closes += 1
        if self.ends:
            self.eof.set()
        if self.close_error is not None:
            raise self.close_error

    def get_nowait(self) -> Any:
        if self.blocks:
            self.eof.wait(WAIT_S)
        raise self.error

    def close(self) -> None:
        self.closed += 1

    def cancel_join_thread(self) -> None:
        pass


CUT = "OSError: got end of file during message"  # test-only: type and text of the end of file inside a frame


def _late_notes(report: run_mod.PassReport) -> list[str]:
    """The diagnostic lines of the late read in `report.secondary` (re-review 2)."""
    return [line for line in report.secondary if line.startswith("late-message read")]


def _noted(report: run_mod.PassReport, shown: str) -> bool:
    """Exactly one diagnostic line, carrying `shown` (the exception's type and text), and nothing of the read
    among the worker close errors."""
    notes = _late_notes(report)
    return len(notes) == 1 and shown in notes[0] and report.worker_close_errors == []


def _teardown_on_a_thread(results: Any, launcher: Any) -> tuple[teardown.Body, run_mod.PassReport]:
    report = run_mod.PassReport("hash")
    body = teardown.Body("r4-teardown", lambda: run_mod.teardown({}, results, launcher, STOP_S, report))
    body.start()
    return body, report


def test_r4_a_late_message_cut_short_cannot_hold_the_queue_close() -> None:
    """Review 1, R4 (win32-runnable, a labelled queue double): before the fix the drain ran on the caller and
    never returned, so the queue close and every later teardown step waited behind it."""
    results = TornQueue()
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        results.eof.set()
    assert body.error is None and results.closed == 1
    assert _noted(report, CUT)
    assert run_mod.unsettled_reads() == []


def test_r4_a_read_that_never_ends_is_a_named_lifecycle_defect_behind_a_closed_queue() -> None:
    results = TornQueue(ends=False)
    body, _ = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
        assert isinstance(body.error, GpuPassError) and run_mod.LATE_READER in str(body.error)
        assert results.closed == 1  # the queue was closed all the same
        owned = run_mod.unsettled_reads()
        assert [read.name for read in owned] == [run_mod.LATE_READER]
    finally:
        results.eof.set()
    assert owned[0].ended.wait(WAIT_S) and run_mod.unsettled_reads() == []


def test_r4_the_configured_worker_stop_bounds_each_wait_for_the_late_read() -> None:
    """Configuration audit: `worker_stop_s` (a profile value) bounds each of the two waits for the late read; a
    value above the floor `POLL_S` is waited for in full (the floor alone would end the teardown after 0.4 s)."""
    stop_s = 3 * cancel.POLL_S  # test-only: a non-default value above the floor
    results = TornQueue(ends=False)
    started = time.monotonic()
    try:
        with pytest.raises(GpuPassError, match=run_mod.LATE_READER):
            run_mod.teardown({}, results, ProcessLauncher(), stop_s, run_mod.PassReport("hash"))
        elapsed = time.monotonic() - started
        owned = run_mod.unsettled_reads()
    finally:
        results.eof.set()
    assert elapsed >= 2 * stop_s - 0.1  # two waits of 0.6 s; 0.1 s covers the clock's resolution
    assert len(owned) == 1 and owned[0].ended.wait(WAIT_S) and run_mod.unsettled_reads() == []


def test_r4_whole_late_messages_are_still_read_before_the_queue_is_closed() -> None:
    import queue

    results: queue.Queue[tuple[Any, ...]] = queue.Queue()
    results.put(("exit", 3, "close failed"))
    results.put(("exit", 4, ""))
    closed: list[int] = []
    launcher = SimpleNamespace(close_queue=lambda q: closed.append(q.qsize()))  # TEST DOUBLE of the launcher
    body, report = _teardown_on_a_thread(results, launcher)
    assert body.ended.wait(R4_S) and body.error is None
    assert report.worker_close_errors == ["worker 3: close failed"] and closed == [0]


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="needs a byte-stream pipe: a win32 process queue is a message-mode named pipe (PipeConnection)",
)
def test_r4_posix_a_frame_cut_short_in_a_real_process_queue_cannot_hold_the_teardown() -> None:
    """Review 1, R4 on a real spawn-context queue: the bytes a feeder killed part-way leaves, a 4-byte header for
    16,385 bytes and the first payload byte (CPython 3.12.10 `multiprocessing/connection.py:416-421`), with this
    process's write end still open. The frame read waits for the other 16,384 bytes (`connection.py:390-404`)."""
    launcher = ProcessLauncher()
    results = launcher.new_queue()
    os.write(results._writer.fileno(), struct.pack("!i", 16385) + b"x")
    body, report = _teardown_on_a_thread(results, launcher)
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        results._writer.close()  # releases the read of the unfixed code
    assert body.error is None
    assert _noted(report, CUT)
    assert run_mod.unsettled_reads() == []


# ---- re-review 1: RR1 (the reader stays owned whatever the release raises), RR2 (an error of the read is an error) --
def test_rr1_a_release_that_raises_leaves_the_live_reader_owned_named_and_waited_for() -> None:
    """Re-review 1, RR1: before the fix the close error left `end_read` at once: no second wait, and the running
    reader in no list (`owned=[]`)."""
    refused = OSError("injected writer close error")
    results = TornQueue(ends=False, close_error=refused)
    body, _ = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
        owned = run_mod.unsettled_reads()
        assert [read.name for read in owned] == [run_mod.LATE_READER]
        # the defect is raised and names the failed release; the close error is its evidence
        assert isinstance(body.error, GpuPassError) and run_mod.LATE_READER in str(body.error)
        assert "release of its write end failed" in str(body.error)
        assert any("injected writer close error" in note for note in body.error.__notes__)
        assert results.writer_closes == 1 and results.closed == 1
    finally:
        results.eof.set()
    assert owned[0].ended.wait(WAIT_S) and run_mod.unsettled_reads() == []


def test_rr1_the_read_is_waited_for_again_after_a_release_that_raised_and_its_outcome_is_kept() -> None:
    """The native close can take effect and still raise (CPython clears the handle in a `finally`): the read
    then ends inside the second wait. Before the fix that wait was skipped and the outcome of the read lost."""
    refused = OSError("injected writer close error")
    results = TornQueue(close_error=refused)
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        results.eof.set()
    assert body.error is refused  # the close error is raised, never dropped
    assert _noted(report, CUT)
    assert run_mod.unsettled_reads() == []


def test_rr1_the_reader_is_listed_from_its_start_until_it_ended() -> None:
    results = TornQueue()
    body, _ = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        seen: list[str] = []
        deadline = time.monotonic() + R4_S
        while not seen and not body.ended.is_set() and time.monotonic() < deadline:
            seen = [read.name for read in run_mod.unsettled_reads()]
            time.sleep(0.005)
        assert seen == [run_mod.LATE_READER]  # owned inside the first wait, before any close
        assert body.ended.wait(R4_S)
    finally:
        results.eof.set()
    assert run_mod.unsettled_reads() == []


# test-only: errors of a read that are no end of file, one factory each
READ_ERRORS: dict[str, Callable[[], BaseException]] = {
    "decode": lambda: pickle.UnpicklingError("invalid load key, '!'."),
    "decode-value": lambda: ValueError("unsupported pickle protocol: 9"),
    "os-error": lambda: OSError(errno.EIO, "injected input/output error"),
    "closed-handle": lambda: OSError("handle is closed"),
    "eof-subclass": lambda: BrokenPipeError("got end of file during message"),
}


@pytest.mark.parametrize("blocks", [False, True], ids=["inside-the-first-wait", "after-the-release"])
@pytest.mark.parametrize("kind", sorted(READ_ERRORS))
def test_rr2_an_error_of_the_late_read_is_one_verbatim_line_whenever_it_arrives(
    kind: str, blocks: bool
) -> None:
    """Re-review 1, RR2, under the diagnostic-only contract of re-review 2: an error of the read is never
    silent and never renamed, whichever wait it arrives in; it is one `report.secondary` line with its own type
    and text, and it does not fail the teardown (before: raised)."""
    error = READ_ERRORS[kind]()
    results = TornQueue(error=error, blocks=blocks)
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        results.eof.set()
    assert body.error is None
    assert _late_notes(report) == [run_mod.late_read_note(error)]
    assert _noted(report, f"ended by {type(error).__name__}: {error};") and results.closed == 1
    assert run_mod.unsettled_reads() == []


@pytest.mark.parametrize("blocks", [False, True], ids=["inside-the-first-wait", "after-the-release"])
@pytest.mark.parametrize("kind", [KeyboardInterrupt, SystemExit])
def test_rrr_an_interrupt_the_late_read_ended_with_is_raised_never_made_a_line(
    kind: type[BaseException], blocks: bool
) -> None:
    """The one outcome that is no outcome of a read: a stop of the process named by the completion record
    (`Body.terminal`) leaves the teardown as itself."""
    stop = kind()
    results = TornQueue(error=stop, blocks=blocks)
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        results.eof.set()
    assert body.error is stop and _late_notes(report) == [] and results.closed == 1
    assert run_mod.unsettled_reads() == []


def test_rr2_an_error_that_ends_the_read_between_the_two_waits_is_noted() -> None:
    """The read ends with its error after the first wait and before `end_read` looks: a settled record is read
    there too (re-review 1), and its error is the diagnostic line (re-review 2)."""
    error = pickle.UnpicklingError("invalid load key, '!'.")
    results = TornQueue(error=error)

    class Releasing:  # TEST DOUBLE of the launcher: the read ends while the queue is being closed
        def close_queue(self, q: Any) -> None:
            q.eof.set()
            deadline = time.monotonic() + WAIT_S
            while any(t.name == run_mod.LATE_READER for t in threading.enumerate()):
                assert time.monotonic() < deadline, "the late read did not end"
                time.sleep(0.005)

    body, report = _teardown_on_a_thread(results, Releasing())
    assert body.ended.wait(R4_S) and body.error is None
    assert _noted(report, "UnpicklingError: invalid load key, '!'.") and results.writer_closes == 0


def test_rr2_an_end_of_file_at_a_frame_start_is_a_line_that_claims_no_cut_frame() -> None:
    results = TornQueue(error=EOFError())
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S)
    finally:
        results.eof.set()
    assert body.error is None and _noted(report, "ended by EOFError: ;")
    assert "cut" not in _late_notes(report)[0]


def test_rr2_native_a_whole_frame_that_does_not_decode_keeps_its_error_type() -> None:
    """Re-review 1, RR2 on a real spawn-context queue (both platforms): one complete frame, the byte `!`, is no
    pickle. The read is held after the frame was received until the write end is released, so its
    `UnpicklingError` arrives after the first wait: at `b11225c` the note said "cut short"; now the line names
    the `UnpicklingError`. The slot is the one a `put` takes and the `get` gives back (CPython 3.12.10
    `queues.py:89,118`)."""
    launcher = ProcessLauncher()
    results = launcher.new_queue()
    writer, receive, released = results._writer, results._recv_bytes, threading.Event()
    results._sem.acquire()
    writer.send_bytes(b"!")

    def held() -> Any:
        data = receive()
        released.wait(WAIT_S)
        return data

    def release() -> None:
        writer.close()
        released.set()

    results._recv_bytes = held
    results._writer = SimpleNamespace(close=release)  # what `end_of_stream` closes
    body, report = _teardown_on_a_thread(results, launcher)
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        released.set()
        writer.close()
        results._reader.close()
    assert body.error is None and _noted(report, "UnpicklingError: invalid load key, '!'.")
    assert run_mod.unsettled_reads() == []


# ---- re-review 2: RRR1 (a healthy close races the read), RRR2 (a decode error keeps its own type) -------------------
@pytest.mark.parametrize("gate", [True, False], ids=["resumes-after-the-close", "control"])
@pytest.mark.parametrize("feeder", [False, True], ids=["s2-no-parent-feeder", "s3-parent-feeder"])
def test_rrr1_a_healthy_reader_that_resumes_after_the_queue_close_does_not_fail_the_pass(
    feeder: bool, gate: bool
) -> None:
    """Re-review 2, RRR1 on a real spawn-context queue (both platforms): one whole message, no damaged frame, no
    live producer. The reader takes it and is held before its second real `get_nowait` until the real close set
    the queue's closed flag; the native `ValueError("Queue ... is closed")` (CPython 3.12.10 `queues.py:99-100`)
    failed the teardown at `484a482`. The gate imposes a valid scheduling order only. Control (no gate): the read
    ends at the empty queue, 0 lines."""
    results = ProcessLauncher().new_queue()
    if feeder:
        results.put(("parent", None))  # the S3 shape: this process put on the queue, so a feeder exists
    else:
        results._sem.acquire()  # the slot a `put` takes (`queues.py:89`)
        results._writer.send_bytes(pickle.dumps(("exit", 1, "")))
    assert results._reader.poll(WAIT_S)
    read, closed = results.get_nowait, threading.Event()
    calls: list[int] = []

    def gated() -> Any:
        calls.append(len(calls))
        if gate and len(calls) == 2:
            closed.wait(WAIT_S)
        return read()

    class Closing(ProcessLauncher):  # the real close of the real queue, then the gate opens
        def close_queue(self, queue: Any) -> None:
            super().close_queue(queue)
            closed.set()

    results.get_nowait = gated
    body, report = _teardown_on_a_thread(results, Closing())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        closed.set()
        if feeder:
            results._thread.join(WAIT_S)
        else:
            results._writer.close()
            results._reader.close()
    assert body.error is None and len(calls) == 2 and closed.is_set()
    if gate:
        assert _noted(report, "ended by ValueError: Queue ") and "is closed" in _late_notes(report)[0]
    else:
        assert report.secondary == [] and report.worker_close_errors == []
    assert run_mod.unsettled_reads() == []


class Undecodable:
    """TEST FIXTURE (trusted, stdlib only): its pickle is one whole, well-formed frame whose decode raises
    `kind(*args)`: `pickle.loads` calls the builtin `exec` on the one statement below."""

    def __init__(self, kind: str, text: str) -> None:
        self.statement = f"raise {kind}({text})"

    def __reduce__(self) -> tuple[Any, ...]:
        return exec, (self.statement,)


# test-only: whole frames whose decode raises what a transport end of file also raises -> the line's type and text
WHOLE_FRAMES: dict[str, tuple[Callable[[], bytes], str]] = {
    "exact-cut-frame-oserror": (
        lambda: pickle.dumps(Undecodable("OSError", "'got end of file during message'")),
        f"ended by {CUT};",
    ),
    "eof-error": (lambda: pickle.dumps(Undecodable("EOFError", "")), "ended by EOFError: ;"),
    "truncated-pickle": (lambda: b"N", "ended by EOFError: Ran out of input;"),  # the opcode NONE, no STOP
}


@pytest.mark.parametrize("kind", sorted(WHOLE_FRAMES))
def test_rrr2_native_a_decode_error_of_a_whole_frame_is_a_line_with_its_real_type(kind: str) -> None:
    """Re-review 2, RRR2 on a real spawn-context queue (both platforms): the frame is received whole (the bytes
    `_recv_bytes` returned are compared) and its decode raises the very class, and for one case the very
    arguments, a transport end of file has. At `484a482` each became "a late worker message was cut short ... and
    was dropped" or "met the end of the result queue". Now the read claims nothing: the line carries the
    exception's type and text, and the teardown does not fail."""
    make, shown = WHOLE_FRAMES[kind]
    frame = make()
    results = ProcessLauncher().new_queue()
    receive = results._recv_bytes
    received: list[bytes] = []

    def recording() -> bytes:
        received.append(receive())
        return received[-1]

    results._recv_bytes = recording
    results._sem.acquire()
    results._writer.send_bytes(frame)
    assert results._reader.poll(WAIT_S)
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        results._writer.close()
        results._reader.close()
    assert received == [frame]  # the whole frame arrived: the error is the decoder's
    assert body.error is None and _noted(report, shown)
    line = _late_notes(report)[0]
    assert "cut short" not in line and "end of the result queue" not in line
    assert run_mod.unsettled_reads() == []


# ---- re-review 3: D1 (the text of the error that ended the late read is rendered on the reader thread) ------------
class TextArg:
    """TEST FIXTURE: the one argument of an exception that ends the late read. Its text conversion records the
    thread it runs on, then calls `gate` (a wait, when given) and raises `failure` (when given)."""

    def __init__(self, failure: BaseException | None = None, gate: Callable[[], Any] | None = None) -> None:
        self.failure, self.gate = failure, gate
        self.threads: list[str] = []

    def __str__(self) -> str:
        self.threads.append(threading.current_thread().name)
        if self.gate is not None:
            self.gate()
        if self.failure is not None:
            raise self.failure
        return "text of the argument"


def test_d1_native_an_error_whose_text_cannot_be_rendered_is_a_type_only_line() -> None:
    """Re-review 3, D1 on a real spawn-context queue (both platforms): one whole frame whose decode raises the
    builtin `OSError` over an integer one digit above the interpreter's conversion limit, so `str()` of it raises
    `ValueError`. At `03164d5` the teardown raised that `ValueError` with 0 lines; now the read is one type-only
    line and the teardown does not fail."""
    limit = sys.get_int_max_str_digits()
    if limit == 0:
        pytest.skip("the integer string conversion limit is off in this interpreter: the text renders")
    with pytest.raises(ValueError, match="integer string conversion"):
        str(OSError(10**limit))
    frame = pickle.dumps(Undecodable("OSError", "10 ** __import__('sys').get_int_max_str_digits()"))
    results = ProcessLauncher().new_queue()
    results._sem.acquire()
    results._writer.send_bytes(frame)
    assert results._reader.poll(WAIT_S)
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        results._writer.close()
        results._reader.close()
    assert body.error is None
    assert _noted(report, "ended by OSError (text not rendered: its conversion raised ValueError);")
    assert run_mod.unsettled_reads() == []


@pytest.mark.parametrize("blocks", [False, True], ids=["inside-the-first-wait", "after-the-release"])
@pytest.mark.parametrize("failure", [ValueError, KeyboardInterrupt, SystemExit])
def test_d1_a_text_conversion_that_raises_is_a_type_only_line_whenever_the_error_arrives(
    failure: type[BaseException], blocks: bool
) -> None:
    """D1 (a labelled queue double): whatever the conversion raises, an interrupt class included, is no outcome
    of the read and no stop of the process; the line names the two types and the conversion ran once, on the
    reader thread."""
    arg = TextArg(failure=failure("no text"))
    error = OSError(arg)
    results = TornQueue(error=error, blocks=blocks)
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        results.eof.set()
    assert body.error is None and results.closed == 1
    assert _late_notes(report) == [run_mod.late_read_type_only(error, failure())]
    assert _noted(report, f"ended by OSError (text not rendered: its conversion raised {failure.__name__});")
    assert arg.threads == [run_mod.LATE_READER]
    assert run_mod.unsettled_reads() == []


def test_d1_a_renderable_error_is_rendered_once_on_the_reader_thread_never_on_the_teardown_caller() -> None:
    arg = TextArg()
    results = TornQueue(error=OSError(arg), blocks=False)
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        results.eof.set()
    assert body.error is None and _noted(report, "ended by OSError: text of the argument;")
    assert arg.threads == [run_mod.LATE_READER]  # at `03164d5`: the teardown caller's thread


def test_d1_a_text_conversion_that_blocks_is_a_named_lifecycle_defect_inside_the_two_bounds() -> None:
    """D1, the blocking shape: the conversion waits for 1 byte on a real OS pipe. At `03164d5` it ran on the
    teardown caller after the reader had ended, outside both bounds, and the teardown never returned. Now it runs
    on the reader thread: the teardown ends after its two bounds with the lifecycle defect of a thread still
    running, which names what the thread is in, and the record stays owned until the conversion returns."""
    read_end, write_end = os.pipe()
    arg = TextArg(gate=lambda: os.read(read_end, 1))
    results = TornQueue(error=OSError(arg), blocks=False)
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the text conversion of the read's error"
        defect = f"the thread {run_mod.LATE_READER} still renders the error that ended its read"
        assert isinstance(body.error, GpuPassError) and defect in str(body.error)
        assert results.closed == 1 and results.writer_closes == 1 and _late_notes(report) == []
        assert [read.name for read in run_mod.unsettled_reads()] == [run_mod.LATE_READER]
        assert arg.threads == [run_mod.LATE_READER]
    finally:
        os.write(write_end, b"x")  # releases the conversion wherever it runs
        body.ended.wait(WAIT_S)
        ended = [read.ended.wait(WAIT_S) for read in run_mod.unsettled_reads()]
        os.close(read_end)
        os.close(write_end)
    assert all(ended) and run_mod.unsettled_reads() == []


def test_d1_a_release_error_is_raised_whatever_the_text_conversion_did() -> None:
    """D1 with RR1: the error of releasing the write end is ranked and raised although the text of the read's
    error cannot be rendered (at `03164d5` the conversion's own error left the teardown in its place)."""
    close_error = OSError("the close of the write end failed")
    results = TornQueue(error=OSError(TextArg(failure=ValueError("no text"))), close_error=close_error)
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        results.eof.set()
    assert body.error is close_error and results.writer_closes == 1
    assert _noted(report, "ended by OSError (text not rendered: its conversion raised ValueError);")
    assert run_mod.unsettled_reads() == []


def test_d1_a_reader_that_left_no_line_gets_a_fixed_diagnostic(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed diagnostic leaves the original read outcome intact."""

    def no_line(exc: BaseException) -> str:
        raise MemoryError("no room for the line")

    monkeypatch.setattr(run_mod, "late_read_note", no_line)
    results = TornQueue(blocks=False)
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        results.eof.set()
    assert body.error is None
    assert _noted(report, "ended by an error (diagnostic unavailable);")


@pytest.mark.parametrize("case", ["lookup raises", "lookup waits on pipe", "release fails"])
def test_d2_empty_note_never_retries_metadata_on_the_owner(
    case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fault injection at the metadata boundary. A pipe bounds the observation and is released in finally."""
    looked_up: list[str] = []
    owner_lookup = threading.Event()
    read_end, write_end = os.pipe()
    release = OSError("release failed") if case == "release fails" else None
    results = TornQueue(
        error=OSError(TextArg(failure=ValueError())), blocks=release is not None, close_error=release
    )

    def unavailable(*args: object) -> str:
        thread = threading.current_thread().name
        looked_up.append(thread)
        if thread != run_mod.LATE_READER:
            owner_lookup.set()
            if case == "lookup waits on pipe":
                os.read(read_end, 1)
        raise LookupError("metadata unavailable")

    monkeypatch.setattr(run_mod, "late_read_type_only", unavailable)
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    try:
        if case == "lookup waits on pipe":
            assert not owner_lookup.wait(3 * cancel.POLL_S), "owner entered the pipe lookup"
        assert body.ended.wait(R4_S)
        assert body.error is release
        assert looked_up == [run_mod.LATE_READER]
        assert _noted(report, "ended by an error (diagnostic unavailable);")
        assert results.writer_closes == int(release is not None)
    finally:
        os.write(write_end, b"x")
        os.close(write_end)
        assert body.ended.wait(WAIT_S)
        os.close(read_end)
    assert run_mod.unsettled_reads() == []


@pytest.mark.parametrize("stop", [False, True], ids=["ordinary", "interrupt"])
def test_d2_original_outcome_survives_any_renderer_failure(
    stop: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    error = KeyboardInterrupt() if stop else ValueError()
    seen: list[BaseException] = []

    def unavailable(exc: BaseException) -> str:
        seen.append(exc)
        raise SystemExit("formatter failed")

    monkeypatch.setattr(run_mod, "late_read_note", unavailable)
    body, report = _teardown_on_a_thread(TornQueue(error=error, blocks=False), ProcessLauncher())
    assert body.ended.wait(R4_S)
    assert len(seen) == 1 and seen[0] is error
    assert body.error is (error if stop else None)
    if stop:
        assert _late_notes(report) == []
    else:
        assert _noted(report, "diagnostic unavailable")


def test_d2_terminal_dispatch_stays_on_reader_even_when_ranked_with_release() -> None:
    arg = TextArg()
    stop = KeyboardInterrupt(arg)
    release = OSError("release failed")
    results = TornQueue(error=stop, close_error=release)
    body, report = _teardown_on_a_thread(results, ProcessLauncher())
    assert body.ended.wait(R4_S)
    assert body.error is stop and _late_notes(report) == []
    assert any("release failed" in line for line in stop.__notes__)
    assert arg.threads and set(arg.threads) == {run_mod.LATE_READER}


def test_d2_hidden_stop_survives_failure_to_describe_the_read_error() -> None:
    stop = KeyboardInterrupt("stop")
    arg = TextArg(failure=ValueError("no text"))
    error = OSError(arg)
    error.__cause__ = stop
    body, report = _teardown_on_a_thread(TornQueue(error=error, blocks=False), ProcessLauncher())
    assert body.ended.wait(R4_S)
    assert body.error is stop and _late_notes(report) == []
    assert stop.__notes__ == ["hidden by: reader error (diagnostic unavailable)"]
    assert set(arg.threads) == {run_mod.LATE_READER}


@pytest.mark.parametrize("terminal", [False, True])
def test_d2_received_values_are_opaque_through_the_return_of_teardown(terminal: bool) -> None:
    """Record the thread of each protocol operation on the message, its fields and the read exception."""
    calls: list[tuple[str, str]] = []

    def observed(operation: str) -> None:
        calls.append((operation, threading.current_thread().name))

    class Field:
        def __eq__(self, other: object) -> bool:
            observed("compare")
            return other == "exit"

        def __bool__(self) -> bool:
            observed("truth")
            return True

        def __format__(self, spec: str) -> str:
            observed("format")
            return "field"

    class Message:
        def __getitem__(self, index: int) -> Field:
            observed("index")
            return Field()

    class Observed:
        def __getattribute__(self, name: str) -> Any:
            observed(name)
            return super().__getattribute__(name)

        def __str__(self) -> str:
            observed("str")
            return "observed"

        def __repr__(self) -> str:
            observed("repr")
            return "observed"

        def __hash__(self) -> int:
            observed("hash")
            return object.__hash__(self)

        def __eq__(self, other: object) -> bool:
            observed("compare")
            return self is other

    class ObservedType(type):
        def __getattribute__(self, name: str) -> Any:
            observed(name)
            return super().__getattribute__(name)

    class Stop(Observed, cancel.Cancelled, metaclass=ObservedType):
        pass

    class ReadError(Observed, ValueError, metaclass=ObservedType):
        pass

    error = Stop() if terminal else ReadError()
    release = SystemExit(7)
    results = TornQueue(error=error, close_error=release)
    reads = iter([Message()])
    original = results.get_nowait

    def get_message() -> Any:
        message = next(reads, None)
        return message if message is not None else original()

    results.get_nowait = get_message  # type: ignore[method-assign]
    report = run_mod.PassReport("hash")
    calls.clear()
    try:
        run_mod.teardown({}, results, ProcessLauncher(), STOP_S, report)
    except BaseException as chosen:
        assert chosen is release
    else:
        pytest.fail("release was lost")
    assert {thread for _, thread in calls} == {run_mod.LATE_READER}
    assert {"compare", "truth", "format", "index", "str"} <= {operation for operation, _ in calls}
    assert report.worker_close_errors == ["worker field: field"]
    if terminal:
        assert any("Stop: observed" in note for note in release.__notes__)


# ---- re-review 1: RR4 (a queue this process put on has a feeder that owns the write end) ----------------------------
def test_rr4_the_write_end_of_a_queue_with_a_feeder_is_left_to_the_feeder() -> None:
    """Re-review 1, RR4: the S3 parent posts wake-ups on the result queue, so a feeder thread exists; before the
    fix `end_of_stream` closed the write end beside it (1 close)."""
    closes: list[str] = []
    writer = SimpleNamespace(close=lambda: closes.append("close"))
    fed = SimpleNamespace(_writer=writer, _thread=threading.current_thread())  # TEST DOUBLE of a queue
    end_of_stream(fed)
    assert closes == []
    end_of_stream(SimpleNamespace(_writer=writer, _thread=None))
    assert closes == ["close"]
    end_of_stream(SimpleNamespace())  # an in-process double: no pipe


def test_rr4_native_the_feeder_of_a_closed_queue_closes_both_ends_itself() -> None:
    """The measurement behind the rule above, on a real spawn-context queue (both platforms): after one `put` of
    this process, `close_queue` makes the feeder thread close the read end and the write end and end."""
    launcher = ProcessLauncher()
    results = launcher.new_queue()
    results.put(("parent", None))
    assert results.get(timeout=WAIT_S) == ("parent", None)
    feeder = results._thread
    assert feeder is not None and feeder.is_alive()
    launcher.close_queue(results)
    feeder.join(WAIT_S)
    assert not feeder.is_alive() and results._writer.closed and results._reader.closed
    end_of_stream(results)  # nothing left to do, and no error


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="needs a byte-stream pipe: a win32 process queue is a message-mode named pipe (PipeConnection)",
)
def test_rr4_posix_a_frame_cut_short_behind_a_parent_feeder_cannot_hold_the_teardown() -> None:
    """RR4 on POSIX (planned measurement, CI `ubuntu-latest`): the S3 shape, a frame cut short and a wake-up this
    process put behind it. The read is inside the cut frame; the queue close makes the feeder close the write
    end, which ends the read."""
    launcher = ProcessLauncher()
    results = launcher.new_queue()
    os.write(results._writer.fileno(), struct.pack("!i", 16385) + b"x")
    results.put(("parent", None))
    feeder = results._thread
    body, report = _teardown_on_a_thread(results, launcher)
    try:
        assert body.ended.wait(R4_S), "the teardown is still inside the late-message read"
    finally:
        feeder.join(WAIT_S)
    assert body.error is None
    # which exception the feeder's closes give the blocked read is the measurement: whatever it is, one line
    assert len(_late_notes(report)) == 1 and report.worker_close_errors == []
    assert run_mod.unsettled_reads() == [] and not feeder.is_alive()


# ---- review 1: R5 (baseline outcomes name the probes still owned) ---------------------------------------------------
def test_r5_the_baseline_timeout_names_the_probe_still_owned() -> None:
    """Review 1, R5: a successful query `0, 8000, 8000`, a 0.1 s admission wait: the `DeviceBusy` text had 0
    occurrences of the owned probe's PID."""
    _leave_a_probe_owned()
    probe = devices.NvidiaSmiProbe(1.0, runner=lambda argv, t: "0, 8000, 8000\n", executable="nvidia-smi")
    ticks = iter([0.0, 1.0])
    with pytest.raises(DeviceBusy, match="GPU 0: 0 MiB free; the budget is 1024 MiB") as caught:
        devices.wait_for_free(probe, (0,), 1.0, 0.1, 0.01, sleep=lambda s: None, clock=lambda: next(ticks))
    assert str(caught.value).count("pid 777") == 1


@pytest.mark.parametrize(
    ("wanted", "budget_gb", "text"), [((1,), 1.0, "disappeared"), ((0,), 9.0, "more than")]
)
def test_r5_every_other_failed_baseline_outcome_names_it_too(
    wanted: tuple[int, ...], budget_gb: float, text: str
) -> None:
    _leave_a_probe_owned()
    probe = devices.NvidiaSmiProbe(1.0, runner=lambda argv, t: GOOD, executable="nvidia-smi")
    with pytest.raises(DeviceUnavailable, match=text) as caught:
        devices.wait_for_free(probe, wanted, budget_gb, 0.1, 0.01, sleep=lambda s: None)
    assert str(caught.value).count("pid 777") == 1


def test_r5_the_s3_baseline_names_the_owned_probe_in_its_report() -> None:
    """Review 1, R5: S3 recorded its baseline without the line; with the return check disabled by the profile the
    report never got it. Only the state `_prepare` uses (labelled doubles of the execution and its settings)."""
    from curation.concepts import schedule

    _leave_a_probe_owned()
    check = SimpleNamespace(before=True, query_timeout_s=1.0, wait_timeout_s=0.1, poll_s=0.01)
    gpu = SimpleNamespace(vram_check=check, gpus=(0,), vram_budget_gb=1.0)
    settings = SimpleNamespace(gpu=gpu, run=SimpleNamespace(compute="gpu", cpu_processes=1))
    ex = SimpleNamespace(
        settings=settings, report=SimpleNamespace(executions=[]), sleep=lambda s: None, clock=time.monotonic
    )
    scheduler = schedule._Scheduler.__new__(schedule._Scheduler)
    vars(scheduler).update(
        ex=ex,
        needs_models=False,
        report=SimpleNamespace(secondary=[], baseline={}),
        the_probe=devices.NvidiaSmiProbe(1.0, runner=lambda argv, t: GOOD, executable="nvidia-smi"),
        baseline={},
    )
    scheduler._prepare()
    assert scheduler.report.baseline == {0: VramReading(0, 100.0, 8000.0)}
    assert sum("VRAM probe pid 777" in line for line in scheduler.report.secondary) == 1
