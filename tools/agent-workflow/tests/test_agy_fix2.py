"""T-AGYBUILD fix round 2 (Codex review 2 R2-1 to R2-8, open F5/F6/G1/G6): one test per reachable site of the
re-audit in tasks/active/T-AGYBUILD.md "Fix round 2 (review 2)". The agy CLI, the test runner and `codex --version`
are labelled doubles (fake_agy.py, the Build fixture); the Windows Job tests use real Win32 calls on tiny Python
children. Matrix evidence files are labelled placeholders written by `write_matrix_record` (no live run)."""

from __future__ import annotations

import argparse
import importlib.util
import inspect
import json
import os
import subprocess
import sys
import time
import tomllib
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


TB = _load("t_agy_build_fix2", HERE / "test_agy_build.py")
AW, cw, ab, cb, guard = TB.AW, TB.cw, TB.ab, TB.cb, TB.guard
CONV = AW.CONV
WINDOWS = os.name == "nt"
win_only = pytest.mark.skipif(not WINDOWS, reason="Job Objects and junctions are Windows-only")


def old_record(w: Any) -> Path:
    """The round-1 record shape: hashes, version and one passing H7b row (what review 2 showed was admitted)."""
    files = {**ab.MATRIX_FILES, "agy_profiles.json": w.config}
    version = subprocess.run([sys.executable, "--version"], capture_output=True, text=True)
    data = {
        "tool_sha256": {k: ab._sha256(Path(p)) for k, p in files.items()},
        "agy_version": version.stdout.strip(),
        "cases": [{"id": "H7b", "result": "pass", "evidence": "runs/matrix/h7b.log"}],
    }
    path = w.root.joinpath(*w.cfg["matrix_record"].split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def gate_args(tmp_path: Path, cmd: str = "start") -> argparse.Namespace:
    tests = tmp_path / "tests.json"
    tests.write_text(json.dumps([TB.pm_test_argv(tmp_path)]), encoding="utf-8")
    return argparse.Namespace(name="w1", cmd=cmd, tests_file=str(tests))


# D trust inputs (R2-1, R2-2) -----------------------------------------------------------------------------------
def test_matrix_record_needs_every_case_once_and_the_measured_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-1: an H7b-only record is refused; the complete record passes; a duplicate, unknown or missing id, another
    host, a changed Codex config, an unmeasured role, changed evidence or a hard-linked record are refused."""
    b = TB.Build(tmp_path, monkeypatch, matrix=False)
    monkeypatch.setattr(ab, "check_version", lambda *_a, **_k: None)
    args = gate_args(tmp_path)
    old_record(b.w)
    with pytest.raises(SystemExit, match="matrix_record"):
        cw.agy_gates(args, b.w.entry["agy"])
    record = TB.write_matrix_record(b.w)
    assert cw.agy_gates(args, b.w.entry["agy"]) is not None  # control
    good = json.loads(record.read_text(encoding="utf-8"))
    cases = good["cases"]
    bad = [
        {**good, "cases": [*cases, cases[0]]},
        {**good, "cases": [*cases, {**cases[0], "id": "H99"}]},
        {**good, "cases": cases[1:]},
        {**good, "host": {**good["host"], "node": good["host"]["node"] + "x"}},
        {**good, "codex": {**good["codex"], "config_sha256": "0" * 64}},
        {**good, "roles": ["agy-review"]},
        {**good, "cases": [{**cases[0], "evidence_sha256": "0" * 64}, *cases[1:]]},
        {**good, "cases": [{**cases[0], "evidence": "x/../runs/a.log"}, *cases[1:]]},
    ]
    for data in bad:
        record.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(SystemExit, match="matrix_record"):
            cw.agy_gates(args, b.w.entry["agy"])
    record.write_text(json.dumps(good), encoding="utf-8")
    os.link(record, record.with_name("second-link.json"))
    with pytest.raises(SystemExit, match="single-link"):
        cw.agy_gates(args, b.w.entry["agy"])


def test_every_turn_repeats_the_builder_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-1: the auto-fix recursion re-checks the matrix record (two turns, two checks)."""
    b = TB.Build(tmp_path, monkeypatch, agy={"auto_fix_turns": 1}, rc=1, output="1 failed in 0.1s")
    seen: list[int] = []
    real = getattr(ab, "check_matrix_record", None)

    def counting(*a: Any, **k: Any) -> Any:
        seen.append(1)
        return real(*a, **k) if real else None

    monkeypatch.setattr(ab, "check_matrix_record", counting, raising=False)
    b.turn()
    assert len(seen) == 2


def test_builder_turn_without_a_test_set_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-2: an existing edit-capable entry without a PM test set (from before F1) never runs a turn."""
    b = TB.Build(tmp_path, monkeypatch)
    b.w.entry.pop("tests")
    with pytest.raises(SystemExit, match="test set"):
        b.turn()
    assert b.w.registry["w1"]["status"] == "error refused"


def test_workspace_holding_a_pm_owned_path_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-2: a workspace that contains the matrix record (here `.tmp/pm-state`) is never admitted."""
    w = AW.World(tmp_path, monkeypatch)
    ws = w.root / ".tmp" / "pm-state"
    ws.mkdir(parents=True, exist_ok=True)  # T-AGYBUILD2: World's pins file already lives there
    ab.preflight(w.entry, w.root, w.root / ".tmp" / "cli-jobs")  # control
    with pytest.raises(SystemExit, match="PM-owned"):
        ab.preflight({"agy": {**w.entry["agy"], "workspace": str(ws)}}, w.root, w.root / "jobs")


def test_workspace_inside_another_checkout_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G6: a folder of a nested checkout (`<root>/other` holds `.git`) is no admitted workspace."""
    w = AW.World(tmp_path, monkeypatch)
    sub = w.root / "other" / "sub"
    sub.mkdir(parents=True)
    (w.root / "other" / ".git").mkdir()
    with pytest.raises(SystemExit, match="another checkout"):
        ab.preflight({"agy": {**w.entry["agy"], "workspace": str(sub)}}, w.root, w.root / "jobs")


# C containment (R2-3) ------------------------------------------------------------------------------------------
def marker_child(tmp_path: Path) -> tuple[list[str], Path]:
    marker = tmp_path / "ran.txt"
    script = tmp_path / "child.py"
    script.write_text(f"open({str(marker)!r}, 'w').write('ran')\n", encoding="utf-8")
    return [sys.executable, "-B", "-I", str(script)], marker


def small_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT")}


@win_only
def test_assignment_failure_never_runs_the_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-3/F7, PM decision (c): a real Win32 refusal of the Job at creation (the job list holds an event handle,
    not a Job) leaves no process and no payload code ran; the later-assignment call is never made."""
    import ctypes
    from ctypes import wintypes

    argv, marker = marker_child(tmp_path)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    k32.CreateEventW.restype = wintypes.HANDLE
    event = k32.CreateEventW(None, True, False, None)
    assert event
    real_k32, real_handle = ab._win_job()
    real_k32.CloseHandle(real_handle)
    monkeypatch.setattr(ab, "_win_job", lambda: (real_k32, event))  # the drain closes the event

    def assigned(*_: Any) -> None:
        raise AssertionError("membership must come from creation, never from a later assignment")

    monkeypatch.setattr(ab, "_win_assign", assigned, raising=False)
    with pytest.raises(OSError, match="CreateProcessW"):
        ab.run_contained(argv, small_env(), tmp_path, 30, subprocess.DEVNULL, subprocess.DEVNULL)
    time.sleep(0.5)
    assert not marker.exists()


@win_only
def test_child_is_a_job_member_from_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PM decision (c): the child is in the Job before it is resumed (IsProcessInJob on the suspended child, real
    Win32), with no AssignProcessToJobObject call; it then runs to completion and the Job drains."""
    import ctypes
    from ctypes import wintypes

    argv, marker = marker_child(tmp_path)
    seen: list[bool] = []
    real_job, real_resume = ab._win_job, ab._win_resume
    jobs: list[Any] = []

    def recording_job() -> Any:
        jobs.append(real_job())
        return jobs[-1]

    def checked_resume(child: Any) -> None:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
        k32.IsProcessInJob.argtypes = [
            wintypes.HANDLE,
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.BOOL),
        ]
        member = wintypes.BOOL()
        assert k32.IsProcessInJob(child._handle, jobs[0][1], ctypes.byref(member))
        seen.append(bool(member.value) and child.poll() is None and not marker.exists())
        real_resume(child)

    def assigned(*_: Any) -> None:
        raise AssertionError("membership must come from creation, never from a later assignment")

    monkeypatch.setattr(ab, "_win_job", recording_job)
    monkeypatch.setattr(ab, "_win_resume", checked_resume)
    monkeypatch.setattr(ab, "_win_assign", assigned, raising=False)
    rc, timed_out, state = ab.run_contained(
        argv, small_env(), tmp_path, 60, subprocess.DEVNULL, subprocess.DEVNULL
    )
    assert seen == [True] and (rc, timed_out, state) == (0, False, "job_empty") and marker.exists()


@win_only
def test_interrupt_before_resume_leaves_no_suspended_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-3: an interrupt between creation and resume kills the suspended child (round 1 caught OSError only)."""
    argv, marker = marker_child(tmp_path)
    started: list[Any] = []

    def interrupted(child: Any) -> None:
        started.append(child)  # the real suspended child, recorded before the interrupt
        raise KeyboardInterrupt

    monkeypatch.setattr(ab, "_win_resume", interrupted)
    with pytest.raises(KeyboardInterrupt):
        ab.run_contained(argv, small_env(), tmp_path, 30, None, None)
    assert started and hasattr(started[0], "returncode")
    # run_contained waited for it and closed its handles: it ended (killed by the Job), and never ran
    assert started[0].returncode is not None and not marker.exists()


@win_only
def test_startup_probe_containment_is_not_discarded(tmp_path: Path) -> None:
    """R2-3: a probe that leaves a survivor in the Job is refused, never reported as a normal result."""
    script = tmp_path / "spawn.py"
    script.write_text(
        "import subprocess, sys\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n",
        encoding="utf-8",
    )
    run = ab.contained_runner(tmp_path / "probe", tmp_path)
    with pytest.raises(OSError, match="containment"):
        run([sys.executable, "-B", str(script)], env=small_env(), cwd=str(tmp_path), timeout=60)


def test_agy_turn_containment_is_a_decision_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-3: survivors agy leaves in its Job fail the turn."""
    w = AW.World(tmp_path, monkeypatch)
    real = ab.run_contained

    def leaky(*a: Any, **k: Any) -> Any:
        rc, timed_out, _ = real(*a, **k)
        return rc, timed_out, "survivors_killed"

    monkeypatch.setattr(ab, "run_contained", leaky)
    assert w.turn({"calls": []}) == 1
    assert any("containment" in p for p in w.registry["w1"]["last_problems"])


def test_builder_is_refused_before_launch_where_containment_is_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-3: a file-editing role on a platform without verified containment never launches agy or a test."""
    b = TB.Build(tmp_path, monkeypatch)
    monkeypatch.setattr(ab, "CONTAINED_PLATFORMS", (), raising=False)
    with pytest.raises(SystemExit, match="containment"):
        b.turn()
    assert b.runs == [] and not Path(str(b.w.script) + ".argv.json").exists()


# F effective timeout (R2-4) ------------------------------------------------------------------------------------
def test_async_minimum_follows_the_effective_send_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-4: a `send --timeout-minutes 90` turn writes a 90-minute async minimum, not the stored role value."""
    w = AW.World(tmp_path, monkeypatch)
    w.script.write_text(json.dumps({"calls": []}), encoding="utf-8")
    cw.run_agy_turn("w1", {**w.entry, "_usage": {}}, "Reply in English. brief", 90, 1)
    policy = json.loads((cw.JOBS / "w1" / "001.guard" / "policy.json").read_text(encoding="utf-8"))
    assert policy["command_min_wait_ms"] == 90 * 60_000


# G sandbox table (R2-5) ----------------------------------------------------------------------------------------
def test_read_entries_are_absolute_approved_paths_only(tmp_path: Path) -> None:
    """R2-5: a relative `"read"` entry is refused; an absolute one only when the caller approved it."""
    absolute = str(tmp_path / ".git")
    item = f'permissions.p.filesystem={{{cb.toml_string(".git")}="read"}}'
    with pytest.raises(SystemExit, match="refused"):
        cb.check_override(item)
    approved = f'permissions.p.filesystem={{{cb.toml_string(absolute)}="read"}}'
    with pytest.raises(SystemExit, match="refused"):
        cb.check_override(approved)
    assert cb.check_override(approved, (), None, [absolute])[0] == "permissions.p.filesystem"


def test_explicit_deny_wins_over_a_read_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-5: a Codex config that denies `<wt>/.git` yields one valid table with `.git` denied (no duplicate key)."""
    b = TB.Build(tmp_path, monkeypatch)
    real = cb.resolve_worker

    def denying(*a: Any, **k: Any) -> Any:
        cx, model, effort = real(*a, **k)
        return {**cx, "deny": [*cx["deny"], str(b.ws / ".git")]}, model, effort

    monkeypatch.setattr(cb, "resolve_worker", denying)
    cx = ab.resolve_test_runner(b.w.cfg, b.root, b.ws, "w1", os.environ)
    item = next(i for i in ab.test_overrides(cx, b.ws) if ".filesystem=" in i)
    try:
        table = tomllib.loads("v = " + item.split("=", 1)[1])["v"]
    except tomllib.TOMLDecodeError:
        table = None
    assert table is not None and table[str(b.ws / ".git")] == "deny"
    assert table[str(b.ws / "AGENTS.md")] == "read"  # control


def test_limiter_keeps_an_environment_it_already_leads(monkeypatch: pytest.MonkeyPatch) -> None:
    """R2-5: the PATH the cycle hashed is the PATH the payload gets (the limiter adds nothing)."""
    slot = _load("t_test_slot_fix2", HERE.parent / "test_slot.py")
    path = os.path.dirname(sys.executable) + os.pathsep + os.environ.get("PATH", "")
    monkeypatch.setenv("PATH", path)
    assert slot._prepare(["probe-tool"])[1]["PATH"] == path


# A host I/O below agent-writable folders (R2-6, F5) ------------------------------------------------------------
@win_only
def test_finish_turn_checks_ancestors_before_any_unlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-6: `.agents` renamed and replaced by a junction during the turn: nothing behind the junction is removed."""
    w, prepared = TB.prepared_world(tmp_path, monkeypatch)
    agents = w.ws / ".agents"
    moved = w.ws / "moved"
    os.chmod(prepared["hooks_path"], 0o600)
    agents.rename(moved)
    outside = tmp_path / "outside"
    (outside / "agy").mkdir(parents=True)
    (outside / "hooks.json").write_text("x", encoding="utf-8")
    (outside / "agy" / "keep.txt").write_text("keep", encoding="utf-8")
    TB.make_junction(agents, outside)
    try:
        problems = ab.finish_turn(prepared)
        assert (outside / "hooks.json").exists() and (outside / "agy" / "keep.txt").exists()
        assert any("replaced" in p for p in problems)
    finally:
        os.rmdir(agents)


@win_only
def test_linked_scratch_tmp_is_never_exported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-6: test code that replaces the scratch `tmp` with a junction never gets TEMP through it."""
    b = TB.Build(tmp_path, monkeypatch)
    cx = ab.resolve_test_runner(b.w.cfg, b.root, b.ws, "w1", os.environ)
    worker = {"codex": cx, "cwd": str(b.ws)}
    tmp = Path(cb.child_env(worker, os.environ, b.root)["TEMP"])  # control: created plain
    tmp.rmdir()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    TB.make_junction(tmp, outside)
    try:
        with pytest.raises(SystemExit, match="link"):
            cb.child_env(worker, os.environ, b.root)
    finally:
        os.rmdir(tmp)


def test_test_scratch_is_cleaned_after_an_exception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-6: an exception in the test cycle still empties the scratch folder."""
    b = TB.Build(tmp_path, monkeypatch)
    calls: list[bool] = []

    def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("TEST DOUBLE cycle failure")

    monkeypatch.setattr(ab, "test_cycle", boom)
    monkeypatch.setattr(cw, "agy_clean_test_scratch", lambda *a, **k: calls.append(True) or [])
    with pytest.raises(RuntimeError):
        b.turn()
    assert calls == [True]


def test_probe_folder_is_checked_before_it_is_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F5: an `agy.check_dir` inside the workspace is refused before anything is created there."""
    w = AW.World(tmp_path, monkeypatch)
    cfg = {**w.cfg, "check_dir": "ws/probe"}
    extra = (w.ws,) if len(inspect.signature(ab.fresh_check_dir).parameters) == 3 else ()
    try:
        ab.fresh_check_dir(w.root, cfg, *extra)
    except SystemExit:
        pass
    assert not (w.ws / "probe").exists()


# E accounting (R2-7, R2-8, F6) ---------------------------------------------------------------------------------
def test_unknown_stream_record_fails_a_successful_turn() -> None:
    """R2-7: a record outside init/step_update/result is unaccounted activity, never ignored."""
    result = {"conversation_id": CONV, "status": "SUCCESS", "response": "ok"}
    lines = [
        {"event": "init", "conversation_id": CONV},
        {"event": "telemetry", "payload": "x"},
        {"event": "result", "result": result},
    ]
    parsed = ab.parse_stream("\n".join(json.dumps(x) for x in lines))
    problems, _, _ = ab.judge(0, parsed, None)
    assert any("unaccounted" in p for p in problems)


def test_tool_error_text_is_no_account_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-8: a stop marker inside a tool step's error (a file error, no guard prefix) never stops every agy job."""
    w = AW.World(tmp_path, monkeypatch)
    marker = w.cfg["stop_markers"][0]
    real = ab.parse_stream

    def with_error(text: str) -> dict[str, Any]:
        parsed = real(text)
        step = {"tool": "read_file", "states": ["ERROR"], "params": {}}
        parsed["steps"][7] = {**step, "errors": [f"open: {marker}"]}
        return parsed  # type: ignore[no-any-return]

    monkeypatch.setattr(ab, "parse_stream", with_error)
    w.turn({"calls": []})
    assert not ab.stop_file(w.root).exists()


def test_post_receipt_after_a_denied_pre_is_a_problem() -> None:
    """R2-8: a denied call never runs, so a PostToolUse receipt for it is inconsistent."""
    path = "D:/ws/a.txt" if WINDOWS else "/ws/a.txt"
    steps = {2: {"tool": "read_file", "states": ["ERROR"], "params": {"Path": path}, "errors": []}}
    parsed = {"steps": steps, "results": [], "other": [], "conversations": {CONV}, "untyped": []}
    row = {"step": 2, "conversation_id": CONV, "tool": "read_file", "binding": path}
    receipts = [{**row, "event": "pre", "decision": "deny", "reason": "x"}]
    receipts.append({**row, "event": "post", "decision": "allow"})
    problems, _ = ab.verify(parsed, receipts, CONV)
    assert any("denied PreToolUse" in p for p in problems)


@win_only
def test_probe_logs_are_read_bounded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """F6: the startup probe's logs are read with the bounded tail reader, never whole."""

    def whole(_self: Path) -> bytes:
        raise AssertionError("whole-file read of a probe log")

    run = ab.contained_runner(tmp_path / "probe", tmp_path)
    monkeypatch.setattr(Path, "read_bytes", whole)
    argv = [sys.executable, "-c", "print('x' * 200000)"]
    out = run(argv, env=small_env(), cwd=str(tmp_path), timeout=60)
    assert len(out.stdout.encode("utf-8")) <= ab.TAIL_BYTES


# B tool schema (G1) --------------------------------------------------------------------------------------------
def test_contradictory_write_and_nested_step_values_are_denied(tmp_path: Path) -> None:
    """G1: `Overwrite` and `Append` together, and an `update_steps` item with a nested value, are denied."""
    ws = tmp_path / "ws"
    ws.mkdir()
    policy = TB.guard_policy(ws)
    base = {"Path": str(ws / "a.txt"), "Content": "x"}
    assert guard.decide("write_file", {**base, "Append": True}, policy)  # control
    with pytest.raises(guard.Denied):
        guard.decide("write_file", {**base, "Append": True, "Overwrite": True}, policy)
    assert guard.decide("update_steps", {"steps": [{"title": "a", "done": True}]}, policy)
    with pytest.raises(guard.Denied):
        guard.decide("update_steps", {"steps": [{"title": {"nested": "x"}}]}, policy)


# PM decision (a): the `agy --version` wall bound is a validated profile value -----------------------------------
@pytest.mark.parametrize("bad", [0, 601, "60", None])
def test_version_timeout_refuses_an_invalid_or_missing_value(tmp_path: Path, bad: Any) -> None:
    path = AW.write_config(
        tmp_path / "bad.json", lambda d: d["agy"].update({"version_timeout_seconds": bad})
    )
    with pytest.raises(SystemExit, match="agy.version_timeout_seconds"):
        ab.load_agy_config(path)
    gone = AW.write_config(
        tmp_path / "gone.json", lambda d: d["agy"].pop("version_timeout_seconds")
    )
    with pytest.raises(SystemExit, match="exactly"):
        ab.load_agy_config(gone)


def test_version_timeout_override_reaches_both_version_queries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A non-default `agy.version_timeout_seconds` (7) bounds the gate's version check and the matrix record's."""
    b = TB.Build(tmp_path, monkeypatch, agy={"version_timeout_seconds": 7})
    assert ab.load_agy_config(b.w.config)["version_timeout_seconds"] == 7
    seen: list[tuple[str, Any]] = []
    real_run = subprocess.run

    def recording_run(argv: list[str], **kw: Any) -> Any:
        if argv[-1:] == ["--version"]:
            seen.append(("record", kw.get("timeout")))
        return real_run(argv, **kw)

    monkeypatch.setattr(
        ab,
        "check_version",
        # T-AGYBUILD2 L6: the gate passes the root `cwd` and the pinned `env` too
        lambda exe, tested, timeout, runner=None, cwd=None, env=None: seen.append(
            ("gate", timeout)
        ),
    )
    # TEST SEAM: cli_worker passes `query_runner(...)` to turn_gate (code review 1 F6); the record check gets the
    # recorder instead (the containment of that runner has its own tests in test_agy_review1.py)
    monkeypatch.setattr(ab, "query_runner", lambda scratch: recording_run)
    cw.agy_gates(gate_args(tmp_path), b.w.entry["agy"])
    assert ("gate", 7) in seen and ("record", 7) in seen
