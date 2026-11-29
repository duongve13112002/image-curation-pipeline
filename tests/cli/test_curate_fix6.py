"""T-030 Part 1 round 2, fix round after code review 6: the command-layer findings (R6-1, R6-2, R6-3, R6-6, R6-8).

Presses are real handled SIGINT deliveries (`signal.raise_signal`), acknowledged through `cancel.presses()` and
`cancel.acted()`; ordering comes from events and predicate polls. Children are real CPU processes. Stage and
stream objects are labelled doubles."""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import curation
from curation import cancel, teardown
from curation.cli import outcome as oc

main_mod: Any = sys.modules["curation.cli.main"]  # the module (`curation.cli.main` names the function)
SRC = Path(curation.__file__).resolve().parents[1]
WAIT_S = 60.0  # test-only: the bound of every predicate poll and child wait


def _acted(n: int) -> bool:
    """The supervisor read press `n` and is back in its wait."""
    return cancel.acted() == n


def _until(predicate: Callable[[], bool]) -> None:
    deadline = time.monotonic() + WAIT_S
    while not predicate():
        assert time.monotonic() < deadline, "the awaited state never came"
        time.sleep(0.005)


@pytest.fixture(autouse=True)
def _clean_command_state() -> Any:
    yield
    main_mod._pending = None
    main_mod._notices = None
    cancel.end()


def test_r6_1_three_recorded_presses_are_never_a_success_when_the_body_ends_before_the_poll(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    forced: list[bool] = []
    real_force = main_mod._force
    real_acknowledge = cancel.acknowledge

    def acknowledge(count: int) -> None:
        real_acknowledge(count)
        if count == 2:
            body = main_mod._pending
            assert body is not None and body.ended.wait(WAIT_S)

    def force(notices: Any, restore: Any, body: Any, *, hard: bool) -> int:
        forced.append(body.ended.is_set())
        return int(real_force(notices, restore, body, hard=hard))

    def command() -> int:
        assert cancel.cutoff() is False  # the success cutoff is behind the body
        for n in (1, 2):
            signal.raise_signal(signal.SIGINT)
            _until(partial(_acted, n))
        signal.raise_signal(signal.SIGINT)  # the third press: the body ends before the supervisor's next poll
        return 0

    monkeypatch.setattr(main_mod, "_force", force)
    monkeypatch.setattr(cancel, "acknowledge", acknowledge)
    previous = signal.getsignal(signal.SIGINT)
    code = main_mod._supervise(command, hard=False)
    assert code == main_mod.EXIT_FORCED  # never the body's 0
    assert forced == [True]  # the third press was read only after the body ended
    assert signal.getsignal(signal.SIGINT) is previous
    assert main_mod.pending() is None  # the body had ended: nothing is left to clean up


class HeldStream:
    """TEST DOUBLE of stderr: a write of the notice thread is held until the test releases it."""

    def __init__(self) -> None:
        self.entered, self.release = threading.Event(), threading.Event()
        self.written: list[str] = []
        self.supervisor_id = threading.get_ident()

    def write(self, text: str) -> int:
        if threading.get_ident() != self.supervisor_id:
            self.entered.set()
            assert self.release.wait(WAIT_S)
        self.written.append(text)
        return len(text)

    def flush(self) -> None:
        pass


def test_pending_command_refuses_while_all_stderr_writes_are_held(monkeypatch: pytest.MonkeyPatch) -> None:
    entered, release, returned = (threading.Event() for _ in range(3))
    statuses: list[int] = []

    class Blocked:
        def write(self, text: str) -> int:
            entered.set()
            assert release.wait(5)
            return len(text)

        def flush(self) -> None:
            pass

    def refuse() -> None:
        statuses.append(main_mod._supervise(lambda: 0, hard=False))
        returned.set()

    monkeypatch.setattr(sys, "stderr", Blocked())
    monkeypatch.setattr(main_mod, "_pending", teardown.Body("prior", lambda: None))
    caller = threading.Thread(target=refuse)
    caller.start()
    try:
        assert entered.wait(2)
        assert returned.wait(1) and statuses == [oc.EXIT_REFUSED]
        notices = main_mod.pending_notices()
        assert notices is not None and not notices.settled
    finally:
        release.set()
        caller.join(5)
    assert notices.wait(5)


def test_r6_2_a_cooperative_return_waits_for_the_notice_writer(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = HeldStream()
    body_done = threading.Event()
    polls_after_end: list[int] = []
    notices = cancel.Notices()
    monkeypatch.setattr(cancel, "Notices", lambda: notices)

    def command() -> int:
        signal.raise_signal(signal.SIGINT)
        _until(lambda: cancel.acted() == 1)
        assert stream.entered.wait(WAIT_S)  # the notice writer is inside its write
        body_done.set()
        return oc.EXIT_FAILED

    def poll_hook() -> None:
        if body_done.is_set():
            polls_after_end.append(1)
            if len(polls_after_end) == 3:  # the supervisor kept polling: it has not accepted the completion
                stream.release.set()

    monkeypatch.setattr(sys, "stderr", stream)
    monkeypatch.setattr(main_mod, "_poll_hook", poll_hook)
    try:
        code = main_mod._supervise(command, hard=False)
        released_by_supervisor_polls = stream.release.is_set()
    finally:
        stream.release.set()
    assert code == oc.EXIT_FAILED
    # 1a799d8 returned after a timed wait with the writer still in `write`
    assert released_by_supervisor_polls
    assert any("interrupt received" in text for text in stream.written)
    assert main_mod.pending_notices() is None
    assert notices.settled


def test_r6_2_a_forced_in_process_return_keeps_the_blocked_writer_under_a_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = HeldStream()
    release_body = threading.Event()

    def command() -> int:
        for n in (1, 2):
            signal.raise_signal(signal.SIGINT)
            _until(partial(_acted, n))
        signal.raise_signal(signal.SIGINT)
        assert release_body.wait(WAIT_S)
        return oc.EXIT_FAILED

    monkeypatch.setattr(sys, "stderr", stream)
    try:
        code = main_mod._supervise(command, hard=False)
        assert code == main_mod.EXIT_FORCED
        record = main_mod.pending_notices()
        # the writer is still in `write`: owned by the record
        assert record is not None and not record.settled
        body = main_mod._pending
        release_body.set()
        assert body is not None and body.ended.wait(WAIT_S)
        # the body ended, the writer has not: a new command is refused for the writer alone
        assert main_mod._supervise(lambda: 0, hard=False) == oc.EXIT_REFUSED
        assert not record.settled
    finally:
        stream.release.set()
        release_body.set()
    assert record.wait(WAIT_S)
    assert any("notice writer" in text for text in stream.written)
    assert main_mod.pending_notices() is None
    assert main_mod._supervise(lambda: 0, hard=False) == oc.EXIT_OK  # settled: the next command runs


# ---- R6-3 -----------------------------------------------------------------------------------------------------------
def test_r6_3_the_external_argv_follows_the_containment(monkeypatch: pytest.MonkeyPatch) -> None:
    argv = [sys.executable, "-c", "pass"]
    for mode in (cancel.NO_HARD_EXIT, cancel.JOB):
        monkeypatch.setattr(cancel, "_containment", mode)
        assert cancel.external_argv(argv) == argv
    monkeypatch.setattr(cancel, "_containment", cancel.PDEATHSIG)
    guarded = cancel.external_argv(argv)
    assert guarded[:4] == [sys.executable, "-I", "-S", "-c"] and guarded[5] == str(os.getpid())
    assert guarded[6:] == argv  # the same executable and arguments, behind the guard
    with pytest.raises(FileNotFoundError):
        cancel.external_argv(["no-such-executable-of-this-test"])
    monkeypatch.setattr(cancel, "_containment", "injected: no containment")
    with pytest.raises(cancel.Uncontained, match="injected: no containment"):
        cancel.external_argv(argv)


UNCONTAINED_ENTRY = """
import subprocess, sys
from curation import cancel
from curation.gpu_pass import devices
import curation.cli
main_mod = sys.modules["curation.cli.main"]
started = []
real_popen = subprocess.Popen
class Recording(real_popen):
    def __init__(self, *args, **kwargs):
        started.append(args[0])
        super().__init__(*args, **kwargs)
def command(mode, args, runners):  # below real command setup, one production probe launch
    cancel.bind_teardown(5.0)
    try:
        devices._run([sys.executable, "-c", "import time; time.sleep(120)"], 5.0)
    except cancel.Uncontained as exc:
        print(f"REFUSED {exc}")
    print(f"STARTED {len(started)}")
    return 0
cancel._install_containment = lambda: ("injected for the test", "")
devices.subprocess.Popen = Recording
main_mod._run = command
sys.argv = ["curate", "score", "--project-root", ".", "--profile", "fixture.yaml", "--run-id", "guard"]
main_mod.entry()
"""


def test_r6_3_without_containment_the_hard_entry_refuses_an_external_launch_before_a_child_exists(
    tmp_path: Path,
) -> None:
    env = dict(os.environ, PYTHONPATH=str(SRC), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run(  # noqa: S603 - this interpreter, a fixed script
        [sys.executable, "-B", "-X", "faulthandler", "-c", UNCONTAINED_ENTRY],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=WAIT_S,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "warning: child containment is not active: injected for the test" in done.stderr
    assert "REFUSED" in done.stdout and "injected for the test" in done.stdout
    assert "STARTED 0" in done.stdout  # no process was created: nothing can outlive a forced exit


GUARDED_PARENT = """
import os, subprocess, sys
from curation import cancel
assert cancel.contain_children() == ""
child = subprocess.Popen(cancel.external_argv([sys.executable, "-c", "import time; time.sleep(120)"]))
print(child.pid, flush=True)
sys.stdin.readline()  # the test saw the PID: now the hard exit, with the child never adopted
os._exit(1)
"""


def _gone(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text(encoding="ascii").rsplit(")", 1)[1].split()[0]
    except OSError:
        return True
    return state == "Z"  # a zombie has exited; its reaper is not this test


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the parent death signal is Linux only")
def test_r6_3_on_linux_an_unadopted_external_child_ends_with_the_hard_exit(tmp_path: Path) -> None:
    env = dict(os.environ, PYTHONPATH=str(SRC), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    parent = subprocess.Popen(  # noqa: S603 - this interpreter, a fixed script
        [sys.executable, "-B", "-X", "faulthandler", "-c", GUARDED_PARENT],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env=env,
        cwd=tmp_path,
    )
    try:
        assert parent.stdout is not None and parent.stdin is not None
        pid = int(parent.stdout.readline())
        assert not _gone(pid)
        parent.stdin.write("\n")
        parent.stdin.flush()
        assert parent.wait(WAIT_S) == 1
        _until(lambda: _gone(pid))
    finally:
        parent.kill()
        parent.wait(WAIT_S)


# ---- R6-6, R6-8 -----------------------------------------------------------------------------------------------------
def _wrapped(terminal: BaseException) -> OSError:
    try:
        try:
            raise terminal
        except BaseException as exc:
            raise OSError("an ordinary close failure") from exc
    except OSError as wrapper:
        return wrapper


@pytest.mark.parametrize("case", ["direct", "hidden"])
def test_r6_6_the_timings_close_never_replaces_the_first_terminal(
    case: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    summary: BaseException = RuntimeError("summary")
    close: BaseException = _wrapped(KeyboardInterrupt("in the close"))
    if case == "direct":
        summary, close = KeyboardInterrupt("in the summary"), SystemExit(7)
    closed: list[str] = []

    def summarize(store: Any, run_id: str, schedule: Any) -> Any:
        raise summary

    def close_store(run_id: str) -> None:
        closed.append(run_id)
        raise close

    store = SimpleNamespace(close=close_store)  # TEST DOUBLE of the storage
    monkeypatch.setattr(main_mod, "load_profile", lambda *args, **kwargs: object())
    monkeypatch.setattr("curation.storage.StorageSettings.from_config", staticmethod(lambda config: object()))
    monkeypatch.setattr("curation.storage.Storage.open", staticmethod(lambda settings, root, run_id: store))
    monkeypatch.setattr("curation.timing.summarize", summarize)
    # the schedule of the report is read from the profile (T-030 Part 3); the profile is a double here
    monkeypatch.setattr(main_mod, "_schedule", lambda store, config: object())
    args = argparse.Namespace(project_root=tmp_path, profile=tmp_path / "profile.yaml", run_id="r1")
    with pytest.raises(KeyboardInterrupt) as raised:
        main_mod._timings(args)
    assert closed == ["r1"]
    notes = " ".join(getattr(raised.value, "__notes__", ()))
    if case == "direct":
        assert raised.value is summary and "the storage close failed: SystemExit: 7" in notes
    else:  # the interrupt the ordinary close failure hid outranks the ordinary summary failure
        assert str(raised.value) == "in the close"
        assert "RuntimeError: summary" in notes and "an ordinary close failure" in notes


def test_first_terminal_keeps_the_oldest_genuine_terminal_and_every_other_error_as_a_note() -> None:
    primary, later = RuntimeError("primary"), OSError("later")
    assert teardown.first_terminal(primary, later, what="cleanup failed") is primary
    assert primary.__notes__ == ["cleanup failed: OSError: later"]
    stop, real = cancel.Cancelled("a cooperative stop"), SystemExit(7)
    assert teardown.first_terminal(stop, real) is real  # a real terminal outranks the vehicle of a stop
    assert teardown.first_terminal(SystemExit(1), KeyboardInterrupt()).code == 1  # type: ignore[attr-defined]
    outer = KeyboardInterrupt("in flight before the operation")
    try:
        try:
            raise outer
        except KeyboardInterrupt:
            raise ValueError("the operation's own error") from None
    except ValueError as own:
        assert own.__context__ is outer
        assert teardown.first_terminal(own, outer=outer) is own  # never mistaken for the operation's


def test_r6_8_the_vram_reason_is_compared_with_the_visible_headline() -> None:
    reason = "the VRAM return was not verified: probe failed"
    report = type("Report", (), {"vram_error": reason})()  # TEST DOUBLE of a pass report
    exc = KeyboardInterrupt(reason)  # the hidden text of an interrupt equals the reason
    teardown.attach(exc, report)
    assert oc.interrupted("S2 gpu_pass", exc, "interrupted").lines == (f"error: VRAM check: {reason}",)
    shown = OSError(reason)
    teardown.attach(shown, report)
    assert oc.failed("S2 gpu_pass", shown).lines == ()  # in the visible headline: not repeated
