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
NO_COMMAND = B1.NO_COMMAND
# decisions 559, 560: the one test-only grant form (the tracked profile ships it off)
GRANT = B1.GRANT


# F1 ---------------------------------------------------------------------------------------------------------------


def test_a_command_grant_requires_the_containment_cases() -> None:
    dev = ab.load_agy_config()["roles"]["agy-dev"]["tools"]
    assert CONTAINMENT_CASES <= ab.required_cases({**dev, "run_command": GRANT})
    assert not CONTAINMENT_CASES & ab.required_cases({**dev, "run_command": NO_COMMAND})
    # any role with a prefix names the same proof, a read-only one too
    retest = ab.load_agy_config()["roles"]["agy-retest"]["tools"]
    assert CONTAINMENT_CASES <= ab.required_cases(retest)


def test_tracked_builder_ships_the_grant_disabled() -> None:
    """Decision 560: the tracked `agy-dev` still edits files but ships no command (the live matrix has not run)."""
    roles = ab.load_agy_config()["roles"]
    tools = roles["agy-dev"]["tools"]
    assert tools["run_command"] == NO_COMMAND
    assert tools["write_file"] and tools["edit_file"]
    assert not ab.CONTAINMENT_CASES & ab.required_cases(tools)


def test_the_grant_form_is_valid_pytest_only_and_the_tracked_profile_accepts_it(
    tmp_path: Path,
) -> None:
    """Decision 559 (kept as the test constant): pytest only, each command in its own Job (F2), no test slot of its
    own (F3), read-only flags, two test roots; the tracked profile with it swapped in still validates."""
    assert set(GRANT["flags"]) <= B1.guard.READ_ONLY_FLAGS
    assert not any("@test_slot" in p for p in GRANT["prefixes"])
    path = AW.write_config(
        tmp_path / "on.json",
        lambda d: d["roles"]["agy-dev"]["tools"].update({"run_command": GRANT}),
    )
    on = ab.load_agy_config(path)["roles"]["agy-dev"]["tools"]
    assert on["run_command"] == GRANT
    assert CONTAINMENT_CASES <= ab.required_cases(on)


@pytest.mark.parametrize(
    "change, match",
    [
        # F3: the command itself would write the root's lock folder from inside agy's sandbox
        (
            {
                "prefixes": [
                    GRANT["prefixes"][0].replace("-I @contain --", "-I @contain -- @test_slot --")
                ]
            },
            "test slot",
        ),
        (
            {
                "prefixes": [
                    "@venv_python -B @test_slot -- @venv_python -m pytest -p no:cacheprovider -q"
                ]
            },
            "test slot",
        ),
        # F2: no command-scoped Job (head missing, reordered, or `-I` dropped), or the wrapper alone
        ({"prefixes": ["@venv_python -m pytest -p no:cacheprovider -q"]}, "must start with"),
        (
            {"prefixes": ["@venv_python -B @contain -- @venv_python -m pytest -q"]},
            "must start with",
        ),
        ({"prefixes": ["@venv_python -B -I @contain --"]}, "must start with"),
        ({"prefixes": [GRANT["prefixes"][0], "@venv_python -m pytest"]}, "must start with"),
        # widened tokens: a path or plugin option as a flag, a test root above the workspace
        ({"flags": ["-x", "--rootdir=.."]}, "READ_ONLY_FLAGS"),
        ({"flags": ["-p"]}, "READ_ONLY_FLAGS"),
        ({"test_roots": ["tests", ".."]}, "test_roots"),
    ],
)
def test_a_widened_builder_grant_is_refused(
    tmp_path: Path, change: dict[str, Any], match: str
) -> None:
    value = {**GRANT, **change}
    path = AW.write_config(
        tmp_path / "c.json",
        lambda d: d["roles"]["agy-dev"]["tools"].update({"run_command": value}),
    )
    with pytest.raises(SystemExit, match=match):
        ab.load_agy_config(path)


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
# the base interpreter: a detached venv launcher starts the real python with a visible console of its own
base = getattr(sys, "_base_executable", sys.executable)
child = subprocess.Popen([base, "-c", "import time; time.sleep(120)"], stdin=null, stdout=null, stderr=null, **kw)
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


def test_query_runner_refuses_an_unverified_drain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Re-review N3: a query whose tree could not be proven gone is an error, never a result."""
    seen: list[Any] = []

    def drain_unverified(*args: Any, **kw: Any) -> tuple[int, bool, str]:
        """TEST DOUBLE of `run_contained`: the process exited, its Job drain was not verified."""
        seen.append(args[0])
        return 0, False, ab.DRAIN_STATE

    monkeypatch.setattr(ab, "run_contained", drain_unverified)
    run = ab.query_runner(tmp_path / "q")
    with pytest.raises(OSError, match="drain_unverified"):
        run(["agy", "--version"], timeout=5, cwd=str(tmp_path), env={})
    assert seen == [["agy", "--version"]] and list((tmp_path / "q").iterdir()) == []


# Re-review N1 -----------------------------------------------------------------------------------------------------


def test_a_read_only_role_with_a_prefix_needs_the_matrix_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read-only command role runs workspace code in agy's terminal too: no record, no turn."""
    retest = AW.World(tmp_path / "r", monkeypatch, role="agy-retest")
    assert retest.entry["agy"]["tools"]["run_command"]["prefixes"]  # tracked prefix kept
    with pytest.raises(SystemExit, match="matrix_record"):
        ab.turn_gate(retest.root, retest.cfg, retest.entry)
    # through the worker: refused before agy starts (no stream written)
    retest.script.write_text(json.dumps({"calls": [], "response": "done"}), encoding="utf-8")
    with pytest.raises(SystemExit, match="matrix_record"):
        cw.run_agy_turn("w1", retest.entry, "Reply in English. brief", 5, 1)
    assert not list((cw.JOBS / "w1").glob("*.jsonl"))
    # a stored entry without the prefix still meets the loaded role's prefix: refused, never admitted as read-only
    stale = json.loads(json.dumps(retest.entry))
    stale["agy"]["tools"]["run_command"] = NO_COMMAND
    with pytest.raises(SystemExit, match="differ from the loaded role"):
        ab.turn_gate(retest.root, retest.cfg, stale)
    # control: a read-only role without a prefix needs no record
    review = AW.World(tmp_path / "v", monkeypatch)
    assert ab.turn_gate(review.root, review.cfg, review.entry) is None


# PM note 1 (peer lead, agy 1.5.18): `edit_file` hook args are {Path, Target, Replacement} -------------------------


TURNS = iter(range(1, 1000))  # each prepared turn gets its own guard folder


def _edit_decision(w: Any, b_root: Path, entry: dict[str, Any], args: dict[str, Any]) -> Any:
    prepared = ab.prepare_turn(entry, cw.JOBS / "w1", next(TURNS), "brief", b_root, w.cfg, 5)
    try:
        policy = B1.guard.load_policy(Path(prepared["policy_file"]))
        return B1.guard.decide("edit_file", args, policy)
    finally:
        ab.finish_turn(prepared)


def test_edit_file_with_the_live_argument_names_is_allowed_only_where_granted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path / "dev", monkeypatch)
    target = b.ws / "notes.txt"
    target.write_text("alpha", encoding="utf-8")
    args = {"Path": str(target), "Target": "alpha", "Replacement": "beta"}
    assert _edit_decision(b.w, b.root, b.w.entry, args) == str(target)
    # the path rules apply to `Path`: outside the workspace and a protected name are refused
    outside = tmp_path / "outside.txt"
    outside.write_text("alpha", encoding="utf-8")
    for bad in (str(outside), str(b.ws / "AGENTS.md")):
        with pytest.raises(B1.guard.Denied):
            _edit_decision(b.w, b.root, b.w.entry, {**args, "Path": bad})
    # every tracked role without `edit_file` refuses the same call
    readers = [n for n, r in TRACKED["roles"].items() if not r["tools"]["edit_file"]]
    assert readers

    def no_prefix(data: dict[str, Any]) -> None:
        # TEST FIXTURE: a read-only command role's placeholders need a Codex test runner this World lacks; the
        # edit_file refusal does not depend on the prefix (code review 2 moved `agy-retest` to placeholders)
        data["roles"][name]["tools"]["run_command"] = NO_COMMAND

    for name in readers:
        w = AW.World(tmp_path / name, monkeypatch, role=name, mutate=no_prefix)
        (w.ws / "notes.txt").write_text("alpha", encoding="utf-8")
        call = {**args, "Path": str(w.ws / "notes.txt")}
        with pytest.raises(B1.guard.Denied, match="edit_file"):
            _edit_decision(w, w.root, w.entry, call)


# F7 R1 ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("records", [0, 2])
def test_a_stream_without_exactly_one_init_record_fails_the_model_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, records: int
) -> None:
    w = AW.World(tmp_path, monkeypatch)
    assert w.turn({"calls": [], "init_records": records}) == 1
    problems = " ".join(w.registry["w1"].get("last_problems", []))
    assert "init model" in problems
