"""T-REVLINUX (decision 475): a review-run child is listed with the hard supervisor before its identity write, and at the
Linux hard entry it ends with the command, also when the identity write stalls and the command is forced out. The
providers are labelled stub children of the test (`python -c` sleepers that end by themselves within 120 seconds), never
an agent CLI."""

from __future__ import annotations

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
# a hard-entry launcher: containment as `curate` installs it, one review call on a thread, then by mode
# `sweep`: identity write stalls, forced route (close, sweep inside the published cutoff), `os._exit`
# `exit`: identity write stalls, `os._exit` at once (the parent dies; only the parent death signal acts)
# `stop`: a normal stop (the cancel event) and a clean exit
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
    "if mode == 'sweep':\n"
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
    launcher = subprocess.Popen(
        [sys.executable, "-X", "faulthandler", "-c", LAUNCHER, str(tmp_path), mode, str(CUTOFF_S), STUB],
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
@pytest.mark.parametrize("mode", ["sweep", "exit"])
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
        if mode == "sweep":  # the forced sweep ends the whole group, the descendant included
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

    def started(pid: int, created: float | None) -> None:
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
