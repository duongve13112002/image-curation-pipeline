"""Run-lock tests: a live owner is never displaced, a killed owner's lock is recovered with a warning.

The kill test starts a real `judge-pilot` process against a labelled loopback double, kills it by recorded
PID while a request is in flight, and resumes with the same command and no manual cleanup.
"""

import errno
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import types
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from experiments.aesthetic.bounded import read_line, stop_server
from experiments.aesthetic.locking import StaleLockWarning, _try_lock, owned_lock
from experiments.aesthetic.test_judge_pilot import _paths, _setup

_ROOT = Path(__file__).resolve().parents[2]
# test-only: how often and how long a resume that the OS has not yet released is rerun
_MAX_RERUNS = 10
_RERUN_PAUSE_SECONDS = 1.0


def _child_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        PYTHONPATH=os.pathsep.join([str(_ROOT), str(_ROOT / "src")]),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    return env


def test_live_owner_is_refused_and_clean_exit_leaves_no_stale_record(tmp_path: Path) -> None:
    lock = tmp_path / "run.lock"
    with owned_lock(lock) as info:
        assert info.recovered is None
        with pytest.raises(FileExistsError, match="running process"):
            with owned_lock(lock):
                raise AssertionError("a second owner must never enter")
        assert json.loads(lock.read_text(encoding="utf-8"))["pid"] == os.getpid()
    assert lock.read_text(encoding="utf-8") == ""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with owned_lock(lock) as again:
            assert again.recovered is None


def test_lock_held_by_another_process_is_refused_until_that_process_exits(tmp_path: Path) -> None:
    lock = tmp_path / "run.lock"
    code = (
        "import sys; from experiments.aesthetic.locking import owned_lock\n"
        f"with owned_lock(__import__('pathlib').Path({str(lock)!r})):\n"
        "    print('held', flush=True); sys.stdin.readline()\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-X", "faulthandler", "-B", "-c", code],
        cwd=_ROOT,
        env=_child_env(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None and read_line(child.stdout, 60).strip() == "held"
        with pytest.raises(FileExistsError):
            with owned_lock(lock):
                raise AssertionError("a live owner's lock was taken")
        assert child.stdin is not None
        child.stdin.write("\n")
        child.stdin.flush()
        child.wait(timeout=30)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=30)
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # the child exited cleanly, so there is nothing to recover
        with owned_lock(lock):
            pass


def test_a_killed_pilot_is_resumed_without_manual_lock_removal(tmp_path: Path) -> None:
    profile, data = _setup(tmp_path, items=2, repeats=2, shard_size=1)
    prompts = tmp_path / data["qjudger"]["prompt_data"]
    prompts.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(_ROOT / "experiments" / "aesthetic" / "qjudger_prompts.json", prompts)
    keys = tmp_path / ".secrets"  # owned dummy credential inside the temporary project
    keys.mkdir()
    (keys / "qjudger.key").write_text("dummy-key", encoding="utf-8")
    stalled, release = threading.Event(), threading.Event()
    served: list[int] = []

    class Handler(BaseHTTPRequestHandler):  # labelled loopback double of the judge backend
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            served.append(1)
            if len(served) == 3 and not release.is_set():
                stalled.set()  # the third request (item 1) hangs until the pilot is killed
                release.wait(60)
            text = json.dumps(
                {"choices": [{"message": {"content": json.dumps({"Composition": {"score": 60}})}}]}
            )
            self.send_response(200)
            self.send_header("Content-Length", str(len(text)))
            self.end_headers()
            try:
                self.wfile.write(text.encode())
            except OSError:
                pass

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    data["qjudger"].update(
        endpoint=f"http://127.0.0.1:{server.server_port}/v1", concurrency=1, timeout_seconds=60
    )
    profile.write_text(json.dumps(data), encoding="utf-8")
    command = [
        sys.executable,
        "-X",
        "faulthandler",
        "-B",
        "-m",
        "experiments.aesthetic",
        "--project-root",
        str(tmp_path),
        "--profile",
        str(profile),
        "judge-pilot",
    ]
    table, journal, output = _paths(tmp_path, data)
    lock = journal.with_name(journal.name + ".lock")
    ledger = tmp_path / data["qjudger"]["ledger"]
    first = subprocess.Popen(
        command, cwd=_ROOT, env=_child_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    try:
        assert stalled.wait(120), "the pilot never reached the stalled request"
        first.kill()  # recorded PID, killed while holding the lock with one item journaled
        first.communicate(timeout=60)
        release.set()
        assert lock.read_text(encoding="utf-8").strip(), "the dead owner's record should remain"
        assert sorted(path.name for path in journal.glob("u*.json")) == [
            "u00000000-0000.json",
            "u00000000-0001.json",
        ]
        assert json.loads(ledger.read_text(encoding="utf-8")) == {
            "calls": 3
        }  # the in-flight call was charged
        # Win32 releases a terminated process's locks after an unspecified time (N197), so an immediate resume
        # may be refused with the documented message; the same command is rerun, never the lock deleted.
        for _ in range(_MAX_RERUNS):
            resumed = subprocess.run(
                command, cwd=_ROOT, env=_child_env(), capture_output=True, text=True, timeout=180, check=False
            )
            if "held by a running process" not in resumed.stderr:
                break
            time.sleep(_RERUN_PAUSE_SECONDS)
    finally:
        release.set()
        if first.poll() is None:
            first.kill()
            first.communicate(timeout=60)
        stop_server(server, thread, 30)
    assert resumed.returncode == 0, resumed.stderr[-2000:]
    assert "recovered stale lock" in resumed.stderr
    report = json.loads(resumed.stdout)
    assert report["resumed_units"] == 2 and report["journaled_attempts"] == 4
    # Three calls were charged before the kill (the third never finished); the resume spends two more.
    assert (report["ledger_calls_before"], report["ledger_calls_after"]) == (3, 5)
    assert any("recovered stale lock" in warning for warning in report["warnings"])
    assert pq.read_table(table).num_rows == 4 and output.is_file()
    assert lock.read_text(encoding="utf-8") == ""


def test_a_waiting_owner_gets_the_lock_when_the_holder_releases_and_is_refused_after_the_deadline(
    tmp_path: Path,
) -> None:
    lock = tmp_path / "run.lock"
    held, release = threading.Event(), threading.Event()

    def hold() -> None:
        with owned_lock(lock):
            held.set()
            release.wait(30)

    holder = threading.Thread(target=hold)
    holder.start()
    try:
        assert held.wait(30)
        started = time.monotonic()
        with pytest.raises(FileExistsError, match="never delete the lock file"):
            with owned_lock(lock, wait_seconds=0.3):
                raise AssertionError("the holder is still alive")
        assert time.monotonic() - started >= 0.3  # it waited the whole bound before refusing
        threading.Timer(0.3, release.set).start()
        with owned_lock(lock, wait_seconds=20) as info:  # the holder lets go during the wait
            assert info.recovered is None
    finally:
        release.set()
        holder.join(60)
        assert not holder.is_alive(), "the lock holder thread did not finish"
    with pytest.raises(ValueError, match="negative"):
        with owned_lock(lock, wait_seconds=-1):
            raise AssertionError("a negative wait is refused")


def test_only_a_held_error_means_held_and_any_other_error_is_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(code: int) -> Any:
        def locker(*_args: Any) -> None:
            raise OSError(code, "double")

        return locker

    fake_fcntl = types.SimpleNamespace(LOCK_EX=2, LOCK_NB=4, LOCK_UN=8, flock=fail(errno.EWOULDBLOCK))
    monkeypatch.setitem(sys.modules, "fcntl", fake_fcntl)
    monkeypatch.setattr(sys, "platform", "linux")  # the POSIX branch, driven by a labelled double of `fcntl`
    assert _try_lock(0) is False
    fake_fcntl.flock = fail(errno.EAGAIN)
    assert _try_lock(0) is False
    for code in (errno.EBADF, errno.ENOLCK, errno.EACCES):
        fake_fcntl.flock = fail(code)
        with pytest.raises(OSError) as raised:
            _try_lock(0)
        assert not isinstance(raised.value, FileExistsError) and raised.value.errno == code
    if os.name != "nt":
        return
    monkeypatch.setattr(sys, "platform", "win32")
    import msvcrt

    for code, held in (
        (errno.EACCES, True),
        (errno.EDEADLOCK, True),
        (errno.EBADF, False),
        (errno.EINVAL, False),
    ):
        monkeypatch.setattr(msvcrt, "locking", fail(code))
        fd = os.open(tmp_path / "w.lock", os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0))
        try:
            if held:
                assert _try_lock(fd) is False
            else:
                with pytest.raises(OSError) as raised:
                    _try_lock(fd)
                assert not isinstance(raised.value, FileExistsError) and raised.value.errno == code
        finally:
            os.close(fd)


def test_the_previous_owner_is_read_through_the_held_descriptor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = tmp_path / "run.lock"
    lock.write_text('{"pid": 4242}', encoding="utf-8")  # a dead owner's record

    def no_reopen(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the lock file must not be opened a second time")

    monkeypatch.setattr(Path, "open", no_reopen)
    with pytest.warns(StaleLockWarning, match="4242"):
        with owned_lock(lock) as info:
            assert info.recovered is not None and "4242" in info.recovered


def test_the_lock_file_is_opened_without_following_a_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flag = 0x40000000  # a labelled double of `os.O_NOFOLLOW`, stripped before the real open
    seen: list[int] = []
    real_open = os.open

    def recording_open(path: Any, flags: int, mode: int = 0o777) -> int:
        seen.append(flags)
        return real_open(path, flags & ~flag, mode)

    monkeypatch.setattr(os, "O_NOFOLLOW", flag, raising=False)
    monkeypatch.setattr(os, "open", recording_open)
    with owned_lock(tmp_path / "run.lock"):
        pass
    assert seen and all(flags & flag for flags in seen)
