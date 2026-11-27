"""Hidden-console `creationflags` for every tool launch (T-NOWIN, decision 562).

Platform cases go through the helper's `platform` input (a stub `no_window` on the module under test); shared
`sys.platform` is never changed (README "Platform tests")."""

from __future__ import annotations

import ast
import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

AW = Path(__file__).resolve().parents[1]
HOOKS = AW / "hooks"
WIN, LINUX = "win32", "linux"
NO_WINDOW = 0x08000000
PROCESS_GROUP = 0x00000200  # CREATE_NEW_PROCESS_GROUP, test-only input


def load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


nw = load(HOOKS / "no_window.py", "nw_helper")
cw = load(AW / "cli_worker.py", "nw_cli_worker")
ts = load(AW / "test_slot.py", "nw_test_slot")
pi = load(HOOKS / "pm_invariants.py", "nw_pm_invariants")
ab = load(AW / "agy_backend.py", "nw_agy_backend")
us = load(AW / "usage_snapshot.py", "nw_usage_snapshot")
ch = load(AW / "codex_hooks.py", "nw_codex_hooks")


def on(module: ModuleType, platform: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `module`'s launches compute their flags for `platform` through the real helper."""
    assert hasattr(module, "no_window"), f"{module.__name__} does not bind the shared helper"
    stub = SimpleNamespace(creationflags=lambda extra=0: nw.creationflags(extra, platform=platform))
    monkeypatch.setattr(module, "no_window", stub)


def expected(platform: str) -> int:
    return NO_WINDOW if platform == WIN else 0


class Spy:
    """Records the keyword arguments of one launch and returns a finished process."""

    def __init__(self, stdout: Any = "") -> None:
        self.kwargs: dict[str, Any] = {}
        self.stdout = stdout

    def __call__(self, argv: Any, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        return SimpleNamespace(returncode=0, stdout=self.stdout, stderr="", pid=4242)


# --- the helper ---------------------------------------------------------------------------------


def test_helper_sets_the_flag_on_windows_only() -> None:
    assert nw.creationflags(platform=WIN) == NO_WINDOW
    assert nw.creationflags(platform=LINUX) == 0
    assert nw.creationflags(platform="darwin") == 0
    assert nw.creationflags() == expected(sys.platform)
    if sys.platform == "win32":  # the literal equals the stdlib constant where it exists
        assert subprocess.CREATE_NO_WINDOW == NO_WINDOW


def test_helper_keeps_existing_flags_by_or() -> None:
    assert nw.creationflags(PROCESS_GROUP, platform=WIN) == NO_WINDOW | PROCESS_GROUP
    assert nw.creationflags(PROCESS_GROUP, platform=LINUX) == PROCESS_GROUP


@pytest.mark.parametrize("bad", [0x8, 0x10, 0x18 | PROCESS_GROUP, -1, True, 1.0, "0"])
def test_helper_refuses_detached_new_console_and_bad_values(bad: Any) -> None:
    with pytest.raises(ValueError):
        nw.creationflags(bad, platform=WIN)
    with pytest.raises(ValueError):
        nw.creationflags(bad, platform=LINUX)


def test_pm_invariants_reuses_the_helper_constant() -> None:
    assert pi.WINDOWS_NO_WINDOW == nw.CREATE_NO_WINDOW == NO_WINDOW


# --- each launch path ---------------------------------------------------------------------------


@pytest.mark.parametrize("platform", [WIN, LINUX])
def test_worker_turn_launch_passes_the_flag(
    platform: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spy = Spy()
    spy_proc = SimpleNamespace(pid=4242, wait=lambda timeout: 0)
    monkeypatch.setattr(cw.subprocess, "Popen", lambda argv, **k: spy(argv, **k) and spy_proc)
    monkeypatch.setattr(cw, "own_start", lambda pid: None)
    monkeypatch.setattr(cw, "update_entry", lambda *a, **k: None)
    on(cw, platform, monkeypatch)
    worker = {"cwd": str(tmp_path), "session_id": "s"}
    assert cw.launch_turn("w", worker, ["x"], {}, tmp_path / "log.jsonl", 1) == 0
    assert spy.kwargs["creationflags"] == expected(platform)
    assert spy.kwargs["start_new_session"] == (cw.os.name != "nt")  # the existing option stays


@pytest.mark.skipif(sys.platform != WIN, reason="taskkill branch is the win32 path of kill_tree")
def test_taskkill_passes_the_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = Spy()
    monkeypatch.setattr(cw.subprocess, "run", spy)
    monkeypatch.setattr(cw, "process_state", lambda pid, created, *a: cw.ALIVE)
    assert cw.kill_tree(4242, 1.0) is True
    assert spy.kwargs["creationflags"] == NO_WINDOW and spy.kwargs["capture_output"] is True


@pytest.mark.parametrize("platform", [WIN, LINUX])
def test_test_slot_command_passes_the_flag(
    platform: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(ts, "_prepare", lambda cmd: (cmd, {"A": "1"}))
    monkeypatch.setattr(ts, "slots_dir", lambda: tmp_path)
    monkeypatch.setattr(ts, "_acquire", lambda: tmp_path / "slot")
    monkeypatch.setattr(ts.subprocess, "call", lambda cmd, **k: seen.update(k) or 7)
    on(ts, platform, monkeypatch)
    assert ts.main(["--", "prog", "arg"]) == 7  # the exit code passes through unchanged
    assert seen == {
        "env": {"A": "1"},
        "stdin": ts._inheritable(sys.stdin),
        "stdout": ts._inheritable(sys.stdout),
        "stderr": ts._inheritable(sys.stderr),
        "creationflags": expected(platform),
    }


def test_test_slot_passes_only_streams_with_an_os_handle(tmp_path: Path) -> None:
    with (tmp_path / "f.txt").open("w", encoding="utf-8") as real:
        assert ts._inheritable(real) is real
    assert ts._inheritable(None) is None
    assert ts._inheritable(SimpleNamespace()) is None  # no fileno at all
    closed = (tmp_path / "g.txt").open("w", encoding="utf-8")
    closed.close()
    assert ts._inheritable(closed) is None  # ValueError from a closed file


def test_test_slot_child_output_reaches_the_caller(tmp_path: Path) -> None:
    """Live: through the real `subprocess.call` with the flag, the child's stdout and exit code reach the caller
    (without explicit streams the child writes into its own hidden console: measured, T-NOWIN)."""
    driver = (
        "import importlib.util, sys\n"
        "spec = importlib.util.spec_from_file_location('slot', sys.argv[1])\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "m._prepare = lambda c: (c, None); m.slots_dir = lambda: None\n"
        "m._acquire = lambda: m.Path(sys.argv[2])\n"
        "raise SystemExit(m.main(['--', sys.executable, '-c', \"print('child-out'); raise SystemExit(5)\"]))\n"
    )
    done = subprocess.run(
        [sys.executable, "-B", "-c", driver, str(AW / "test_slot.py"), str(tmp_path / "slot")],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert (done.returncode, done.stdout.strip()) == (5, "child-out"), done.stderr


@pytest.mark.parametrize("platform", [WIN, LINUX])
def test_pm_invariants_run_lines_passes_the_flag(
    platform: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    spy = Spy(stdout=b"a\n\nb\n")
    monkeypatch.setattr(pi.subprocess, "run", spy)
    on(pi, platform, monkeypatch)
    assert pi._run_lines(["git", "x"], 5) == ["a", "b"]
    assert spy.kwargs["creationflags"] == expected(platform)


@pytest.mark.parametrize("platform", [WIN, LINUX])
def test_injected_runners_get_the_flag(platform: str, monkeypatch: pytest.MonkeyPatch) -> None:
    version = Spy(stdout="agy 1.5.16\n")
    on(ab, platform, monkeypatch)
    monkeypatch.setattr(ab, "VERSION", re.compile(r"1\.5\.16"))
    # merge with agybuild: the flag and the pinned `cwd` / `env` both reach the runner
    ab.check_version("agy", "1.5.16", 5, runner=version, cwd=Path("w"), env={"A": "1"})
    assert version.kwargs["creationflags"] == expected(platform)
    assert (version.kwargs["cwd"], version.kwargs["env"]) == (str(Path("w")), {"A": "1"})
    usage = Spy(stdout="{}")
    on(us, platform, monkeypatch)
    us.antigravity_snapshot("agy", 5, runner=usage, cwd="w", env={"A": "1"})
    assert usage.kwargs["creationflags"] == expected(platform)
    assert (usage.kwargs["cwd"], usage.kwargs["env"]) == ("w", {"A": "1"})
    codex = Spy(stdout="codex-cli 1.2.3\n")
    on(ch, platform, monkeypatch)
    cx = {"tested_codex_version": "1.2.3", "command": ["codex"], "check_timeout_seconds": 5}
    ch.check_version(cx, {"A": "1"}, runner=codex, cwd=Path("w"))
    assert codex.kwargs["creationflags"] == expected(platform)
    assert codex.kwargs["cwd"] == str(Path("w"))


# --- live: capture, exit code and the worker launch path with a real child ----------------------

CHILD = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"


def test_capture_and_exit_code_unchanged_with_the_flag() -> None:
    done = subprocess.run(
        [sys.executable, "-c", CHILD],
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=nw.creationflags(),
    )
    assert (done.returncode, done.stdout.strip(), done.stderr.strip()) == (3, "out", "err")


FAKE_CLI = "import json; print(json.dumps({'type': 'result', 'result': 'done'}))"


def test_live_worker_launch_with_a_fake_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real child through `launch_turn`: the flag reaches `Popen`, output and exit code are kept."""
    real = subprocess.Popen
    seen: dict[str, Any] = {}

    def spy(argv: Any, **kwargs: Any) -> Any:
        seen.update(kwargs)
        return real(argv, **kwargs)

    monkeypatch.setattr(cw.subprocess, "Popen", spy)
    monkeypatch.setattr(cw, "update_entry", lambda *a, **k: None)
    log = tmp_path / "001.jsonl"
    worker = {"cwd": str(tmp_path), "session_id": "s"}
    rc = cw.launch_turn("w", worker, [sys.executable, "-c", FAKE_CLI], {**cw.os.environ}, log, 1)
    assert rc == 0 and '"result": "done"' in log.read_text(encoding="utf-8")
    assert seen["creationflags"] == expected(sys.platform)


# --- sweep: every production spawn site uses the helper ------------------------------------------

LAUNCHERS = {"Popen", "run", "call", "check_call", "check_output", "getoutput", "getstatusoutput"}
FORBIDDEN = {
    ("os", "system"),
    ("os", "popen"),
    ("os", "startfile"),
    ("asyncio", "create_subprocess_exec"),
    ("asyncio", "create_subprocess_shell"),
}
OS_LAUNCH = {"system", "popen", "startfile"}
SPAWN_PREFIXES = ("spawn", "posix_spawn")


def production_files() -> list[Path]:
    files = sorted(AW.glob("*.py")) + sorted(HOOKS.glob("*.py"))
    return [f for f in files if f.name != "no_window.py"]


def dotted(node: ast.AST) -> tuple[str, ...]:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return tuple(reversed(parts))
    return ()


def is_launcher(node: ast.AST) -> bool:
    name = dotted(node)
    return len(name) == 2 and name[0] == "subprocess" and name[1] in LAUNCHERS


STREAMS = {"stdin", "stdout", "stderr", "capture_output"}


def uses_helper(call: ast.Call) -> bool:
    """`creationflags=<...>.no_window.creationflags(...)` and at least one explicit stream: with none, Windows
    gives the hidden-console child that console's handles and its output is lost (measured, T-NOWIN)."""
    names = {kw.arg for kw in call.keywords}
    for kw in call.keywords:
        if kw.arg == "creationflags" and isinstance(kw.value, ast.Call):
            name = dotted(kw.value.func)
            helper = len(name) >= 2 and name[-2:] == ("no_window", "creationflags")
            return helper and bool(names & STREAMS or None in names)  # None: a `**kwargs` spread
    return False


def annotation_ids(tree: ast.AST) -> set[int]:
    """Node ids inside type annotations (`subprocess.Popen[Any]` there starts nothing)."""
    roots: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.arg | ast.AnnAssign) and node.annotation is not None:
            roots.append(node.annotation)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.returns is not None:
            roots.append(node.returns)
    return {id(n) for root in roots for n in ast.walk(root)}


def is_helper_call(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and dotted(node.func)[-2:] == ("no_window", "creationflags")


# the Win32 launch agybuild's `_win_spawn` calls through ctypes (T-AGYBUILD2)
RAW_CREATE = "CreateProcessW"
RAW_FLAGS_ARG = 5  # protocol-bound: dwCreationFlags is CreateProcessW's sixth parameter
# test-only: the one raw launch that inherits the host's (already hidden) console; CREATE_NO_WINDOW there makes the
# new console's conhost.exe a Job member and every contained run `survivors_killed` (T-NOWIN merge probe)
RAW_CREATE_INHERITS = frozenset({("agy_backend.py", "_win_spawn")})


def raw_create_findings(
    tree: ast.AST, rel: str, inherits: frozenset[tuple[str, str]] = RAW_CREATE_INHERITS
) -> tuple[int, list[str]]:
    """Every `<k32>.CreateProcessW(...)` call: its dwCreationFlags is the helper's result, directly or through a
    name that a helper call assigns in the same function, unless its function is a listed inheriting launch
    (merge with agybuild, T-NOWIN)."""
    # id(call) -> (line, helper-backed in some enclosing function)
    seen: dict[int, tuple[int, bool]] = {}
    for scope in [tree, *ast.walk(tree)]:
        if scope is not tree and not isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        # the module scope finds every call; only a function vouches for its own `flags = helper(...)` name
        helper_names: set[str] = set()
        if scope is not tree:
            helper_names = {
                t.id
                for n in ast.walk(scope)
                if isinstance(n, ast.Assign) and is_helper_call(n.value)
                for t in n.targets
                if isinstance(t, ast.Name)
            }
        for call in ast.walk(scope):
            if isinstance(call, ast.Call) and dotted(call.func)[-1:] == (RAW_CREATE,):
                flags = call.args[RAW_FLAGS_ARG] if len(call.args) > RAW_FLAGS_ARG else None
                ok = flags is not None and (
                    is_helper_call(flags)
                    or (isinstance(flags, ast.Name) and flags.id in helper_names)
                )
                ok = ok or (scope is not tree and (rel, scope.name) in inherits)  # type: ignore[attr-defined]
                seen[id(call)] = (call.lineno, ok or seen.get(id(call), (0, False))[1])
    problems = [
        f"{rel}:{line}: `{RAW_CREATE}` flags lack the helper"
        for line, ok in seen.values()
        if not ok
    ]
    return len(seen), problems


def spawn_findings(path: Path) -> tuple[int, list[str]]:
    """(launch count, problems) for one file: every launch, direct or through a parameter defaulting to a
    `subprocess` launcher, must pass the helper; any other launch form or bare launcher reference fails."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    skip = annotation_ids(tree)
    rel = path.relative_to(AW).as_posix()
    launches, problems = raw_create_findings(tree, rel)
    allowed: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "subprocess":
            problems.append(f"{rel}:{node.lineno}: `from subprocess import` hides launches")
        if isinstance(node, ast.Import) and any(
            a.name in ("subprocess", "os") and a.asname not in (None, a.name) for a in node.names
        ):
            problems.append(f"{rel}:{node.lineno}: an aliased subprocess/os import hides launches")
        if isinstance(node, ast.ImportFrom) and node.module == "os":
            if any(a.name.startswith(SPAWN_PREFIXES) or a.name in OS_LAUNCH for a in node.names):
                problems.append(f"{rel}:{node.lineno}: `from os import` of a launch function")
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            args = node.args
            positional = [*args.posonlyargs, *args.args]
            with_defaults = positional[len(positional) - len(args.defaults) :]
            pairs = list(zip(with_defaults, args.defaults, strict=True))
            pairs += [
                (a, d)
                for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True)
                if d is not None
            ]
            runners = {a.arg for a, d in pairs if is_launcher(d)}
            allowed |= {id(d) for a, d in pairs if is_launcher(d)}
            for inner in ast.walk(node):
                if (
                    isinstance(inner, ast.Call)
                    and isinstance(inner.func, ast.Name)
                    and inner.func.id in runners
                ):
                    launches += 1
                    if not uses_helper(inner):
                        problems.append(f"{rel}:{inner.lineno}: `{inner.func.id}(...)` no helper")
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = ".".join(dotted(node.func))
            spawn = len(dotted(node.func)) == 2 and dotted(node.func)[0] == "os"
            if dotted(node.func) in FORBIDDEN or (
                spawn and dotted(node.func)[1].startswith(SPAWN_PREFIXES)
            ):
                problems.append(f"{rel}:{node.lineno}: `{name}` is forbidden")
            if is_launcher(node.func):
                allowed.add(id(node.func))
                launches += 1
                if not uses_helper(node):
                    problems.append(f"{rel}:{node.lineno}: `{name}` lacks the helper")
        elif (
            isinstance(node, ast.Attribute) and is_launcher(node) and id(node) not in allowed | skip
        ):
            problems.append(f"{rel}:{node.lineno}: bare `{'.'.join(dotted(node))}` reference")
    return launches, problems


def test_every_production_spawn_site_uses_the_helper() -> None:
    total, problems = 0, []
    for path in production_files():
        count, found = spawn_findings(path)
        total += count
        problems += found
    assert not problems, "\n".join(problems)
    assert total >= 20  # the scan sees the launches (27 on 2026-11-27); a broken walk finds none


def test_the_sweep_catches_a_launch_without_the_helper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text(
        "import os, subprocess\n"
        "def f(runner=subprocess.run):\n"
        "    runner(['x'])\n"
        "    runner(['x'], capture_output=True, creationflags=no_window.creationflags())\n"
        "subprocess.Popen(['x'], stdout=1, creationflags=0)\n"
        "subprocess.run(['x'], capture_output=True, creationflags=m.no_window.creationflags())\n"
        "g = subprocess.check_output\n"
        "os.system('x')\n"
        "subprocess.call(['x'], creationflags=no_window.creationflags())\n"
        "import subprocess as sp\n"
        "from subprocess import run as r\n"
        "os.spawnl(0, 'x')\n"
        "os.posix_spawn('x', [], {})\n"
        "from os import system as s\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys.modules[__name__], "AW", tmp_path)
    count, problems = spawn_findings(bad)
    assert count == 5
    lines = sorted((p.split(":")[1] for p in problems), key=int)
    assert lines == ["3", "5", "7", "8", "9", "10", "11", "12", "13", "14"]


def test_the_sweep_checks_raw_create_process_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ctypes `CreateProcessW` launch (agybuild `_win_spawn`) keeps CREATE_NO_WINDOW in dwCreationFlags."""
    raw = tmp_path / "raw.py"
    raw.write_text(
        "def good(k32):\n"
        "    flags = no_window.creationflags(4 | 0x400)\n"
        "    k32.CreateProcessW(None, 'x', None, None, True, flags, None, None, 0, 0)\n"
        "def direct(k32):\n"
        "    k32.CreateProcessW(None, 'x', None, None, True, no_window.creationflags(4), None, None, 0, 0)\n"
        "def plain(k32):\n"
        "    flags = 4 | 0x400\n"
        "    k32.CreateProcessW(None, 'x', None, None, True, flags, None, None, 0, 0)\n"
        "def borrowed(k32):\n"
        "    k32.CreateProcessW(None, 'x', None, None, True, flags, None, None, 0, 0)\n"
        "def short(k32):\n"
        "    k32.CreateProcessW(None, 'x')\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys.modules[__name__], "AW", tmp_path)
    count, problems = spawn_findings(raw)
    assert count == 5
    assert sorted((p.split(":")[1] for p in problems), key=int) == ["8", "10", "12"]


def test_win_spawn_is_the_only_inheriting_raw_launch() -> None:
    """The sweep sees the real `_win_spawn` CreateProcessW and passes it only through the named exemption: any
    other raw launch, or this one outside the list, needs the helper."""
    tree = ast.parse((AW / "agy_backend.py").read_text(encoding="utf-8"))
    assert raw_create_findings(tree, "agy_backend.py") == (1, [])
    count, problems = raw_create_findings(tree, "agy_backend.py", frozenset())
    assert count == 1 and len(problems) == 1 and "CreateProcessW" in problems[0]


CONSOLE_CHILD = (
    "import ctypes\n"
    "ids = (ctypes.c_uint32 * 16)()\n"
    "print(ctypes.WinDLL('kernel32').GetConsoleProcessList(ids, 16))\n"
)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job launch (CreateProcessW) only")
def test_contained_child_shares_the_hosts_console(tmp_path: Path) -> None:
    """Live: `run_contained` (agy turns, test steps, queries, `agy_contain.py`) starts the child in the host's
    console, hidden when the host's own launch used the helper, so no console host joins the Job and it drains
    empty. CREATE_NO_WINDOW here gives the child a console of its own (count 1) and `survivors_killed`."""
    import ctypes

    ids = (ctypes.c_uint32 * 16)()
    if ctypes.WinDLL("kernel32").GetConsoleProcessList(ids, 16) == 0:  # type: ignore[attr-defined,unused-ignore]
        pytest.skip("the test process has no console: a shared console cannot be told apart")
    out = tmp_path / "child.out"
    with out.open("wb") as sink:
        rc, timed_out, containment = ab.run_contained(
            # the base interpreter: a venv `python.exe` is a launcher that would share the console with its child
            [getattr(sys, "_base_executable", sys.executable), "-I", "-c", CONSOLE_CHILD],
            {k: v for k, v in ab.os.environ.items() if k.upper() in ("SYSTEMROOT", "PATH")},
            tmp_path,
            60,
            sink,
            subprocess.STDOUT,
        )
    # a shared console lists the host as well; 1 would be a console of the child's own
    assert (rc, timed_out, containment) == (0, False, "job_empty")
    assert int(out.read_text(encoding="utf-8").strip()) >= 2
