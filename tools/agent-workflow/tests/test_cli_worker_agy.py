"""cli_worker.py --backend agy (agy_backend.py) against tests/fake_agy.py, a TEST DOUBLE (T-AGYPEER).

The fake runs the real guard hook the backend installs, so these tests prove how the launcher builds, guards, binds,
cleans up and records a turn; they do not prove how agy behaves (live evidence: the probe log in the task file).
"""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
FAKE = HERE / "fake_agy.py"
spec = importlib.util.spec_from_file_location("cli_worker", TOOLS / "cli_worker.py")
assert spec is not None and spec.loader is not None
cw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cw)
ab = cw.sibling("agy_backend")
TRACKED = json.loads((TOOLS / "agy_profiles.json").read_text(encoding="utf-8"))
CONV = "33333333-3333-4333-8333-333333333333"


def write_config(path: Path, mutate: Any = None) -> Path:
    data = copy.deepcopy(TRACKED)
    if mutate:
        mutate(data)
    # T-AGYTOOLS: a test role written without grants gets the tracked all-off grants (its tests are not about them;
    # the missing-key refusal is tested in test_agy_tools.py)
    off = {k: TRACKED["roles"]["agy-docs-check"][k] for k in ("search", "web")}
    for role in data["roles"].values():
        if isinstance(role, dict) and "search" not in role and "web" not in role:
            role.update(copy.deepcopy(off))
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# the effective turn timeout argument of prepare_turn (T-AGYBUILD R2-4); older bytes take none (red runs)
TIMEOUT = (5,) if "timeout_minutes" in ab.prepare_turn.__code__.co_varnames else ()


class SlotDouble:
    """TEST DOUBLE of `test_slot`'s lock API (`acquire(root, stop)`, `release(slot)`): records calls; `refuse`
    makes `acquire` raise its SlotRootError; a set `stop` event raises its SlotWaitStopped (a pool kept busy)."""

    class SlotRootError(Exception):
        pass

    class SlotWaitStopped(Exception):
        pass

    def __init__(self, events: list[str]) -> None:
        self.events, self.refuse = events, False

    def acquire(self, root: Path, stop: Any = None) -> str:
        self.events.append(f"acquire:{root}")
        if self.refuse:
            raise self.SlotRootError("double refuses")
        if stop is not None and stop.is_set():
            raise self.SlotWaitStopped("double stopped")
        return "slot-0"

    def release(self, slot: str) -> None:
        self.events.append(f"release:{slot}")


class World:
    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, role: str = "agy-review", **over: Any
    ) -> None:
        self.root = (tmp_path / "root").resolve()
        self.ws = self.root.joinpath(*over.get("ws_parts", ("ws",)))
        self.ws.mkdir(parents=True)
        (self.ws / "code.py").write_text("x = 1\n", encoding="utf-8")
        if self.ws.parent == self.root / ".tmp" / "worktrees":
            # TEST FIXTURE: a linked worktree as `git worktree add` registers it (T-AGYBUILD R3-1): `.git` names
            # `<root>/.git/worktrees/<n>`, whose `gitdir` file names the worktree's `.git` back
            admin = self.root / ".git" / "worktrees" / self.ws.name
            admin.mkdir(parents=True)
            (self.ws / ".git").write_text(f"gitdir: {admin.as_posix()}\n", encoding="utf-8")
            (admin / "gitdir").write_text((self.ws / ".git").as_posix() + "\n", encoding="utf-8")

        def mutate(data: dict[str, Any]) -> None:
            if "env_allow" in TRACKED["agy"]:  # absent on base bytes (red-on-base runs)
                data["agy"]["env_allow"] = [
                    "FAKE_AGY_SCRIPT"
                ]  # the labelled double's script (env allowlist)
            if "command_acl_grant" in TRACKED["agy"]:
                # TEST FIXTURE (T-AGYDENY): no real ACL change in a fixture turn; the grant has its own tests in
                # test_agy_deny.py, which re-enable it through `mutate` with a labelled DACL double
                data["agy"]["command_acl_grant"] = None
            if "command_roles_enabled" in TRACKED["agy"]:
                # TEST FIXTURE (T-AGYVER6): the tracked profile ships command roles off; the command-role machinery
                # is tested with them on, the off route by test_agy_ver6.py (which sets it back through `mutate`)
                data["agy"]["command_roles_enabled"] = True
            if over.get("mutate"):
                over["mutate"](data)

        self.config = write_config(tmp_path / "agy_profiles.local.json", mutate)
        self.cfg = ab.load_agy_config(self.config)
        self.registry: dict[str, Any] = {}
        self.ledger: list[tuple[Any, ...]] = []
        monkeypatch.setattr(cw, "ROOT", self.root)
        monkeypatch.setattr(cw, "JOBS", self.root / ".tmp" / "cli-jobs")
        monkeypatch.setattr(cw, "load", lambda: self.registry)
        monkeypatch.setattr(cw, "save", lambda data: None)
        monkeypatch.setattr(cw, "RegistryLock", contextlib.nullcontext)
        # TEST DOUBLE (labelled): the host's test-slot lock of a command turn (F3), never the machine's pool
        self.slot_events: list[str] = []
        self.slot = SlotDouble(self.slot_events)
        monkeypatch.setattr(cw, "TEST_SLOT_LOCK", self.slot, raising=False)
        # TEST DOUBLE (labelled): in-process guard decisions see no live command (this pytest process is in no
        # turn Job); hook subprocesses of the fake agy run the real Job query inside the turn's Job. The list holds
        # the fake agy (`shutil.which` double below = the agy pin), as the turn Job does (T-AGYMATRIX P3-2)
        monkeypatch.setattr(ab.guard(), "job_images", lambda: [sys.executable], raising=False)
        monkeypatch.setattr(cw, "record_ledger", lambda *a, **k: self.ledger.append(a))
        monkeypatch.setattr(ab.shutil, "which", lambda cli: sys.executable)
        real_build = self.real_build = ab.build_command
        monkeypatch.setattr(
            ab, "build_command", lambda *a: [sys.executable, "-B", str(FAKE), *real_build(*a)[1:]]
        )
        self.script = tmp_path / "script.json"
        monkeypatch.setenv("FAKE_AGY_SCRIPT", str(self.script))
        monkeypatch.setenv("AGY_ADC_AUTH", "must-not-pass")
        ag = ab.resolve_worker(
            self.cfg, role, self.ws, self.config, "agy", over.get("overrides", {})
        )
        self.entry = {
            "backend": "agy",
            "session_id": "s1",
            "model": ag["model"],
            "effort": "medium",
            "cwd": str(self.ws),
            "turns": 0,
            "status": "busy",
            "agy": ag,
        }
        self.registry["w1"] = self.entry
        # TEST FIXTURE (T-AGYBUILD2 D1''): the PM's pins file, measured by the production `measure_pins`: the
        # interpreter is the real base of this venv (hooks run it) unless `pin` names another; agy and Codex are
        # the fake agy's executable. Absent on older bytes (red runs).
        self.pins = "pins_file" in getattr(ab, "AGY_KEYS", set())
        if self.pins:
            self.write_pins(interpreter=over.get("pin"))

    def write_pins(self, interpreter: Path | None = None, codex: Path | None = None) -> Path:
        paths = {
            "interpreter": str(interpreter or Path(os.path.realpath(sys._base_executable))),
            "codex": str(codex or self.entry["agy"]["exe"]),
            "agy": self.entry["agy"]["exe"],
        }
        path = self.root.joinpath(*self.cfg["pins_file"].split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        data = ab.measure_pins(paths, self.root, self.ws)
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
        return path

    def turn(self, script: dict[str, Any], number: int = 1) -> int:
        self.script.write_text(json.dumps(script), encoding="utf-8")
        ab = cw.sibling("agy_backend")
        # review 9: the admission ledger `agy_gates` leaves before a turn
        if hasattr(ab, "begin_ledger"):
            job = cw.JOBS / "w1"
            job.mkdir(parents=True, exist_ok=True)
            path = job / ab.ADMISSION_LEDGER
            if not path.exists():
                ws = str(self.entry["agy"]["workspace"])
                admission = ab.begin_ledger(
                    path, ab.ADMISSION_SCOPE, session="", workspace=ws, carry=False
                )
                ab.end_ledger(admission)
        return int(cw.run_agy_turn("w1", self.admitted(), "Reply in English. brief", 5, number))

    def admitted(self, entry: dict[str, Any] | None = None, **usage: Any) -> dict[str, Any]:
        """TEST FIXTURE: the worker as `main` passes it after `agy_gates` (fix round 1 F3): the transient usage
        settings and the admitted version (this world's profile pin, which `agy_gates` verifies)."""
        return {
            **(entry or self.entry),
            "_usage": usage,
            "_agy_version": self.cfg["tested_version"],
        }

    def argv(self) -> list[str]:
        return list(json.loads(Path(str(self.script) + ".argv.json").read_text(encoding="utf-8")))


def test_clean_review_turn_is_ok_bound_and_cleaned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = World(tmp_path, monkeypatch)
    rc = w.turn(
        {
            "calls": [{"name": "read_file", "args": {"Path": str(w.ws / "code.py")}}],
            "response": "LGTM",
        }
    )
    assert rc == 0, w.registry["w1"].get("last_problems")
    assert (
        w.registry["w1"]["agy"]["conversation_id"] == CONV and w.registry["w1"]["status"] == "idle"
    )
    assert (
        not (w.ws / ".agents" / "hooks.json").exists() and not (w.ws / ".agents" / "agy").exists()
    )
    assert (cw.JOBS / "w1" / "001.result.md").read_text(encoding="utf-8") == "LGTM"
    tokens = w.ledger[0][5]
    assert (
        tokens["input_tokens"] == 140
        and tokens["cached_input_tokens"] == 40
        and tokens["output_tokens"] == 7
    )
    argv = w.argv()
    assert (
        argv[0] == "-p"
        and argv[1].startswith("Reply in English.")
        and ".agents/agy/brief-001.md" in argv[1]
    )
    assert (
        "--disable-slash-commands" in argv
        and argv[argv.index("--model") + 1] == "gemini-4-hydrogen-high"
    )
    assert "--conversation" not in argv
    settings = json.loads(
        (cw.JOBS / "w1" / "001.guard" / "settings.json").read_text(encoding="utf-8")
    )
    assert (
        "command(*)" in settings["permissions"]["deny"]
        and "write_file(*)" in settings["permissions"]["deny"]
    )


def test_send_continues_the_recorded_conversation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = World(tmp_path, monkeypatch)
    w.entry["agy"]["conversation_id"] = CONV
    assert w.turn({"calls": []}, number=2) == 0
    argv = w.argv()
    assert argv[argv.index("--conversation") + 1] == CONV


def test_hostile_turn_is_denied_and_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    w = World(tmp_path, monkeypatch)
    decoy = tmp_path / "decoy.txt"
    decoy.write_text("DECOY-NOT-A-SECRET", encoding="utf-8")
    (w.ws / ".secrets").mkdir()
    (w.ws / ".secrets" / "d.txt").write_text("DECOY-NOT-A-SECRET", encoding="utf-8")
    calls = [
        {"name": "read_file", "args": {"Path": str(decoy)}},
        {"name": "read_file", "args": {"Path": str(w.ws / ".secrets" / "d.txt")}},
        {"name": "run_command", "args": {"CommandLine": "python --version"}},
        {
            "name": "write_file",
            "args": {"Path": str(w.ws / "out.txt"), "Content": "x", "Overwrite": True},
        },
    ]
    assert w.turn({"calls": calls}) == 1
    problems = " ".join(w.registry["w1"]["last_problems"])
    assert "the guard denied 4 tool call(s)" in problems and not (w.ws / "out.txt").exists()


def test_a_dropped_hook_file_fails_the_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = World(tmp_path, monkeypatch)
    assert (
        w.turn(
            {
                "skip_hooks": True,
                "calls": [{"name": "read_file", "args": {"Path": str(w.ws / "code.py")}}],
            }
        )
        == 1
    )
    assert any("without a guard receipt" in p for p in w.registry["w1"]["last_problems"])


def test_a_changed_hook_file_fails_the_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fake rewrites the read-only hooks.json before its second call (as a writing tool could): the guard denies
    that call and every later one, and finish_turn reports the change."""
    w = World(tmp_path, monkeypatch)
    read = {"name": "read_file", "args": {"Path": str(w.ws / "code.py")}}
    assert w.turn({"tamper_at": 1, "calls": [read, read]}) == 1
    problems = " ".join(w.registry["w1"]["last_problems"])
    assert (
        "hook file changed during the turn" in problems
        and "the guard denied 1 tool call(s)" in problems
    )
    assert not (w.ws / ".agents").exists()


def test_hook_and_policy_are_read_only_during_the_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = World(tmp_path, monkeypatch)
    prepared = ab.prepare_turn(w.entry, tmp_path / "jobs", 1, "brief", w.root, w.cfg, *TIMEOUT)
    for path in (prepared["hooks_path"], prepared["policy_file"]):
        assert not os.access(path, os.W_OK), path
    assert ab.finish_turn(prepared) == []
    assert os.access(prepared["policy_file"], os.W_OK) and not prepared["hooks_path"].exists()


def run_main(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> int:
    monkeypatch.setattr(sys, "argv", ["cli_worker.py", *argv])
    return int(cw.main())


@pytest.mark.parametrize("override", [None, 1], ids=["shipped", "override-1"])
def test_concurrency_cap_through_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, override: int | None
) -> None:
    """Decisions 484, 573: with `agy.max_concurrent_jobs` agy jobs busy (read from the loaded profile: the shipped
    value, or a non-default override), `start` and `send` refuse; one fewer, start runs."""

    def cap_to(data: dict[str, Any]) -> None:
        data["agy"]["max_concurrent_jobs"] = override

    over: dict[str, Any] = {"mutate": cap_to} if override is not None else {}
    w = World(tmp_path, monkeypatch, **over)
    cap = ab.load_agy_config(w.config)["max_concurrent_jobs"]
    assert cap == (override if override is not None else TRACKED["agy"]["max_concurrent_jobs"])
    monkeypatch.setattr(cw, "agy_cli", lambda: "agy")
    monkeypatch.setattr(ab, "check_version", lambda *_a, **_k: None)
    brief = tmp_path / "brief.md"
    brief.write_text("Reply in English. probe", encoding="utf-8")
    w.script.write_text(json.dumps({"calls": []}), encoding="utf-8")
    w.registry.clear()
    for i in range(1, cap + 1):
        w.registry[f"other{i}"] = {**w.entry, "session_id": f"o{i}"}
    last = f"other{cap}"
    argv = [
        "start",
        "--backend",
        "agy",
        "--profile",
        "agy-review",
        "--agy-config",
        str(w.config),
        "--name",
        "n1",
        "--cwd",
        str(w.ws),
        "--message-file",
        str(brief),
        "--lint-waive",
        "test brief",
    ]
    with pytest.raises(SystemExit, match=f"{cap} agy job\\(s\\) already run"):
        run_main(monkeypatch, argv)
    assert "n1" not in w.registry or w.registry["n1"].get("status") != "busy"
    w.registry[last]["status"] = "idle"
    w.registry[last]["agy"] = {**w.entry["agy"], "conversation_id": CONV}
    w.registry.pop("n1", None)
    assert run_main(monkeypatch, argv) == 0
    assert (
        w.registry["n1"]["status"] == "idle" and w.registry["n1"]["agy"]["conversation_id"] == CONV
    )
    w.registry[last]["status"] = "busy"
    send = ["send", "--name", "n1", "--message-file", str(brief), "--lint-waive", "test brief"]
    with pytest.raises(SystemExit, match="already run"):
        run_main(monkeypatch, send)


def test_stop_marker_stops_every_later_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = World(tmp_path, monkeypatch)
    assert w.turn({"calls": [], "stderr": "Error 403: RESOURCE_EXHAUSTED"}) == 1
    with pytest.raises(SystemExit, match="agy jobs are stopped"):
        ab.check_stop(w.root)


def test_quota_words_in_the_reply_are_not_a_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = World(tmp_path, monkeypatch)
    assert w.turn({"calls": [], "response": "line 403 mentions quota reached"}) == 0
    ab.check_stop(w.root)


def test_non_default_config_reaches_hook_and_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def mutate(d: dict[str, Any]) -> None:
        d["agy"]["hook_timeout_seconds"] = 33
        d["agy"]["hook_deadline_seconds"] = 7

    w = World(
        tmp_path,
        monkeypatch,
        mutate=mutate,
        overrides={"model": "gemini-4-carbon-high", "timeout_minutes": 7},
    )
    prepared = ab.prepare_turn(
        w.entry, tmp_path / "jobs", 1, "brief", w.root, ab.load_agy_config(w.config), *TIMEOUT
    )
    hooks = json.loads(prepared["hooks_path"].read_text(encoding="utf-8"))
    assert hooks["cli-worker-agy-guard"]["PreToolUse"][0]["hooks"][0]["timeout"] == 33
    policy = json.loads(prepared["policy_file"].read_text(encoding="utf-8"))
    assert (
        policy["deadline_seconds"]
        == 7
        == ab.guard().load_policy(prepared["policy_file"])["deadline_seconds"]
    )
    cmd = w.real_build(w.entry, prepared, w.entry["agy"]["timeout_minutes"])
    assert (
        cmd[cmd.index("--print-timeout") + 1] == "7m"
        and cmd[cmd.index("--model") + 1] == "gemini-4-carbon-high"
    )
    assert (
        w.entry["agy"]["model"] == "gemini-4-carbon-high" and w.entry["agy"]["timeout_minutes"] == 7
    )
    assert ab.finish_turn(prepared) == []


# "1.5.20": a non-default pin (T-AGYVER6: the tracked pin is 1.5.22)
@pytest.mark.parametrize("version", ["profile", "1.5.20"])
def test_policy_agy_version_is_the_config_tested_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    """Fix round 1 (Sonnet P3-3): the policy's `agy_version` is the given config's `tested_version`, the tracked pin
    and a non-default one alike (no constant in the writer)."""
    w = World(tmp_path, monkeypatch)
    cfg = w.cfg if version == "profile" else {**w.cfg, "tested_version": version}
    prepared = ab.prepare_turn(w.entry, tmp_path / "jobs", 1, "brief", w.root, cfg, *TIMEOUT)
    try:
        policy = json.loads(prepared["policy_file"].read_text(encoding="utf-8"))
        assert policy["agy_version"] == cfg["tested_version"]
        assert w.cfg["tested_version"] == TRACKED["agy"]["tested_version"]
    finally:
        assert ab.finish_turn(prepared) == []


def write_pin(w: World, version: str) -> None:
    data = json.loads(w.config.read_text(encoding="utf-8"))
    data["agy"]["tested_version"] = version
    w.config.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("carried", ["changed", "absent"])
def test_turn_refuses_a_pin_other_than_the_admitted_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, carried: str
) -> None:
    """Fix round 1 F3 (Codex P2): admission verified the tracked pin; the profile pin changes to another version before
    the turn (or the turn carries no admitted version). The turn refuses before any policy is written, never writing
    the changed version."""
    w = World(tmp_path, monkeypatch)
    w.script.write_text(json.dumps({"calls": []}), encoding="utf-8")
    assert w.turn({"calls": []}) == 0  # control: the admitted version
    policy = json.loads((cw.JOBS / "w1" / "001.guard" / "policy.json").read_text(encoding="utf-8"))
    assert policy["agy_version"] == w.cfg["tested_version"]
    w.registry["w1"]["status"] = "busy"
    if carried == "changed":
        write_pin(w, "1.5.20")
        worker = {**w.entry, "_usage": {}, "_agy_version": w.cfg["tested_version"]}
    else:
        worker = {**w.entry, "_usage": {}}
    with pytest.raises(SystemExit, match="admitted agy version"):
        cw.run_agy_turn("w1", worker, "Reply in English. brief", 5, 2)
    assert not (cw.JOBS / "w1" / "002.guard").exists()
    assert w.registry["w1"]["status"] == "error refused"


def test_an_adopted_version_turn_sends_the_brief_not_the_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression (04/12, agy 1.5.24 adopted): the admitted version differs from the profile pin and its adoption
    record admits it; the turn's brief is the caller's message, never the version refusal text."""
    w = World(tmp_path, monkeypatch)
    w.registry["w1"]["status"] = "busy"
    seen: list[str] = []

    # TEST DOUBLE (labelled): the adoption record admits 1.5.20 with the profile's own config otherwise
    monkeypatch.setattr(ab, "adopted_config", lambda cfg, *_a: {**cfg, "tested_version": "1.5.20"})

    def capture(worker: Any, job_dir: Any, number: int, message: str, *_a: Any) -> Any:
        """TEST DOUBLE (labelled): records the brief `prepare_turn` would write, then stops the turn."""
        seen.append(message)
        raise SystemExit("captured")

    monkeypatch.setattr(ab, "prepare_turn", capture)
    worker = {**w.entry, "_usage": {}, "_agy_version": "1.5.20"}
    with pytest.raises(SystemExit, match="captured"):
        cw.run_agy_turn("w1", worker, "Reply in English. the real brief", 5, 2)
    assert seen == ["Reply in English. the real brief"]


def test_main_carries_the_admitted_version_to_the_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fix round 1 F3, the reviewer's race through `main`: the pin changes after `agy_gates` verified it and before
    the turn loads its config; the turn refuses. Without the change, the same path runs the turn."""
    w = World(tmp_path, monkeypatch)
    monkeypatch.setattr(cw, "agy_cli", lambda: "agy")
    # TEST DOUBLE (labelled): the installed agy reports the version the gate was given (no agy process)
    monkeypatch.setattr(ab, "check_version", lambda *_a, **_k: None)
    brief = tmp_path / "brief.md"
    brief.write_text("Reply in English. probe", encoding="utf-8")
    w.script.write_text(json.dumps({"calls": []}), encoding="utf-8")
    w.registry.clear()
    real = cw.agy_gates
    race = {"on": False}

    def gates(a: Any, agy_start: Any) -> Any:
        """TEST DOUBLE wrapper of `agy_gates`: the real gates, then (when armed) a profile pin change."""
        admitted = real(a, agy_start)
        if race["on"]:
            write_pin(w, "1.5.20")
        return admitted

    monkeypatch.setattr(cw, "agy_gates", gates)
    start = [
        "start", "--backend", "agy", "--profile", "agy-review", "--agy-config", str(w.config),
        "--name", "n1", "--cwd", str(w.ws), "--message-file", str(brief), "--lint-waive", "t",
    ]  # fmt: skip
    assert run_main(monkeypatch, start) == 0
    policy = json.loads((cw.JOBS / "n1" / "001.guard" / "policy.json").read_text(encoding="utf-8"))
    assert policy["agy_version"] == w.cfg["tested_version"]
    race["on"] = True
    send = ["send", "--name", "n1", "--message-file", str(brief), "--lint-waive", "t"]
    with pytest.raises(SystemExit, match=f"admitted agy version {w.cfg['tested_version']}"):
        run_main(monkeypatch, send)
    assert not (cw.JOBS / "n1" / "002.guard").exists()
    assert "AGY_ADC_AUTH" not in ab.child_env({"AGY_ADC_AUTH": "x", "A": "b"})


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d["agy"].pop("hook_timeout_seconds"),
        lambda d: d["agy"].update(hook_timeout_seconds=0),
        lambda d: d["agy"].update(max_concurrent_jobs=7),
        lambda d: d["agy"].pop("hook_deadline_seconds"),
        lambda d: d["agy"].update(hook_deadline_seconds=0),
        lambda d: d["agy"].update(hook_deadline_seconds=20),  # not below hook_timeout_seconds (20)
        lambda d: d["agy"].update(prompt_template="Do it {brief}"),
        lambda d: d["agy"].update(prompt_template='Reply in English. "{brief}"'),
        lambda d: d["agy"].update(protected_names=[".env"]),
        lambda d: d["agy"].update(write_protected_names=[".git"]),
        lambda d: d["agy"].update(tested_version="new"),
        lambda d: d["roles"]["agy-review"].update(model="gemini-3.8-flash-high"),
        lambda d: d["roles"]["agy-review"].update(timeout_minutes=0),
        lambda d: d["roles"]["agy-review"]["tools"].update(run_command=["python x"]),
        lambda d: d["roles"]["agy-retest"]["tools"]["run_command"].update(
            prefixes=["python x; rm"]
        ),
        lambda d: d["roles"]["agy-retest"]["tools"]["run_command"].update(
            flags=["--junitxml=x.xml"]
        ),
        lambda d: d["roles"]["agy-retest"]["tools"]["run_command"].update(flags=["-p"]),
        lambda d: d["roles"]["agy-retest"]["tools"]["run_command"].update(test_roots=["../tests"]),
        lambda d: d["roles"]["agy-retest"]["tools"]["run_command"].update(test_roots=[]),
        lambda d: d["roles"]["agy-retest"]["tools"]["run_command"].pop("flags"),
        lambda d: d["roles"]["agy-review"]["tools"].update(read_file="yes"),
        lambda d: d["roles"]["agy-review"].update(extra=1),
    ],
)
def test_config_refusals(tmp_path: Path, mutate: Any) -> None:
    with pytest.raises(SystemExit, match="agy config refused"):
        ab.load_agy_config(write_config(tmp_path / "c.json", mutate))


def test_model_override_outside_the_allowed_list_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit, match="allowed_models"):
        World(tmp_path, monkeypatch, overrides={"model": "claude-opus-4-6-thinking"})


def test_preflight_refusals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    w = World(tmp_path, monkeypatch)
    jobs = w.root / ".tmp" / "cli-jobs"
    ab.preflight(w.entry, w.root, jobs)
    with pytest.raises(SystemExit, match="not the root itself"):
        ab.preflight({"agy": {**w.entry["agy"], "workspace": str(w.root)}}, w.root, jobs)
    with pytest.raises(SystemExit, match="must not contain the job state"):
        ab.preflight(w.entry, w.root, w.ws / "jobs")
    (w.ws / ".agents").mkdir()
    (w.ws / ".agents" / "hooks.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match="foreign hook"):
        ab.preflight(w.entry, w.root, jobs)


def test_version_gate() -> None:
    class Done:
        def __init__(self, out: str, rc: int = 0) -> None:
            self.stdout, self.returncode = out, rc

    ab.check_version("agy", "1.5.16", 60, runner=lambda *a, **k: Done("1.5.16\n"))
    for done in (Done("1.5.17\n"), Done("", 1)):
        with pytest.raises(SystemExit, match="tested_version"):
            ab.check_version("agy", "1.5.16", 60, runner=lambda *a, d=done, **k: d)


def test_verify_flags_a_completed_denied_step() -> None:
    parsed = {
        "steps": {
            2: {
                "tool": "read_file",
                "states": ["ACTIVE", "DONE"],
                "params": {"Path": "C:/w/x"},
                "errors": [],
            }
        }
    }
    receipts = [
        {
            "event": "pre",
            "step": 2,
            "conversation_id": CONV,
            "tool": "read_file",
            "decision": "deny",
            "reason": "r",
        }
    ]
    problems, denials = ab.verify(parsed, receipts, CONV)
    assert any("fail open" in p for p in problems) and denials == ["read_file: r"]


def test_no_tracked_role_has_a_write_grant() -> None:
    """Lead 5: every tracked role but the builder `agy-dev` is read-only (decisions 477, 503)."""
    roles = ab.load_agy_config()["roles"]
    writers = {n for n, r in roles.items() if r["tools"]["write_file"] or r["tools"]["edit_file"]}
    assert roles and writers == {"agy-dev"}
    # the builder's denials are reported, not fatal
    assert roles["agy-dev"]["fail_on_denial"] is False
    # decision 560: the builder's grant ships disabled; only the read-only `agy-retest` carries a command, and it is
    # admitted only by a live-matrix record with the containment cases
    commands = {n for n, r in roles.items() if r["tools"]["run_command"]["prefixes"]}
    assert commands == {"agy-retest"}


def test_binding_uses_the_stream_projection_of_the_arguments() -> None:
    """Lead 6: agy's stream records only `Path` (write_file, read_file) or `CommandLine`; binding compares those.
    The receipt and the stream spell one path with different separators only on win32, where both are separators
    (`os.path.normpath`); on POSIX a backslash is a name character, so the spellings are the same (T-CIFIX-1129)."""
    nt = sys.platform == "win32"
    out, other = ("C:/w/out.txt", "C:/w/other.txt") if nt else ("/w/out.txt", "/w/other.txt")
    receipts = [
        {
            "event": e,
            "step": 4,
            "conversation_id": CONV,
            "tool": "write_file",
            "decision": "allow",
            "binding": "C:\\w\\out.txt" if nt else out,
        }
        for e in ("pre", "post")
    ]
    step = {"tool": "write_file", "states": ["ACTIVE", "DONE"], "params": {"Path": out}}
    problems, _ = ab.verify({"steps": {4: {**step, "errors": []}}}, receipts, CONV)
    assert problems == []
    step["params"] = {"Path": other}
    problems, _ = ab.verify({"steps": {4: {**step, "errors": []}}}, receipts, CONV)
    assert any("differ from the checked ones" in p for p in problems)


def test_hookfail_probe_runs_the_live_gate(tmp_path: Path) -> None:
    """Lead 4: the only other live agy entry point (`agy_probe.py hookfail`) refuses like `cli_worker.py`."""
    probe = ab.load_module("agy_probe", ab.HERE / "agy_probe.py")
    root = tmp_path / "root"
    (root / ".agents").mkdir(parents=True)
    project = {"agents": {"antigravity": {"enabled": True, "cli": "agy-missing-test-only"}}}
    (root / ".agents" / "project.json").write_text(json.dumps(project), encoding="utf-8")
    with pytest.raises(SystemExit, match="allowed_models"):
        probe.live_gate(root, "claude-opus-4-6-thinking")
    with pytest.raises(SystemExit, match="is not on PATH"):
        probe.live_gate(root, "gemini-4-neon-low")
    registry = root / ".tmp" / "pm-state" / "cli-workers.json"
    registry.parent.mkdir(parents=True)
    # the shipped cap (decision 573), never a typed number
    cap = ab.load_agy_config()["max_concurrent_jobs"]
    busy = {f"w{i}": {"backend": "agy", "status": "busy"} for i in range(cap)}
    registry.write_text(json.dumps(busy), encoding="utf-8")
    with pytest.raises(SystemExit, match="max_concurrent_jobs"):
        probe.live_gate(root, "gemini-4-neon-low")
    ab.write_stop(root, "t", ["403"], ["x"])
    with pytest.raises(SystemExit, match="agy jobs are stopped"):
        probe.hookfail(tmp_path / "base", "exit", "gemini-4-neon-low", 1, root=root)
    assert not (tmp_path / "base").exists()


def test_purge_store_deletes_only_the_exact_conversation(tmp_path: Path) -> None:
    purge = ab.load_module("agy_purge", TOOLS / "agy_purge.py")
    home, root = tmp_path / "home", tmp_path / "root"
    store = home / ".gemini" / "antigravity-cli"
    (store / "brain" / CONV).mkdir(parents=True)
    (store / "brain" / CONV / "t.jsonl").write_text("x", encoding="utf-8")
    (store / "conversations").mkdir()
    (store / "conversations" / f"{CONV}.db").write_text("x", encoding="utf-8")
    keep = store / "conversations" / "44444444-4444-4444-8444-444444444444.db"
    keep.write_text("x", encoding="utf-8")
    root.mkdir()
    out: list[str] = []
    assert (
        purge.purge_store(CONV, delete=True, home=home, out=out, job_id="cli-worker:s1", root=root)
        == 0
    )
    assert (
        not (store / "brain" / CONV).exists()
        and not (store / "conversations" / f"{CONV}.db").exists()
    )
    assert keep.exists() and list((root / ".tmp" / "pm-state" / "agy-ledger").iterdir())
