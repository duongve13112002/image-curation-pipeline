"""T-030PP: P-2 (can a stage lose a started GPU worker: evidence), N-2 (a probe left owned is named in every later
VRAM read result), N-3 (a sampler child that survives its kill stays owned by the process and is retried), N-4 (a
sampler line whose utilization nvidia-smi did not report keeps its memory sample). CPU only; the children are
labelled doubles, except the two real spawned processes of P-2."""

from __future__ import annotations

import io
import multiprocessing
import subprocess
import sys
import time
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest

from curation import cancel, teardown, timing
from curation.gpu_pass import devices
from curation.gpu_pass import run as run_mod
from curation.gpu_pass.devices import VramReading
from curation.gpu_pass.errors import DeviceUnavailable, VramNotReturned
from curation.gpu_pass.launch import ProcessLauncher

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
