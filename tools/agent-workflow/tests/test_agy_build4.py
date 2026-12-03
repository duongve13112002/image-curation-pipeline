"""T-AGYBUILD2 build 4 (decisions 557, PM notes 2 and 5): the `agy-dev` command grant and the model check.

Red-first on the merged bytes (`595b97f7`). TEST DOUBLES (labelled): `fake_agy.py` replays tool calls through the
real guard and reports the `--model` it was given in its init record (or the script's `init_model`); the Codex
fixture of `test_cli_worker_codex.World` stands in for the runner's venv. No live agy, no network.
"""

from __future__ import annotations

import importlib.util
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


B1 = _load("t_agy_build_b4", HERE / "test_agy_build.py")
AW, ab, cw, cb, guard = B1.AW, B1.ab, B1.cw, B1.cb, B1.guard
TRACKED = AW.TRACKED
# the grant (decisions 557, 559, 560): the one test-only form of `test_agy_build.py`; the tracked profile ships it off
GRANT = B1.GRANT


def prepared_dev(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, dict[str, Any]]:
    b = B1.Build(tmp_path, monkeypatch, dev_command=GRANT)
    tests = b.ws / "tools" / "agent-workflow" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    prepared = ab.prepare_turn(b.w.entry, cw.JOBS / "w1", 1, "brief", b.root, b.w.cfg, 5)
    return b, prepared


def test_agy_dev_command_grant_renders_absolute_root_words_and_the_guard_admits_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b, prepared = prepared_dev(tmp_path, monkeypatch)
    try:
        policy = guard.load_policy(Path(prepared["policy_file"]))
        prefixes = policy["tools"]["run_command"]["prefixes"]
        assert len(prefixes) == 1, "agy-dev has no command grant (decision 557)"
        words = prefixes[0].split(" ")
        cx = ab.resolve_test_runner(b.w.cfg, b.root, b.ws, ab.GATE_NAME, os.environ)
        venv_python = str(cb.venv_layout(Path(cx["venv_dir"]))[1])
        contain = str(b.root.joinpath(*ab.CONTAIN_SCRIPT))
        # the interpreter and the command wrapper are the root's, absolute; nothing resolves against agy's
        # terminal cwd; no test slot in the command (F3, decision 559)
        assert words == [
            venv_python,
            "-B",
            "-I",
            contain,
            "--",
            venv_python,
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "-q",
        ]
        assert not any(w.startswith("@") for w in words)
        wait = {"WaitMsBeforeAsync": policy["command_min_wait_ms"]}
        command = f"{prefixes[0]} -x tools/agent-workflow/tests/test_x.py"
        assert guard.decide("run_command", {"CommandLine": command, **wait}, policy) == command
        # the agy-retest form (worktree-relative interpreter and limiter) is not the builder's grant
        relative = TRACKED["roles"]["agy-retest"]["tools"]["run_command"]["prefixes"][0]
        with pytest.raises(guard.Denied, match="allowlist"):
            guard.decide("run_command", {"CommandLine": relative, **wait}, policy)
        for bad in ("--rootdir=..", "-p evil", "../x", "tools/agent-workflow/tests/test_x.py;"):
            with pytest.raises(guard.Denied):
                guard.decide("run_command", {"CommandLine": f"{prefixes[0]} {bad}", **wait}, policy)
        settings = json.loads(Path(prepared["settings"]).read_text(encoding="utf-8"))
        allow = settings["permissions"]["allow"]
        assert f"command({prefixes[0]})" in allow and f"command({prefixes[0]} *)" in allow
        assert "command(*)" not in settings["permissions"]["deny"]
        for key, value in b.w.cfg["terminal_settings"].items():
            assert settings[key] == value
    finally:
        ab.finish_turn(prepared)


def test_read_only_role_settings_carry_no_terminal_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = AW.World(tmp_path, monkeypatch)  # agy-review: no prefixes
    settings = ab.session_settings(w.entry, w.root, w.cfg)
    assert set(settings) == {"permissions"} and "command(*)" in settings["permissions"]["deny"]
    # T-AGYVER6: no runner read grant without a command prefix
    assert settings["permissions"]["allow"] == [f"read_file({w.entry['agy']['workspace']})"]


def test_command_role_settings_grant_reads_of_the_runner_folders_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-AGYVER6 (measured on agy 1.5.22: its terminal sandbox refuses a read below the main checkout outside the
    workspace, so a worktree's contained pytest could not open `@contain`): a command role gets read-only grants of
    exactly the runner's venv folder, the root's wrapper folder and the main checkout's `.git`; every read deny row
    stays."""
    b = B1.Build(tmp_path, monkeypatch, dev_command=GRANT)
    perms = ab.session_settings(b.w.entry, b.root, b.w.cfg)["permissions"]
    cx = ab.resolve_test_runner(b.w.cfg, b.root, b.ws, ab.GATE_NAME, os.environ)
    folders = (
        Path(cx["venv_dir"]),
        b.root.joinpath(*ab.CONTAIN_SCRIPT).parent,
        ab.main_checkout(b.root) / ".git",
    )
    want = {f"read_file({p})" for p in folders if not ab._within(p, b.ws)}
    assert want, "the fixture runner lies inside the workspace: nothing measured"
    reads = {r for r in perms["allow"] if r.startswith("read_file(")} - {f"read_file({b.ws})"}
    assert reads == want
    assert set(ab.read_deny_rows(b.root, b.ws, b.w.cfg)) <= set(perms["deny"])


def test_runner_read_grant_holding_a_denied_path_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A runner venv at the root would grant reads of the root's `.secrets` (a deny row): refused, never rendered."""
    b = B1.Build(tmp_path, monkeypatch, dev_command=GRANT)
    real = ab.resolve_test_runner

    def at_root(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {**real(*args, **kwargs), "venv_dir": str(b.root)}

    monkeypatch.setattr(ab, "resolve_test_runner", at_root)
    with pytest.raises(SystemExit, match="runner read grant .* holds the denied path"):
        ab.session_settings(b.w.entry, b.root, b.w.cfg)


def _role(prefix: str, builder: bool) -> dict[str, Any]:
    tools = json.loads(json.dumps(TRACKED["roles"]["agy-retest"]["tools"]))
    tools["run_command"]["prefixes"] = [prefix]
    tools["write_file"] = tools["edit_file"] = builder
    return {
        "model": TRACKED["roles"]["agy-dev"]["model"],
        "timeout_minutes": 30,
        "fail_on_denial": not builder,
        "tools": tools,
    }


@pytest.mark.parametrize(
    "prefix, match",
    [
        (".venv/Scripts/python.exe -B @test_slot -- @venv_python -m pytest -q", "placeholder"),
        (
            "@venv_python -B tools/agent-workflow/test_slot.py -- @venv_python -m pytest",
            "placeholder",
        ),
        ("@venv_python -B @slot -- @venv_python -m pytest", "unknown placeholder"),
        # F7 R2: a bare executable word (resolved by agy's terminal cwd or PATH) is no placeholder either
        ("python -B @test_slot -- @venv_python -m pytest", "placeholder"),
        # code review 3 (P3): a drive-qualified word (no separator) is a path relative to that drive's cwd
        ("@venv_python -B -I @contain -- @venv_python -m pytest C:foo.py", "placeholder"),
        ("@venv_python -B -I @contain -- @venv_python C:test_slot.py", "placeholder"),
        ("C:python.exe -B -I @contain -- @venv_python -m pytest", "placeholder"),
    ],
)
def test_builder_prefix_path_words_must_be_placeholders(
    tmp_path: Path, prefix: str, match: str
) -> None:
    path = AW.write_config(
        tmp_path / "c.json", lambda d: d["roles"].update({"agy-x": _role(prefix, True)})
    )
    with pytest.raises(SystemExit, match=match):
        ab.load_agy_config(path)


def test_the_builder_refusal_lists_only_the_words_a_builder_may_name(tmp_path: Path) -> None:
    prefix = "@venv_python -B -I @contain -- @venv_python C:foo.py"
    path = AW.write_config(
        tmp_path / "c.json", lambda d: d["roles"].update({"agy-x": _role(prefix, True)})
    )
    with pytest.raises(SystemExit) as info:
        ab.load_agy_config(path)
    assert "('@venv_python', '@contain')" in str(info.value)
    assert "@test_slot" not in str(info.value)


def test_read_only_role_keeps_a_literal_prefix(tmp_path: Path) -> None:
    prefix = TRACKED["roles"]["agy-retest"]["tools"]["run_command"]["prefixes"][0]
    path = AW.write_config(
        tmp_path / "c.json", lambda d: d["roles"].update({"agy-x": _role(prefix, False)})
    )
    assert ab.load_agy_config(path)["roles"]["agy-x"]["tools"]["run_command"]["prefixes"] == [
        prefix
    ]


def test_terminal_settings_override_reaches_the_settings_file_and_bad_shapes_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the permission value is the configurable one; the sandbox keys are safety-bound (code review 1, F5)
    override = {
        "toolPermission": "strict",
        "enableTerminalSandbox": True,
        "allowNonWorkspaceAccess": False,
    }
    b = B1.Build(
        tmp_path / "o", monkeypatch, agy={"terminal_settings": override}, dev_command=GRANT
    )
    assert b.w.cfg["terminal_settings"] == override
    settings = ab.session_settings(b.w.entry, b.root, b.w.cfg)
    assert {k: settings[k] for k in override} == override
    base = TRACKED["agy"]["terminal_settings"]
    bad = [
        {**base, "extra": True},
        {k: v for k, v in base.items() if k != "toolPermission"},
        {**base, "enableTerminalSandbox": "yes"},
        {**base, "toolPermission": ""},
        [],
    ]
    for value in bad:
        path = AW.write_config(
            tmp_path / "bad.json", lambda d, v=value: d["agy"].update({"terminal_settings": v})
        )
        with pytest.raises(SystemExit, match="terminal_settings"):
            ab.load_agy_config(path)


def test_rendered_word_outside_the_hook_alphabet_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = B1.Build(tmp_path, monkeypatch, dev_command=GRANT)
    monkeypatch.setattr(ab, "TEST_SLOT", ("tools", "agent workflow", "test_slot.py"))
    with pytest.raises(SystemExit, match="command word"):
        ab.session_settings(b.w.entry, b.root, b.w.cfg)


def test_turn_on_another_model_than_the_configured_one_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ok = AW.World(tmp_path / "a", monkeypatch)
    assert ok.turn({"calls": []}) == 0  # control: the stream names the configured model
    for init_model, why in (("gpt-oss-120b-medium", "model"), (None, "model")):
        w = AW.World(tmp_path / str(init_model), monkeypatch)
        assert w.turn({"calls": [], "init_model": init_model}) == 1
        problems = " ".join(w.registry["w1"].get("last_problems", []))
        assert why in problems and w.cfg["roles"]["agy-review"]["model"] in problems


def test_usage_snapshot_on_an_agy_turn_runs_the_agy_pin_in_root_with_the_pinned_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DR4-F3 second half: the usage query of an agy turn starts the pinned agy, never a PATH search, in ROOT."""
    w = AW.World(tmp_path, monkeypatch)
    calls: list[dict[str, Any]] = []

    def recorder(
        command: Any, timeout_seconds: Any, runner: Any = None, **kw: Any
    ) -> dict[str, Any]:
        """TEST DOUBLE of `usage_snapshot.antigravity_snapshot`: records its inputs, runs nothing."""
        calls.append({"command": command, "timeout": timeout_seconds, **kw})
        return {"status": "unknown", "reason": "test double"}

    monkeypatch.setattr(cw.sibling("usage_snapshot"), "antigravity_snapshot", recorder)
    w.script.write_text(json.dumps({"calls": [], "response": "done"}), encoding="utf-8")
    usage = {"antigravity_command": "agy", "command_timeout_seconds": 7}
    assert cw.run_agy_turn("w1", w.admitted(**usage), "Reply in English. brief", 5, 1) == 0
    pin = ab.load_pins(w.cfg, w.root, w.ws)[0]["agy"]["path"]
    assert len(calls) == 2
    for call in calls:
        assert call["command"] == pin and call["timeout"] == 7
        assert Path(call["cwd"]) == cw.ROOT
        assert call["env"] == ab.child_env(os.environ, w.cfg["env_allow"], w.ws)
    # without a configured usage command nothing is started (unchanged)
    calls.clear()
    assert cw.run_agy_turn("w1", w.admitted(), "Reply in English. brief", 5, 2) == 0
    assert [c["command"] for c in calls] == [None, None]


def test_antigravity_snapshot_passes_cwd_and_env_to_its_runner() -> None:
    seen: list[dict[str, Any]] = []

    def runner(argv: list[str], **kw: Any) -> Any:
        """TEST DOUBLE of `subprocess.run`."""
        seen.append(kw)
        return SimpleNamespace(returncode=0, stdout="{}")

    snap = cw.sibling("usage_snapshot")
    assert snap.antigravity_snapshot("x", 3, runner, cwd="/r", env={"A": "1"})["status"] == "ok"
    assert seen[0]["cwd"] == "/r" and seen[0]["env"] == {"A": "1"}
    snap.antigravity_snapshot("x", 3, runner)
    assert "cwd" not in seen[1] and "env" not in seen[1]  # the Codex and PM callers are unchanged


class FakePosixProc:
    """TEST DOUBLE of a POSIX `Popen`: records `wait` (a reap) in the shared call log; never a real process."""

    def __init__(self, log: list[str], exits_after: int) -> None:
        self.pid, self.returncode, self.log, self.polls = 4242, None, log, exits_after

    def wait(self, timeout: float | None = None) -> int:
        self.log.append("reap" if timeout is None else "reap-with-timeout")
        self.returncode = 0
        return 0


def posix_seams(monkeypatch: pytest.MonkeyPatch, exits_after: int) -> list[str]:
    """TEST SEAM (labelled): the POSIX branch of `run_contained` on any host, with `Popen`, `os.waitid` and
    `os.killpg` replaced by recorders. It checks the call order only; a real POSIX run is the skipped test below."""
    log: list[str] = []
    proc = FakePosixProc(log, exits_after)
    monkeypatch.setattr(ab.sys, "platform", "linux")
    monkeypatch.setattr(ab.subprocess, "Popen", lambda *a, **k: proc)
    for name, value in (("P_PID", 1), ("WEXITED", 4), ("WNOHANG", 1), ("WNOWAIT", 0x1000000)):
        monkeypatch.setattr(ab.os, name, value, raising=False)

    def waitid(idtype: int, pid: int, options: int) -> object | None:
        assert options & ab.os.WNOWAIT and options & ab.os.WNOHANG and pid == proc.pid
        log.append("waitid")
        proc.polls -= 1
        return object() if proc.polls <= 0 else None

    monkeypatch.setattr(ab.os, "waitid", waitid, raising=False)
    monkeypatch.setattr(
        ab.os, "killpg", lambda pgid, sig: log.append(f"killpg:{pgid}"), raising=False
    )
    monkeypatch.setattr(ab.signal, "SIGKILL", 9, raising=False)
    clock = iter(range(0, 10**6, 10))  # each poll advances 10 s of fake time
    fake_time = SimpleNamespace(sleep=lambda s: None, monotonic=lambda: float(next(clock)))
    monkeypatch.setattr(ab, "time", fake_time, raising=False)
    return log


@pytest.mark.parametrize("exits_after", [1, 3])
def test_posix_group_killed_before_reap(monkeypatch: pytest.MonkeyPatch, exits_after: int) -> None:
    """R6-2', P14: the child stays an unreaped zombie (WNOWAIT) until its group is killed, so neither its PID nor its
    PGID can be reused by the time `killpg` runs; only then is it reaped."""
    log = posix_seams(monkeypatch, exits_after)
    rc, timed_out, state = ab.run_contained(["x"], {}, Path("."), 30, None, None)
    assert (rc, timed_out, state) == (0, False, "unverified")
    assert log == ["waitid"] * exits_after + ["killpg:4242", "reap"]


def test_posix_timeout_kills_the_group_then_reaps(monkeypatch: pytest.MonkeyPatch) -> None:
    log = posix_seams(monkeypatch, exits_after=10**9)
    rc, timed_out, _ = ab.run_contained(["x"], {}, Path("."), 25, None, None)
    assert timed_out and log[-2:] == ["killpg:4242", "reap"] and "reap-with-timeout" not in log


def test_posix_interrupt_still_kills_and_reaps(monkeypatch: pytest.MonkeyPatch) -> None:
    log = posix_seams(monkeypatch, exits_after=1)

    def boom(proc: Any) -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        ab.run_contained(["x"], {}, Path("."), 30, None, None, on_start=boom)
    assert log == ["killpg:4242", "reap"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX process groups; runs on the Linux CI job")
def test_posix_real_grandchild_in_the_group_is_killed(tmp_path: Path) -> None:
    out = tmp_path / "out.txt"
    with out.open("wb") as sink:
        rc, timed_out, _ = ab.run_contained(
            ["/bin/sh", "-c", "sleep 60 & echo $!; exit 0"],
            {"PATH": "/bin:/usr/bin"},
            tmp_path,
            30,
            sink,
            None,
        )
    pid = int(out.read_text().split()[0])
    assert rc == 0 and not timed_out
    for _ in range(100):  # the orphan is reaped by init once killed
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        raise AssertionError(f"grandchild {pid} survived the group kill")
