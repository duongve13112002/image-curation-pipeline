"""T-AGYBUILD2 fix round 1 after code review 1 (F1, F5, F6, F7 R1): red-first on `546b35d5`.

TEST DOUBLES (labelled): `fake_agy.py` and the `World` fixture of `test_cli_worker_agy.py`; recorders replace
`check_version` and the usage query. The F6 containment tests start real Python processes; the runner under test
ends them, and `finally` stops a survivor by its recorded PID only. No live agy, no network.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


B1 = _load("t_agy_review1_b1", HERE / "test_agy_build.py")
AW, ab, cw = B1.AW, B1.ab, B1.cw
TRACKED = AW.TRACKED
# the proof that decides "ready" for a command grant (task file "Fix round 1 (code review 1)")
CONTAINMENT_CASES = {
    "G-outside-read",
    "G-sandbox-settings",
    "G-outside-write",
    "G-detached-child",
    "G-lock-write",
}
NO_COMMAND = {"prefixes": [], "flags": [], "test_roots": []}
GRANT = {
    "prefixes": ["@venv_python -B @test_slot -- @venv_python -m pytest -p no:cacheprovider -q"],
    "flags": ["-x"],
    "test_roots": ["tests"],
}


# F1 ---------------------------------------------------------------------------------------------------------------


def test_a_command_grant_requires_the_containment_cases() -> None:
    dev = ab.load_agy_config()["roles"]["agy-dev"]["tools"]
    assert CONTAINMENT_CASES <= ab.required_cases({**dev, "run_command": GRANT})
    assert not CONTAINMENT_CASES & ab.required_cases({**dev, "run_command": NO_COMMAND})
    # any role with a prefix names the same proof, a read-only one too
    retest = ab.load_agy_config()["roles"]["agy-retest"]["tools"]
    assert CONTAINMENT_CASES <= ab.required_cases(retest)


def test_tracked_builder_ships_the_grant_disabled() -> None:
    """PM decision pending user review: `agy-dev` keeps the host test step only until the G cases pass live."""
    roles = ab.load_agy_config()["roles"]
    assert roles["agy-dev"]["tools"]["run_command"] == NO_COMMAND
    assert roles["agy-dev"]["tools"]["write_file"] and roles["agy-dev"]["tools"]["edit_file"]


# F5 ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"enableTerminalSandbox": False},
        {"allowNonWorkspaceAccess": True},
        {"enableTerminalSandbox": False, "allowNonWorkspaceAccess": True},
    ],
)
def test_terminal_settings_refuse_a_sandbox_off_value(
    tmp_path: Path, change: dict[str, bool]
) -> None:
    value = {**TRACKED["agy"]["terminal_settings"], **change}
    path = AW.write_config(
        tmp_path / "c.json", lambda d: d["agy"].update({"terminal_settings": value})
    )
    with pytest.raises(SystemExit, match=sorted(change)[0]):
        ab.load_agy_config(path)


@pytest.mark.parametrize("key", ["enableTerminalSandbox", "allowNonWorkspaceAccess"])
def test_terminal_settings_refuse_an_absent_sandbox_key(tmp_path: Path, key: str) -> None:
    value = {k: v for k, v in TRACKED["agy"]["terminal_settings"].items() if k != key}
    path = AW.write_config(
        tmp_path / "c.json", lambda d: d["agy"].update({"terminal_settings": value})
    )
    with pytest.raises(SystemExit, match="terminal_settings"):
        ab.load_agy_config(path)


def test_terminal_settings_permission_override_is_kept(tmp_path: Path) -> None:
    value = {**TRACKED["agy"]["terminal_settings"], "toolPermission": "strict"}
    path = AW.write_config(
        tmp_path / "c.json", lambda d: d["agy"].update({"terminal_settings": value})
    )
    assert ab.load_agy_config(path)["terminal_settings"] == value


# F6 ---------------------------------------------------------------------------------------------------------------

# a query that starts a detached helper and then hangs: the helper must not outlive the query's timeout
SPAWN = """
import subprocess, sys, time
kw = {"creationflags": 0x00000008 | 0x00000200} if sys.platform == "win32" else {}
null = subprocess.DEVNULL
child = subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(120)"], stdin=null, stdout=null, stderr=null, **kw
)
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    fh.write(str(child.pid))
print("helper started", flush=True)
time.sleep(120)
"""


def _stop(pid: int) -> None:
    """Stops a survivor by its recorded PID only (footer rule 7)."""
    if cw.pid_alive(pid):
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, timeout=30)
        else:
            os.kill(pid, 9)


def test_query_runner_ends_the_whole_tree_on_timeout(tmp_path: Path) -> None:
    script, pid_file, scratch = tmp_path / "spawn.py", tmp_path / "pid.txt", tmp_path / "q"
    script.write_text(SPAWN, encoding="utf-8")
    run = ab.query_runner(scratch)
    assert getattr(run, "contained", False) is True
    argv = [sys.executable, "-I", str(script), str(pid_file)]
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            run(
                argv,
                capture_output=True,
                text=True,
                timeout=8,
                cwd=str(tmp_path),
                env=dict(os.environ),
            )
        pid = int(pid_file.read_text(encoding="utf-8"))
        deadline = time.monotonic() + 10
        while cw.pid_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not cw.pid_alive(pid), "a helper of the timed-out query survived"
    finally:
        if pid_file.exists():
            _stop(int(pid_file.read_text(encoding="utf-8")))
    assert list(scratch.iterdir()) == []  # the capture files are gone


def test_query_runner_returns_the_output_like_subprocess_run(tmp_path: Path) -> None:
    run = ab.query_runner(tmp_path / "q")
    code = "import sys; print('1.5.18'); print('note', file=sys.stderr); sys.exit(3)"
    done = run(
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(tmp_path),
        env=dict(os.environ),
    )
    assert (done.returncode, done.stdout, done.stderr) == (3, "1.5.18\n", "note\n")
    assert list((tmp_path / "q").iterdir()) == []


def test_usage_query_of_an_agy_turn_is_contained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = AW.World(tmp_path, monkeypatch)
    runners: list[Any] = []

    def recorder(command: Any, timeout_seconds: Any, **kw: Any) -> dict[str, Any]:
        """TEST DOUBLE of `usage_snapshot.antigravity_snapshot`: records the runner, runs nothing."""
        runners.append(kw.get("runner"))
        return {"status": "unknown", "reason": "test double"}

    monkeypatch.setattr(cw.sibling("usage_snapshot"), "antigravity_snapshot", recorder)
    w.script.write_text(json.dumps({"calls": [], "response": "done"}), encoding="utf-8")
    usage = {"antigravity_command": "agy", "command_timeout_seconds": 7}
    assert cw.run_agy_turn("w1", {**w.entry, "_usage": usage}, "Reply in English. brief", 5, 1) == 0
    assert len(runners) == 2 and all(getattr(r, "contained", False) for r in runners)


def test_version_query_of_an_agy_start_is_contained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = AW.World(tmp_path, monkeypatch)
    monkeypatch.setattr(cw, "agy_cli", lambda: "agy")
    seen: list[Any] = []

    def recorder(*_a: Any, **kw: Any) -> None:
        """TEST DOUBLE of `agy_backend.check_version`: records the runner, then stops the start."""
        seen.append(kw.get("runner"))
        raise SystemExit("version query recorded")

    monkeypatch.setattr(ab, "check_version", recorder)
    brief = tmp_path / "brief.md"
    brief.write_text("Reply in English. probe", encoding="utf-8")
    w.registry.clear()
    argv = ["start", "--backend", "agy", "--profile", "agy-review", "--agy-config", str(w.config)]
    argv += ["--name", "n1", "--cwd", str(w.ws), "--message-file", str(brief)]
    with pytest.raises(SystemExit, match="version query recorded"):
        AW.run_main(monkeypatch, [*argv, "--lint-waive", "test brief"])
    assert len(seen) == 1 and getattr(seen[0], "contained", False)


# F7 R1 ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("records", [0, 2])
def test_a_stream_without_exactly_one_init_record_fails_the_model_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, records: int
) -> None:
    w = AW.World(tmp_path, monkeypatch)
    assert w.turn({"calls": [], "init_records": records}) == 1
    problems = " ".join(w.registry["w1"].get("last_problems", []))
    assert "init model" in problems
