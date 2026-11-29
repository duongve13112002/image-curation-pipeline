"""T-AGYBUILD2: pinned direct launch of every process the host starts before the sandbox (task file "Build").

Each test reaches its assertion on the pre-build bytes too (red-first): new functions are looked up with `getattr`,
and the pins fixture is written only when the profile has `agy.pins_file`. "weak" in a docstring = red before the
build only because the API is missing (only the new `agy.pins_file` key tests stay weak); "Control" = passes on the
pre-build bytes by design. Pin refusals are asserted through a real turn (`refused_turn`, the World turn). TEST DOUBLES (labelled): `fake_agy.py` (replays tool calls through the real
guard), the recording test-step runner and the `codex sandbox` double of `test_agy_build.Build`, the version
runners below. A fake base folder (`fake_base`) holds dummy bytes and is never executed: it is used only where no
hook runs. Tests that run a hook pin the real base interpreter of this venv (read only, never written).
"""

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


TB = _load("t_agy_build_for2", HERE / "test_agy_build.py")
AW, ab, cw = TB.AW, TB.ab, TB.cw
guard = ab.guard()
NT = os.name == "nt"
HAS_PINS = "pins_file" in getattr(ab, "AGY_KEYS", set())
BASE = Path(os.path.realpath(sys._base_executable))  # the real base interpreter (read only)
NAMED = ["pyvenv.cfg", "python312._pth", "python.exe.local", "x.manifest"]
SHAPES = ["relative", "worktree", "metachar", "space", "suffix", "companion"]


def fake_base(tmp_path: Path, name: str = "base") -> Path:
    """TEST FIXTURE: a base-interpreter folder of dummy bytes (never executed)."""
    folder = tmp_path / name
    folder.mkdir()
    exe = folder / ("python.exe" if NT else "python")
    names = [exe.name, "python312.dll", "python3.dll", "vcruntime140.dll"] if NT else [exe.name]
    for n in names:
        (folder / n).write_bytes(n.encode())
    (folder / "DLLs").mkdir()
    (folder / "Lib").mkdir()
    return exe


def outcome(run: Any) -> tuple[str, str]:
    """('rc', n) or ('exit', message) of one turn."""
    try:
        return "rc", str(run())
    except SystemExit as exc:
        return "exit", str(exc)


def refused_turn(tmp_path: Path, monkeypatch: Any, damage: Any) -> str:
    """Behavioural red-first: a builder turn on a measured fake base, `damage(build, exe)` after measurement, must
    refuse before anything starts. Pre-build bytes have no pins, so the same turn runs (`('rc', '0')`)."""
    exe = fake_base(tmp_path)
    b = TB.Build(tmp_path, monkeypatch, base=exe)
    damage(b, exe)
    kind, text = outcome(b.turn)
    assert kind == "exit", (kind, text)
    return text


def swap_pin(b: Any, path: Any) -> None:
    """Rewrite the measured pins file's interpreter path (the PM file edited by hand; absent on pre-build bytes)."""
    pins = b.root / ".tmp" / "pm-state" / "agy-pins.json"
    if pins.exists():
        data = json.loads(pins.read_text(encoding="utf-8"))
        data["interpreter"]["path"] = str(path)
        pins.write_text(json.dumps(data), encoding="utf-8")


# ---- limiter (L1): pinned base, -B -I -S, cwd = root, PATH, environment -------------------------------------


def test_limiter_argv_starts_the_pinned_base_directly(tmp_path: Path, monkeypatch: Any) -> None:
    b = TB.Build(tmp_path, monkeypatch, base=BASE)
    assert b.turn() == 0, b.problems()
    argv = b.runs[0]["argv"]
    assert os.path.normcase(argv[0]) == os.path.normcase(str(BASE))
    assert argv[1:4] == ["-B", "-I", "-S"]


def test_limiter_cwd_is_the_root_not_the_worktree(tmp_path: Path, monkeypatch: Any) -> None:
    b = TB.Build(tmp_path, monkeypatch, base=BASE)
    assert b.turn() == 0, b.problems()
    assert b.runs[0]["cwd"] == str(b.root)


def test_relative_home_and_stale_executable_never_reach_the_launch(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """R6-1, R6-3: a relative `home` with a worktree twin and a missing `executable` target: admission succeeds
    and the launch never derives from `pyvenv.cfg`."""
    b = TB.Build(tmp_path, monkeypatch, base=BASE, matrix=False)
    venv = b.cx.venv_dir
    (venv / "pyvenv.cfg").write_text(
        "home = rel\nexecutable = C:/missing/python.exe\n", encoding="utf-8"
    )
    (b.ws / "rel").mkdir()
    (b.ws / "rel" / "python.exe").write_bytes(b"twin")
    TB.write_matrix_record(b.w)
    assert b.turn() == 0, b.problems()
    assert os.path.normcase(b.runs[0]["argv"][0]) == os.path.normcase(str(BASE))


def test_limiter_path_drops_only_unsafe_items(tmp_path: Path, monkeypatch: Any) -> None:
    outside = str(tmp_path / "tools-bin")
    # Build's worktree: PATH is in the digest, so it is set before the record
    ws = tmp_path.resolve() / "root" / ".tmp" / "worktrees" / "ws"
    current = os.environ.get("PATH", "")
    monkeypatch.setenv("PATH", os.pathsep.join(["", "relbin", str(ws / "bin"), outside, current]))
    b = TB.Build(tmp_path, monkeypatch, base=BASE)
    assert b.ws == ws
    assert b.turn() == 0, b.problems()
    items = b.runs[0]["env"]["PATH"].split(os.pathsep)
    assert os.path.normcase(items[0]) == os.path.normcase(str(BASE.parent))
    assert "" not in items and "relbin" not in items
    assert all(not Path(i).is_relative_to(b.ws) for i in items if i)
    assert outside in items


def test_path_item_linked_into_the_worktree_is_dropped(tmp_path: Path) -> None:
    """Part 3 (red in `p3i.log`, fix4 `test_interpreter_entry_linked_into_the_workspace_is_refused`): a PATH item
    outside the worktree by name that reaches it through a junction (nt) or symlink is dropped like a lexical one."""
    wt = tmp_path / "wt"
    (wt / "bin").mkdir(parents=True)
    linked, outside = tmp_path / "linked-bin", tmp_path / "tools-bin"
    outside.mkdir()
    if NT:
        import _winapi

        _winapi.CreateJunction(str(wt / "bin"), str(linked))
    else:
        linked.symlink_to(wt / "bin", target_is_directory=True)
    try:
        env = ab.pinned_env({"PATH": os.pathsep.join([str(linked), str(outside)])}, wt)
        assert env["PATH"].split(os.pathsep) == [str(outside)]
    finally:
        os.rmdir(linked) if NT else linked.unlink()  # the link itself, never recursed


def test_launcher_variables_never_reach_the_limiter(tmp_path: Path, monkeypatch: Any) -> None:
    """Control (labelled): the third pass of the red run on `fac604aa`. Head already built the limiter env from an
    allowlist, so ambient launcher variables never reached it there either; this guards the property, it is no
    red-first test (`pinned_env`'s own drop is red-first in `test_agy_env_drops_launcher_names_even_when_allowed`)."""
    b = TB.Build(tmp_path, monkeypatch, base=BASE)
    monkeypatch.setenv("__PYVENV_LAUNCHER__", str(b.ws / "x" / "python.exe"))
    monkeypatch.setenv("PYTHONEXECUTABLE", str(b.ws / "y" / "python.exe"))
    assert b.turn() == 0, b.problems()
    names = {k.upper() for k in b.runs[0]["env"]}
    assert "__PYVENV_LAUNCHER__" not in names and "PYTHONEXECUTABLE" not in names


def test_agy_env_drops_launcher_names_even_when_allowed() -> None:
    env = ab.child_env({"__PYVENV_LAUNCHER__": "x", "PATH": "p"}, ["__PYVENV_LAUNCHER__"])
    assert "__PYVENV_LAUNCHER__" not in {k.upper() for k in env}


INJECTION = [
    "__pyvenv_launcher__",
    "PYTHONEXECUTABLE",
    "openssl_conf",
    "LD_PRELOAD",
    "node_options",
]


@pytest.mark.parametrize("name", INJECTION)
def test_loader_injection_names_refused_case_folded(tmp_path: Path, name: str) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["agy"]["env_allow"] = [name]

    path = AW.write_config(tmp_path / "p.json", mutate)
    with pytest.raises(SystemExit, match="env_allow"):
        ab.load_agy_config(path)


@pytest.mark.skipif(not NT, reason="nt environment blocks are case-insensitive")
def test_env_with_two_casings_of_one_name_is_refused() -> None:
    with pytest.raises(SystemExit, match="casing"):
        ab.child_env({"Path": "a", "PATH": "b"})


@pytest.mark.skipif(sys.platform != "win32", reason="CreateProcessW application name")
def test_win_spawn_passes_the_application_name(tmp_path: Path) -> None:
    """D12: a bare name is never searched (the parent's PATH would find `python`)."""
    env = {"SYSTEMROOT": os.environ["SYSTEMROOT"], "PATH": os.path.dirname(sys.executable)}
    with pytest.raises(OSError):
        ab.run_contained(
            ["python", "-c", "pass"], env, tmp_path, 30, subprocess.DEVNULL, subprocess.DEVNULL
        )


# ---- outer Codex (L3, L5) and agy version query (L11) ----------------------------------------------------------


def test_startup_check_and_codex_version_run_in_root(tmp_path: Path, monkeypatch: Any) -> None:
    b = TB.Build(tmp_path, monkeypatch, base=BASE)
    seen: list[Any] = []
    tested = TB.cb.load_codex_config(b.cx.config)["runtime"]["tested_codex_version"]

    def sandbox(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        """TEST DOUBLE of `codex sandbox` recording the outer cwd."""
        seen.append(("sandbox", kw.get("cwd")))
        if argv[-1] == "echo":
            return subprocess.CompletedProcess(argv, 0, TB.cb.CONTROL_TOKEN, "")
        return subprocess.CompletedProcess(argv, TB.cb.READER_DENIED, "", "")

    def version(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        """TEST DOUBLE of `codex --version` recording the cwd."""
        seen.append(("version", kw.get("cwd")))
        return subprocess.CompletedProcess(argv, 0, f"codex-cli {tested}\n", "")

    monkeypatch.setattr(ab, "SANDBOX_RUNNER", sandbox)
    monkeypatch.setattr(ab, "CODEX_VERSION_RUNNER", version)
    assert b.turn() == 0, b.problems()
    assert seen and all(str(cwd) == str(b.root) for _, cwd in seen), seen


def test_matrix_version_query_runs_the_pin_in_root_with_pinned_env(
    tmp_path: Path, monkeypatch: Any
) -> None:
    b = TB.Build(tmp_path, monkeypatch, base=BASE)
    monkeypatch.setenv("__PYVENV_LAUNCHER__", "x")
    seen: list[Any] = []
    want = json.loads(b.root.joinpath(*b.w.cfg["matrix_record"].split("/")).read_text())

    def runner(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        """TEST DOUBLE of `agy --version`."""
        seen.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, want["agy_version"] + "\n", "")

    ab.check_matrix_record(b.root, b.w.cfg, b.w.entry, runner)
    argv, kw = seen[0]
    assert str(kw.get("cwd")) == str(b.root)
    env = kw.get("env")
    assert env is not None and "AGY_ADC_AUTH" not in env and "__PYVENV_LAUNCHER__" not in env


# ---- pins file custody and content (D1'', D2, D2', D3) -------------------------------------------------------


def test_read_only_turn_needs_the_pins_file(tmp_path: Path, monkeypatch: Any) -> None:
    w = AW.World(tmp_path, monkeypatch)
    pins = w.root / ".tmp" / "pm-state" / "agy-pins.json"
    if pins.exists():
        pins.unlink()
    kind, text = outcome(lambda: w.turn({"calls": [], "response": "x"}))
    assert kind == "exit" and "pins" in text, (kind, text)


def test_read_only_hook_starts_the_pin_with_minus_S(tmp_path: Path, monkeypatch: Any) -> None:
    """DR3-F1: the read-only hook never starts the venv redirector."""
    w = AW.World(tmp_path, monkeypatch, pin=BASE)
    job = tmp_path / "jobs"
    job.mkdir()
    prepared = ab.prepare_turn(w.entry, job, 1, "brief", w.root, w.cfg, *AW.TIMEOUT)
    try:
        hooks = json.loads(prepared["hooks_path"].read_text(encoding="utf-8"))
    finally:
        ab.finish_turn(prepared)
    command = hooks["cli-worker-agy-guard"]["PreToolUse"][0]["hooks"][0]["command"].split(" ")
    assert os.path.normcase(command[0]) == os.path.normcase(str(BASE))
    assert command[1:4] == ["-B", "-I", "-S"]
    exe = Path(command[0])
    assert not any((p / "pyvenv.cfg").exists() for p in (exe.parent, exe.parent.parent))


def test_read_turn_guard_runs_under_the_pin(tmp_path: Path, monkeypatch: Any) -> None:
    """Control (P1): the real guard answers a real read under `pin -B -I -S` (the fake agy runs the hook)."""
    w = AW.World(tmp_path, monkeypatch, pin=BASE)
    call = {"name": "read_file", "args": {"Path": str(w.ws / "code.py")}}
    rc = w.turn({"calls": [call], "response": "ok"})
    assert rc == 0, w.registry["w1"].get("last_problems")


def test_agy_exe_must_equal_the_pin(tmp_path: Path, monkeypatch: Any) -> None:
    """DR4-F3, L12: the stored agy executable is the pinned one on every turn."""
    w = AW.World(tmp_path, monkeypatch)
    other = fake_base(tmp_path, "other")
    w.entry["agy"]["exe"] = str(other)
    kind, text = outcome(lambda: w.turn({"calls": [], "response": "x"}))
    assert kind == "exit" and "agy" in text and "pin" in text, (kind, text)


def test_pins_file_inside_the_workspace_is_refused(tmp_path: Path, monkeypatch: Any) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["agy"]["pins_file"] = "ws/pins.json"

    w = AW.World(tmp_path, monkeypatch, mutate=mutate)
    with pytest.raises(SystemExit, match="pins"):
        ab.preflight(w.entry, w.root, w.root / ".tmp" / "cli-jobs", w.cfg)


@pytest.mark.parametrize("damage", ["missing", "nonjson", "duplicate", "extra", "hardlink"])
def test_pins_file_custody_is_enforced(tmp_path: Path, monkeypatch: Any, damage: str) -> None:
    w = AW.World(tmp_path, monkeypatch)
    pins = w.root / ".tmp" / "pm-state" / "agy-pins.json"
    good = pins.read_text(encoding="utf-8") if pins.exists() else "{}"
    # pre-build bytes write no pins folder: the damage still lands
    pins.parent.mkdir(parents=True, exist_ok=True)
    if damage == "missing" and pins.exists():
        pins.unlink()
    elif damage == "nonjson":
        pins.write_text("{not json", encoding="utf-8")
    elif damage == "duplicate":
        pins.write_text(good[:-1] + ', "agy": {}}', encoding="utf-8")
    elif damage == "extra":
        pins.write_text(json.dumps({**json.loads(good), "x": 1}), encoding="utf-8")
    elif damage == "hardlink" and pins.exists():
        os.link(pins, tmp_path / "second-name")
    # behavioural (was weak): the read-only turn itself refuses; pre-build bytes run it (`('rc', '0')`)
    kind, text = outcome(lambda: w.turn({"calls": [], "response": "x"}))
    assert kind == "exit" and "pins" in text, (kind, text)


def test_non_default_pins_file_is_used(tmp_path: Path, monkeypatch: Any) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["agy"]["pins_file"] = ".tmp/pm-state/other-pins.json"

    """Weak (labelled; the key is new, so pre-build bytes refuse the profile): the turn reads the configured file:
    it runs on it, and a damaged copy at that path refuses the next turn."""
    w = AW.World(tmp_path, monkeypatch, mutate=mutate)
    other = w.root / ".tmp" / "pm-state" / "other-pins.json"
    assert w.turn({"calls": [], "response": "x"}) == 0, w.registry["w1"].get("last_problems")
    other.write_text("{not json", encoding="utf-8")
    kind, text = outcome(lambda: w.turn({"calls": [], "response": "x"}, 2))
    assert kind == "exit" and "other-pins.json" in text, (kind, text)


@pytest.mark.skipif(not NT, reason="the nt base folder pin")
def test_changed_folder_dll_bytes_are_refused(tmp_path: Path, monkeypatch: Any) -> None:
    exe = fake_base(tmp_path)
    b = TB.Build(tmp_path, monkeypatch, base=exe)
    (exe.parent / "python312.dll").write_bytes(b"swapped")
    kind, text = outcome(b.turn)
    assert kind == "exit" and "re-measure the pins" in text, (kind, text)


@pytest.mark.skipif(not NT, reason="the nt base folder pin")
@pytest.mark.parametrize("entry", ["newdir", "extra.dll"])
def test_entry_added_after_measurement_is_drift(
    tmp_path: Path, monkeypatch: Any, entry: str
) -> None:
    exe = fake_base(tmp_path)
    b = TB.Build(tmp_path, monkeypatch, base=exe)
    target = exe.parent / entry
    target.mkdir() if entry == "newdir" else target.write_bytes(b"x")
    kind, text = outcome(b.turn)
    assert kind == "exit" and "re-measure the pins" in text, (kind, text)


def test_changed_base_exe_bytes_are_refused(tmp_path: Path, monkeypatch: Any) -> None:
    exe = fake_base(tmp_path)
    b = TB.Build(tmp_path, monkeypatch, base=exe)
    exe.write_bytes(b"swapped exe")
    kind, text = outcome(b.turn)
    assert kind == "exit" and "re-measure the pins" in text, (kind, text)


@pytest.mark.skipif(not NT, reason="nt loader names")
@pytest.mark.parametrize("entry", NAMED)
def test_named_entry_refused_at_measurement(tmp_path: Path, monkeypatch: Any, entry: str) -> None:
    """Behavioural (was weak): a loader file named in the base folder after measurement refuses the turn by name
    (the fresh `measure_pins` of `load_pins`), not only as byte drift."""

    def damage(b: Any, exe: Path) -> None:
        target = exe.parent / entry
        target.mkdir() if entry.endswith(".local") else target.write_bytes(b"x")

    text = refused_turn(tmp_path, monkeypatch, damage)
    assert entry in text, text


def test_parent_pyvenv_cfg_of_the_base_is_refused(tmp_path: Path, monkeypatch: Any) -> None:
    def damage(b: Any, exe: Path) -> None:
        (exe.parent.parent / "pyvenv.cfg").write_text("home = x\n", encoding="utf-8")

    assert "pyvenv.cfg" in refused_turn(tmp_path, monkeypatch, damage)


@pytest.mark.skipif(not NT, reason="nt base DLLs")
@pytest.mark.parametrize("dll", ["python312.dll", "python3.dll", "vcruntime140.dll"])
def test_missing_required_base_dll_is_refused(tmp_path: Path, monkeypatch: Any, dll: str) -> None:
    def damage(b: Any, exe: Path) -> None:
        (exe.parent / dll).unlink()

    assert "(dll)" in refused_turn(tmp_path, monkeypatch, damage)


@pytest.mark.skipif(sys.platform != "win32", reason="junction")
def test_pin_path_through_a_junction_is_refused(tmp_path: Path, monkeypatch: Any) -> None:
    """Behavioural (was weak): a pins file naming the base through a junction refuses the turn."""
    import _winapi

    def damage(b: Any, exe: Path) -> None:
        _winapi.CreateJunction(str(exe.parent), str(tmp_path / "via"))
        swap_pin(b, tmp_path / "via" / exe.name)

    assert "link" in refused_turn(tmp_path, monkeypatch, damage)


@pytest.mark.skipif(sys.platform != "win32", reason="junction")
def test_reparse_entry_in_base_is_refused(tmp_path: Path, monkeypatch: Any) -> None:
    import _winapi

    def damage(b: Any, exe: Path) -> None:
        (exe.parent / "DLLs").rmdir()
        (tmp_path / "elsewhere").mkdir()
        _winapi.CreateJunction(str(tmp_path / "elsewhere"), str(exe.parent / "DLLs"))

    assert "reparse" in refused_turn(tmp_path, monkeypatch, damage)


@pytest.mark.parametrize("kind", SHAPES)
def test_pin_path_shape_is_refused(tmp_path: Path, monkeypatch: Any, kind: str) -> None:
    """Behavioural (was weak): a pins file whose interpreter path has a refused shape refuses the turn, naming
    the interpreter pin."""
    if kind == "suffix" and not NT:
        pytest.skip("the .exe rule is nt only")
    if kind == "companion" and not NT:
        pytest.skip("companions are nt loader files")

    def damage(b: Any, exe: Path) -> None:
        if kind == "relative":
            path: Any = Path("python.exe")
        elif kind == "worktree":
            wt = b.root / ".tmp" / "worktrees" / "other"
            wt.mkdir(parents=True)
            path = wt / "python.exe"
            path.write_bytes(b"x")
        elif kind in ("metachar", "space"):
            folder = tmp_path / ("a&b" if kind == "metachar" else "a b")
            folder.mkdir()
            path = folder / exe.name
            path.write_bytes(b"x")
        elif kind == "suffix":
            path = exe.parent / "python"
            path.write_bytes(b"x")
        else:
            path = exe
            (exe.parent / (exe.name + ".manifest")).write_bytes(b"x")
        swap_pin(b, path)

    assert "pins.interpreter" in refused_turn(tmp_path, monkeypatch, damage)


# ---- record, digest and cases (D3, D17) -------------------------------------------------------------------------


def test_matrix_cases_include_H_pin_and_H_agy_cwd() -> None:
    assert {"H-pin", "H-agy-cwd"} <= ab.MATRIX_CASES


def test_record_binds_the_pins_file_bytes(tmp_path: Path, monkeypatch: Any) -> None:
    b = TB.Build(tmp_path, monkeypatch, base=BASE)
    pins = b.root / ".tmp" / "pm-state" / "agy-pins.json"
    data = json.loads(pins.read_text(encoding="utf-8")) if pins.exists() else {}
    pins.parent.mkdir(parents=True, exist_ok=True)
    pins.write_text(json.dumps(data, indent=3), encoding="utf-8")  # same content, other bytes
    kind, text = outcome(b.turn)
    assert kind == "exit" and "pins" in text, (kind, text)


def test_pin_recheck_precedes_the_codex_version_query(tmp_path: Path, monkeypatch: Any) -> None:
    exe = fake_base(tmp_path)
    b = TB.Build(tmp_path, monkeypatch, base=exe)
    _, digest = ab.gate_snapshot(b.w.cfg, b.root, {"agy": b.w.entry["agy"]}, os.environ)
    exe.write_bytes(b"swapped after admission")
    calls: list[Any] = []
    monkeypatch.setattr(ab, "CODEX_VERSION_RUNNER", lambda argv, **kw: calls.append(argv))
    job = tmp_path / "jobs"
    job.mkdir()
    problems, _, passed = ab.test_cycle(
        "w1", b.w.entry, b.w.cfg, b.root, job, 1, os.environ, admitted=digest
    )
    assert calls == [] and not passed
    assert any("pins" in p for p in problems), problems


def test_pins_are_rechecked_at_turn_finish(tmp_path: Path, monkeypatch: Any) -> None:
    exe = fake_base(tmp_path)
    w = AW.World(tmp_path, monkeypatch, pin=exe)
    job = tmp_path / "jobs"
    job.mkdir()
    prepared = ab.prepare_turn(w.entry, job, 1, "brief", w.root, w.cfg, *AW.TIMEOUT)
    exe.write_bytes(b"changed during the turn")
    problems = ab.finish_turn(prepared)
    assert any("pins" in p for p in problems), problems


# ---- loader files at the workspace top (D18, D19) ----------------------------------------------------------------


@pytest.mark.parametrize("name", ["version.dll", "cmd.EXE", "x.bat", "agy.exe.local"])
def test_agy_start_refused_when_ws_top_holds_a_loader_file(
    tmp_path: Path, monkeypatch: Any, name: str
) -> None:
    w = AW.World(tmp_path, monkeypatch)
    target = w.ws / name
    target.mkdir() if name.endswith(".local") else target.write_bytes(b"x")
    kind, text = outcome(lambda: w.turn({"calls": [], "response": "x"}))
    assert kind == "exit" and name in text, (kind, text)


def test_unrelated_ws_top_file_passes(tmp_path: Path, monkeypatch: Any) -> None:
    w = AW.World(tmp_path, monkeypatch)
    (w.ws / "notes.txt").write_text("x", encoding="utf-8")
    assert w.turn({"calls": [], "response": "x"}) == 0, w.registry["w1"].get("last_problems")


@pytest.mark.parametrize("name", ["version.dll", "run.CMD", "x.manifest"])
def test_guard_denies_writing_a_loader_name_at_ws_top(tmp_path: Path, name: str) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    policy = TB.guard_policy(ws)
    with pytest.raises(guard.Denied):
        guard.check_path(str(ws / name), policy, write=True)
    (ws / "sub").mkdir()
    guard.check_path(str(ws / "sub" / "notes.txt"), policy, write=True)  # control


# ---- test commands and per-step scratch (D9', D15) ---------------------------------------------------------------


def test_test_command_must_name_the_venv_interpreter(tmp_path: Path, monkeypatch: Any) -> None:
    b = TB.Build(tmp_path, monkeypatch, base=BASE)
    b.w.entry["tests"] = [["python", "-m", "pytest", "-q"]]
    kind, text = outcome(b.turn)
    assert kind == "exit" and "interpreter" in text, (kind, text)


def test_scratch_tmp_relinked_between_steps_is_refused(tmp_path: Path, monkeypatch: Any) -> None:
    b = TB.Build(tmp_path, monkeypatch, base=BASE)
    b.w.entry["tests"] = [b.w.entry["tests"][0], b.w.entry["tests"][0]]
    inner = ab.run_test_step
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    def relinking(argv: list[str], env: dict[str, str], *a: Any, **k: Any) -> Any:
        """TEST DOUBLE: the sandboxed step relinks the scratch tmp before the next unsandboxed start."""
        done = inner(argv, env, *a, **k)
        tmp = Path(env["TEMP"])
        if tmp.is_dir() and not os.path.islink(tmp):
            tmp.rmdir()
            if sys.platform == "win32":
                import _winapi

                _winapi.CreateJunction(str(elsewhere), str(tmp))
            else:
                os.symlink(elsewhere, tmp)
        return done

    monkeypatch.setattr(ab, "run_test_step", relinking)
    b.turn()
    assert len(b.runs) == 1, len(b.runs)
    assert "scratch" in b.problems() or "tmp" in b.problems(), b.problems()


# ---- peer lead (prompt-enhancer PM, agy 1.5.17): no current-folder search for bare names ------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 NeedCurrentDirectoryForExePathW rule")
def test_bare_cmd_name_never_resolves_to_the_current_folder(tmp_path: Path) -> None:
    """A builder-written `<name>.bat` in the launch cwd (agy and hooks start in the workspace) is not what a bare
    `cmd /c <name>` runs under the pinned environment: `NODEFAULTCURRENTDIRECTORYINEXEPATH` keeps the current
    folder out of the search. Pre-build bytes leave it unset, so the planted file runs (red).

    The ambient environment is stripped of the name first: a launcher (the agent harness on the dev machine) may
    export it already, and an inherited value would hide a missing pin (the weak red of part 2, mutant M7)."""
    name = "agyplantedprobe"
    (tmp_path / f"{name}.bat").write_text("@echo PLANTED-RAN\r\n", encoding="ascii")
    var = "NODEFAULTCURRENTDIRECTORYINEXEPATH"
    ambient = {k: v for k, v in os.environ.items() if k.upper() != var}
    comspec = os.path.join(os.environ["SYSTEMROOT"], "System32", "cmd.exe")

    def bare_run(env: dict[str, str]) -> tuple[int, str]:
        done = subprocess.run(
            [comspec, "/d", "/c", name],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return done.returncode, done.stdout

    # Control: without the pin the plant does run, so a pass below is the pin's effect, not a dead plant
    rc, out = bare_run(ambient)
    assert rc == 0 and "PLANTED-RAN" in out, (rc, out)
    # host launches (`pinned_env`) and the agy turn (`child_env`)
    for env in (ab.pinned_env(ambient), ab.child_env(ambient, ())):
        rc, out = bare_run(env)
        assert rc != 0 and "PLANTED-RAN" not in out, (rc, out)
        assert env.get(var) == "1"


# ---- DR4-F1 (third item): no `send` after an unverified drain ------------------------------------------------------

# the note `run_contained` attaches to an error whose Job drain failed (present on the pre-build bytes too)
DRAIN_NOTE = "agy_backend.run_contained: containment drain_unverified"


def send_gate() -> tuple[str, str]:
    """('ok', '') or ('exit', message) of `cli_worker`'s send admission for worker w1."""
    try:
        cw.agy_gates(argparse.Namespace(cmd="send", name="w1"), None)
    except SystemExit as exc:
        return "exit", str(exc)
    return "ok", ""


def verified_ledgers(w: Any, jobs: Path, turn: str = "001") -> None:
    """TEST FIXTURE (fix round 5, reviews 9-10): whole, bound, verified ledgers of w1's newest turn and admission."""
    jobs.mkdir(parents=True, exist_ok=True)
    session, ws = w.registry["w1"]["session_id"], str(w.registry["w1"]["agy"]["workspace"])
    for name, scope in ((f"{turn}.drain.json", f"turn {turn}"), (ab.ADMISSION_LEDGER, "admission")):
        data = {"scope": scope, "session": session, "workspace": ws, "launches": []}
        (jobs / name).write_text(json.dumps(data), encoding="utf-8")


def noted_oserror() -> OSError:
    exc = OSError("teardown failed")
    exc.add_note(DRAIN_NOTE)
    return exc


@pytest.mark.parametrize("states", ["drain_unverified", "job_empty,drain_unverified"])
def test_send_refused_after_a_recorded_agy_drain_failure(
    tmp_path: Path, monkeypatch: Any, states: str
) -> None:
    w = AW.World(tmp_path, monkeypatch)
    w.registry["w1"].update(status="error rc=0", last_agy_containment=states)
    verified_ledgers(w, cw.JOBS / "w1")  # so the registry state is what refuses
    kind, text = send_gate()
    assert kind == "exit" and "drain_unverified" in text, (kind, text)


def test_agy_turn_error_with_a_failed_drain_is_recorded_and_blocks_send(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """The launch raised and the Job drain failed (the note): the registry keeps the state, and `send` refuses."""
    w = AW.World(tmp_path, monkeypatch)

    def failing(argv: list[str], *a: Any, **k: Any) -> Any:
        """TEST DOUBLE: `run_contained` whose body and Job teardown both failed (fix round 5: its ledger entry
        stays `started`, as the real one leaves it)."""
        ab.ledger_start(argv)
        raise noted_oserror()

    monkeypatch.setattr(ab, "run_contained", failing)
    with pytest.raises(OSError):
        w.turn({"calls": [], "response": "x"})
    kind, text = send_gate()
    assert kind == "exit" and "started without a verified drain" in text, (kind, text)


def test_test_step_drain_failure_is_recorded_and_blocks_send(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """A test step whose Job drain failed raises with the note: `NNN.tests.json` records `drain_unverified`, and
    `send` refuses on that record even when the registry says nothing."""
    b = TB.Build(tmp_path, monkeypatch, base=BASE)

    def failing(argv: list[str], *a: Any, **k: Any) -> Any:
        """TEST DOUBLE: a sandboxed test step whose Job teardown failed (its ledger entry stays `started`)."""
        ab.ledger_start(argv)
        raise noted_oserror()

    monkeypatch.setattr(ab, "run_test_step", failing)
    b.turn()
    record = json.loads((cw.JOBS / "w1" / "001.tests.json").read_text(encoding="utf-8"))
    assert record["containment"] == "drain_unverified", record
    b.w.registry["w1"].pop("last_agy_containment", None)
    kind, text = send_gate()
    assert kind == "exit" and "started without a verified drain" in text, (kind, text)


def test_unreadable_newest_tests_record_blocks_send(tmp_path: Path, monkeypatch: Any) -> None:
    w = AW.World(tmp_path, monkeypatch)  # installs the registry, JOBS and the profile for w1
    jobs = cw.JOBS / "w1"
    verified_ledgers(w, jobs, "002")  # so the extra tests-record refusal is reached
    (jobs / "001.tests.json").write_text(json.dumps({"containment": "job_empty"}), encoding="utf-8")
    (jobs / "002.tests.json").write_text("{cut", encoding="utf-8")
    kind, text = send_gate()
    assert kind == "exit" and "002.tests.json" in text, (kind, text)


# ---- measure-pins command (`agy_pins.py`; PM-run, writes `agy.pins_file`) ----------------------------------------
# Weak (labelled): the command is new, so pre-build bytes fail at `pins_cli` (file missing). Behaviour: the file it
# writes is what `load_pins` and a real turn accept, and every custody or pin refusal leaves the old file in place.


def pins_cli() -> Any:
    path = HERE.parent / "agy_pins.py"
    assert path.is_file(), "weak: no measure-pins command"
    return _load("t_agy_pins", path)


def measure_args(w: Any, command: str = "measure", **paths: Any) -> list[str]:
    argv = [command, "--workspace", str(w.ws), "--config", str(w.config)]
    for key, value in paths.items():
        argv += [f"--{key}", str(value)]
    return argv


def test_measure_pins_writes_a_file_load_pins_and_a_turn_accept(
    tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    w = AW.World(tmp_path, monkeypatch)
    pins = w.root.joinpath(*w.cfg["pins_file"].split("/"))
    pins.unlink(missing_ok=True)
    exe = w.entry["agy"]["exe"]
    assert pins_cli().main(measure_args(w, interpreter=BASE, codex=exe, agy=exe), root=w.root) == 0
    data, digest = ab.load_pins(w.cfg, w.root, w.ws)
    assert ab.same_path(data["interpreter"]["path"], str(BASE))
    assert ab.same_path(data["agy"]["path"], exe)
    assert f"pins_sha256={digest}" in capsys.readouterr().out
    assert w.turn({"calls": [], "response": "x"}) == 0, w.registry["w1"].get("last_problems")
    assert pins_cli().main(measure_args(w, "verify"), root=w.root) == 0
    assert f"pins_sha256={digest}" in capsys.readouterr().out


def test_measure_pins_verify_refuses_a_changed_pin(tmp_path: Path, monkeypatch: Any) -> None:
    exe = fake_base(tmp_path)
    w = AW.World(tmp_path, monkeypatch, pin=exe)
    exe.write_bytes(b"changed after measurement")
    with pytest.raises(SystemExit, match="re-measure"):
        pins_cli().main(measure_args(w, "verify"), root=w.root)


def test_measure_pins_defaults_are_the_venv_base_and_the_configured_agy_cli(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """Interpreter default = the running venv's base CPython; agy default = `agents.antigravity.cli` of the root's
    `.agents/project.json` through `which` (the World double answers every name with the fake agy). A CI job runs
    the base interpreter with no venv: the test then simulates one (a `sys.prefix` apart from `sys.base_prefix`;
    `sys._base_executable` is the running base), as `default_interpreter` reads only those (T-CIFIX-1129)."""
    if sys.prefix == sys.base_prefix:
        monkeypatch.setattr(sys, "prefix", str(tmp_path / "simulated-venv"))
    w = AW.World(tmp_path, monkeypatch)
    (w.root / ".agents").mkdir(exist_ok=True)
    (w.root / ".agents" / "project.json").write_text(
        json.dumps({"agents": {"antigravity": {"enabled": True, "cli": "agy"}}}), encoding="utf-8"
    )
    exe = w.entry["agy"]["exe"]
    assert pins_cli().main(measure_args(w, codex=exe), root=w.root) == 0
    data, _ = ab.load_pins(w.cfg, w.root, w.ws)
    assert ab.same_path(data["interpreter"]["path"], os.path.realpath(sys._base_executable))
    assert ab.same_path(data["agy"]["path"], exe)


def test_measure_pins_needs_the_agy_cli_name(tmp_path: Path, monkeypatch: Any) -> None:
    w = AW.World(tmp_path, monkeypatch)
    (w.root / ".agents").mkdir(exist_ok=True)
    (w.root / ".agents" / "project.json").write_text(
        json.dumps({"agents": {"antigravity": {"enabled": False, "cli": "agy"}}}), encoding="utf-8"
    )
    exe = w.entry["agy"]["exe"]
    with pytest.raises(SystemExit, match="antigravity"):
        pins_cli().main(measure_args(w, interpreter=BASE, codex=exe), root=w.root)


def test_measure_pins_without_a_codex_runtime_names_the_codex_flag(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """World has no `agy.test_runner` Codex runtime (as a worktree without `codex.local.json`): the default refuses
    and says which flag to pass."""
    w = AW.World(tmp_path, monkeypatch)
    exe = w.entry["agy"]["exe"]
    with pytest.raises(SystemExit, match="--codex"):
        pins_cli().main(measure_args(w, interpreter=BASE, agy=exe), root=w.root)


def test_measure_pins_outside_a_venv_needs_an_explicit_interpreter(
    tmp_path: Path, monkeypatch: Any
) -> None:
    w = AW.World(tmp_path, monkeypatch)
    cli = pins_cli()
    monkeypatch.setattr(cli.sys, "prefix", sys.base_prefix)
    exe = w.entry["agy"]["exe"]
    with pytest.raises(SystemExit, match="--interpreter"):
        cli.main(measure_args(w, codex=exe, agy=exe), root=w.root)


def test_measure_pins_default_codex_is_the_resolved_test_runner(
    tmp_path: Path, monkeypatch: Any
) -> None:
    b = TB.Build(tmp_path, monkeypatch, base=BASE)
    pins = b.root.joinpath(*b.w.cfg["pins_file"].split("/"))
    before = json.loads(pins.read_text(encoding="utf-8"))
    pins.unlink()
    exe = b.w.entry["agy"]["exe"]
    assert pins_cli().main(measure_args(b.w, interpreter=BASE, agy=exe), root=b.root) == 0
    assert json.loads(pins.read_text(encoding="utf-8"))["codex"] == before["codex"]


@pytest.mark.parametrize(
    "damage", ["pin_in_workspace", "pins_hardlinked", "pins_folder_junction", "relative_pin"]
)
def test_measure_pins_refusal_keeps_the_old_file(
    tmp_path: Path, monkeypatch: Any, damage: str
) -> None:
    w = AW.World(tmp_path, monkeypatch)
    pins = w.root.joinpath(*w.cfg["pins_file"].split("/"))
    good = pins.read_bytes()
    exe = w.entry["agy"]["exe"]
    paths: dict[str, Any] = {"interpreter": BASE, "codex": exe, "agy": exe}
    link = None
    if damage == "pin_in_workspace":
        planted = w.ws / Path(exe).name
        planted.write_bytes(Path(exe).read_bytes())
        paths["agy"] = planted
    elif damage == "pins_hardlinked":
        os.link(pins, tmp_path / "second-name")
    elif damage == "pins_folder_junction":
        link, real = pins.parent, tmp_path / "elsewhere"
        link.rename(real)
        if NT:
            import _winapi

            _winapi.CreateJunction(str(real), str(link))
        else:
            link.symlink_to(real, target_is_directory=True)
        pins = real / pins.name
    else:
        paths["codex"] = "relative.exe"
    try:
        with pytest.raises(SystemExit):
            pins_cli().main(measure_args(w, **paths), root=w.root)
        assert pins.read_bytes() == good
        assert sorted(p.name for p in pins.parent.iterdir()) == [pins.name]  # no temp file left
    finally:
        if link is not None:
            os.rmdir(link) if NT else link.unlink()  # the link itself, never recursed


# ---- part 3 turn 2: argv-only pins accept `@` (npm scoped folders); hook words stay strict ----------------------
# Red on part-3 bytes: one hook-word rule (`SAFE_HOOK_PATH`) for all three pins refused the real Codex install
# (`...\node_modules\@openai\codex-win32-x64\...\codex.exe`, PM run 26/11 12:45); no hook-word check at use.


def scoped_copy(tmp_path: Path, name: str) -> Path:
    """TEST FIXTURE: an executable's bytes under an npm-style scoped folder (never executed by these tests)."""
    folder = tmp_path / "npm" / "node_modules" / "@openai" / "codex-win32-x64" / "bin"
    folder.mkdir(parents=True)
    exe = folder / name
    exe.write_bytes(Path(sys.executable).read_bytes())
    return exe


def test_codex_pin_under_a_scoped_npm_folder_is_measured_and_a_turn_runs(
    tmp_path: Path, monkeypatch: Any
) -> None:
    w = AW.World(tmp_path, monkeypatch)
    codex = scoped_copy(tmp_path, "codex.exe" if NT else "codex")
    exe = w.entry["agy"]["exe"]
    argv = measure_args(w, interpreter=BASE, codex=codex, agy=exe)
    assert pins_cli().main(argv, root=w.root) == 0
    data, _ = ab.load_pins(w.cfg, w.root, w.ws)
    assert ab.same_path(data["codex"]["path"], str(codex))
    assert w.turn({"calls": [], "response": "x"}) == 0, w.registry["w1"].get("last_problems")


def test_agy_pin_under_a_scoped_folder_is_measured(tmp_path: Path, monkeypatch: Any) -> None:
    w = AW.World(tmp_path, monkeypatch)
    agy = scoped_copy(tmp_path, "agy.exe" if NT else "agy")
    exe = w.entry["agy"]["exe"]
    data = ab.measure_pins({"interpreter": str(BASE), "codex": exe, "agy": str(agy)}, w.root, w.ws)
    assert data["agy"]["path"] == str(agy)


def test_interpreter_pin_under_a_scoped_folder_stays_refused(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """The interpreter is a hook word (the hook command is one unquoted string): `@` stays refused there."""
    w = AW.World(tmp_path, monkeypatch)
    interp = scoped_copy(tmp_path, "python.exe" if NT else "python")
    exe = w.entry["agy"]["exe"]
    with pytest.raises(SystemExit, match="pins.interpreter"):
        ab.measure_pins({"interpreter": str(interp), "codex": exe, "agy": exe}, w.root, w.ws)


@pytest.mark.parametrize("bad", [" ", "&", ";", "%", "^", "`", "$", "'", "(", "!", "\n", "\t", '"'])
@pytest.mark.parametrize("key", ["codex", "agy"])
def test_argv_pin_with_a_shell_character_stays_refused(
    tmp_path: Path, monkeypatch: Any, key: str, bad: str
) -> None:
    """Refused by shape before any file is touched (the path need not exist)."""
    w = AW.World(tmp_path, monkeypatch)
    exe = w.entry["agy"]["exe"]
    paths = {"interpreter": str(BASE), "codex": exe, "agy": exe}
    paths[key] = str(tmp_path / f"a{bad}b" / ("x.exe" if NT else "x"))
    with pytest.raises(SystemExit, match=f"pins.{key}.*metacharacters"):
        ab.measure_pins(paths, w.root, w.ws)


def test_hook_command_word_with_a_space_is_refused_before_the_turn_state(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """Every path word of the hook command is checked where the command is built: a job folder whose worker name
    holds a space (the policy path) refuses, and no turn state is created."""
    w = AW.World(tmp_path, monkeypatch)
    job_dir = w.root / ".tmp" / "cli-jobs" / "w 1"
    with pytest.raises(SystemExit, match="hook command word"):
        ab.prepare_turn(w.entry, job_dir, 1, "Reply in English. brief", w.root, w.cfg, 5)
    assert not (job_dir / "001.guard").exists()
