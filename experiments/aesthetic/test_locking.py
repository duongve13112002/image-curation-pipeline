"""Run-lock tests: a live owner is never displaced, a killed owner's lock is recovered with a warning.

The kill test starts a real `judge-pilot` process against a labelled loopback double, kills it by recorded
PID while a request is in flight, and resumes with the same command and no manual cleanup.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from experiments.aesthetic.locking import owned_lock
from experiments.aesthetic.test_judge_pilot import _paths, _setup

_ROOT = Path(__file__).resolve().parents[2]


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
        assert child.stdout is not None and child.stdout.readline().strip() == "held"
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
        resumed = subprocess.run(
            command, cwd=_ROOT, env=_child_env(), capture_output=True, text=True, timeout=180, check=False
        )
    finally:
        release.set()
        if first.poll() is None:
            first.kill()
            first.communicate(timeout=60)
        server.shutdown()
        server.server_close()
        thread.join()
    assert resumed.returncode == 0, resumed.stderr[-2000:]
    assert "recovered stale lock" in resumed.stderr
    report = json.loads(resumed.stdout)
    assert report["resumed_units"] == 2 and report["attempts"] == 4
    assert any("recovered stale lock" in warning for warning in report["warnings"])
    assert pq.read_table(table).num_rows == 4 and output.is_file()
    assert lock.read_text(encoding="utf-8") == ""
