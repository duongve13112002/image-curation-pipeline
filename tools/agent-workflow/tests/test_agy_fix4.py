"""T-AGYBUILD fix round 4 (Codex review 4 R4-1 to R4-5): one test per reachable gap of the launch-input table in
tasks/active/T-AGYBUILD.md "Fix round 4 (review 4)". The agy CLI, the test runner and `codex --version` are labelled
doubles (fake_agy.py, the Build fixture); the venv interpreters are empty placeholder files (never run)."""

from __future__ import annotations

import importlib.util
import json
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


F3 = _load("t_agy_fix3_fix4", HERE / "test_agy_fix3.py")
# ONE module set: `F3.gated` patches the modules its own fixtures loaded, so these tests use exactly those
TB = F3.TB
AW, cw, ab = TB.AW, TB.cw, TB.ab
# exact refusal phrases: pytest's tmp folders carry the test names (`test_interpreter_...`), so a bare word would
# also match a path inside an unrelated refusal
INSIDE = r"test interpreter .*lies inside the worktree"
DIFFERS = "effective policy differs from the admitted one"


def edit_codex_config(b: Any, key: str, value: Any) -> None:
    """Rewrite one `runtime` key of the fixture's Codex config (the PM-owned file, outside the workspace)."""
    data = json.loads(b.cx.config.read_text(encoding="utf-8"))
    data["runtime"][key] = value
    b.cx.config.write_text(json.dumps(data), encoding="utf-8")


def after_prepare(monkeypatch: pytest.MonkeyPatch, change: Any) -> None:
    """Run `change()` after the gate admitted the turn (prepare_turn runs after turn_gate)."""
    real = ab.prepare_turn

    def late(*a: Any, **k: Any) -> Any:
        out = real(*a, **k)
        change()
        return out

    monkeypatch.setattr(ab, "prepare_turn", late)


def venv_python(b: Any) -> Path:
    return Path(ab.codex().venv_layout(b.cx.venv_dir)[1])


def pin_started(run: dict[str, Any]) -> bool:
    """T-AGYBUILD2 D5: one recorded host start is the pinned base (`Build`'s default pin) under `-B -I -S`."""
    pin = os.path.normcase(os.path.realpath(sys._base_executable))
    return os.path.normcase(run["argv"][0]) == pin and run["argv"][1:4] == ["-B", "-I", "-S"]


def assert_pin_launches(b: Any) -> None:
    """Every host start was the pin, and no workspace path is on its PATH (the planted file is never loaded)."""
    assert b.runs, b.problems()
    for run in b.runs:
        assert pin_started(run), run["argv"][:4]
        items = [i for i in run["env"].get("PATH", "").split(os.pathsep) if i]
        assert not any(Path(i).resolve().is_relative_to(b.ws.resolve()) for i in items), items


# R4-1 (L3, L4) and the scratch root (L8) ------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("windows_sandbox", "unelevated"),
        ("scratch_dir", ".tmp/codex-run-2"),
        ("check_timeout_seconds", 21),  # changes only the config bytes the launch form binds
    ],
)
def test_test_cycle_refuses_launch_options_changed_after_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, value: str
) -> None:
    """R4-1: the Windows sandbox mode (an override the launch adds) or the scratch root (TEMP, TMP, caches) changed
    in the Codex config after admission gives another launch form; the test cycle refuses before any step."""
    b = TB.Build(tmp_path, monkeypatch)
    after_prepare(monkeypatch, lambda: edit_codex_config(b, key, value))
    assert b.turn() != 0
    assert DIFFERS in b.problems()
    assert b.runs == []


def test_test_cycle_refuses_a_prefix_that_differs_from_the_admitted_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R4-1: the digest binds the launch prefix itself, not a key subset: an override list that changed after
    admission with every config byte the same (TEST SEAM: `test_overrides` drops network-off) is refused."""
    b = TB.Build(tmp_path, monkeypatch)
    real = ab.test_overrides

    def drop_network() -> None:
        monkeypatch.setattr(ab, "test_overrides", lambda cx, wt: real(cx, wt)[:-1])

    after_prepare(monkeypatch, drop_network)
    assert b.turn() != 0
    assert DIFFERS in b.problems()
    assert b.runs == []


def test_steps_launch_the_admitted_prefix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """R4-1: every test step launches exactly the prefix (with `windows.sandbox`) the digest was computed from."""
    b = TB.Build(tmp_path, monkeypatch)
    assert b.turn() == 0, b.problems()  # control
    argv = b.runs[0]["argv"]
    assert 'windows.sandbox="elevated"' in argv


# R4-2 (L7) ------------------------------------------------------------------------------------------------------
def test_interpreter_whose_launcher_target_is_in_the_workspace_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R4-2, retargeted by T-AGYBUILD2 D5 (the attack stays): the venv's launcher target (`pyvenv.cfg` `home`)
    names a builder-written interpreter in the workspace. The planted file is never started unsandboxed: every
    step starts the pin `-B -I -S`, and no workspace item reaches the limiter's argv head or PATH."""
    b = TB.Build(tmp_path, monkeypatch)
    planted = b.ws / "planted-python"
    planted.mkdir()
    (planted / venv_python(b).name).write_bytes(b"builder bytes")
    (b.cx.venv_dir / "pyvenv.cfg").write_text(f"home = {planted}\n", encoding="utf-8")
    assert b.turn() == 0, b.problems()
    assert_pin_launches(b)


def test_interpreter_entry_linked_into_the_workspace_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R4-2, retargeted by T-AGYBUILD2 D5 (the attack stays): the venv's interpreter folder (`Scripts` / `bin`) is a
    junction into the workspace, so its python entry is builder-written. It is refused, or never started outside
    the sandbox: every step the host starts is the pin."""
    b = TB.Build(tmp_path, monkeypatch)
    entry = venv_python(b)
    folder = entry.parent
    target = b.ws / "evil-scripts"
    target.mkdir()
    (target / entry.name).write_text("", encoding="utf-8")
    for child in folder.iterdir():
        child.unlink()
    folder.rmdir()
    TB.make_junction(folder, target)
    try:
        rc = b.turn()
    except SystemExit:
        return  # refused at admission: nothing started
    if rc == 0:
        assert_pin_launches(b)
    else:
        assert not b.runs or all(pin_started(r) for r in b.runs), b.runs


def test_interpreter_changed_after_admission_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R4-2, retargeted by T-AGYBUILD2 D5: the venv's `pyvenv.cfg` is no launch input any more. A launcher target
    rewritten after the gate (to a folder outside the workspace) changes nothing: the step still starts the
    admitted pin, never the new `home`."""
    b = TB.Build(tmp_path, monkeypatch)
    other = tmp_path / "other-python"
    other.mkdir()
    (other / venv_python(b).name).write_bytes(b"placeholder")
    cfg = b.cx.venv_dir / "pyvenv.cfg"
    after_prepare(monkeypatch, lambda: cfg.write_text(f"home = {other}\n", encoding="utf-8"))
    assert b.turn() == 0, b.problems()
    pin = os.path.realpath(sys._base_executable)
    assert os.path.normcase(b.runs[0]["argv"][0]) == os.path.normcase(pin)
    assert_pin_launches(b)


def test_interpreter_changed_between_steps_is_refused_before_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R4-2, retargeted by T-AGYBUILD2 D5 (the attack stays): a launcher target rewritten after the first step
    (to another interpreter) is never started: the second step starts the same admitted pin."""
    b = TB.Build(tmp_path, monkeypatch)
    b.w.entry["tests"] = [b.test_argv, b.test_argv]
    other = tmp_path / "other-python"
    other.mkdir()
    (other / venv_python(b).name).write_bytes(b"placeholder")  # round 5 (R5-2), never run
    real = ab.run_test_step

    def then_change(*a: Any, **k: Any) -> Any:
        out = real(*a, **k)
        (b.cx.venv_dir / "pyvenv.cfg").write_text(f"home = {other}\n", encoding="utf-8")
        return out

    monkeypatch.setattr(ab, "run_test_step", then_change)
    assert b.turn() == 0, b.problems()
    assert len(b.runs) == 2
    assert_pin_launches(b)


# R4-3 (L6) ------------------------------------------------------------------------------------------------------
def test_sibling_listing_root_metadata_denial_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R4-3: a metadata access error on the listing root is no absence; only FileNotFoundError is."""
    root = tmp_path / "main"
    base = root / ".tmp" / "worktrees"
    base.mkdir(parents=True)
    real = os.lstat

    def denied(path: Any, *a: Any, **k: Any) -> Any:
        if os.path.normcase(os.fspath(path)) == os.path.normcase(str(base)):
            raise PermissionError(13, "TEST DOUBLE: access denied", str(path))
        return real(path, *a, **k)

    monkeypatch.setattr(os, "lstat", denied)
    with pytest.raises(SystemExit, match="worktree"):
        ab.worktree_secrets(root)


# R4-4 (L11) -----------------------------------------------------------------------------------------------------
def test_non_string_state_is_malformed_and_not_aggregated() -> None:
    """R4-4: a step whose state is a list or an object is recorded as malformed (no TypeError), and no malformed
    tool row is aggregated for receipt binding."""
    info = {"name": "read_file", "parameters": {"Path": "x"}}
    for state in ([], {"a": 1}):
        step = F3._step("tool", 7, tool_name="read_file", tool_info=info, state=state)
        parsed = ab.parse_stream(F3._stream(step))
        assert parsed["malformed"], state
        assert 7 not in parsed["steps"]
        problems, _, _ = ab.judge(0, parsed, None)
        assert any("malformed" in p for p in problems)
    extra = F3._step("tool", 8, tool_name="read_file", tool_info=info, surprise=1)
    assert 8 not in ab.parse_stream(F3._stream(extra))["steps"]


# R4-5 (L2, L5) --------------------------------------------------------------------------------------------------
def add_worktree(root: Path, name: str) -> Path:
    """TEST FIXTURE: a second linked worktree registered as `git worktree add` does, with its canary."""
    ws = root / ".tmp" / "worktrees" / name
    admin = root / ".git" / "worktrees" / name
    admin.mkdir(parents=True)
    (ws / ".secrets").mkdir(parents=True)
    (ws / ".secrets" / "README.md").write_text("tracked readme", encoding="utf-8")
    (ws / ".git").write_text(f"gitdir: {admin.as_posix()}\n", encoding="utf-8")
    (admin / "gitdir").write_text((ws / ".git").as_posix() + "\n", encoding="utf-8")
    return ws


def test_digest_is_the_same_in_every_managed_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R4-5: with the launcher in the main checkout, one measurement covers every PM-managed worktree: switching
    the workspace between two present worktrees, or adding a third, leaves the digest unchanged."""
    b = TB.Build(tmp_path, monkeypatch)
    ag = b.w.entry["agy"]
    assert ab.main_checkout(b.root) == b.root  # the launcher runs in the main checkout
    other = add_worktree(b.root, "ws2")

    def digest(ws: Path) -> str:
        return str(
            ab.gate_snapshot(b.w.cfg, b.root, {"agy": {**ag, "workspace": str(ws)}}, os.environ)[1]
        )

    first = digest(b.ws)
    assert digest(other) == first
    add_worktree(b.root, "ws3")
    assert digest(b.ws) == first
