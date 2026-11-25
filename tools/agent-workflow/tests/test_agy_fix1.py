"""T-AGYBUILD fix round 1 (Codex review 1 F1-F7, Gemini Carbon review 1 G1-G7): one test per reachable site of the
class audit in tasks/active/T-AGYBUILD.md "Fix round 1 (review 1)". Runners and the agy CLI are labelled doubles
(fake_agy.py, the Build fixture); the Windows Job Object tests use real Win32 calls on tiny Python children."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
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


TB = _load("t_agy_build_fix1", HERE / "test_agy_build.py")
AW, cw, ab, cb, guard = TB.AW, TB.cw, TB.ab, TB.cb, TB.guard
CONV = AW.CONV
WINDOWS = os.name == "nt"


def pre(ws: Path, name: str, args: dict[str, Any], policy: dict[str, Any]) -> str:
    _, _, _, tool, checked = guard.check_input(TB.hook_input(ws, name, args), "pre", policy)
    return str(guard.decide(tool, checked, policy))


def start_argv(w: Any, profile: str, config: Path, brief: Path) -> list[str]:
    return [
        "start", "--backend", "agy", "--profile", profile, "--agy-config", str(config),
        "--name", "n1", "--cwd", str(w.ws), "--message-file", str(brief), "--lint-waive", "test brief",
    ]  # fmt: skip


def start_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, role: str) -> tuple[Any, Path]:
    w = AW.World(tmp_path, monkeypatch, role=role)
    monkeypatch.setattr(cw, "agy_cli", lambda: "agy")
    monkeypatch.setattr(ab, "check_version", lambda exe, tested, runner=None: None)
    brief = tmp_path / "brief.md"
    brief.write_text("Reply in English. probe", encoding="utf-8")
    w.script.write_text(json.dumps({"calls": []}), encoding="utf-8")
    w.registry.clear()
    return w, brief


# A path canonicalization ----------------------------------------------------------------------------------------
def test_backslash_is_no_separator_on_posix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F3: on POSIX `/ws\\x` names a sibling of the workspace; the guard must deny it, not check `/ws/x`."""
    ws = tmp_path / "ws"
    ws.mkdir()
    policy = TB.guard_policy(ws)
    assert pre(ws, "write_file", {"Path": str(ws / "a.txt"), "Content": "x"}, policy)  # control
    monkeypatch.setattr(guard, "PATH_SEPARATORS", "/", raising=False)  # the POSIX rule, on any host
    with pytest.raises(guard.Denied, match="backslash"):
        guard.check_path(str(ws) + "\\x.txt", policy, write=True)
    with pytest.raises(guard.Denied, match="backslash"):
        roots = {"run_command": {"test_roots": [["tests"]]}}
        guard.check_test_arg("tests\\x.py", {**policy, "tools": roots})


def test_hook_file_reparse_refused_before_it_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F5: `check_hook_file` must test the lstat before opening the file (a link is never followed)."""
    hooks = tmp_path / "hooks.json"
    hooks.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(guard, "is_reparse", lambda st: True)

    def no_read(self: Path) -> bytes:
        raise AssertionError("the hook file was opened before the reparse test")

    monkeypatch.setattr(guard.Path, "read_bytes", no_read)
    with pytest.raises(guard.Denied, match="link"):
        guard.check_hook_file({"hooks_file": str(hooks), "hooks_sha256": "0" * 64})


@pytest.mark.skipif(not WINDOWS, reason="directory junctions are Windows-only")
def test_finish_turn_never_empties_a_junction_brief_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G6: a junction in place of the brief folder is reported; its target's files stay."""
    w, prepared = TB.prepared_world(tmp_path, monkeypatch)
    brief_dir = prepared["brief_dir"]
    for child in brief_dir.iterdir():
        child.unlink()
    brief_dir.rmdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    TB.make_junction(brief_dir, outside)
    try:
        problems = ab.finish_turn(prepared)
        assert (outside / "keep.txt").is_file()
        assert any("link" in p for p in problems)
    finally:
        if os.path.lexists(brief_dir):
            os.rmdir(brief_dir)  # removes the junction only


def test_check_dir_refuses_worktrees_in_any_case(tmp_path: Path) -> None:
    """F5: `.TMP/Worktrees/x` is the same folder as `.tmp/worktrees/x` on Windows."""
    assert ab.validate_check_dir(".tmp/pm-state/x") == ".tmp/pm-state/x"  # control
    with pytest.raises(SystemExit, match="worktree"):
        ab.validate_check_dir(".TMP/Worktrees/x")


# B tool-schema contract ----------------------------------------------------------------------------------------
def test_measured_tool_shapes_are_admitted_and_typed(tmp_path: Path) -> None:
    """G1: binary-measured keys (agy.exe 1.5.16 struct tags, N215): edit_file Target/Replacement, write_file Append,
    read_file ByteOffset and EndLine alone, update_steps at most 12 typed items; hidden keys stay denied."""
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "a.txt").write_text("alpha", encoding="utf-8")
    policy, a = TB.guard_policy(ws), str(ws / "a.txt")
    assert pre(ws, "read_file", {"Path": a}, policy) == a  # control
    assert pre(ws, "edit_file", {"Path": a, "Target": "al", "Replacement": "be"}, policy) == a
    assert pre(ws, "write_file", {"Path": a, "Content": "x", "Append": True}, policy) == a
    assert pre(ws, "read_file", {"Path": a, "ByteOffset": 0}, policy) == a
    assert pre(ws, "read_file", {"Path": a, "EndLine": 5}, policy) == a
    steps = [{"title": "t", "status": "todo"}]
    assert pre(ws, "update_steps", {"steps": steps}, policy) == "update_steps"
    for name, args in (
        ("edit_file", {"Path": a, "Target": 1, "Replacement": "x"}),
        ("write_file", {"Path": a, "Content": "x", "Append": "yes"}),
        ("read_file", {"Path": a, "ByteOffset": -1}),
        ("update_steps", {"steps": steps * 13}),
        ("update_steps", {"steps": ["not an object"]}),
        ("run_command", {"CommandLine": "x", "WaitMsBeforeAsync": 0, "BypassSandbox": True}),
        ("run_command", {"CommandLine": "x", "WaitMsBeforeAsync": 0, "IsDaemon": True}),
    ):
        with pytest.raises(guard.Denied):
            pre(ws, name, args, policy)


def test_write_may_create_new_plain_folders(tmp_path: Path) -> None:
    """G1: write_file creates parent folders; new names are still checked lexically."""
    ws = tmp_path / "ws"
    ws.mkdir()
    policy = TB.guard_policy(ws)
    assert pre(ws, "write_file", {"Path": str(ws / "f.py"), "Content": "x"}, policy)  # control
    new = ws / "pkg" / "sub" / "f.py"
    assert pre(ws, "write_file", {"Path": str(new), "Content": "x"}, policy) == str(new)
    for bad in (ws / "pkg" / ".git" / "x", ws / "pkg" / ".secrets" / "x", ws / "pkg" / "AGENTS.md"):
        with pytest.raises(guard.Denied):
            pre(ws, "write_file", {"Path": str(bad), "Content": "x"}, policy)
    with pytest.raises(guard.Denied, match="does not exist"):
        pre(ws, "read_file", {"Path": str(new)}, policy)  # reads still need every component


def test_session_settings_deny_network_and_subagent_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G2: the second layer denies every 1.5.16 tool the guard never admits."""
    w = AW.World(tmp_path, monkeypatch)
    deny = ab.session_settings(w.entry, w.root, w.cfg)["permissions"]["deny"]
    assert "mcp(*)" in deny  # control
    tools = ("search_web", "invoke_subagent", "define_subagent", "run_workflow", "swarm")
    for tool in (*tools, "schedule"):
        assert f"{tool}(*)" in deny


def test_stream_split_and_non_tool_steps(tmp_path: Path) -> None:
    """G2: U+2028 inside a JSON string is not a line break; a non-`tool` step that carries tool data is unbound."""
    event = {"event": "result", "result": {"conversation_id": CONV, "response": "a\u2028b"}}
    parsed = ab.parse_stream(json.dumps(event, ensure_ascii=False) + "\n")
    assert parsed["other"] == [] and parsed["results"][0]["response"] == "a\u2028b"
    su = {"conversation_id": CONV, "step_index": 3, "step_type": "subagent", "state": "DONE",
          "tool_name": "invoke_subagent", "tool_info": {"name": "invoke_subagent"}}  # fmt: skip
    parsed = ab.parse_stream(json.dumps({"event": "step_update", "step_update": su}) + "\n")
    problems, _ = ab.verify(parsed, [], CONV)
    assert any("not a tool step" in p for p in problems)


# C process containment -----------------------------------------------------------------------------------------
@pytest.mark.skipif(not WINDOWS, reason="Job Objects are Windows-only")
def test_win_active_counts_a_live_member() -> None:
    """G5/F4: the 48-byte JOBOBJECT_BASIC_ACCOUNTING_INFORMATION query sees a live member (probe: 64 B fails)."""
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        k32, job = ab._win_job(int(child._handle))  # type: ignore[attr-defined]
        try:
            assert ab._win_active(k32, job) == 1
        finally:
            k32.CloseHandle(job)  # KILL_ON_JOB_CLOSE ends the child
    finally:
        child.kill()
        child.wait(timeout=30)
    with pytest.raises(OSError):
        ab._win_active(k32, job)  # closed handle: a failed query is an error, never "empty"


@pytest.mark.skipif(not WINDOWS, reason="Job Objects are Windows-only")
def test_survivor_is_reported_by_the_real_runner(tmp_path: Path) -> None:
    """F4/F7: a detached grandchild left in the job is `survivors_killed`, through the real `run_test_step`."""
    script = tmp_path / "spawn.py"
    script.write_text(
        "import subprocess, sys\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n",
        encoding="utf-8",
    )
    env = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT")}
    argv = [sys.executable, "-B", "-I", str(script)]
    step = ab.run_test_step(argv, env, tmp_path, 60, tmp_path / "o.log")
    assert step["rc"] == 0 and step["containment"] == "survivors_killed"


@pytest.mark.skipif(WINDOWS, reason="POSIX process groups")
def test_posix_containment_is_unverified(tmp_path: Path) -> None:
    """F4: a `setsid` escapee is invisible to killpg, so POSIX containment is never reported as proven."""
    env = {"PATH": os.environ.get("PATH", "")}
    step = ab.run_test_step([sys.executable, "-c", "pass"], env, tmp_path, 60, tmp_path / "o.log")
    assert step["containment"] == "unverified"


# D trust of worktree and profile inputs ------------------------------------------------------------------------
def test_write_role_start_needs_tests_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """F1: a role that edits files never starts without the PM's test set."""
    w, brief = start_world(tmp_path, monkeypatch, "agy-dev")
    with pytest.raises(SystemExit, match="tests-file"):
        AW.run_main(monkeypatch, start_argv(w, "agy-dev", w.config, brief))
    assert "n1" not in w.registry


def test_agy_config_inside_the_workspace_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G3: the builder could rewrite a profile inside its workspace before the next turn reloads it."""
    w, brief = start_world(tmp_path, monkeypatch, "agy-review")
    inside = w.ws / "agy.local.json"
    inside.write_text(w.config.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(SystemExit, match="inside the workspace"):
        AW.run_main(monkeypatch, start_argv(w, "agy-review", inside, brief))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d["agy"]["write_protected_names"].remove(".git"),
        lambda d: d["agy"]["write_protected_names"].append(".."),
        lambda d: d["agy"]["write_protected_names"].append("a/b"),
        lambda d: d["agy"]["write_protected_names"].remove("AGENTS.md"),
        lambda d: d["agy"]["protected_names"].append("."),
        lambda d: d["agy"].update(env_allow=["OWNED_DUMMY_TOKEN"]),
    ],
)
def test_mandatory_plain_protected_names_and_no_credential_env(tmp_path: Path, mutate: Any) -> None:
    """F5/G3: every mandatory name stays, every name is a plain leaf, no credential-like variable passes."""
    assert ab.load_agy_config(AW.write_config(tmp_path / "ok.json"))  # control
    with pytest.raises(SystemExit):
        ab.load_agy_config(AW.write_config(tmp_path / "bad.json", mutate))


def test_test_runner_executable_and_config_bound_outside_the_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F2: a worktree-owned Codex executable or config is refused; the stored command is absolute."""
    b = TB.Build(tmp_path, monkeypatch)
    cx = ab.resolve_test_runner(b.w.cfg, b.root, b.ws, "w1", os.environ)
    assert os.path.isabs(cx["command"][0])  # control
    real = cb.resolve_worker

    def planted(*a: Any, **k: Any) -> Any:
        cx, x, y = real(*a, **k)
        return {**cx, "command": [str(b.ws / "codex.cmd")]}, x, y

    (b.ws / "codex.cmd").write_text("@echo codex-cli 0.0.0\n", encoding="utf-8")
    monkeypatch.setattr(cb, "resolve_worker", planted)
    with pytest.raises(SystemExit, match="worktree"):
        ab.resolve_test_runner(b.w.cfg, b.root, b.ws, "w1", os.environ)
    monkeypatch.setattr(cb, "resolve_worker", real)
    inside = b.ws / "codex.local.json"
    inside.write_text(Path(b.cx.config).read_text(encoding="utf-8"), encoding="utf-8")
    cfg = {**b.w.cfg, "test_runner": {"codex_config": str(inside), "role": "codex-dev"}}
    with pytest.raises(SystemExit, match="worktree"):
        ab.resolve_test_runner(cfg, b.root, b.ws, "w1", os.environ)


def test_test_runner_codex_version_is_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F2: B' runs the test set only under the tested Codex version."""
    b = TB.Build(tmp_path, monkeypatch)

    def old(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 0, "codex-cli 0.0.1\n", "")

    monkeypatch.setattr(ab, "CODEX_VERSION_RUNNER", old, raising=False)
    assert b.turn() == 1
    assert "version" in b.problems().lower() and b.runs == []


def test_test_argv_ends_codex_options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """G4: `--` separates the test from Codex options (`-c ...`, subcommand `uninstall`)."""
    b = TB.Build(tmp_path, monkeypatch)
    assert b.turn() == 0, b.problems()
    argv = b.runs[0]["argv"]
    assert argv[-len(TB.TEST_ARGV) - 1 :] == ["--", *TB.TEST_ARGV]
    bad = tmp_path / "tests.json"
    bad.write_text(json.dumps([["-c", "x=1", "python"]]), encoding="utf-8")
    with pytest.raises(SystemExit, match="option"):
        cw.load_tests_file(str(bad))


def test_sibling_worktree_secrets_are_denied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G6: test code must not read another worktree's `.secrets` (second layer and Codex deny list)."""
    main = (tmp_path / "main").resolve()
    other = main / ".tmp" / "worktrees" / "other"
    (other / ".secrets").mkdir(parents=True)
    root = main / ".tmp" / "worktrees" / "self"
    root.mkdir(parents=True)
    found = ab.worktree_secrets(root) if hasattr(ab, "worktree_secrets") else []
    assert other / ".secrets" in found
    w = AW.World(tmp_path / "w", monkeypatch)
    deny = ab.session_settings(w.entry, root, w.cfg)["permissions"]["deny"]
    assert f"read_file({other / '.secrets'})" in deny


# E result accounting -------------------------------------------------------------------------------------------
def test_failed_test_set_is_recorded_as_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F6: exhausted failures are a distinct status, never idle/ok."""
    b = TB.Build(tmp_path, monkeypatch, agy={"auto_fix_turns": 0}, rc=1, output="1 failed in 0.1s")
    assert b.turn() == 1
    entry = b.w.registry["w1"]
    assert entry["status"] == "failed-tests" and entry["last_tests_passed"] is False
    assert "failed-tests" in str(b.w.ledger[-1])


def test_untested_turn_never_reports_passed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G4: a turn whose test cycle did not run (empty reply) records `last_tests_passed` false, not true."""
    b = TB.Build(tmp_path, monkeypatch)
    assert b.w.turn({"calls": [], "response": ""}) == 1
    assert b.w.registry["w1"]["last_tests_passed"] is False and b.runs == []


def test_output_and_counts_are_bounded(tmp_path: Path) -> None:
    """F6: a huge count never raises; the runner keeps only the bounded tail of the output."""
    assert ab.summary_counts("3 passed in 1s") == {"passed": 3}  # control
    assert ab.summary_counts("9" * 5000 + " passed, 2 failed in 1s") == {"failed": 2}
    script = tmp_path / "big.py"
    source = "import sys\nsys.stdout.write('x' * 300000 + '\\n1 passed in 0.1s\\n')\n"
    script.write_text(source, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT")}
    argv = [sys.executable, "-B", "-I", str(script)]
    text = ab.run_test_step(argv, env, tmp_path, 60, tmp_path / "o.log")["output"]
    assert len(text.encode("utf-8")) <= ab.TAIL_BYTES and text.rstrip().endswith("0.1s")


@pytest.mark.skipif(not WINDOWS, reason="directory junctions are Windows-only")
def test_pre_turn_manifest_refusal_marks_the_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F5: a linked protected folder refuses the turn and the worker leaves `busy`."""
    w = AW.World(tmp_path, monkeypatch)
    outside = tmp_path / "outside"
    outside.mkdir()
    TB.make_junction(w.ws / ".git", outside)
    try:
        with pytest.raises((SystemExit, Exception)):
            w.turn({"calls": []})
        assert w.registry["w1"]["status"] == "error refused"
    finally:
        os.rmdir(w.ws / ".git")


def test_guard_text_is_no_stop_marker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """G7: the guard's own denial text (a tool or file named `...403...`) never writes the global stop file."""
    w = AW.World(tmp_path, monkeypatch)
    assert w.turn({"calls": [{"name": "tool403", "args": {}}]}) == 1
    assert not ab.stop_file(w.root).exists()


def test_post_receipt_of_an_unfinished_step_is_checked() -> None:
    """G7: a failing PostToolUse receipt is a problem even when the step never reached DONE."""
    path = "D:/ws/a.txt" if WINDOWS else "/ws/a.txt"
    step = {"tool": "read_file", "states": ["ACTIVE", "ERROR"], "params": {"Path": path}}
    steps = {2: {**step, "errors": []}}
    parsed = {"steps": steps, "results": [], "other": [], "conversations": {CONV}, "untyped": []}
    row = {"step": 2, "conversation_id": CONV, "tool": "read_file", "binding": path}
    receipts = [{**row, "event": "pre", "decision": "allow"}]
    receipts.append({**row, "event": "post", "decision": "deny"})
    problems, _ = ab.verify(parsed, receipts, CONV)
    assert any("re-check" in p for p in problems)


# Continuation (PM decisions a-d) ------------------------------------------------------------------------------
def test_builder_start_needs_a_passing_matrix_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(a) F1: a file-editing agy start needs the PM's live-matrix record binding tool hashes, profile and version."""
    w = AW.World(tmp_path, monkeypatch, role="agy-dev")
    monkeypatch.setattr(ab, "check_version", lambda exe, tested, runner=None: None)
    args = argparse.Namespace(name="w1", cmd="start")
    with pytest.raises(SystemExit, match="matrix"):
        cw.agy_gates(args, w.entry["agy"])
    files = {**ab.MATRIX_FILES, "agy_profiles.json": w.config}
    version = subprocess.run([sys.executable, "--version"], capture_output=True, text=True)
    good = {
        "tool_sha256": {k: ab._sha256(Path(p)) for k, p in files.items()},
        "agy_version": version.stdout.strip(),
        "cases": [{"id": "H7b", "result": "pass", "evidence": "runs/matrix/h7b.log"}],
    }
    record = w.root.joinpath(*w.cfg["matrix_record"].split("/"))
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(good), encoding="utf-8")
    assert cw.agy_gates(args, w.entry["agy"]) is not None
    for bad in (
        {**good, "cases": [{"id": "H12", "result": "fail", "evidence": "x"}]},
        {**good, "tool_sha256": {**good["tool_sha256"], "test_slot.py": "0" * 64}},
        {**good, "agy_version": "0.0.0"},
    ):
        record.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(SystemExit, match="matrix_record"):
            cw.agy_gates(args, w.entry["agy"])
    with pytest.raises(SystemExit, match="matrix_record"):
        no_key = AW.write_config(tmp_path / "x.json", lambda d: d["agy"].pop("matrix_record"))
        ab.load_agy_config(no_key)


def test_rule_files_are_read_only_not_denied_in_the_test_sandbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(b) G3/G6: `.agents`, `.git` and the rule files are `"read"` in the Codex test profile; the rest stay denied."""
    b = TB.Build(tmp_path, monkeypatch)
    cx = ab.resolve_test_runner(b.w.cfg, b.root, b.ws, "w1", os.environ)
    assert str(b.ws / ".codex") in cx["deny"]  # control
    assert str(b.ws / ".git") not in cx["deny"] and str(b.ws / "AGENTS.md") not in cx["deny"]
    table = next(i for i in ab.test_overrides(cx, b.ws) if ".filesystem=" in i)
    for name in (".agents", ".git", "AGENTS.md", "CLAUDE.md", "GEMINI.md"):
        assert f'{cb.toml_string(str(b.ws / name))}="read"' in table


def test_run_command_never_goes_async_within_the_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(c) G1: `WaitMsBeforeAsync` below the role's turn timeout is denied (derived, no new knob)."""
    ws = tmp_path / "ws"
    ws.mkdir()
    cmd = {"prefixes": ["python -m pytest"], "flags": [], "test_roots": [["tests"]]}
    policy = {**TB.guard_policy(ws, run_command=cmd), "command_min_wait_ms": 60_000}
    ok = {"CommandLine": "python -m pytest", "WaitMsBeforeAsync": 60_000}
    assert guard.decide("run_command", ok, policy) == "python -m pytest"  # control
    with pytest.raises(guard.Denied, match="turn timeout"):
        guard.decide("run_command", {**ok, "WaitMsBeforeAsync": 500}, policy)
    w, prepared = TB.prepared_world(tmp_path / "p", monkeypatch)
    assert prepared["policy"]["command_min_wait_ms"] == w.entry["agy"]["timeout_minutes"] * 60_000


def test_agy_turn_and_startup_probe_run_contained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(d) G5: agy itself and the startup probe run through `run_contained`."""
    w = AW.World(tmp_path / "a", monkeypatch)
    assert w.turn({"calls": []}) == 0
    assert w.registry["w1"].get("last_agy_containment") in ("job_empty", "unverified")
    b = TB.Build(tmp_path / "b", monkeypatch)
    seen: list[Any] = []
    monkeypatch.setattr(ab, "SANDBOX_RUNNER", None)
    monkeypatch.setattr(cb, "startup_check", lambda *a, **k: seen.append(a[3]))
    assert b.turn() == 0, b.problems()
    assert seen and getattr(seen[0], "contained", False)
    probe = [sys.executable, "-c", "print('tok')"]
    out = seen[0](probe, env=dict(os.environ), cwd=str(tmp_path), timeout=60)
    assert out.returncode == 0 and out.stdout.strip() == "tok"


def test_test_scratch_is_emptied_after_the_cycle_and_removed_on_retire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(d) G5: the Codex scratch of the test runs keeps nothing after a cycle; retire removes the folder."""
    b = TB.Build(tmp_path, monkeypatch)
    junk: list[Path] = []

    def writer(argv: list[str], env: dict[str, str], cwd: Path, timeout: int, out: Any) -> Any:
        """TEST DOUBLE of the test step: leaves a file in its TEMP (the scratch folder)."""
        path = Path(env["TEMP"]) / "junk.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
        junk.append(path)
        return {"rc": 0, "timed_out": False, "output": "1 passed in 0.1s", "containment": "proven"}

    monkeypatch.setattr(ab, "run_test_step", writer)
    assert b.turn() == 0, b.problems()
    assert junk and not junk[0].exists()
    scratch = Path(ab.resolve_test_runner(b.w.cfg, b.root, b.ws, "w1", os.environ)["scratch"])
    assert cw.agy_retire_cleanup({**b.w.entry}, False, "w1") == []
    assert not scratch.exists()
