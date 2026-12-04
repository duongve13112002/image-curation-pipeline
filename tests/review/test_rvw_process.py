"""The child-process layer of the review runner (T-013c): the ownership scope of a call, identity-checked stops, bounded
capture, spawn failure. The children are `python -c` sleepers of the test (each ends by itself within 120 seconds), never an
agent CLI."""

from __future__ import annotations

import contextlib
import gc
import importlib
import os
import signal
import subprocess
import sys
import time
import types
import weakref
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from process_doubles import Recording, Refusing, Stubborn

import curation.review.process as process
from curation.review.process import (
    EXIT,
    ORPHANS,
    SPAWN_FAILED,
    STILL_RUNNING,
    STOPPED,
    TIMEOUT,
    Container,
    is_same_process,
    kill_tree,
    own_start,
    process_start,
    run_child,
    stop_recorded,
)

SLEEP_CODE = "import time; time.sleep(120)"  # the bound of every test child: it ends by itself
SLEEP = [sys.executable, "-c", SLEEP_CODE]
WINDOWS = sys.platform == "win32"
# a child that starts a descendant (a sleeper that ends by itself), writes its PID to argv[1] and exits at once
LEAVER = (
    "import pathlib, subprocess, sys\n"
    "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], stdin=subprocess.DEVNULL,\n"
    "                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
    "pathlib.Path(sys.argv[1]).write_text(str(p.pid))\n"
)
# a launcher that runs one call, writes `<pid> <created>` of the child to argv[1] and then waits for its own death
LAUNCHER = (
    "import pathlib, sys, time\n"
    "from pathlib import Path\n"
    "from curation.review.process import run_child\n"
    "root = Path(sys.argv[2])\n"
    "def started(pid, created):\n"
    "    pathlib.Path(sys.argv[1]).write_text(f'{pid} {created}')\n"
    "run_child([sys.executable, '-c', 'import time; time.sleep(120)'], cwd=root, env=None, stdin_file=None,\n"
    "          stdout_file=root / 'o', stderr_file=root / 'e', timeout_s=120, kill_wait_s=10,\n"
    "          max_capture_bytes=10, on_start=started)\n"
)


def sleeper() -> subprocess.Popen[bytes]:
    return subprocess.Popen(SLEEP)


def call(tmp_path: Path, argv: list[str], **over: Any) -> process.ChildResult:
    args: dict[str, Any] = {
        "cwd": tmp_path,
        "env": None,
        "stdin_file": None,
        "stdout_file": tmp_path / "out",
        "stderr_file": tmp_path / "err",
        "timeout_s": 60,
        "kill_wait_s": 10,
        "max_capture_bytes": 100,
    }
    args.update(over)
    return run_child(argv, **args)


def wait_for(path: Path, seconds: float = 30.0) -> str:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.exists() and path.read_text(encoding="utf-8").strip():
            return path.read_text(encoding="utf-8").strip()
        time.sleep(0.05)
    raise AssertionError(f"{path} did not appear")


def gone_within(pid: int, seconds: float = 10.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process_start(pid) is None:
            return True
        time.sleep(0.05)
    return False


def end_by_pid(pid: int) -> None:
    """Test cleanup of a process the test knows by PID only (and has just seen run): identity-checked, that one process or group."""
    created = own_start(pid)
    if created is None:
        return
    if WINDOWS:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)  # `TerminateProcess` of exactly that PID
    else:
        kill_tree(pid, created, 10)


def end_group(pgid: int) -> None:
    """POSIX test cleanup of a process group the test started in its own session."""
    if sys.platform == "win32":
        return
    with contextlib.suppress(OSError):
        os.killpg(pgid, signal.SIGKILL)


# ---- identity ---------------------------------------------------------------------------------------------------------------


def test_a_kill_needs_the_creation_time_that_was_recorded() -> None:
    proc = sleeper()
    try:
        created = own_start(proc.pid)
        assert created is not None and is_same_process(proc.pid, created)
        other = created + 500 if isinstance(created, float) else created.rsplit(":", 1)[0] + ":999999999999"
        assert not is_same_process(proc.pid, other)  # another process that has this PID
        if WINDOWS:
            assert isinstance(created, float)
            assert not is_same_process(proc.pid, created + 1)  # exact FILETIME on the same kernel
        assert not is_same_process(proc.pid, None)  # nothing recorded: never ours
        assert kill_tree(proc.pid, other, 10) is False and proc.poll() is None
        assert kill_tree(proc.pid, None, 10) is False and proc.poll() is None
        # the helper's exit code is not asserted: `taskkill /T` exits 255 when a launcher shim of the tree ends by itself
        # between the walk and the kill (12 of 30 probe runs, N170); the process being gone is the check
        kill_tree(proc.pid, created, 10)
        proc.wait(timeout=10)
        assert process_start(proc.pid) is None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


def test_stop_recorded_reports_gone_stopped_and_never_touches_a_stranger() -> None:
    proc = sleeper()
    try:
        created = own_start(proc.pid)
        assert created is not None
        other = created + 500 if isinstance(created, float) else created.rsplit(":", 1)[0] + ":999999999999"
        assert stop_recorded(proc.pid, other, 1.0) == "gone" and proc.poll() is None
        assert stop_recorded(proc.pid, created, 10.0) == STOPPED
        proc.wait(timeout=10)
        assert stop_recorded(proc.pid, created, 1.0) == "gone"  # nothing of that identity runs any more
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


@pytest.mark.skipif(not WINDOWS, reason="the Windows kill goes through `taskkill`")
@pytest.mark.parametrize("failure", ["exit_code", "timeout"])
def test_a_failed_or_stuck_kill_helper_is_not_a_kill(monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    proc = sleeper()
    seen: list[float] = []

    def helper(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        seen.append(kwargs["timeout"])  # the helper's run time is bounded
        if failure == "timeout":
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        return subprocess.CompletedProcess(args, 1, b"", b"")

    try:
        created = own_start(proc.pid)
        assert created is not None
        monkeypatch.setattr("curation.review.process.subprocess.run", helper)
        assert kill_tree(proc.pid, created, 7.5) is False and seen == [7.5]
        assert stop_recorded(proc.pid, created, 0.3) == STILL_RUNNING and proc.poll() is None
    finally:
        monkeypatch.undo()
        proc.kill()
        proc.wait(timeout=10)


@pytest.mark.skipif(WINDOWS, reason="a process group of a dead root exists on POSIX only")
def test_a_group_whose_root_is_gone_but_has_members_is_refused_not_guessed(tmp_path: Path) -> None:
    pidfile = tmp_path / "grandchild"
    root = subprocess.Popen([sys.executable, "-c", LEAVER, str(pidfile)], start_new_session=True)
    try:
        created = own_start(root.pid)
        root.wait(timeout=30)
        grandchild = int(wait_for(pidfile))
        assert (
            stop_recorded(root.pid, created, 1.0) == ORPHANS
        )  # cannot be shown to be ours: no kill, no guess
        assert process_start(grandchild) is not None
    finally:
        end_group(root.pid)  # the group id is still reserved by its live member


# ---- one call ---------------------------------------------------------------------------------------------------------------


def test_run_child_keeps_only_the_first_bytes_of_the_output(tmp_path: Path) -> None:
    code = "import sys; sys.stdout.write('x' * 5000); sys.stderr.write('e' * 5000)"
    seen: list[tuple[int, float | None]] = []
    result = call(
        tmp_path,
        [sys.executable, "-c", code],
        timeout_s=60,
        kill_wait_s=5,
        on_start=lambda pid, created: seen.append((pid, created)),
    )
    assert (result.outcome, result.returncode, result.gone, result.tree_stopped) == (EXIT, 0, True, False)
    assert result.stdout == b"x" * 100 and result.stderr == b"e" * 100
    assert [pid for pid, _ in seen] == [result.pid]  # the identity was handed out before the wait


def test_run_child_stops_a_child_that_outlives_its_timeout(tmp_path: Path) -> None:
    result = call(tmp_path, SLEEP, timeout_s=0.5)
    assert (result.outcome, result.tree_stopped, result.gone) == (TIMEOUT, True, True)
    assert result.pid is not None and process_start(result.pid) is None


def test_a_descendant_the_child_leaves_behind_after_a_normal_exit_is_ended_and_reported(
    tmp_path: Path,
) -> None:
    """F1 of review round 1: `gone` used to describe the direct child only; a background process it started survived."""
    pidfile = tmp_path / "grandchild"
    grandchild = 0
    try:
        result = call(tmp_path, [sys.executable, "-c", LEAVER, str(pidfile)])
        grandchild = int(wait_for(pidfile))
        assert (result.outcome, result.returncode, result.gone) == (EXIT, 0, True)
        assert (
            result.tree_stopped is True
        )  # something was still running at the end of the call, and was killed
        assert gone_within(grandchild)  # not left to run for its 120 seconds
    finally:
        if grandchild:
            end_by_pid(grandchild)


def lagging_count(monkeypatch: pytest.MonkeyPatch, calls: int) -> None:
    """A labelled double of the kernel's lag: the job's active count reads 1 (the exited root, as measured on CI under load)
    for its first `calls` readings, then the real count."""
    winjob = winjob_module()
    real: Callable[[Any], int | None] = winjob.Job.active
    left = [calls]

    def active(self: Any) -> int | None:
        if left[0] > 0:
            left[0] -= 1
            return 1
        return real(self)

    monkeypatch.setattr(winjob.Job, "active", active)


@pytest.mark.skipif(not WINDOWS, reason="the job accounting lag is a Windows behaviour")
def test_a_root_that_exited_but_is_still_counted_by_the_job_is_not_a_process_left_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CI run 43347539370: `ActiveProcesses` still counted the root right after its handle was signalled, so a clean exit
    was reported as a tree stop (`tree_stopped` True) and a kill was issued to nothing."""
    lagging_count(monkeypatch, calls=3)
    result = call(tmp_path, [sys.executable, "-c", "pass"], kill_wait_s=5)
    assert (result.outcome, result.returncode, result.gone, result.tree_stopped) == (EXIT, 0, True, False)


@pytest.mark.skipif(not WINDOWS, reason="the job accounting lag is a Windows behaviour")
def test_a_live_descendant_is_still_alive_when_the_job_count_also_lags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lag exemption covers the exited root only: the PID list of the job names a live descendant, so a count of 1 that
    is really a grandchild is never taken for the root."""
    winjob = winjob_module()
    pidfile = tmp_path / "grandchild"
    grandchild = 0
    job = winjob.Job()
    try:
        with (
            Path(os.devnull).open("rb") as stdin,
            (tmp_path / "o").open("wb") as out,
            (tmp_path / "e").open("wb") as err,
        ):
            root = job.spawn(
                [sys.executable, "-c", LEAVER, str(pidfile)],
                cwd=tmp_path,
                env=None,
                stdin=stdin,
                stdout=out,
                stderr=err,
            )
        root.wait(timeout=60)
        grandchild = int(wait_for(pidfile))
        assert job.alive() is True  # the real count
        lagging_count(monkeypatch, calls=1_000_000)  # the count now reads 1 whatever runs
        assert job.alive() is True  # still True: the list holds the grandchild, which is not the root
        monkeypatch.undo()
        job.kill()
        assert gone_within(grandchild)
        deadline = time.monotonic() + 10
        while job.alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert job.alive() is False
    finally:
        job.close()
        if grandchild:
            end_by_pid(grandchild)


@pytest.mark.skipif(not WINDOWS, reason="the job accounting lag is a Windows behaviour")
def test_a_root_that_still_runs_is_alive_whatever_the_job_count_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The exemption needs the root to have exited: a count of 1 with a running root (a plain interpreter has no launcher
    process, so it is the real shape on CI) is the root itself, and it is alive."""
    winjob = winjob_module()
    job = winjob.Job()
    try:
        with (
            Path(os.devnull).open("rb") as stdin,
            (tmp_path / "o").open("wb") as out,
            (tmp_path / "e").open("wb") as err,
        ):
            root = job.spawn(SLEEP, cwd=tmp_path, env=None, stdin=stdin, stdout=out, stderr=err)
        lagging_count(monkeypatch, calls=1_000_000)
        assert root.poll() is None and job.alive() is True
        monkeypatch.undo()
        job.kill()
        root.wait(timeout=30)
    finally:
        job.close()


@pytest.mark.skipif(
    not WINDOWS, reason="a Windows job ends with its last handle; POSIX has the residual test below"
)
def test_the_whole_tree_ends_when_the_launcher_dies_abruptly(tmp_path: Path) -> None:
    pidfile = tmp_path / "child"
    launcher = subprocess.Popen(
        [sys.executable, "-c", LAUNCHER, str(pidfile), str(tmp_path)],
        env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)},
    )
    child = 0
    try:
        child = int(wait_for(pidfile).split()[0])
        launcher.kill()  # no `finally` of the launcher runs: only the OS can end the child
        launcher.wait(timeout=30)
        assert gone_within(child)
    finally:
        if launcher.poll() is None:
            launcher.kill()
            launcher.wait(timeout=30)
        if child:
            end_by_pid(child)


@pytest.mark.skipif(
    WINDOWS, reason="the abrupt end of a POSIX launcher leaves the child: a stated residual (N170)"
)
def test_a_posix_child_survives_an_abruptly_dead_launcher_and_the_next_run_stops_it_by_identity(
    tmp_path: Path,
) -> None:
    pidfile = tmp_path / "child"
    launcher = subprocess.Popen(
        [sys.executable, "-c", LAUNCHER, str(pidfile), str(tmp_path)],
        env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)},
    )
    child = 0
    try:
        text = wait_for(pidfile).split()
        # the recorded identity is a float on Windows and `linux:<boot_id>:<ticks>` on Linux (T-AF-13, N230)
        child = int(text[0])
        created: process.Identity = text[1] if text[1].startswith("linux:") else float(text[1])
        launcher.kill()
        launcher.wait(timeout=30)
        assert process_start(child) is not None  # the residual: nothing watched the launcher
        assert (
            stop_recorded(child, created, 10.0) == STOPPED
        )  # the next run ends it, after the identity check
        assert gone_within(child)
    finally:
        if launcher.poll() is None:
            launcher.kill()
            launcher.wait(timeout=30)
        if child:
            end_by_pid(child)


def test_a_teardown_that_does_not_take_effect_is_reported_as_not_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F3 of review round 1: the kill did not work; `gone` must say so, and the next run must still be able to stop it."""
    holder: list[Stubborn] = []
    real = process.open_container

    def stubborn() -> Container:
        holder.append(Stubborn(real()))
        return holder[-1]

    monkeypatch.setattr(process, "open_container", stubborn)
    result = call(tmp_path, SLEEP, timeout_s=0.3, kill_wait_s=0.3)
    pid, created = result.pid, result.created
    try:
        assert result.outcome == TIMEOUT and result.gone is False and result.tree_stopped is True
        assert pid is not None and is_same_process(pid, created)  # it is still running, as reported
        assert stop_recorded(pid, created, 10.0) == STOPPED  # a later run can end it: identity recorded
    finally:
        if pid is not None:
            end_by_pid(pid)
        for scope in holder:
            scope.inner.close()


def test_a_descendant_that_survives_a_failed_kill_is_not_gone_even_when_the_root_exited(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The root exits normally and is reaped; the background process it left cannot be killed: `gone` must stay False."""
    holder: list[Stubborn] = []
    real = process.open_container

    def stubborn() -> Container:
        holder.append(Stubborn(real()))
        return holder[-1]

    monkeypatch.setattr(process, "open_container", stubborn)
    pidfile = tmp_path / "grandchild"
    grandchild = 0
    try:
        result = call(tmp_path, [sys.executable, "-c", LEAVER, str(pidfile)], kill_wait_s=0.3)
        grandchild = int(wait_for(pidfile))
        assert (result.outcome, result.returncode) == (EXIT, 0)
        assert result.gone is False and result.tree_stopped is True
        assert process_start(grandchild) is not None
    finally:
        if grandchild:
            end_by_pid(grandchild)
        for scope in holder:
            scope.inner.close()


def test_a_scope_that_refuses_the_child_means_the_child_does_not_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Any] = []
    monkeypatch.setattr(process, "open_container", lambda: Refusing(seen))
    marker = tmp_path / "ran"
    result = call(tmp_path, [sys.executable, "-c", f"open({str(marker)!r}, 'w').write('x')"])
    assert result.outcome == SPAWN_FAILED and result.error and "refused on purpose" in result.error
    assert (
        len(seen) == 1
    )  # the creation was asked once and refused: nothing exists that could be left running
    assert not marker.exists()


def test_a_program_that_cannot_start_is_an_outcome_not_a_crash(tmp_path: Path) -> None:
    result = call(tmp_path, [str(tmp_path / "no-such-program")], timeout_s=5, kill_wait_s=5)
    assert result.outcome == SPAWN_FAILED and result.pid is None and result.error


def test_standard_input_comes_from_the_given_file(tmp_path: Path) -> None:
    (tmp_path / "in").write_bytes(b"hello")
    result = call(
        tmp_path,
        [sys.executable, "-c", "import sys; sys.stdout.write(sys.stdin.read().upper())"],
        stdin_file=tmp_path / "in",
        kill_wait_s=5,
    )
    assert result.stdout == b"HELLO"


# ---- creation inside the scope, bounded output (review round 2) -------------------------------------------------------------

# a launcher that dies at the first instant after `CreateProcessW` has returned, before the creating function returns: the
# real `CreateProcessW` is wrapped, the child's PID is written to argv[1], and the launcher exits at once
CREATION_DEATH = (
    "import os, sys\n"
    "from pathlib import Path\n"
    "from curation.review import winjob\n"
    "from curation.review.process import run_child\n"
    "real = winjob._kernel32\n"
    "class Wrapped:\n"
    "    def __init__(self, k):\n"
    "        self._k = k\n"
    "    def __getattr__(self, name):\n"
    "        return getattr(self._k, name)\n"
    "    def CreateProcessW(self, *args):\n"
    "        ok = self._k.CreateProcessW(*args)\n"
    "        Path(sys.argv[1]).write_text(str(args[-1]._obj.dwProcessId))\n"
    "        os._exit(0)\n"
    "winjob._kernel32 = lambda: Wrapped(real())\n"
    "root = Path(sys.argv[2])\n"
    "run_child([sys.executable, '-c', 'import time; time.sleep(120)'], cwd=root, env=None, stdin_file=None,\n"
    "          stdout_file=root / 'o', stderr_file=root / 'e', timeout_s=120, kill_wait_s=10, max_capture_bytes=10)\n"
)


@pytest.mark.skipif(not WINDOWS, reason="the Windows job object; the POSIX equivalent is stated in N170")
def test_a_launcher_that_dies_right_after_the_child_is_created_leaves_no_child(tmp_path: Path) -> None:
    """Review round 2, F1: the child used to exist (suspended) outside the job until it was assigned to it."""
    pidfile = tmp_path / "child"
    launcher = subprocess.Popen(
        [sys.executable, "-c", CREATION_DEATH, str(pidfile), str(tmp_path)],
        env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)},
    )
    child = 0
    try:
        launcher.wait(timeout=60)
        child = int(wait_for(pidfile))
        assert gone_within(child)  # the venv launcher shim of the child and the interpreter behind it
    finally:
        if launcher.poll() is None:
            launcher.kill()
            launcher.wait(timeout=30)
        if child:
            end_by_pid(child)


def test_an_interrupt_right_after_the_child_exists_still_ends_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review round 2 (Sonnet P3): a `KeyboardInterrupt` between the creation and the first wait must not leave the child."""
    pids: list[int] = []
    real = process.open_container
    holder: list[Recording] = []

    def recording() -> Container:
        holder.append(Recording(real(), pids))
        return holder[-1]

    def interrupted(pid: int) -> float | None:
        raise KeyboardInterrupt

    monkeypatch.setattr(process, "open_container", recording)
    monkeypatch.setattr(process, "own_start", interrupted)
    with pytest.raises(KeyboardInterrupt):
        call(tmp_path, SLEEP)
    assert len(pids) == 1 and gone_within(pids[0])


def test_output_over_the_bound_is_flagged_and_exactly_the_bound_is_not(tmp_path: Path) -> None:
    code = "import sys; sys.stdout.write('x' * int(sys.argv[1])); sys.stderr.write('y' * int(sys.argv[1]))"
    over = call(tmp_path, [sys.executable, "-c", code, "101"], max_capture_bytes=100)
    assert over.outcome == EXIT and over.stdout == b"x" * 100 and over.stderr == b"y" * 100
    assert over.stdout_truncated is True and over.stderr_truncated is True
    exact = call(tmp_path, [sys.executable, "-c", code, "100"], max_capture_bytes=100)
    assert exact.stdout == b"x" * 100 and exact.stdout_truncated is False and exact.stderr_truncated is False


class _SlowToExit:
    """TEST DOUBLE of a `Child` whose wait always times out (the Windows branch of `_wait`); only `_wait` touches it."""

    pid = 0

    def wait(self, timeout: float | None = None) -> int:
        raise subprocess.TimeoutExpired("double", timeout or 0.0)


def test_a_child_that_exits_between_the_exit_check_and_the_size_check_is_an_exit_not_a_flood(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """CI run 43332658057: a short burst over the bound and an exit inside one wait slice were read as `output_limit`.
    Deterministic on both platforms: the child is seen running at the exit check and gone once the size has been read."""
    written = {"seen": False}

    def size_over_the_bound(_: Path) -> int:
        written["seen"] = True  # the child wrote its excess and exited just now
        return 101

    monkeypatch.setattr(process, "_size", size_over_the_bound)
    monkeypatch.setattr(process, "_exited", lambda _proc: written["seen"])
    outcome = process._wait(_SlowToExit(), 60, None, (tmp_path / "out", 100))  # type: ignore[arg-type]
    assert outcome == EXIT
    monkeypatch.setattr(
        process, "_exited", lambda _proc: False
    )  # still running over the bound: that is the flood
    assert process._wait(_SlowToExit(), 60, None, (tmp_path / "out", 100)) == process.OUTPUT_LIMIT  # type: ignore[arg-type]


def test_a_child_that_floods_standard_output_is_ended_when_the_file_passes_the_bound(tmp_path: Path) -> None:
    flood = (
        "import sys, time\n"
        "end = time.monotonic() + 100\n"  # the child ends by itself within 100 seconds
        "while time.monotonic() < end:\n"
        "    sys.stdout.write('x' * 8192)\n"
        "    sys.stdout.flush()\n"
        "    time.sleep(0.005)\n"
    )
    result = call(tmp_path, [sys.executable, "-c", flood], max_capture_bytes=1000, timeout_s=60)
    assert result.outcome == process.OUTPUT_LIMIT and result.gone is True
    assert result.stdout_truncated is True and len(result.stdout) == 1000
    assert (
        tmp_path / "out"
    ).stat().st_size < 5_000_000  # stopped at the next look, not left to run until the timeout


def test_a_flooded_standard_error_is_kept_to_the_bound_and_flagged_but_does_not_end_the_call(
    tmp_path: Path,
) -> None:
    code = "import sys; sys.stderr.write('e' * 5000); sys.stdout.write('ok')"
    result = call(tmp_path, [sys.executable, "-c", code], max_capture_bytes=1000)
    assert result.outcome == EXIT and result.stdout == b"ok" and result.stdout_truncated is False
    assert result.stderr_truncated is True and len(result.stderr) == 1000


# ---- native resources released at every failing step (review round 3, F5) ---------------------------------------------------


def native_handles() -> int:
    """Handles (Windows) or open file descriptors (Linux) of this process: what a leaking failure path would grow."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        k = ctypes.WinDLL("kernel32")
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.GetProcessHandleCount.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        count = wintypes.DWORD()
        assert k.GetProcessHandleCount(k.GetCurrentProcess(), ctypes.byref(count))
        return int(count.value)
    return len(os.listdir("/proc/self/fd"))


def _restore_collector() -> Iterator[None]:
    """`handles_at_window_start` switches the automatic collector off for the rest of its test: switch it back on."""
    was_enabled = gc.isenabled()
    yield
    if was_enabled:
        gc.enable()


@pytest.fixture(autouse=True)
def _collector_restored() -> Iterator[None]:
    # a plain generator underneath, so its test calls it directly (a fixture object has no typed `__wrapped__`)
    yield from _restore_collector()


def handles_at_window_start() -> int:
    """The count a leak test compares against (CI run 43360893570: 530 before, 521 after four failing calls).

    The count is process-wide, and a worker that ran other tests first holds handles that are not leaks of the test: cyclic
    garbage of earlier tests (an error kept in a traceback cycle, a file held by a frame) whose handles are released when the
    automatic collector next runs, which can be inside the window. So the garbage is collected here once, and the automatic
    collector stays off until the test ends (`_collector_restored`): inside the window only what the code under test does
    changes the count, and a handle kept alive by a reference cycle of the call itself still counts as a leak."""
    gc.collect()
    gc.disable()
    return native_handles()


def test_collector_restored_after_window() -> None:
    gc.enable()
    fixture = _restore_collector()
    next(fixture)
    try:
        handles_at_window_start()
        assert not gc.isenabled()
        with pytest.raises(StopIteration):
            next(fixture)
        assert gc.isenabled()
    finally:
        gc.enable()


class _Holder:
    """A reference cycle that holds one open file: what an earlier test leaves for the collector."""

    def __init__(self, path: Path) -> None:
        self.me = self
        self.file = path.open("wb")


def test_the_window_starts_after_the_garbage_of_earlier_tests_and_runs_without_the_collector(
    tmp_path: Path,
) -> None:
    """CI run 43360893570: the handles of a cyclic garbage released inside the window made the count fall (530 -> 521)."""
    gc.collect()  # the process may hold garbage of other tests: start from a collected heap
    base = native_handles()
    holder = _Holder(tmp_path / "held")
    watcher = weakref.ref(holder)
    held = native_handles()
    assert held > base  # an open file is at least one handle (Windows counts more than one)
    del holder  # unreachable now, but only the collector can free it
    assert watcher() is not None and native_handles() == held
    before = handles_at_window_start()
    assert watcher() is None and before == base  # collected before the window opened: its handle is gone
    assert not gc.isenabled()
    # a handle kept alive by a cycle made inside the window is a leak, not hidden
    cycle = _Holder(tmp_path / "second")
    cycle_watch = weakref.ref(cycle)
    del cycle
    assert cycle_watch() is not None and native_handles() > before  # no automatic collection took it away
    gc.collect()  # the test's own cleanup: the cycle (and its file) must not outlive it


class Faulty:
    """TEST DOUBLE of kernel32: every call passes through to the real library, except the `nth` call of one function, which
    fails (returns `failure`, a Win32 FALSE by default)."""

    def __init__(self, real: Any, function: str, nth: int, failure: int = 0) -> None:
        self._real, self._function, self._nth, self._failure, self._calls = real, function, nth, failure, 0

    def __getattr__(self, name: str) -> Any:
        target = getattr(self._real, name)
        if name != self._function:
            return target

        def call(*args: Any) -> Any:
            self._calls += 1
            return self._failure if self._calls == self._nth else target(*args)

        return call


def winjob_module() -> Any:
    return importlib.import_module(
        "curation.review.winjob"
    )  # a Windows-only module: imported only by Windows tests


# every acquisition of `Job.__init__` and `Job.spawn`, each failed in turn: the job, the three stream duplicates, the
# attribute list (its second initialisation is the real one), the two attributes, the creation
ACQUISITIONS = [
    ("CreateJobObjectW", 1),
    ("SetInformationJobObject", 1),
    ("DuplicateHandle", 1),
    ("DuplicateHandle", 2),
    ("DuplicateHandle", 3),
    ("InitializeProcThreadAttributeList", 2),
    ("UpdateProcThreadAttribute", 1),
    ("UpdateProcThreadAttribute", 2),
    ("CreateProcessW", 1),
]


@pytest.mark.skipif(
    not WINDOWS, reason="native Windows handles; the file-descriptor tests below run everywhere"
)
@pytest.mark.parametrize(("function", "nth"), ACQUISITIONS)
def test_a_failure_at_any_native_acquisition_step_releases_everything_acquired_before_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, function: str, nth: int
) -> None:
    """Review round 3, F5: the stream duplicates were handed to the cleanup only after all three had succeeded, so a failure
    of the second or third leaked the earlier ones (+1 and +2 handles per failed call)."""
    winjob = winjob_module()
    real = winjob._kernel32
    monkeypatch.setattr(winjob, "_kernel32", lambda: Faulty(real(), function, nth))
    call(tmp_path, SLEEP, timeout_s=5)  # warms up whatever the first call initialises
    before = handles_at_window_start()
    for _ in range(4):
        result = call(tmp_path, SLEEP, timeout_s=5)
        assert result.outcome == SPAWN_FAILED and result.pid is None
    assert native_handles() == before


@pytest.mark.skipif(not WINDOWS, reason="native Windows handles")
@pytest.mark.parametrize("nth", [1, 2, 3])
def test_a_duplicate_that_reports_success_but_returns_no_handle_is_a_failed_spawn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, nth: int
) -> None:
    """Backlog row 8: `int(duplicate.value or 0)` turned an unwritten handle into 0, which went on to the cleanup and the
    child's handle list as if it were a handle. TEST DOUBLE: the `nth` DuplicateHandle returns TRUE and writes nothing."""
    winjob = winjob_module()
    real = winjob._kernel32
    monkeypatch.setattr(winjob, "_kernel32", lambda: Faulty(real(), "DuplicateHandle", nth, failure=1))
    call(tmp_path, SLEEP, timeout_s=5)
    before = handles_at_window_start()
    for _ in range(3):
        result = call(tmp_path, SLEEP, timeout_s=5)
        assert result.outcome == SPAWN_FAILED and result.pid is None
        assert "returned no handle" in (result.error or "")
    assert native_handles() == before


@pytest.mark.skipif(not WINDOWS, reason="native Windows handles")
def test_a_failure_after_the_process_was_created_closes_its_handles_and_the_job_ends_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise OSError("injected after the creation")

    winjob = winjob_module()
    monkeypatch.setattr(winjob, "_WinChild", Broken)
    call(tmp_path, SLEEP, timeout_s=5)
    before = handles_at_window_start()
    for _ in range(4):
        result = call(tmp_path, SLEEP, timeout_s=5)
        assert result.outcome == SPAWN_FAILED and "injected after the creation" in (result.error or "")
    assert native_handles() == before


class RefusingList(list[Any]):
    """TEST DOUBLE: a list that cannot grow (a labelled allocation failure at the registration of a child)."""

    def append(self, item: Any) -> None:
        raise MemoryError("labelled list allocation failure while registering the child")


@pytest.mark.skipif(not WINDOWS, reason="native Windows handles")
def test_a_failure_to_register_the_created_child_keeps_the_guard_responsible_for_its_handle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review round 4, F5: the guard skipped the process handle as soon as a `_WinChild` existed, but the job holds the child
    only once the append succeeded: a failing append leaked one process handle per call (284 -> 287 in the reviewer's probe)."""
    winjob = winjob_module()
    original = winjob.Job.__init__

    def refusing(self: Any) -> None:
        original(self)
        self._children = RefusingList()

    call(tmp_path, SLEEP, timeout_s=5)
    before = handles_at_window_start()
    monkeypatch.setattr(winjob.Job, "__init__", refusing)
    for _ in range(4):
        with pytest.raises(MemoryError):
            call(tmp_path, SLEEP, timeout_s=5)
    monkeypatch.undo()
    assert native_handles() == before
    assert (
        call(tmp_path, SLEEP, timeout_s=0.5).outcome == TIMEOUT
    )  # the success path still keeps its handle until the close


@pytest.mark.skipif(not WINDOWS, reason="native Windows handles")
@pytest.mark.parametrize("position", [1, 2, 3, 4, 5])
def test_a_failure_of_the_registration_itself_releases_the_resource_just_acquired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, position: int
) -> None:
    """Review round 4, sweep (a): between an acquisition and the guard that releases it there is the registration; when that
    fails (positions: the three stream duplicates, the attribute list, the process guard) the resource is released at once."""
    winjob = winjob_module()

    class FailingStack(contextlib.ExitStack):
        """TEST DOUBLE: the `position`th registration of each stack raises (a labelled allocation failure)."""

        def __init__(self) -> None:
            super().__init__()
            self._registered = 0

        def callback(self, callback: Any, /, *args: Any, **kwds: Any) -> Any:
            self._registered += 1
            if self._registered == position:
                raise MemoryError("labelled allocation failure while registering a release")
            return super().callback(callback, *args, **kwds)

    call(tmp_path, SLEEP, timeout_s=5)
    before = handles_at_window_start()
    monkeypatch.setattr(
        winjob, "contextlib", types.SimpleNamespace(ExitStack=FailingStack, suppress=contextlib.suppress)
    )
    for _ in range(4):
        with pytest.raises(MemoryError):
            call(tmp_path, SLEEP, timeout_s=5)
    monkeypatch.undo()
    assert native_handles() == before


@pytest.mark.skipif(not WINDOWS, reason="native Windows handles")
def test_a_failure_while_the_job_is_being_set_up_closes_the_job_handle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    winjob = winjob_module()

    def refusing() -> Any:
        raise MemoryError("labelled allocation failure after the job object exists")

    call(tmp_path, SLEEP, timeout_s=5)
    before = handles_at_window_start()
    monkeypatch.setattr(winjob, "_ExtendedLimits", refusing)
    for _ in range(4):
        with pytest.raises(MemoryError):
            call(tmp_path, SLEEP, timeout_s=5)
    monkeypatch.undo()
    assert native_handles() == before


@pytest.mark.skipif(not WINDOWS, reason="native Windows handles")
def test_closing_the_job_closes_every_child_even_when_one_close_fails(tmp_path: Path) -> None:
    winjob = winjob_module()

    def cycle() -> None:
        job = winjob.Job()
        children = []
        with (
            (tmp_path / "in").open("wb") as stdin,
            (tmp_path / "out").open("wb") as out,
            (tmp_path / "err").open("wb") as err,
        ):
            for _ in range(3):
                children.append(job.spawn(SLEEP, cwd=tmp_path, env=None, stdin=stdin, stdout=out, stderr=err))
            real_close = children[1].close

            def failing() -> None:
                real_close()
                raise OSError("injected: this child's close failed")

            children[1].close = failing
            try:
                with pytest.raises(OSError, match="injected"):
                    job.close()
            finally:
                del children[
                    1
                ].close  # the double's own reference cycle (child <-> closure) must not outlive the test
        assert job._job is None and all(c._h is None for c in children) and job._children == []

    cycle()
    gc.collect()
    before = handles_at_window_start()
    for _ in range(3):
        cycle()
    # the error that leaves `Job.close` must not sit in a reference cycle that keeps the frames (and what they hold) alive
    assert native_handles() == before


@pytest.mark.skipif(not WINDOWS, reason="native Windows handles")
def test_a_failed_look_at_the_child_while_closing_the_scope_does_not_keep_its_handle(tmp_path: Path) -> None:
    winjob = winjob_module()

    def cycle(faulty: bool) -> None:
        job = winjob.Job()
        with (
            (tmp_path / "in").open("wb") as stdin,
            (tmp_path / "out").open("wb") as out,
            (tmp_path / "err").open("wb") as err,
        ):
            child = job.spawn(SLEEP, cwd=tmp_path, env=None, stdin=stdin, stdout=out, stderr=err)
            if faulty:  # the wait inside `close` fails (WAIT_FAILED)
                child._k = Faulty(child._k, "WaitForSingleObject", 1, failure=0xFFFFFFFF)
            job.close()  # ends the sleeper: closing the last job handle kills it

    cycle(False)
    before = handles_at_window_start()
    for _ in range(3):
        cycle(True)
    assert native_handles() == before


def test_a_program_that_cannot_start_leaves_no_handle_or_descriptor_behind(tmp_path: Path) -> None:
    call(tmp_path, [str(tmp_path / "no-such-program")], timeout_s=5, kill_wait_s=5)
    before = handles_at_window_start()
    for _ in range(4):
        assert (
            call(tmp_path, [str(tmp_path / "no-such-program")], timeout_s=5, kill_wait_s=5).outcome
            == SPAWN_FAILED
        )
    assert native_handles() == before


def test_an_output_file_that_cannot_be_opened_leaves_no_handle_or_descriptor_behind(tmp_path: Path) -> None:
    """The input file and the scope were acquired before the output file failed: all of it is released."""
    missing = tmp_path / "no-folder" / "out"
    for _ in range(2):
        with pytest.raises(OSError):
            call(tmp_path, SLEEP, stdout_file=missing)
    before = handles_at_window_start()
    for _ in range(4):
        with pytest.raises(OSError):
            call(tmp_path, SLEEP, stdout_file=missing)
    assert native_handles() == before
