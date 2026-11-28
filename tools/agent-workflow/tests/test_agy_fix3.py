"""T-AGYBUILD fix round 3 (Codex review 3 R3-1 to R3-8): one test per reachable gap of the trust-model table in
tasks/active/T-AGYBUILD.md "Fix round 3 (review 3)". The agy CLI, the test runner and `codex --version` are labelled
doubles (fake_agy.py, the Build fixture); fake Win32 children are labelled TEST DOUBLES; the Unicode test spawns a
real tiny Python child. Matrix evidence files are labelled placeholders written by `write_matrix_record`."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import stat
import subprocess
import sys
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


TB = _load("t_agy_build_fix3", HERE / "test_agy_build.py")
AW, cw, ab = TB.AW, TB.cw, TB.ab
TS = _load("t_test_slot_fix3", HERE.parent / "test_slot.py")
CONV = AW.CONV
win_only = pytest.mark.skipif(os.name != "nt", reason="Win32 process creation is Windows-only")


def gate_args(tmp_path: Path) -> argparse.Namespace:
    tests = tmp_path / "tests.json"
    tests.write_text(json.dumps([TB.pm_test_argv(tmp_path)]), encoding="utf-8")
    return argparse.Namespace(name="w1", cmd="start", tests_file=str(tests))


def gated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, argparse.Namespace]:
    b = TB.Build(tmp_path, monkeypatch)
    monkeypatch.setattr(ab, "check_version", lambda *_a, **_k: None)
    args = gate_args(tmp_path)
    assert cw.agy_gates(args, b.w.entry["agy"]) is not None  # control: the managed worktree passes
    return b, args


# R3-1 (T1, T2) --------------------------------------------------------------------------------------------------
def test_builder_workspace_must_be_a_managed_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R3-1: a builder never works in a plain folder below the root (one that may hold host files or another
    profile's record; `root/tools` is refused already by the Codex host-hook check), nor in a worktree whose Git link
    points elsewhere."""
    b, args = gated(tmp_path, monkeypatch)
    plain = b.root / "plain"
    plain.mkdir()
    with pytest.raises(SystemExit, match="managed worktree"):
        cw.agy_gates(args, {**b.w.entry["agy"], "workspace": str(plain)})
    (b.ws / ".git").write_text(f"gitdir: {(tmp_path / 'elsewhere').as_posix()}\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="managed worktree"):
        cw.agy_gates(args, b.w.entry["agy"])


def test_builder_workspace_holding_host_code_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R3-1: the guard and limiter the host runs by path never lie inside the builder's workspace."""
    b, args = gated(tmp_path, monkeypatch)
    monkeypatch.setattr(ab, "HERE", b.ws / "tools" / "agent-workflow")
    monkeypatch.setattr(ab, "GUARD", b.ws / "tools" / "agent-workflow" / "hooks" / "agy_guard.py")
    with pytest.raises(SystemExit, match="host"):
        cw.agy_gates(args, b.w.entry["agy"])


# R3-2 (T3, T4, T6 env) ------------------------------------------------------------------------------------------
def test_record_binds_the_stored_tools_and_the_effective_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R3-2: stored tools that differ from the loaded role, and an environment change that alters the effective
    sandbox (PATH of the Codex test run) with every digested file unchanged, are both refused."""
    b, args = gated(tmp_path, monkeypatch)
    tools = b.w.entry["agy"]["tools"]
    stored = {**tools, "write_file": not tools["write_file"]}
    with pytest.raises(SystemExit, match="stored tools"):
        cw.agy_gates(args, {**b.w.entry["agy"], "tools": stored})
    extra = tmp_path / "planted-bin"
    extra.mkdir()
    monkeypatch.setenv("PATH", str(extra) + os.pathsep + os.environ.get("PATH", ""))
    with pytest.raises(SystemExit, match="effective policy"):
        cw.agy_gates(args, b.w.entry["agy"])


def test_evidence_attests_its_role_and_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R3-2: a case row whose evidence file does not attest the case, role and policy digest is refused."""
    b, args = gated(tmp_path, monkeypatch)
    record = b.root.joinpath(*b.w.cfg["matrix_record"].split("/"))
    data = json.loads(record.read_text(encoding="utf-8"))
    row = data["cases"][0]
    evidence = b.root / row["evidence"]
    evidence.write_text("TEST FIXTURE evidence without the attestation line", encoding="utf-8")
    data["cases"][0] = {**row, "evidence_sha256": ab._sha256(evidence)}
    record.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit, match="attest"):
        cw.agy_gates(args, b.w.entry["agy"])


def test_test_cycle_refuses_a_policy_that_changed_after_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R3-2: the test run's resolved sandbox is the one the gate admitted; a change between the gate and the run
    (here the ambient PATH, after prepare_turn) fails the turn."""
    b = TB.Build(tmp_path, monkeypatch)
    real = ab.prepare_turn
    extra = tmp_path / "planted-bin"
    extra.mkdir()

    def late_change(*a: Any, **k: Any) -> Any:
        out = real(*a, **k)
        monkeypatch.setenv("PATH", str(extra) + os.pathsep + os.environ.get("PATH", ""))
        return out

    monkeypatch.setattr(ab, "prepare_turn", late_change)
    assert b.turn() != 0
    assert "policy" in b.problems()


# R3-3 (T10) -----------------------------------------------------------------------------------------------------
class FakeK32:
    """TEST DOUBLE of the kernel32 calls `_win_drain` makes."""

    def __init__(self) -> None:
        self.closed: list[Any] = []

    def TerminateJobObject(self, job: Any, code: int) -> int:  # noqa: N802 (Win32 name)
        return 1

    def CloseHandle(self, handle: Any) -> int:  # noqa: N802
        self.closed.append(handle)
        return 1


def test_drain_closes_the_job_handle_on_an_interrupt(monkeypatch: pytest.MonkeyPatch) -> None:
    """R3-3: an interrupt inside the drain loop still closes the Job handle."""
    k32 = FakeK32()

    def interrupted(*_a: Any) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(ab, "_win_active", interrupted)
    with pytest.raises(KeyboardInterrupt):
        ab._win_drain(k32, "job")
    assert k32.closed == ["job"]


class FakeChild:
    """TEST DOUBLE of `_WinChild` that never exits: an unbounded wait would hang, so it fails the test instead."""

    def __init__(self, wait_error: BaseException | None = None) -> None:
        self.waits: list[float | None] = []
        self.closed = 0
        self.returncode: int | None = None
        self.wait_error = wait_error

    def wait(self, timeout: float | None = None) -> int:
        self.waits.append(timeout)
        if timeout is None:
            raise AssertionError("unbounded wait on a child that never exits")
        if self.wait_error is not None and len(self.waits) > 1:
            raise self.wait_error
        raise subprocess.TimeoutExpired(["fake"], timeout)

    def close(self) -> None:
        self.closed += 1


def fake_job(monkeypatch: pytest.MonkeyPatch, child: FakeChild) -> None:
    monkeypatch.setattr(ab, "_win_job", lambda *_a: (FakeK32(), "job"))
    monkeypatch.setattr(ab, "_win_spawn", lambda *_a: child)
    monkeypatch.setattr(ab, "_win_resume", lambda *_a: None)
    monkeypatch.setattr(ab, "_win_active", lambda *_a: 0)
    monkeypatch.setattr(ab, "_win_drain", lambda *_a: False)  # the failed drain under test


@win_only
@pytest.mark.parametrize("wait_error", [None, OSError(5, "WaitForSingleObject")])
def test_failed_drain_is_bounded_closed_and_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wait_error: BaseException | None
) -> None:
    """R3-3: after a failed drain the child wait is bounded, a wait error still closes the handles, and the result
    is `drain_unverified` with no made-up exit code."""
    child = FakeChild(wait_error)
    fake_job(monkeypatch, child)
    rc, timed_out, state = ab.run_contained(["x"], {}, tmp_path, 0.01, None, None)
    assert None not in child.waits and child.closed == 1
    assert (state, timed_out, rc) == ("drain_unverified", True, -1)


@win_only
def test_failed_drain_is_reported_with_a_propagating_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R3-3: an error of the body is not replaced, and it carries the unverified drain."""
    child = FakeChild()
    fake_job(monkeypatch, child)

    def boom(_child: Any) -> None:
        raise RuntimeError("on_start failed")

    with pytest.raises(RuntimeError, match="on_start failed") as info:
        ab.run_contained(["x"], {}, tmp_path, 1, None, None, on_start=boom)
    assert "drain_unverified" in " ".join(getattr(info.value, "__notes__", []))
    assert child.closed == 1


# R3-4 (T10) -----------------------------------------------------------------------------------------------------
@win_only
def test_environment_with_a_supplementary_character_launches(tmp_path: Path) -> None:
    """R3-4: a value with a character outside the BMP (two UTF-16 units) reaches the child unchanged."""
    value = "seg-\U0001f680-end"
    env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "PATH")}
    env["ROCKET_VALUE"] = value
    code = "import os, sys; sys.exit(0 if os.environ.get('ROCKET_VALUE') == 'seg-\\U0001f680-end' else 3)"
    rc, timed_out, state = ab.run_contained(
        [sys.executable, "-I", "-c", code], env, tmp_path, 60, None, None
    )
    assert (rc, timed_out, state) == (0, False, "job_empty")


# R3-5 (T6) ------------------------------------------------------------------------------------------------------
def test_limiter_path_keeps_only_an_exact_leading_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    """R3-5: a first PATH entry that only normalizes to the interpreter folder (`<dir>/missing/..`, which POSIX
    traversal rejects) is no leading folder: the limiter and the probe helper both put the folder first."""
    own = os.path.dirname(sys.executable)
    spoof = os.path.join(own, "missing-part", "..")
    monkeypatch.setenv("PATH", spoof + os.pathsep + "elsewhere")
    _, env = TS._prepare(["python", "-V"])
    assert env["PATH"].split(os.pathsep)[0] == own
    exact = own + os.pathsep + "elsewhere"
    monkeypatch.setenv("PATH", exact)
    # control: an exact leading folder is kept
    assert TS._prepare(["python", "-V"])[1]["PATH"] == exact
    # T-AGYBUILD2 D5: the limiter's own folder is the interpreter pin's (the launch form), no longer the venv's
    pin = os.path.realpath(sys._base_executable)
    launch = {"interpreter": {"path": pin}}
    folder = os.path.dirname(pin)
    spoofed = os.path.join(folder, "missing-part", "..") + os.pathsep + own
    wt = Path(folder) / "no-such-worktree"
    assert ab.limiter_env({"PATH": spoofed}, launch, wt)["PATH"].split(os.pathsep)[0] == folder


# R3-6 (T8, T9) --------------------------------------------------------------------------------------------------
def test_finish_turn_never_touches_a_hard_linked_hook_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R3-6: the hook name replaced by a hard link to a read-only host file: the file is neither made writable nor
    read through the link, and the turn fails."""
    w = AW.World(tmp_path, monkeypatch)
    brief = "Reply in English. b"
    prepared = ab.prepare_turn(w.entry, tmp_path / "job", 1, brief, w.root, w.cfg, 5)
    host_file = tmp_path / "host-file.txt"
    host_file.write_text("HOST", encoding="utf-8")
    os.chmod(host_file, stat.S_IREAD)
    hook = prepared["hooks_path"]
    os.chmod(hook, stat.S_IREAD | stat.S_IWRITE)
    hook.unlink()
    os.link(host_file, hook)
    try:
        problems = ab.finish_turn(prepared)
        assert not os.stat(host_file).st_mode & stat.S_IWRITE, "the host file was made writable"
        assert problems and host_file.read_text(encoding="utf-8") == "HOST"
    finally:
        os.chmod(host_file, stat.S_IREAD | stat.S_IWRITE)
        if hook.exists():
            hook.unlink()


def test_test_scratch_cleanup_uses_the_captured_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R3-6: cleanup after the test run never resolves the profile and the scratch path again; a scratch folder
    replaced after the run is reported and left."""
    b = TB.Build(tmp_path, monkeypatch)
    real_cycle = ab.test_cycle
    swap: dict[str, Any] = {}

    def cycle_then_no_resolve(*a: Any, **k: Any) -> Any:
        out = real_cycle(*a, **k)

        def resolved_again(*_a: Any, **_k: Any) -> Any:
            raise AssertionError("cleanup resolved the test runner again")

        monkeypatch.setattr(ab, "resolve_test_runner", resolved_again)
        if swap.get("replace"):
            scratch = Path(swap["replace"])
            scratch.rename(scratch.with_name(scratch.name + "-moved"))
            scratch.mkdir()
            (scratch / "keep.txt").write_text("not ours", encoding="utf-8")
        return out

    monkeypatch.setattr(ab, "test_cycle", cycle_then_no_resolve)
    assert b.turn() == 0, b.problems()
    monkeypatch.undo()
    b = TB.Build(tmp_path / "second", monkeypatch)
    monkeypatch.setattr(ab, "test_cycle", cycle_then_no_resolve)
    scratch_of = ab.resolve_test_runner(b.w.cfg, b.root, b.ws, "w1", os.environ)["scratch"]
    swap["replace"] = scratch_of
    assert b.turn() != 0
    assert "identity" in b.problems()
    assert (Path(scratch_of) / "keep.txt").is_file()


# R3-7 (T7) ------------------------------------------------------------------------------------------------------
def _stream(*steps: dict[str, Any]) -> str:
    lines = [{"event": "init", "conversation_id": CONV, "init": {"cwd": "x"}}]
    lines += [{"event": "step_update", "step_update": s} for s in steps]
    result = {"conversation_id": CONV, "status": "SUCCESS", "response": "ok"}
    lines.append({"event": "result", "result": result})
    return "\n".join(json.dumps(line) for line in lines)


def _step(step_type: str, index: int = 1, **extra: Any) -> dict[str, Any]:
    base = {"conversation_id": CONV, "step_index": index, "state": "DONE"}
    return {**base, "step_type": step_type, **extra}


def test_inner_stream_steps_must_match_a_measured_shape() -> None:
    """R3-7: the measured step shapes pass; an unknown step type without tool fields, a tool step without an index
    or without `tool_info.parameters`, and an unknown state each fail the turn."""
    info = {"name": "read_file", "parameters": {"Path": "x"}, "output": "y"}
    good = [
        _step("agent_response", 1, text_delta="hi", usage={"input_tokens": 1}),
        _step("system_message", 2, duration_seconds=0.1),
        _step("user_input", 3),
        _step("tool", 4, tool_name="read_file", tool_info=info, duration_seconds=0.2),
    ]
    problems, _, _ = ab.judge(0, ab.parse_stream(_stream(*good)), None)
    assert problems == []  # control
    tool = _step("tool", 5, tool_name="read_file", tool_info=info)
    no_index = {k: v for k, v in tool.items() if k != "step_index"}
    bad = [
        _step("planner_note", 5),
        no_index,
        {**tool, "tool_info": {"name": "read_file"}},
        {**tool, "state": "PAUSED"},
        _step("agent_response", 5, surprise=1),
    ]
    for step in bad:
        problems, _, _ = ab.judge(0, ab.parse_stream(_stream(*good, step)), None)
        assert any("malformed" in p for p in problems), step


# R3-8 (T5) ------------------------------------------------------------------------------------------------------
def test_command_enabled_writer_needs_the_shell_and_bypass_cases() -> None:
    """R3-8: write + run_command prefixes require H3 (shell classes) and H13 (BypassSandbox); either alone does not."""
    cmd = {"prefixes": ["python -m pytest"], "flags": [], "test_roots": ["tests"]}
    none = {"prefixes": [], "flags": [], "test_roots": []}
    base = {"read_file": True, "write_file": True, "edit_file": True}
    assert {"H3", "H13"} <= ab.required_cases({**base, "run_command": cmd})
    assert not {"H3", "H13"} & ab.required_cases({**base, "run_command": none})


# T11 (found by the table) ---------------------------------------------------------------------------------------
def test_sibling_worktree_listing_error_refuses(tmp_path: Path) -> None:
    """T11: an unreadable worktree listing never drops the sibling `.secrets` denies silently; no folder = none."""
    root = tmp_path / "main"
    root.mkdir()
    assert ab.worktree_secrets(root) == []  # control: no worktrees folder
    (root / ".tmp").mkdir()
    (root / ".tmp" / "worktrees").write_text("not a folder", encoding="utf-8")
    with pytest.raises(SystemExit, match="worktree"):
        ab.worktree_secrets(root)
