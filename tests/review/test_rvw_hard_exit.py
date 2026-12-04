"""T-REVLINUX (decision 475): a review-run child is listed with the hard supervisor before its identity write, and at the
Linux hard entry it ends with the command, also when the identity write stalls and the command is forced out. The
providers are labelled stub children of the test (`python -c` sleepers that end by themselves within 120 seconds), never
an agent CLI."""

from __future__ import annotations

import _thread
import contextlib
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

import curation.review.process as process
from curation import cancel
from curation.review.process import CANCELLED, EXIT, kill_tree, own_start, process_start, run_child

WINDOWS = sys.platform == "win32"
LINUX = sys.platform.startswith("linux")
CUTOFF_S = 2.0  # test-only: the command clock the launcher publishes (`forced_deadline` = now + this)
SLACK_S = 5.0  # test-only: platform slack for process exit and procfs visibility on a loaded CI runner
# labelled stub provider: starts a descendant sleeper, writes its PID to argv[1], then sleeps (ends by itself)
STUB = (
    "import pathlib, subprocess, sys, time\n"
    "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], stdin=subprocess.DEVNULL,\n"
    "                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
    "pathlib.Path(sys.argv[1]).write_text(str(p.pid))\n"
    "time.sleep(120)\n"
)
# labelled stub provider whose root exits at once and leaves its descendant sleeper in the group (F2 of review 2)
STUB_EARLY = STUB.rpartition("time.sleep(120)\n")[0]
# a hard-entry launcher: containment as `curate` installs it, one review call on a thread, then by mode
# `sweep`: identity write stalls, forced route (close, sweep inside the published cutoff), `os._exit`
# `exit`: identity write stalls, `os._exit` at once (the parent dies; only the parent death signal acts)
# `stop`: a normal stop (the cancel event) and a clean exit
# `early`: as `sweep`, after the root has exited (unreaped) while its descendant still runs
LAUNCHER = (
    "import os, sys, threading, time\n"
    "from pathlib import Path\n"
    "from curation import cancel\n"
    "from curation.review.process import run_child\n"
    "root, mode, cutoff, stub = Path(sys.argv[1]), sys.argv[2], float(sys.argv[3]), sys.argv[4]\n"
    "note = cancel.contain_children()\n"
    "if note:\n    (root / 'refused').write_text(note); os._exit(4)\n"
    "cancel.install()\n"
    "cancel.children.admit_validated(cutoff)\n"
    "stall, stop, out = threading.Event(), threading.Event(), {}\n"
    "def started(pid, created):\n"
    "    out['listed'] = [c.pid for c in cancel.children.snapshot()]\n"
    "    (root / 'root').write_text(str(pid))\n"
    "    if mode != 'stop':\n        stall.wait(120)\n"
    "def call():\n"
    "    out['r'] = run_child([sys.executable, '-c', stub, str(root / 'grand')], cwd=root, env=None, stdin_file=None,\n"
    "        stdout_file=root / 'o', stderr_file=root / 'e', timeout_s=120, kill_wait_s=10, max_capture_bytes=10,\n"
    "        on_start=started, cancel=stop)\n"
    "t = threading.Thread(target=call, daemon=True)\n"
    "t.start()\n"
    "end = time.monotonic() + 60\n"
    "while not (root / 'grand').exists() or not (root / 'root').exists():\n"
    "    if time.monotonic() > end: os._exit(5)\n"
    "    time.sleep(0.05)\n"
    "(root / 'listed').write_text(' '.join(map(str, out['listed'])))\n"
    "if mode == 'stop':\n"
    "    stop.set(); t.join(60); r = out.get('r')\n"
    "    (root / 'result').write_text('none' if r is None else f'{r.outcome} {r.gone}'); os._exit(0)\n"
    "if mode == 'early':\n"
    "    pid, end = int((root / 'root').read_text()), time.monotonic() + 30\n"
    "    while os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is None and time.monotonic() < end:\n"
    "        time.sleep(0.05)\n"
    "    time.sleep(0.5)\n"  # the supervisor's exit observer has seen the root's exit
    "if mode in ('sweep', 'early'):\n"
    "    deadline = cancel.forced_deadline(); cancel.children.close()\n"
    "    (root / 'sweep').write_text('\\n'.join(cancel.children.sweep(deadline)))\n"
    "os._exit(3)\n"
)


def _pids(root: Path, name: str) -> int:
    path = root / name
    return int(path.read_text(encoding="utf-8")) if path.exists() else 0


def _gone_within(pid: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process_start(pid) is None:
            return True
        time.sleep(0.05)
    return process_start(pid) is None


def _end(pid: int) -> None:
    """Cleanup of a stub the test knows by PID (identity-checked): that process, or its group on POSIX."""
    created = own_start(pid) if pid else None
    if created is None:
        return
    if WINDOWS:
        with contextlib.suppress(OSError):
            os.kill(pid, 15)  # `TerminateProcess` of exactly that PID
    else:
        kill_tree(pid, created, 10)


def _launch(tmp_path: Path, mode: str) -> tuple[subprocess.Popen[bytes], float]:
    stub = STUB_EARLY if mode == "early" else STUB
    launcher = subprocess.Popen(
        [sys.executable, "-X", "faulthandler", "-c", LAUNCHER, str(tmp_path), mode, str(CUTOFF_S), stub],
        env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)},
    )
    return launcher, time.monotonic()


def _settle(launcher: subprocess.Popen[bytes], tmp_path: Path) -> int:
    try:
        code = launcher.wait(timeout=60)
    except subprocess.TimeoutExpired:
        launcher.kill()
        launcher.wait(timeout=30)
        raise
    assert not (tmp_path / "refused").exists(), (tmp_path / "refused").read_text(encoding="utf-8")
    return code


@pytest.mark.skipif(
    not LINUX, reason="Linux parent-death containment (PR_SET_PDEATHSIG); win32 uses the Job Object"
)
@pytest.mark.parametrize("mode", ["sweep", "exit", "early"])
def test_a_forced_exit_during_a_stalled_identity_write_leaves_no_review_child(
    tmp_path: Path, mode: str
) -> None:
    launcher, _ = _launch(tmp_path, mode)
    root = grand = 0
    try:
        code = _settle(launcher, tmp_path)
        root, grand = _pids(tmp_path, "root"), _pids(tmp_path, "grand")
        assert code == 3 and root and grand
        # listed before the identity write
        assert str(root) in (tmp_path / "listed").read_text(encoding="utf-8").split()
        assert _gone_within(root, CUTOFF_S + SLACK_S)
        # the forced sweep ends the whole group, the descendant included, also after the root's own exit (`early`)
        if mode in ("sweep", "early"):
            assert "killed and confirmed" in (tmp_path / "sweep").read_text(encoding="utf-8")
            assert _gone_within(grand, CUTOFF_S + SLACK_S)
    finally:
        if launcher.poll() is None:
            launcher.kill()
            launcher.wait(timeout=30)
        _end(root)
        # `exit` mode: a descendant of a root killed by the parent death signal is the stated residual
        _end(grand)


def test_a_normal_stop_at_the_hard_entry_still_ends_the_review_child(tmp_path: Path) -> None:
    launcher, _ = _launch(tmp_path, "stop")
    root = grand = 0
    try:
        code = _settle(launcher, tmp_path)
        root, grand = _pids(tmp_path, "root"), _pids(tmp_path, "grand")
        assert code == 0 and root and grand
        assert (tmp_path / "result").read_text(encoding="utf-8") == f"{CANCELLED} True"
        assert _gone_within(root, SLACK_S) and _gone_within(grand, SLACK_S)
    finally:
        if launcher.poll() is None:
            launcher.kill()
            launcher.wait(timeout=30)
        _end(root)
        _end(grand)


def test_the_posix_scope_lists_the_child_with_the_supervisor_before_the_identity_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the POSIX scope on every platform (on win32 `start_new_session` is ignored), inside a command (`cancel.scope`)
    monkeypatch.setattr(process, "open_container", process._Group)
    seen: dict[str, Any] = {}

    def started(pid: int, created: process.Identity | None) -> None:
        seen["pid"] = pid
        seen["listed"] = {c.pid: c.handle for c in cancel.children.snapshot()}

    with cancel.scope():
        result = run_child(
            [sys.executable, "-c", "pass"],
            cwd=tmp_path,
            env=None,
            stdin_file=None,
            stdout_file=tmp_path / "out",
            stderr_file=tmp_path / "err",
            timeout_s=60,
            kill_wait_s=10,
            max_capture_bytes=100,
            on_start=started,
        )
    assert result.outcome == EXIT and result.gone
    assert isinstance(seen["listed"].get(seen["pid"]), process._Custody)


def test_outside_a_command_nothing_is_listed_and_the_argv_is_as_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(process, "open_container", process._Group)
    argv: list[list[str]] = []
    real = subprocess.Popen

    def recording(args: list[str], **kw: Any) -> subprocess.Popen[bytes]:
        argv.append(list(args))
        return real(args, **kw)

    monkeypatch.setattr(subprocess, "Popen", recording)
    seen: list[int] = []
    exe = Path(sys.executable)
    result = run_child(
        [exe.name, "-c", "pass"],  # a bare name: the guard form would carry the resolved path
        cwd=tmp_path,
        env={**os.environ, "PATH": str(exe.parent)},
        stdin_file=None,
        stdout_file=tmp_path / "out",
        stderr_file=tmp_path / "err",
        timeout_s=60,
        kill_wait_s=10,
        max_capture_bytes=100,
        on_start=lambda pid, created: seen.append(len(cancel.children.snapshot())),
    )
    assert result.outcome == EXIT and seen == [0]
    assert argv == [[exe.name, "-c", "pass"]]


def test_the_executable_is_resolved_as_popen_would_resolve_it(tmp_path: Path) -> None:
    exe = Path(sys.executable)
    env = {**os.environ, "PATH": str(exe.parent)}
    assert process._resolve([exe.name, "a"], tmp_path, env) == [str(exe), "a"]
    assert process._resolve(["sub/tool", "a"], tmp_path, env) == [str(tmp_path / "sub/tool"), "a"]
    assert process._resolve([str(exe), "a"], tmp_path, None) == [str(exe), "a"]
    assert process._resolve(["no-such-tool-revlinux"], tmp_path, env) == ["no-such-tool-revlinux"]
    # the platform's own separator (on win32 `/` is only the alternative one)
    native = f"sub{os.sep}tool"
    assert process._resolve([native], tmp_path, env) == [str(tmp_path / native)]
    # the child's PATH, not this process's: a directory only the child's PATH names
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tool = bin_dir / ("revlinux-tool.exe" if WINDOWS else "revlinux-tool")
    tool.write_bytes(b"")
    tool.chmod(0o755)
    assert process._resolve([tool.name], tmp_path, {"PATH": str(bin_dir)}) == [str(tool)]
    # a relative cwd: the path is absolute (the guard `execv`s it after `Popen` changed into `cwd`)
    assert process._resolve(["sub/tool"], Path("rel"), env) == [os.path.abspath(Path("rel") / "sub/tool")]


def test_an_empty_command_is_a_spawn_failure_in_the_posix_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(process, "open_container", process._Group)
    result = run_child(
        [],
        cwd=tmp_path,
        env=None,
        stdin_file=None,
        stdout_file=tmp_path / "out",
        stderr_file=tmp_path / "err",
        timeout_s=60,
        kill_wait_s=10,
        max_capture_bytes=100,
    )
    assert result.outcome == process.SPAWN_FAILED and result.error and result.error.startswith("ValueError")


def test_under_the_guard_a_name_not_on_the_childs_path_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(process, "open_container", process._Group)
    # labelled double of the hard-entry guard, which would search this process's PATH for an unresolved name
    monkeypatch.setattr(cancel, "external_argv", lambda argv: ["guard", *argv])
    starts: list[Any] = []
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kw: starts.append(args))
    result = run_child(
        ["no-such-tool-revlinux"],
        cwd=tmp_path,
        env={"PATH": str(tmp_path)},
        stdin_file=None,
        stdout_file=tmp_path / "out",
        stderr_file=tmp_path / "err",
        timeout_s=60,
        kill_wait_s=10,
        max_capture_bytes=100,
    )
    assert result.outcome == process.SPAWN_FAILED and starts == []
    assert result.error and result.error.startswith("FileNotFoundError")


FAULTS = ["thread", "closed"]
RAISED: dict[str, type[BaseException]] = {"thread": RuntimeError, "closed": cancel.Cancelled}


def _adoption_fault(
    monkeypatch: pytest.MonkeyPatch, fault: str, ready: Path | None
) -> list[subprocess.Popen[bytes]]:
    """Labelled doubles of the two faults after `Popen` inside the POSIX scope (F1 of review 2): the exit observer's
    thread start fails (`thread`), or the forced exit closes admission while the start is in flight (`closed`).
    `ready`: a file the root writes once its descendant runs, waited for before the fault. Returns the started roots."""
    started: list[subprocess.Popen[bytes]] = []
    real_popen, real_thread = subprocess.Popen, _thread.start_new_thread

    def wait_ready() -> None:
        end = time.monotonic() + 30
        while ready is not None and not ready.exists() and time.monotonic() < end:
            time.sleep(0.05)

    def popen(args: list[str], **kw: Any) -> subprocess.Popen[bytes]:
        proc = real_popen(args, **kw)
        started.append(proc)
        if fault == "closed":
            wait_ready()
            cancel.children.close()
        return proc

    def start_thread(func: Any, args: Any, *rest: Any) -> int:
        if fault == "thread" and getattr(func, "__name__", "") == "_observe":
            wait_ready()
            raise RuntimeError("can't start new thread (test double)")
        return int(real_thread(func, args, *rest))

    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(_thread, "start_new_thread", start_thread)  # `cancel` calls it through the module
    return started


@pytest.mark.parametrize("fault", FAULTS)
def test_a_fault_after_the_start_in_the_posix_scope_reaps_the_child_and_records_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    # the POSIX scope on every platform; a root that ends by itself, since win32 has no group to kill
    monkeypatch.setattr(process, "open_container", process._Group)
    started = _adoption_fault(monkeypatch, fault, None)
    seen: list[int] = []
    with cancel.scope():
        with pytest.raises(RAISED[fault]):
            run_child(
                [sys.executable, "-c", "import time; time.sleep(1)"],
                cwd=tmp_path,
                env=None,
                stdin_file=None,
                stdout_file=tmp_path / "out",
                stderr_file=tmp_path / "err",
                timeout_s=60,
                kill_wait_s=30,
                max_capture_bytes=100,
                on_start=lambda pid, created: seen.append(pid),
            )
        entries = cancel.children.snapshot()
    assert seen == [] and len(started) == 1
    assert started[0].returncode is not None  # reaped before the exception left `run_child`
    # the adoption was taken back: the start is recorded as failed, its kill thread released
    if fault == "thread":
        assert [(c.state, c.handle, c.pid) for c in entries] == [(cancel.START_FAILED, None, None)]
        assert entries[0].ticket.is_set()


@pytest.mark.skipif(
    not LINUX, reason="POSIX process group of a review child; win32 holds the tree in a Job Object"
)
@pytest.mark.parametrize("fault", FAULTS)
def test_a_fault_after_the_start_kills_the_whole_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    monkeypatch.setattr(process, "open_container", process._Group)
    started = _adoption_fault(monkeypatch, fault, tmp_path / "grand")
    grand = 0
    try:
        with cancel.scope(), pytest.raises(RAISED[fault]):
            run_child(
                [sys.executable, "-c", STUB, str(tmp_path / "grand")],
                cwd=tmp_path,
                env=None,
                stdin_file=None,
                stdout_file=tmp_path / "out",
                stderr_file=tmp_path / "err",
                timeout_s=60,
                kill_wait_s=10,
                max_capture_bytes=100,
            )
        grand = _pids(tmp_path, "grand")
        assert grand and len(started) == 1 and started[0].returncode is not None
        assert _gone_within(grand, SLACK_S)
    finally:
        for proc in started:
            _end(proc.pid)
        _end(grand)


def test_the_custody_counts_the_child_as_exited_only_when_its_group_is_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # F2 of review 2: labelled doubles of an exited, unreaped root and of the procfs group listing
    class Root:
        pid: int = 7
        returncode: int | None = None

    answers = [[7], [7], []]
    monkeypatch.setattr(
        process, "_group_members", lambda pgid: answers.pop(0) if len(answers) > 1 else answers[0]
    )
    custody = process._Custody(Root())  # type: ignore[arg-type]
    monkeypatch.setattr(custody, "_root_code", lambda block: 0)
    # the root exited, a member still runs: a forced sweep still kills the group
    assert custody.poll() is None
    assert custody.wait() == 0 and answers == [[]]  # polled until the group is empty
    # reaped by the runner (after its own group kill): the id may name another group, the reaped code is the answer
    answers[:] = [[7]]
    Root.returncode = -9
    monkeypatch.setattr(custody, "_root_code", lambda block: -9)
    assert custody.poll() == -9 and custody.wait() == -9
