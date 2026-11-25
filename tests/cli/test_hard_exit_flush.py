"""T-GPUSTART K3: output already produced is never lost on a hard-exit route of `curation.cli.entry`.

`os._exit` flushes no stdio buffer, and a stream that goes to a file or a pipe is block-buffered, so the outcome lines of
a finished run were lost on every route that ends with `_exit` (kill-path smoke t04). Each process test runs the real
entry in a child process (tests/cli/cli_flush_child.py, labelled stage doubles) with both streams redirected to files and
reads the files afterwards. Source of the behaviour: https://docs.python.org/3/library/os.html#os._exit ("normal exit
cleanup handlers such as flushing of standard I/O buffers are not called")."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

import curation.cli  # noqa: F401  (loads `curation.cli.main`, the module; the package exports the function `main`)
from cli_helpers import write_child

main_mod: Any = sys.modules["curation.cli.main"]
SRC = str(Path(curation.__file__).resolve().parents[1])
HERE = Path(__file__).resolve().parent


def run_entry(case: str, root: Path, profile: Path) -> tuple[int, str, str]:
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([SRC, str(HERE)]), PYTHONNOUSERSITE="1")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    out, err = root / f"{case}.out", root / f"{case}.err"
    script = str(HERE / "cli_flush_child.py")
    with out.open("wb") as stdout, err.open("wb") as stderr:
        done = subprocess.run(
            [sys.executable, "-X", "faulthandler", script, case, str(root), str(profile)],
            stdout=stdout,
            stderr=stderr,
            timeout=240,
            env=env,
            check=False,
        )
    return (
        done.returncode,
        out.read_text(encoding="utf-8", errors="replace"),
        err.read_text(encoding="utf-8", errors="replace"),
    )


@pytest.mark.parametrize("case", ["released", "abandoned"])
def test_a_finished_run_keeps_its_outcome_lines_on_the_exit_after_the_report(case: str, root: Path) -> None:
    code, out, err = run_entry(case, root, write_child(root, {}))
    # exit 4 = the shipped smoke profile has a not-fitted threshold (a not_run); the code is not the subject here
    assert code in (0, 4), (code, out, err)
    assert f"curate score: exit {code} (" in out, (
        out,
        err,
    )  # the exit line is the last print of the command body
    assert "S0/S1 decode: done" in out, out


def test_the_crash_route_keeps_the_notice_and_the_output_printed_before_it(root: Path) -> None:
    code, out, err = run_entry("crash", root, write_child(root, {}))
    assert code == 1, (code, out, err)
    assert "BUFFERED-BEFORE-CRASH" in out, (out, err)
    assert "the command raised RuntimeError" in err, err


def test_the_forced_route_keeps_the_buffered_stdout(root: Path) -> None:
    code, out, err = run_entry("forced", root, write_child(root, {}))
    assert code == 1, (code, out, err)
    assert "BUFFERED-BEFORE-FORCED" in out, (out, err)
    assert "third interrupt: forced exit" in err, err


class Stream(io.StringIO):
    """A labelled stream double that counts the flushes (a file stream buffers; this one shows the call)."""

    def __init__(self) -> None:
        super().__init__()
        self.flushes = 0

    def flush(self) -> None:
        self.flushes += 1
        super().flush()


def test_the_flush_covers_stdout_and_stderr_inside_the_window(monkeypatch: pytest.MonkeyPatch) -> None:
    out, err = Stream(), Stream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    # `logging.shutdown` also flushes `logging.lastResort`, whose stream is the current `sys.stderr`: it is switched
    # off here so that only the two stream lanes can flush the doubles
    monkeypatch.setattr(main_mod.logging, "shutdown", lambda: None)
    main_mod._flush_outputs(time.monotonic() + 5.0)  # test-only window
    assert out.flushes >= 1 and err.flushes >= 1


def test_the_flush_covers_logging_inside_the_window(monkeypatch: pytest.MonkeyPatch) -> None:
    # the real `logging.shutdown` closes every handler of the test process (pytest's capture handlers too), so a
    # labelled double records the call
    calls: list[int] = []
    monkeypatch.setattr(main_mod.logging, "shutdown", lambda: calls.append(1))
    monkeypatch.setattr(sys, "stdout", Stream())
    monkeypatch.setattr(sys, "stderr", Stream())
    main_mod._flush_outputs(time.monotonic() + 5.0)  # test-only window
    assert calls == [1]


def test_a_flush_after_the_deadline_still_runs_inside_the_command_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = Stream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(main_mod.logging, "shutdown", lambda: None)  # the real one closes pytest's handlers
    monkeypatch.setattr(main_mod.cancel, "teardown_seconds", lambda: 5.0)  # test-only command clock
    main_mod._flush_outputs(time.monotonic() - 1.0)  # the stop clock is spent, as after a slow teardown
    assert out.flushes >= 1


def test_a_blocked_stdout_holds_neither_the_other_streams_nor_the_exit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()

    class Blocked(Stream):
        def flush(self) -> None:
            release.wait(30)  # test-only: the stream does not answer

    err = Stream()
    monkeypatch.setattr(sys, "stdout", Blocked())
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setattr(main_mod.logging, "shutdown", lambda: None)  # the real one closes pytest's handlers
    monkeypatch.setattr(main_mod.cancel, "teardown_seconds", lambda: 0.2)  # test-only command clock
    started = time.monotonic()
    try:
        main_mod._flush_outputs(started + 0.2)  # test-only window
        assert time.monotonic() - started < 5.0  # returned at the window, not at the stream
        assert err.flushes >= 1
    finally:
        release.set()
