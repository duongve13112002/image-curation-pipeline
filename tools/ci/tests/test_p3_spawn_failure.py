import signal
import subprocess
from pathlib import Path
from typing import Any

import pytest

import ci_config
import gh_ci


def test_spawn_failure_during_poll_still_restores_private(
    make_env: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # TEST DOUBLES: all visibility and subprocess operations are in memory; no network.
    env = make_env()
    tool = gh_ci.Tool(ci_config.load(env.config, env.root), env.root)
    calls: list[str] = []
    monkeypatch.setattr(tool, "preflight", lambda ref: ("owner/repo", "head", "private"))
    monkeypatch.setattr(tool, "scan_secrets", lambda: None)
    monkeypatch.setattr(tool, "write_state", lambda state: None)
    monkeypatch.setattr(tool, "set_visibility", lambda repo, visibility: calls.append(visibility))

    def read_visibility(repo: str, visibility: str) -> bool:
        calls.append("read-" + visibility)
        return True

    monkeypatch.setattr(tool, "wait_visibility", read_visibility)
    monkeypatch.setattr(tool, "dispatch", lambda *args: 42)
    monkeypatch.setattr(tool, "verify_bound", lambda *args: None)

    def failed_spawn(*args: object, **kwargs: object) -> Any:
        raise OSError("simulated spawn failure")

    def failed_run_view(*args: object, **kwargs: object) -> Any:
        return subprocess.run(["fake-gh"])

    monkeypatch.setattr(subprocess, "run", failed_spawn)
    monkeypatch.setattr(tool, "run_view", failed_run_view)
    monkeypatch.setattr(tool, "clear_state", lambda: None)
    assert tool.run("main") == gh_ci.EXIT_ERROR
    assert calls[-2:] == ["private", "read-private"]


def test_ctrl_c_during_emergency_private_is_ignored(make_env: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    # TEST DOUBLES: visibility is held in memory, with no subprocess or network.
    env = make_env()
    tool = gh_ci.Tool(ci_config.load(env.config, env.root), env.root)
    visibility = ["private"]
    reads: list[str] = []
    previous = signal.getsignal(signal.SIGINT)
    monkeypatch.setattr(tool, "preflight", lambda ref: ("owner/repo", "head", "private"))
    monkeypatch.setattr(tool, "scan_secrets", lambda: None)
    monkeypatch.setattr(tool, "write_state", lambda state: None)
    monkeypatch.setattr(tool, "dispatch", lambda *args: 42)
    monkeypatch.setattr(tool, "verify_bound", lambda *args: None)
    monkeypatch.setattr(tool, "restore", lambda *args, **kwargs: False)

    def change(repo: str, value: str) -> None:
        if value == "private":
            signal.raise_signal(signal.SIGINT)
        visibility[0] = value

    def read(repo: str, value: str) -> bool:
        reads.append(value)
        return visibility[0] == value

    def poll(*args: object) -> Any:
        raise OSError("simulated polling failure")

    monkeypatch.setattr(tool, "set_visibility", change)
    monkeypatch.setattr(tool, "wait_visibility", read)
    monkeypatch.setattr(tool, "wait_completed", poll)
    try:
        result = tool.run("main")
    except KeyboardInterrupt:
        pytest.fail("SIGINT escaped the emergency restore")
    assert result == gh_ci.EXIT_ERROR
    assert visibility == ["private"] and reads[-1] == "private"
    assert signal.getsignal(signal.SIGINT) == previous
