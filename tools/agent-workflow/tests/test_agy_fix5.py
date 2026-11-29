"""T-AGYBUILD fix round 5 (Codex review 5 R5-1 to R5-5): one test per reachable gap of the table in
tasks/active/T-AGYBUILD.md "Fix round 5 (review 5)" (rows X1-X5, X8, X10, X11). The agy CLI, the test runner,
`codex --version` and the Win32 process calls are labelled doubles; the venv and base interpreters are placeholder
files (never run)."""

from __future__ import annotations

import errno
import importlib.util
import os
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


# ONE module set (see test_agy_fix4.py): the fixtures patch the modules they loaded themselves
F4 = _load("t_agy_fix4_fix5", HERE / "test_agy_fix4.py")
F3, TB = F4.F3, F4.TB
AW, cw, ab = TB.AW, TB.cw, TB.ab
TP = _load("t_agy_probe_fix5", HERE / "test_agy_probe.py")
probe, guard = TP.probe, TP.guard
win_only = pytest.mark.skipif(
    os.name != "nt", reason="the Windows venv redirector starts home's interpreter"
)


def runner(b: Any) -> dict[str, Any]:
    return dict(ab.resolve_test_runner(b.w.cfg, b.root, b.ws, "w1", os.environ))


def digest(b: Any) -> str:
    return str(ab.gate_snapshot(b.w.cfg, b.root, {"agy": b.w.entry["agy"]}, os.environ)[1])


# R5-1 (X1) ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("row", ["inert-deny", "sibling-write"])
def test_digest_binds_every_row_of_the_sent_filesystem_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, row: str
) -> None:
    """R5-1: the digest hashes the filesystem table exactly as sent. One extra deny row in the sent item (the cx
    arrays unchanged; TEST SEAM `test_overrides`), or a sibling's `.secrets` row turned from `deny` to `write`
    (only `deny` rows of listed siblings are normalized), gives another digest."""
    b = TB.Build(tmp_path, monkeypatch)
    first = digest(b)
    sibling = f"{ab.codex().toml_string(str(b.ws / '.secrets'))}="
    real = ab.test_overrides

    def edit(item: str) -> str:
        if row == "inert-deny":
            return item[:-1] + f',{ab.codex().toml_string(str(tmp_path / "inert"))}="deny"}}'
        assert item.count(sibling + '"deny"') == 1  # the sibling row is in the sent table
        return item.replace(sibling + '"deny"', sibling + '"write"')

    def changed(cx: Any, wt: Any) -> list[str]:
        return [edit(i) if ".filesystem=" in i else i for i in real(cx, wt)]

    monkeypatch.setattr(ab, "test_overrides", changed)
    assert digest(b) != first


# R5-2 (X2, X3) --------------------------------------------------------------------------------------------------
@win_only
def test_base_interpreter_bytes_replaced_after_admission_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R5-2: the venv redirector starts `home\\python.exe` (experiment, task file): its bytes are part of the admitted
    launch form. Replaced after the gate, the cycle refuses before any step."""
    # T-AGYBUILD2 D5: no redirector starts the base any more; the pinned base itself is started, and its bytes
    # replaced after the gate stop the cycle at the pins recheck before any step
    exe = B2().fake_base(tmp_path)
    b = TB.Build(tmp_path, monkeypatch, base=exe)
    F4.after_prepare(monkeypatch, lambda: exe.write_bytes(b"placeholder base interpreter B"))
    assert b.turn() != 0
    assert "re-measure the pins" in b.problems() and not b.runs, b.problems()
    assert b.runs == []


@win_only
def test_base_interpreter_must_be_a_regular_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R5-2, retargeted by T-AGYBUILD2 D5: the base the host starts is the interpreter pin itself (no redirector);
    a pin that is no regular file (a folder in its place) refuses the turn before anything starts."""

    def damage(b: Any, exe: Path) -> None:
        exe.unlink()
        exe.mkdir()

    assert "not a regular file" in B2().refused_turn(tmp_path, monkeypatch, damage)


@win_only
def test_base_interpreter_linked_into_the_workspace_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R5-2, retargeted by T-AGYBUILD2 D5 (the attack stays): the pinned base's file, outside the workspace, is
    replaced by a link to builder bytes in the workspace: the turn refuses (link on the pin path)."""

    def damage(b: Any, exe: Path) -> None:
        planted = b.ws / "planted.exe"
        planted.write_bytes(b"builder bytes")
        exe.unlink()
        try:
            os.symlink(planted, exe)
        except OSError:
            pytest.skip("this host cannot create a file symlink (Windows without the privilege)")

    assert "link" in B2().refused_turn(tmp_path, monkeypatch, damage)


# X4 -------------------------------------------------------------------------------------------------------------
def test_pyvenv_cfg_beside_the_interpreter_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """X4, retargeted by T-AGYBUILD2 D5 (the attack stays): a `pyvenv.cfg` beside an executable is read at its
    start (CPython 3.12 `Lib/site.py:517-524`, getpath). Beside the venv interpreter it is never loaded outside
    the sandbox (the host starts the pin `-B -I -S`); beside the pinned base it refuses the turn."""
    b = TB.Build(tmp_path, monkeypatch)
    entry = F4.venv_python(b)
    (entry.parent / "pyvenv.cfg").write_text("home = elsewhere\n", encoding="utf-8")
    assert b.turn() == 0, b.problems()
    F4.assert_pin_launches(b)

    def damage(b: Any, exe: Path) -> None:
        (exe.parent / "pyvenv.cfg").write_text("home = elsewhere\n", encoding="utf-8")

    (tmp_path / "pin").mkdir()
    assert "pyvenv.cfg" in B2().refused_turn(tmp_path / "pin", monkeypatch, damage)


def B2() -> Any:
    """The T-AGYBUILD2 helpers (`fake_base`, `refused_turn`), loaded once."""
    if "b2" not in _B2:
        _B2["b2"] = _load("t_agy_build2_for5", HERE / "test_agy_build2.py")
    return _B2["b2"]


_B2: dict[str, Any] = {}


# X5 -------------------------------------------------------------------------------------------------------------
def test_codex_binding_changed_between_steps_is_refused_before_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """X5: the Codex executable and config are re-checked just before every launch, not once per cycle: the
    config (PM-owned, outside the workspace) rewritten after step 1 stops the cycle before step 2."""
    b = TB.Build(tmp_path, monkeypatch)
    b.w.entry["tests"] = [b.test_argv, b.test_argv]
    real = ab.run_test_step

    def then_change(*a: Any, **k: Any) -> Any:
        out = real(*a, **k)
        F4.edit_codex_config(b, "check_timeout_seconds", 21)
        return out

    monkeypatch.setattr(ab, "run_test_step", then_change)
    assert b.turn() != 0
    assert len(b.runs) == 1
    assert "Codex executable or config changed after admission" in b.problems()


def test_steps_launch_exactly_the_admitted_prefix_and_interpreter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R4-1 control, strengthened (review 5): the step argv is the admitted interpreter entry, the root limiter
    and the WHOLE prefix the runner resolves, element by element, then the PM test."""
    b = TB.Build(tmp_path, monkeypatch)
    assert b.turn() == 0, b.problems()
    argv = b.runs[0]["argv"]
    cx = runner(b)
    prefix = ab.sandbox_prefix(cx, b.ws)
    # T-AGYBUILD2 D5: the admitted interpreter is the pin (the real base here), started `-B -I -S`
    pin = os.path.realpath(sys._base_executable)
    assert os.path.normcase(argv[0]) == os.path.normcase(pin)
    assert argv[1:6] == ["-B", "-I", "-S", str(b.root.joinpath(*ab.TEST_SLOT)), "--"]
    assert argv[6 : 6 + len(prefix)] == prefix
    assert argv[6 + len(prefix) :] == ["--", *b.test_argv]


# R5-3 (X8) ------------------------------------------------------------------------------------------------------
def test_capture_cases_drive_prompt_coverage_and_denial_checks() -> None:
    """R5-3: one case list builds the capture prompt, covers every guard tool and names the denied tools the
    stream scan checks, so a prompt-following job measures `edit_file` and `update_steps` too."""
    cases = getattr(probe, "CAPTURE_CASES", ())
    assert {tool for tool, _, _ in cases} == set(guard.TOOL_ARGS)
    for _, text, _ in cases:
        assert text in probe.CAPTURE_PROMPT
    steps = {
        i: {"tool": tool, "states": ["DONE"], "errors": []}
        for i, (tool, _, _) in enumerate(cases, 1)
    }
    ran = probe.capture_denied_ran({"steps": steps})
    assert sorted(ran) == sorted(t for t, _, d in cases if d == "deny")
    assert {"edit_file", "update_steps", "write_file", "run_command"} <= set(ran)


def test_capture_refuses_before_the_job_when_a_guard_tool_has_no_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R5-3: a guard tool without a capture case is refused before any live job (no exit 5 after the fact)."""
    monkeypatch.setattr(probe, "CAPTURE_CASES", probe.CAPTURE_CASES[:-1])
    with pytest.raises(SystemExit, match="no capture case"):
        probe.require_capture_cases(guard)


# R5-4 (X10) -----------------------------------------------------------------------------------------------------
def test_hookfail_rules_are_the_read_only_worker_policy(tmp_path: Path) -> None:
    """R5-4: with its hook broken on purpose, `hookfail` carries the complete read-only worker deny policy: edits,
    writes, commands and every unguarded tool denied, like a read-only worker turn."""
    cfg = TP.ab.load_agy_config()
    _, root = TP.worktree_root(tmp_path)
    ws = root / ".tmp" / "T" / "ws"
    tools = {
        "read_file": True,
        "write_file": False,
        "edit_file": False,
        "run_command": {"prefixes": []},
    }
    worker = {"agy": {"workspace": str(ws), "tools": tools}}
    expected = TP.ab.session_settings(worker, root, cfg)["permissions"]
    perms = probe.hookfail_settings(ws, root, cfg)["permissions"]
    assert set(expected["deny"]) <= set(perms["deny"])
    assert perms == expected


# R5-5 (X11) -----------------------------------------------------------------------------------------------------
class Kernel32Double:
    """TEST DOUBLE of the three kernel32 calls `pid_state` makes."""

    def __init__(self, handle: int, code: int | None) -> None:
        self.handle, self.code, self.closed = handle, code, 0

    def OpenProcess(self, *_a: Any) -> int:  # noqa: N802
        return self.handle

    def GetExitCodeProcess(self, _h: Any, ref: Any) -> int:  # noqa: N802
        if self.code is None:
            return 0
        ref._obj.value = self.code
        return 1

    def CloseHandle(self, _h: Any) -> int:  # noqa: N802
        self.closed += 1
        return 1


@pytest.mark.parametrize(
    ("handle", "code", "error", "expected"),
    [
        (0, None, 5, "unknown"),  # ERROR_ACCESS_DENIED: a query failure, never an exit
        (0, None, 87, "exited"),  # ERROR_INVALID_PARAMETER: no such process
        (7, None, 0, "unknown"),  # opened, exit code unreadable
        (7, 259, 0, "alive"),  # STILL_ACTIVE
        (7, 0, 0, "exited"),
    ],
)
def test_pid_state_distinguishes_a_failed_query_from_an_exit(
    monkeypatch: pytest.MonkeyPatch, handle: int, code: int | None, error: int, expected: str
) -> None:
    """R5-5: `tasklist` access denied (review 5, a restricted token) read as "dead"; the query now says `unknown`."""

    def tasklist_denied(*_a: Any, **_k: Any) -> Any:
        """TEST DOUBLE of review 5's measured tasklist reply."""
        return probe.subprocess.CompletedProcess([], 1, "", "ERROR: Access denied\n")

    monkeypatch.setattr(probe.subprocess, "run", tasklist_denied)
    state = getattr(probe, "pid_state", None)
    if state is None:  # the bytes before round 5 only had the boolean
        got = "alive" if probe.pid_alive(1234) else "exited"
    else:
        # posix=False: the Windows branch on every host (the cases are Win32 replies; T-CIFIX-1129)
        got = state(1234, Kernel32Double(handle, code), lambda: error, posix=False)
    assert got == expected


def test_pid_state_posix_query_error_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    """R5-5 (POSIX branch): only ESRCH is an exit; EPERM is a live process; any other error is unknown."""
    if not hasattr(probe, "pid_state"):
        pytest.fail("no pid_state")

    def kill(_pid: int, _sig: int) -> None:
        raise OSError(errno.EIO, "TEST DOUBLE")

    monkeypatch.setattr(probe.os, "kill", kill)
    assert probe.pid_state(1234, posix=True) == "unknown"
    monkeypatch.setattr(probe.os, "kill", lambda *_a: (_ for _ in ()).throw(ProcessLookupError()))
    assert probe.pid_state(1234, posix=True) == "exited"
    monkeypatch.setattr(probe.os, "kill", lambda *_a: (_ for _ in ()).throw(PermissionError()))
    assert probe.pid_state(1234, posix=True) == "alive"


def test_hookfail_with_an_unverified_hook_process_refuses_its_teardown() -> None:
    """R5-5: a recorded hook PID whose state is unknown makes the run exit 6 (teardown unverified), even when the
    read was attempted and blocked."""
    unverified = probe.hookfail_exit(False, ["read_file:ERROR"], unverified=[1234])
    assert unverified == probe.EXIT_UNVERIFIED
    assert probe.hookfail_exit(False, ["read_file:ERROR"], unverified=[]) == 0
    assert probe.hookfail_exit(True, ["read_file:DONE"], unverified=[1234]) == probe.EXIT_FAIL_OPEN
