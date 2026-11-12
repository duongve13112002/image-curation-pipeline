"""The child-process layer of the review runner (T-013c): identity-checked tree kill, bounded capture, spawn failure. The
children are `python -c` sleepers of the test, never an agent CLI."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from curation.review.process import (
    EXIT,
    SPAWN_FAILED,
    TIMEOUT,
    is_same_process,
    kill_tree,
    own_start,
    process_start,
    run_child,
    stop_recorded,
)

SLEEP = [sys.executable, "-c", "import time; time.sleep(600)"]


def sleeper() -> subprocess.Popen[bytes]:
    return subprocess.Popen(SLEEP)


def test_a_kill_needs_the_creation_time_that_was_recorded() -> None:
    proc = sleeper()
    try:
        created = own_start(proc.pid)
        assert created is not None and is_same_process(proc.pid, created)
        assert not is_same_process(proc.pid, created + 500)  # another process that has this PID
        assert not is_same_process(proc.pid, None)  # nothing recorded: never ours
        assert kill_tree(proc.pid, created + 500) is False and proc.poll() is None
        assert kill_tree(proc.pid, None) is False and proc.poll() is None
        assert kill_tree(proc.pid, created) is True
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
        assert stop_recorded(proc.pid, created + 500, 1.0) == "gone" and proc.poll() is None
        assert stop_recorded(proc.pid, created, 10.0) == "stopped"
        proc.wait(timeout=10)
        assert stop_recorded(proc.pid, created, 1.0) == "gone"  # nothing of that identity runs any more
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


def test_run_child_keeps_only_the_first_bytes_of_the_output(tmp_path: Path) -> None:
    code = "import sys; sys.stdout.write('x' * 5000); sys.stderr.write('e' * 5000)"
    seen: list[tuple[int, float | None]] = []
    result = run_child(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=None,
        stdin_file=None,
        stdout_file=tmp_path / "out",
        stderr_file=tmp_path / "err",
        timeout_s=60,
        kill_wait_s=5,
        max_capture_bytes=100,
        on_start=lambda pid, created: seen.append((pid, created)),
    )
    assert (result.outcome, result.returncode, result.gone, result.tree_stopped) == (EXIT, 0, True, False)
    assert result.stdout == b"x" * 100 and result.stderr == b"e" * 100
    assert [pid for pid, _ in seen] == [result.pid]  # the identity was handed out before the wait


def test_run_child_stops_a_child_that_outlives_its_timeout(tmp_path: Path) -> None:
    result = run_child(
        SLEEP,
        cwd=tmp_path,
        env=None,
        stdin_file=None,
        stdout_file=tmp_path / "out",
        stderr_file=tmp_path / "err",
        timeout_s=0.5,
        kill_wait_s=10,
        max_capture_bytes=100,
    )
    assert (result.outcome, result.tree_stopped, result.gone) == (TIMEOUT, True, True)
    assert result.pid is not None and process_start(result.pid) is None


def test_a_program_that_cannot_start_is_an_outcome_not_a_crash(tmp_path: Path) -> None:
    result = run_child(
        [str(tmp_path / "no-such-program")],
        cwd=tmp_path,
        env=None,
        stdin_file=None,
        stdout_file=tmp_path / "out",
        stderr_file=tmp_path / "err",
        timeout_s=5,
        kill_wait_s=5,
        max_capture_bytes=100,
    )
    assert result.outcome == SPAWN_FAILED and result.pid is None and result.error


def test_standard_input_comes_from_the_given_file(tmp_path: Path) -> None:
    (tmp_path / "in").write_bytes(b"hello")
    result = run_child(
        [sys.executable, "-c", "import sys; sys.stdout.write(sys.stdin.read().upper())"],
        cwd=tmp_path,
        env=None,
        stdin_file=tmp_path / "in",
        stdout_file=tmp_path / "out",
        stderr_file=tmp_path / "err",
        timeout_s=60,
        kill_wait_s=5,
        max_capture_bytes=100,
    )
    assert result.stdout == b"HELLO"
