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
    gives the hidden-console child that console's handles and its output is lost (measured, T-NOWIN). A `**kwargs`
    spread is never taken as the stream (fix round 1, P3): its keys are unknown here; a spread cannot replace the
    flag itself (a repeated keyword raises TypeError)."""
    names = {kw.arg for kw in call.keywords}
    for kw in call.keywords:
        if kw.arg == "creationflags" and isinstance(kw.value, ast.Call):
            name = dotted(kw.value.func)
            helper = len(name) >= 2 and name[-2:] == ("no_window", "creationflags")
            return helper and bool(names & STREAMS)
    return False


def forbidden_ref(name: tuple[str, ...]) -> bool:
    """`os.system`, `os.popen`, `os.startfile`, `os.spawn*`, `os.posix_spawn*`, `asyncio.create_subprocess_*`."""
    if len(name) != 2:
        return False
    return name in FORBIDDEN or (name[0] == "os" and name[1].startswith(SPAWN_PREFIXES))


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
# test-only: the one raw launch that inherits the host's console (hidden, or taken hidden by `_win_host_console`);
# CREATE_NO_WINDOW there makes the new console's conhost.exe a Job member and every contained run
# `survivors_killed` (T-NOWIN merge probe)
RAW_CREATE_INHERITS = frozenset({("agy_backend.py", "_win_spawn")})


SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def own_nodes(scope: ast.AST) -> list[ast.AST]:
    """The nodes of `scope`'s own body: a nested function, lambda or class is its own scope (fix round 1, P3)."""
    found: list[ast.AST] = []
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        found.append(node)
        if not isinstance(node, SCOPES):
            stack.extend(ast.iter_child_nodes(node))
    return found


def helper_only_names(scope: ast.AST) -> set[str]:
    """Names whose every binding in `scope`'s own body is `name = <...>.no_window.creationflags(...)`: a later
    `flags = 0`, `flags |= ...`, a loop or `with` target, a walrus or a parameter of that name disqualifies it."""
    good: dict[str, bool] = {}
    if isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
        a = scope.args
        for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
            if arg is not None:
                good[arg.arg] = False
    nodes = own_nodes(scope)
    sole = {
        id(n.targets[0])
        for n in nodes
        if isinstance(n, ast.Assign)
        and len(n.targets) == 1
        and isinstance(n.targets[0], ast.Name)
        and is_helper_call(n.value)
    }
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store | ast.Del):
            good[node.id] = good.get(node.id, True) and id(node) in sole
    return {name for name, ok in good.items() if ok}


def raw_create_findings(
    tree: ast.Module, rel: str, inherits: frozenset[tuple[str, str]] = RAW_CREATE_INHERITS
) -> tuple[int, list[str]]:
    """Every `<k32>.CreateProcessW(...)` call: its dwCreationFlags is the helper's result, directly or through a
    name only helper calls bind in the call's innermost function, unless that function is a listed inheriting
    launch at module level (merge with agybuild, T-NOWIN). An exemption or a helper name never reaches a nested
    function (fix round 1, P3)."""
    count, problems = 0, []
    top = {id(n) for n in tree.body}
    for scope in [tree, *(n for n in ast.walk(tree) if isinstance(n, SCOPES))]:
        helper_names = helper_only_names(scope) if scope is not tree else set()
        exempt = (
            isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef)
            and id(scope) in top
            and (rel, scope.name) in inherits
        )
        for call in own_nodes(scope):
            if isinstance(call, ast.Call) and dotted(call.func)[-1:] == (RAW_CREATE,):
                count += 1
                flags = call.args[RAW_FLAGS_ARG] if len(call.args) > RAW_FLAGS_ARG else None
                ok = exempt or (
                    flags is not None
                    and (
                        is_helper_call(flags)
                        or (isinstance(flags, ast.Name) and flags.id in helper_names)
                    )
                )
                if not ok:
                    problems.append(f"{rel}:{call.lineno}: `{RAW_CREATE}` flags lack the helper")
    return count, problems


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
            a.name in ("subprocess", "os", "asyncio") and a.asname not in (None, a.name)
            for a in node.names
        ):
            problems.append(f"{rel}:{node.lineno}: an aliased launch-module import hides launches")
        if isinstance(node, ast.ImportFrom) and node.module in ("os", "asyncio"):
            # a star import binds every launch function under a bare name (fix round 1, P3)
            if any(
                a.name == "*" or forbidden_ref((node.module, a.name)) or a.name in OS_LAUNCH
                for a in node.names
            ):
                problems.append(f"{rel}:{node.lineno}: `from {node.module} import` of a launcher")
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
    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and forbidden_ref(dotted(node))
            and id(node) not in called | skip
        ):
            problems.append(f"{rel}:{node.lineno}: bare `{'.'.join(dotted(node))}` reference")
        if isinstance(node, ast.Call):
            name = ".".join(dotted(node.func))
            if forbidden_ref(dotted(node.func)):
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


# Fix round 1 -------------------------------------------------------------------------------------------------------


def test_the_sweep_catches_star_asyncio_bare_and_spread_gaps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P3: star imports, asyncio launches (bare, aliased, imported), bare `os.system`/`os.spawn*` references, and
    a `**kwargs` spread standing in for the explicit stream."""
    bad = tmp_path / "gaps.py"
    bad.write_text(
        "from os import *\n"
        "from subprocess import *\n"
        "from asyncio import create_subprocess_exec\n"
        "import asyncio as aio\n"
        "asyncio.create_subprocess_exec('x')\n"
        "asyncio.create_subprocess_shell('x')\n"
        "f = os.system\n"
        "g = asyncio.create_subprocess_shell\n"
        "subprocess.run(['x'], **kw, creationflags=no_window.creationflags())\n"
        "subprocess.run(['x'], stdout=1, **kw, creationflags=no_window.creationflags())\n"
        "from asyncio import *\n"
        "h = os.spawnv\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys.modules[__name__], "AW", tmp_path)
    count, problems = spawn_findings(bad)
    assert count == 2
    lines = sorted({p.split(":")[1] for p in problems}, key=int)
    assert lines == ["1", "2", "3", "4", "5", "6", "7", "8", "9", "11", "12"]


def test_raw_exemption_and_helper_names_stay_in_their_own_function() -> None:
    """P3: the `_win_spawn` exemption covers that module-level function only, never a nested one or a method of the
    same name; a helper-bound name rebound later, augmented, or borrowed from an enclosing function fails."""
    tree = ast.parse(
        "def _win_spawn(k32):\n"
        "    k32.CreateProcessW(None, 'x', None, None, True, 4, None, None, 0, 0)\n"
        "    def inner():\n"
        "        k32.CreateProcessW(None, 'x', None, None, True, 4, None, None, 0, 0)\n"
        "def later(k32):\n"
        "    flags = no_window.creationflags(4)\n"
        "    flags = 0\n"
        "    k32.CreateProcessW(None, 'x', None, None, True, flags, None, None, 0, 0)\n"
        "def outer(k32):\n"
        "    flags = no_window.creationflags(4)\n"
        "    def inner2():\n"
        "        k32.CreateProcessW(None, 'x', None, None, True, flags, None, None, 0, 0)\n"
        "def aug(k32):\n"
        "    flags = no_window.creationflags(4)\n"
        "    flags |= 0x10\n"
        "    k32.CreateProcessW(None, 'x', None, None, True, flags, None, None, 0, 0)\n"
        "class C:\n"
        "    def _win_spawn(self, k32):\n"
        "        k32.CreateProcessW(None, 'x', None, None, True, 4, None, None, 0, 0)\n"
        "lam = lambda k32: k32.CreateProcessW(None, 'x', None, None, True, 4, None, None, 0, 0)\n"
        "def good(k32):\n"
        "    flags = no_window.creationflags(4)\n"
        "    k32.CreateProcessW(None, 'x', None, None, True, flags, None, None, 0, 0)\n"
    )
    count, problems = raw_create_findings(tree, "raw.py", frozenset({("raw.py", "_win_spawn")}))
    assert count == 8
    lines = sorted((p.split(":")[1] for p in problems), key=int)
    assert lines == ["4", "8", "12", "16", "19", "20"]


def loads_module(path: Path, name: str) -> bool:
    """`path` imports `name`: an import statement, or a by-path load naming `<name>.py`."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import) and any(a.name == name for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and node.module == name:
            return True
        if isinstance(node, ast.Constant) and node.value == f"{name}.py":
            return True
    return False


PIN_LISTS = {
    "codex_hooks.TRUST_FILES": lambda: list(ch.TRUST_FILES),
    "agy_backend.MATRIX_FILES": lambda: list(ab.MATRIX_FILES),
}


@pytest.mark.parametrize("pin_list", sorted(PIN_LISTS))
def test_every_pinned_importer_of_no_window_has_it_pinned_too(pin_list: str) -> None:
    """P2-1, P2-2: a module a pin list hashes runs `hooks/no_window.py` at import, so the same list pins it."""
    pins = PIN_LISTS[pin_list]()
    importers = [p for p in pins if p.endswith(".py") and loads_module(AW / p, "no_window")]
    assert importers, f"{pin_list}: the scan sees no importer (a broken walk)"
    assert "hooks/no_window.py" in pins, f"{pin_list}: {importers} load hooks/no_window.py unpinned"


def test_matrix_binds_the_helper_file() -> None:
    assert ab.MATRIX_FILES["hooks/no_window.py"] == HOOKS / "no_window.py"


def test_codex_trust_fingerprint_and_paths_cover_the_helper(tmp_path: Path) -> None:
    """P2-1: an edit of `hooks/no_window.py` changes the trust fingerprint, and `trusted_paths` link-checks it."""
    root, tools = tmp_path / "root", tmp_path / "root" / "tools" / "agent-workflow"
    for relative in {*ch.TRUST_FILES, "hooks/no_window.py"}:
        (tools / relative).parent.mkdir(parents=True, exist_ok=True)
        (tools / relative).write_bytes((AW / relative).read_bytes())
    (root / "guard.json").write_text("{}", encoding="utf-8")
    opts = {"guard_config": "guard.json", "policy_dir": "policy"}
    first = ch.fingerprint(root, opts)
    with (tools / "hooks" / "no_window.py").open("a", encoding="utf-8") as fh:
        fh.write("# changed\n")
    assert ch.fingerprint(root, opts) != first
    paths = ch.trusted_paths(root, tmp_path / "wt", [], opts)
    assert tools / "hooks" / "no_window.py" in paths


class FakeK32:
    """Labelled double of the kernel32 console calls `_win_host_console` makes (argtypes are accepted, unused)."""

    def __init__(self, console: int, attach: list[tuple[int, int]]) -> None:
        import ctypes

        self.attached: list[int] = []
        self.restored: list[tuple[int, int]] = []

        def processes(ids: Any, n: int) -> int:
            return console

        def attach_console(pid: int) -> int:
            self.attached.append(pid)
            ok, err = attach.pop(0)
            ctypes.set_last_error(err)  # type: ignore[attr-defined,unused-ignore]
            return ok

        def set_std(n: int, handle: int) -> int:
            self.restored.append((n, handle))
            return 1

        self.GetConsoleProcessList = processes
        self.AttachConsole = attach_console
        self.GetStdHandle = lambda n: 100 - n
        self.SetStdHandle = set_std


class RecordingPopen(subprocess.Popen):  # type: ignore[type-arg]
    made: list[Any] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.kw = kwargs
        RecordingPopen.made.append(self)


windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows console calls only")


@windows_only
def test_host_console_is_kept_when_the_host_has_one(monkeypatch: pytest.MonkeyPatch) -> None:
    RecordingPopen.made = []
    monkeypatch.setattr(ab.subprocess, "Popen", RecordingPopen)
    k32 = FakeK32(console=2, attach=[])
    ab._win_host_console(k32)
    assert (RecordingPopen.made, k32.attached, k32.restored) == ([], [], [])


@windows_only
def test_console_less_host_attaches_a_hidden_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    """P2-3: no console (GetConsoleProcessList 0): a CREATE_NO_WINDOW helper is started, attached to (retrying
    while its console is not made yet), and has exited; the host's standard handles are restored."""
    RecordingPopen.made = []
    monkeypatch.setattr(ab.subprocess, "Popen", RecordingPopen)
    k32 = FakeK32(console=0, attach=[(0, ab.ERROR_INVALID_HANDLE), (1, 0)])
    ab._win_host_console(k32)
    (helper,) = RecordingPopen.made
    assert helper.kw["creationflags"] & NO_WINDOW and helper.kw["stdin"] == subprocess.PIPE
    assert k32.attached == [helper.pid, helper.pid] and helper.returncode is not None
    assert k32.restored == [(n, 100 - n) for n in ab.STD_HANDLE_IDS]


@windows_only
def test_console_less_host_refuses_when_attach_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    RecordingPopen.made = []
    monkeypatch.setattr(ab.subprocess, "Popen", RecordingPopen)
    # ERROR_ACCESS_DENIED: never retried, never a visible console
    k32 = FakeK32(console=0, attach=[(0, 5)])
    with pytest.raises(OSError, match="AttachConsole"):
        ab._win_host_console(k32)
    (helper,) = RecordingPopen.made
    assert helper.returncode is not None and k32.restored == []


DRIVER = """\
import ctypes, importlib.util, json, os, subprocess, sys
from pathlib import Path
aw, out = Path(sys.argv[1]), Path(sys.argv[2])
spec = importlib.util.spec_from_file_location("drv_agy_backend", aw / "agy_backend.py")
ab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ab)
ids = (ctypes.c_uint32 * 16)()
before = ctypes.WinDLL("kernel32").GetConsoleProcessList(ids, 16)
child = (
    "import ctypes, json\\n"
    "k = ctypes.WinDLL('kernel32'); u = ctypes.WinDLL('user32')\\n"
    "k.GetConsoleWindow.restype = ctypes.c_void_p\\n"
    "ids = (ctypes.c_uint32 * 16)(); n = k.GetConsoleProcessList(ids, 16)\\n"
    "w = k.GetConsoleWindow()\\n"
    "print(json.dumps({'visible': bool(w and u.IsWindowVisible(ctypes.c_void_p(w))), 'ids': list(ids)[:n]}))\\n"
)
env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "PATH")}
log = out.with_suffix(".child")
with log.open("wb") as sink:
    rc, timed_out, state = ab.run_contained(
        [sys.executable, "-I", "-c", child], env, out.parent, 60, sink, subprocess.STDOUT
    )
report = {"pid": os.getpid(), "before": before, "rc": rc, "timed_out": timed_out, "containment": state}
report["child"] = json.loads(log.read_text(encoding="utf-8"))
out.write_text(json.dumps(report), encoding="utf-8")
"""


@windows_only
def test_live_console_less_host_gives_no_visible_console_and_an_empty_job(tmp_path: Path) -> None:
    """P2-3, live: a host started with DETACHED_PROCESS (test-only: the console-less parent under test) runs a
    console child through `run_contained`; the child shares the host's (hidden) console, so no new console window
    exists, and the Job drains empty. Before the fix the child got a console of its own and `survivors_killed`."""
    import json

    driver, out = tmp_path / "driver.py", tmp_path / "report.json"
    driver.write_text(DRIVER, encoding="utf-8")
    # the base interpreter: a detached venv launcher would start the real python with a visible console of its own
    base = getattr(sys, "_base_executable", sys.executable)
    detached = 0x00000008  # test-only: DETACHED_PROCESS
    proc = subprocess.run(
        [base, "-B", "-I", str(driver), str(AW), str(out)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=detached, timeout=180,
    )  # fmt: skip
    assert proc.returncode == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["before"] == 0, "the driver had a console: nothing was tested"
    assert (report["rc"], report["timed_out"], report["containment"]) == (0, False, "job_empty")
    assert report["pid"] in report["child"]["ids"], "the child has a console of its own"
    assert report["child"]["visible"] is False
