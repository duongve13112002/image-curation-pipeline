"""T-030 Part 1 extra round 2: cooperative cancellation of `curate` (docs/execution.md, "Ctrl-C").

Every press is a real, handled SIGINT (`signal.raise_signal`), acknowledged through the recorder before the test
goes on; ordering is by events and predicate polls, never by a sleep. The stage functions are labelled doubles; the
hard-entry tests run the real `curation.cli.entry` in a child process (tests/cli/cli_forced_child.py)."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cli_forced_child as child
import pytest

import curation
from cli_doubles import Calls, make_runners
from cli_helpers import write_child
from curation import cancel, exit_record, teardown
from curation.cli import main, pending
from curation.cli import outcome as oc
from curation.profile import load_profile
from curation.storage import Storage, StorageSettings, shard_id_for

main_mod: Any = sys.modules["curation.cli.main"]
SRC = str(Path(curation.__file__).resolve().parents[1])
HERE = Path(__file__).resolve().parent


def argv(root: Path, profile: Path) -> list[str]:
    return ["score", "--profile", str(profile), "--project-root", str(root), "--run-id", "r1"]


def until(done: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + 60
    while not done():
        assert time.monotonic() < deadline, f"not seen within 60 s: {what}"
        threading.Event().wait(0.01)


def press(count: int) -> None:
    """One handled delivery, acknowledged: the recorder counted it and the supervisor acted on it."""
    signal.raise_signal(signal.SIGINT)
    until(lambda: cancel.presses() >= count and cancel.acted() >= count, f"press {count} acted on")


# ---- the recorder ----------------------------------------------------------------------------------------------------
def test_the_recorder_replaces_a_callers_handler_only_for_the_command_and_puts_it_back() -> None:
    seen: list[int] = []

    def custom(signum: int, frame: Any) -> None:
        seen.append(signum)

    before = signal.signal(signal.SIGINT, custom)
    try:
        with cancel.scope():
            assert signal.getsignal(signal.SIGINT) is cancel._record
            signal.raise_signal(signal.SIGINT)
            until(lambda: cancel.presses() == 1, "the recorder counted the delivery")
            # recorded only: nothing raised, the caller's handler not run
            assert seen == [] and cancel.requested()
            with pytest.raises(cancel.Cancelled, match="S2 gpu_pass: stopped at a safe point"):
                teardown.safe_point("S2 gpu_pass")
        assert signal.getsignal(signal.SIGINT) is custom and not cancel.active()
        teardown.safe_point("S2 gpu_pass")  # outside a command: a safe point never raises
    finally:
        signal.signal(signal.SIGINT, before)


# ---- one or two presses ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("presses", [1, 2])
def test_a_cooperative_stop_ends_the_stage_at_its_safe_point_and_the_store_is_closed_once_after_it(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, presses: int
) -> None:
    profile = write_child(root, {"runtime.parallel_stages": True})
    calls = Calls()
    plain = make_runners(calls)
    order: list[str] = []
    real_close = Storage.close

    def close(self: Storage, run_id: str | None = None) -> None:
        order.append("close")
        real_close(self, run_id)

    monkeypatch.setattr(Storage, "close", close)

    def concepts(*a: Any, **k: Any) -> Any:
        for count in range(1, presses + 1):
            press(count)
        try:
            teardown.safe_point("S3 concepts")
        finally:
            order.append("stage ended")
        return plain.concepts(*a, **k)

    before = signal.getsignal(signal.SIGINT)
    assert main(argv(root, profile), runners=make_runners(calls, concepts=concepts)) == oc.EXIT_FAILED
    captured = capsys.readouterr()
    assert "S3 concepts: failed: interrupted: KeyboardInterrupt" in captured.out, captured.out
    assert "S5 flags: skipped: interrupted" in captured.out and "flags" not in calls.names()
    assert "interrupt received; the running stages stop at their next safe point" in captured.err
    assert ("second interrupt; still running:" in captured.err) is (presses == 2)
    assert "forced exit" not in captured.err
    assert order == ["stage ended", "close"]  # one close, after the stage body ended
    assert signal.getsignal(signal.SIGINT) is before and pending() is None and not cancel.active()
    # nothing of the command is left once `score` returned: no command, stage, notice, pool or sampler thread
    owned = ("curate-", "decode-", "gpu-util-sampler", "concepts-parent")
    until(lambda: not [t.name for t in threading.enumerate() if t.name.startswith(owned)], "threads gone")


# ---- J1: one recorded state --------------------------------------------------------------------------------------------
def test_j1_a_press_recorded_while_the_supervisor_is_held_counts_at_the_result_cutoff(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = write_child(root, {})
    calls = Calls()
    plain = make_runners(calls)
    hold, holding = threading.Event(), threading.Event()
    acted_at_cut: list[int] = []

    def poll_hook() -> None:
        # the supervisor, held between two polls until the command body has taken its result cutoff
        if hold.is_set() and not acted_at_cut:
            holding.set()
            until(lambda: cancel.cut() is not None, "the body's cutoff")
            acted_at_cut.append(cancel.acted())

    monkeypatch.setattr(main_mod, "_poll_hook", poll_hook)

    def flags(*a: Any, **k: Any) -> Any:  # S5: the last step of `score`, so no wave gap reads the press
        hold.set()
        until(holding.is_set, "the supervisor is held")
        signal.raise_signal(signal.SIGINT)
        until(lambda: cancel.presses() == 1, "the recorder counted the delivery")
        return plain.flags(*a, **k)

    assert main(argv(root, profile), runners=make_runners(calls, flags=flags)) == oc.EXIT_FAILED
    out = capsys.readouterr().out
    assert acted_at_cut == [0]  # the supervisor had not seen the press: the body read the recorder itself
    assert "S5 flags: done" in out and "exit 3" in out and "exit 0" not in out
    assert "run: failed: interrupted: Ctrl-C received before the run finished" in out


# ---- three presses, in process -----------------------------------------------------------------------------------------
def test_three_presses_in_process_return_1_and_the_body_closes_the_store_after_its_stage_ended(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = write_child(root, {"runtime.parallel_stages": True})
    calls = Calls()
    plain = make_runners(calls)
    release = threading.Event()
    closed: list[str | None] = []
    real_close = Storage.close

    def close(self: Storage, run_id: str | None = None) -> None:
        closed.append(run_id)
        real_close(self, run_id)

    monkeypatch.setattr(Storage, "close", close)

    def concepts(*a: Any, **k: Any) -> Any:
        press(1)
        press(2)
        signal.raise_signal(signal.SIGINT)
        assert release.wait(60)
        return plain.concepts(*a, **k)

    before = signal.getsignal(signal.SIGINT)
    try:
        code = main(argv(root, profile), runners=make_runners(calls, concepts=concepts))
        err = capsys.readouterr().err
        # never a success, and never a hard exit of the caller's process
        assert code == main_mod.EXIT_FORCED == 1
        assert "second interrupt; still running:" in err and "step not ended: S3 concepts" in err
        assert "third interrupt: forced exit, teardown not completed" in err and "storage not closed" in err
        body = pending()
        # the store is open under the stage that still runs
        assert body is not None and not body.ended.is_set() and closed == []
        assert signal.getsignal(signal.SIGINT) is before  # the caller's handler is back on the return
        again = main(argv(root, profile), runners=make_runners(Calls()))
        refusal_writer = main_mod.pending_notices()
        assert refusal_writer is None or refusal_writer.wait(5)
        assert again == oc.EXIT_REFUSED and "still cleaning up" in capsys.readouterr().err  # one at a time
    finally:
        release.set()
    until(body.ended.is_set, "the command body ended")
    assert closed == ["r1"] and pending() is None  # closed once, by its owner, after the stage body ended


# ---- J2: the child registry --------------------------------------------------------------------------------------------
def test_j2_the_forced_sweep_reaches_a_registered_sibling_while_another_start_is_held() -> None:
    late: subprocess.Popen[bytes] | None = None
    with cancel.scope():
        with cancel.children.starting("worker", "sibling") as slot:
            sibling = child.sleeper()
            slot.adopt(sibling)
        try:
            with pytest.raises(cancel.Cancelled, match="forced exit closed child admission"):
                with cancel.children.starting("worker", "held") as held:  # a start that has not returned
                    assert f"running: worker sibling pid {sibling.pid}" in cancel.outstanding()
                    cancel.children.close()
                    lines = cancel.children.sweep(time.monotonic() + 5.0)  # test-only sweep bound
                    # the registry lock is not held across the start: the sibling was reached, killed and confirmed
                    confirmed = [ln for ln in lines if "killed and confirmed" in ln]
                    assert len(confirmed) == 1 and f"pid {sibling.pid}" in confirmed[0], lines
                    assert any("worker held" in ln and "in flight" in ln for ln in lines), lines
                    assert sibling.poll() is not None
                    with pytest.raises(cancel.Cancelled):  # no start is admitted after the close
                        with cancel.children.starting("worker", "refused"):
                            pass
                    late = child.sleeper()
                    held.adopt(late)  # the start returns after the close: its starter ends its own child
            assert late is not None and held.record is not None
            assert held.record.pid == late.pid and held.record.issued is not None
            assert held.record.observed.wait(30) and held.record.exit_code() == late.wait(30)
        finally:
            for proc in (sibling, late):
                if proc is not None and proc.poll() is None:
                    proc.kill()
                    proc.wait(30)


# ---- the hard entry (a real child process) ---------------------------------------------------------------------------------
def _forced(case: str, root: Path, profile: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([SRC, str(HERE)]), PYTHONNOUSERSITE="1")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    script = str(HERE / "cli_forced_child.py")
    return subprocess.run(
        [sys.executable, "-X", "faulthandler", script, case, str(root), str(profile)],
        capture_output=True,
        text=True,
        timeout=240,
        env=env,
        check=False,
    )


def _check_forced(done: subprocess.CompletedProcess[str]) -> None:
    # the promised exit code, never a success
    assert done.returncode == 1, (done.returncode, done.stdout, done.stderr)
    assert "Traceback" not in done.stderr and "KeyboardInterrupt" not in done.stderr, done.stderr
    assert "third interrupt: forced exit, teardown not completed" in done.stderr, done.stderr
    assert "exit 0" not in done.stdout
    # J1: a fourth delivery at the final boundary met the recorder, still installed through `os._exit`; R7-1: the
    # forced route sealed the count at 3, so that delivery is evidence after the seal, never a fourth press
    assert "LATE handler=_record presses=3 late=1" in done.stdout, done.stdout


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            read = bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code)))
            return read and code.value == 259  # STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


@pytest.mark.skipif(sys.platform != "win32", reason="hard-exit containment is a Job Object: Windows only")
def test_j2_a_hard_exit_leaves_neither_the_sibling_nor_the_child_of_a_held_start(root: Path) -> None:
    done = _forced("held", root, write_child(root, {"runtime.parallel_stages": True}))
    pids = {ln.split()[1]: int(ln.split()[2]) for ln in done.stdout.splitlines() if ln.startswith("PID ")}
    try:
        _check_forced(done)
        assert set(pids) == {"sibling", "held"}
        assert f"killed and confirmed: worker sibling pid {pids['sibling']}" in done.stderr, done.stderr
        assert "worker held" in done.stderr  # the start in flight is named, not hidden
        until(lambda: not any(_alive(pid) for pid in pids.values()), f"both children gone: {pids}")
    finally:
        for pid in pids.values():
            if _alive(pid):
                os.kill(pid, signal.SIGTERM)  # by recorded PID only


@pytest.mark.parametrize(("index", "status"), enumerate((0, 0, 7, 0, 1, 1, 1, 1)))
def test_received_exit_status_at_the_hard_entry(root: Path, index: int, status: int) -> None:
    done = _forced(f"status-{index}", root, write_child(root, {}))
    assert done.returncode == status, (done.stdout, done.stderr)
    assert "foreign payload formatting" not in done.stderr
    diagnostic = "fixture exit diagnostic" if index == 6 else "non-integer SystemExit payload"
    assert done.stderr.splitlines().count(diagnostic) == int(index >= 5)
    (header,) = (root / ".tmp" / "teardown" / "r1").glob("*/command.bin")
    assert exit_record.HEADER.unpack(header.read_bytes())[:5] == (1, 0, 1, 1, status)


def test_the_third_press_forces_the_exit_inside_a_long_gpu_settle_window(root: Path) -> None:
    # T-GPUSTART test 6b (decision 470): the GPU worker exit key (30 s here) never delays the forced exit, which
    # stays at the first stop + `runtime.teardown_timeout_s` (2 s)
    began = time.monotonic()
    done = _forced("gpu-settle", root, write_child(root, {"runtime.teardown_timeout_s": 2}))
    took = time.monotonic() - began
    _check_forced(done)
    window = float(next(ln.split()[-1] for ln in done.stdout.splitlines() if ln.startswith("SETTLE WINDOW")))
    assert window > 25 and "SETTLE ENDED" not in done.stdout, done.stdout
    assert took < window, (took, window)


def test_hard_exit_seals_external_evidence_while_stderr_is_held(root: Path) -> None:
    done = _forced("held-stderr", root, write_child(root, {"runtime.teardown_timeout_s": 2}))
    assert done.returncode == 1 and "STDERR BLOCKED" in done.stdout, (done.stdout, done.stderr)
    assert "LATE handler=_record presses=3 late=1" in done.stdout
    (header,) = (root / ".tmp" / "teardown" / "r1").glob("*/command.bin")
    sealed, forced, ended, delivered, status, deadline, observed, writer_id = exit_record.HEADER.unpack(
        header.read_bytes()
    )
    assert writer_id != 0
    assert (sealed, forced, ended, delivered, status) == (1, 1, 0, 0, 1)
    assert 0 < deadline <= observed
    rows = [path.read_bytes() for path in header.parent.glob("start-*.bin")]
    (row,) = [r for r in rows if json.loads(r[exit_record.START.size :])["label"] == "unpublished"]
    marker, owner, pid, _, phase, issued, entered, returned, failed, confirmed = (
        exit_record.START.unpack_from(row)
    )
    assert owner and (marker, pid, phase, issued, entered, returned, failed, confirmed) == (
        1,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
    )


@pytest.mark.parametrize("case", ["before", "after"])
def test_a_forced_exit_before_or_after_the_state_is_published_leaves_a_resumable_store(
    root: Path, case: str
) -> None:
    profile = write_child(root, {"runtime.parallel_stages": True})
    _check_forced(_forced(case, root, profile))
    config = load_profile(profile, project_root=root)
    store = Storage.open(StorageSettings.from_config(config), root, "resume")
    try:
        shard = shard_id_for(child.STAGE, "all")
        verdict = store.resume_check(child.STAGE, shard, child.STAGE_HASH, child.DIGEST)
        # R-031: the state key is published last. Before it, the attempt is invisible; after it, the shard is kept
        assert verdict.done is (case == "after")
        if not verdict.done:
            with store.shard_writer(child.STAGE, shard, child.STAGE_HASH, child.DIGEST) as writer:
                writer.write_bytes(child.FILE, child.DATA)
            verdict = store.resume_check(child.STAGE, shard, child.STAGE_HASH, child.DIGEST)
        assert verdict.done and verdict.state is not None
        key = next(f.key for f in verdict.state.files if f.key.rpartition("/")[2] == child.FILE)
        assert store.read_listed(verdict.state, key) == child.DATA  # the same bytes either way
    finally:
        store.close("resume")


# ---- terminal results and report lines -------------------------------------------------------------------------------------
def test_h4_the_oldest_terminal_exception_is_found_on_both_chains_and_never_through_the_outer_one() -> None:
    stop = KeyboardInterrupt("stop")
    try:
        try:
            try:
                raise stop
            except KeyboardInterrupt as first:
                raise ValueError("cleanup") from first
        except ValueError:
            raise OSError("later")  # noqa: B904 - the implicit context chain is the point
    except OSError as exc:
        hidden = exc
    assert teardown.terminal_in(hidden) is stop  # through `__context__`, then `__cause__`
    # an exception the caller was already handling is not this code's: the walk never goes through it
    assert teardown.terminal_in(hidden, outer=stop) is None and teardown.terminal_in(ValueError("x")) is None
    with pytest.raises(KeyboardInterrupt) as info:
        teardown.raise_hidden(hidden)
    assert info.value is stop


def test_a_real_terminal_result_outranks_the_cooperative_marker_and_an_ordinary_error() -> None:
    marker, real, plain = cancel.Cancelled("S3: stopped"), SystemExit(7), ValueError("x")
    assert teardown.Teardown(marker, []).resolve([plain, real]) is real
    assert teardown.Teardown(plain, []).resolve([marker]) is marker
    assert teardown.Teardown(None, []).resolve([plain]) is plain
    assert teardown.Teardown(None, []).resolve() is None


def test_g5_an_unverified_vram_return_always_has_a_line() -> None:
    report = type("Report", (), {"vram_error": "the VRAM return was not verified: probe failed"})()
    exc = KeyboardInterrupt()
    teardown.attach(exc, report)
    lines = oc.interrupted("S2 gpu_pass", exc, "interrupted").lines
    assert lines == ("error: VRAM check: the VRAM return was not verified: probe failed",)
    shown = OSError("the VRAM return was not verified: probe failed")
    teardown.attach(shown, report)
    assert oc.failed("S2 gpu_pass", shown).lines == ()  # already in the visible headline: not repeated
