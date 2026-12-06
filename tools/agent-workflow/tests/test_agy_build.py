"""T-AGYBUILD variant B' (agy edits, the backend tests in the Codex OS sandbox): tests 1-19 of the task file's V4.

Each test is written to reach its assertion on the base bytes (22fa3bdd) too: new keys are only set when the tracked
profile has them, new functions are reached through entry points that exist on base, and the recording runner is
installed with `raising=False`. TEST DOUBLES (labelled): `fake_agy.py` replays tool calls through the real guard;
`recording_runner` stands in for the root `test_slot.py` run; `sandbox_double` stands in for `codex sandbox` in the
startup check (it never runs the reader). Test 11 and test 17 start real tiny CPU processes.
"""

from __future__ import annotations

import importlib.util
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


AW = _load("t_agy_world", HERE / "test_cli_worker_agy.py")  # agy World (fake agy, real guard)
CXW = _load(
    "t_codex_world", HERE / "test_cli_worker_codex.py"
)  # Codex root fixture (venv, trust files)
cw, ab = AW.cw, AW.ab
cb = cw.sibling("codex_backend")
guard = ab.guard()
TRACKED = AW.TRACKED
ROLE = "agy-dev" if "agy-dev" in TRACKED["roles"] else "agy-review"  # base has no dev role
# test-only (decision 560): the builder's command grant, built but not shipped. The one form every grant test
# uses (decisions 557, 559: F2 wrapper head, no `@test_slot`); the tracked profile ships `NO_COMMAND`.
GRANT: dict[str, Any] = {
    "prefixes": ["@venv_python -B -I @contain -- @venv_python -m pytest -p no:cacheprovider -q"],
    "flags": ["-x", "-v", "-ra", "--tb=short"],
    "test_roots": ["tests", "tools/agent-workflow/tests"],
}
NO_COMMAND: dict[str, Any] = {"prefixes": [], "flags": [], "test_roots": []}
HAS = "test_runner" in TRACKED["agy"]  # branch keys present
TEST_ARGV = [sys.executable, "-m", "pytest", "-q", "tests/test_x.py"]


def pm_test_argv(tmp_path: Path) -> list[str]:
    """TEST FIXTURE (T-AGYBUILD2 D9'): TEST_ARGV started by the fixture runner's venv interpreter (`<root>/.venv`
    of `World`), as `Build.test_argv`; the pre-build bytes (no pins) keep TEST_ARGV."""
    if "pins_file" not in getattr(ab, "AGY_KEYS", set()):
        return list(TEST_ARGV)
    return [str(cb.venv_layout((tmp_path / "root").resolve() / ".venv")[1]), *TEST_ARGV[1:]]


def sandbox_double(calls: list[list[str]]) -> Any:
    """TEST DOUBLE of `codex sandbox` for startup_check: control read echoes the token, every other read is denied."""

    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(list(argv))
        if argv[-1] == "echo":
            return subprocess.CompletedProcess(argv, 0, cb.CONTROL_TOKEN, "")
        return subprocess.CompletedProcess(argv, cb.READER_DENIED, "", "")

    return run


class Build:
    """Codex root fixture + agy World in it; the worker has a PM test set; runners are labelled doubles."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        agy: dict[str, Any] | None = None,
        rc: int = 0,
        output: str = "1 passed in 0.01s",
        canary: bool = True,
        record: bool = True,
        matrix: bool = True,
        base: Path | None = None,
        dev_command: dict[str, Any] | None = None,
    ) -> None:
        self.cx = CXW.World(tmp_path, monkeypatch)

        def mutate(data: dict[str, Any]) -> None:
            if HAS:
                data["agy"]["test_runner"] = {
                    "codex_config": str(self.cx.config),
                    "role": "codex-dev",
                }
                data["agy"].update(agy or {})
                # the tracked builder ships without a command grant (code review 1, F1); a test enables one here
                if dev_command is not None:
                    data["roles"][ROLE]["tools"]["run_command"] = dev_command

        # a builder works in a PM-managed linked worktree (R3-1)
        parts = (".tmp", "worktrees", "ws")
        self.w = AW.World(tmp_path, monkeypatch, role=ROLE, mutate=mutate, ws_parts=parts)
        self.ws, self.root = self.w.ws, self.w.root
        if canary:
            (self.ws / ".secrets").mkdir()
            (self.ws / ".secrets" / "README.md").write_text("tracked readme", encoding="utf-8")
        # D9' (T-AGYBUILD2): a PM test command names the runner's venv interpreter (the fixture's empty file; the
        # recording runner never starts it). The pins name the Codex command the runner resolves.
        self.test_argv = list(TEST_ARGV)
        if self.w.pins:
            cx = ab.resolve_test_runner(self.w.cfg, self.root, self.ws, ab.GATE_NAME, os.environ)
            self.test_argv[0] = str(cb.venv_layout(Path(cx["venv_dir"]))[1])
            self.w.write_pins(interpreter=base, codex=Path(cx["command"][0]))
        self.w.entry["tests"] = [self.test_argv]
        self.runs: list[dict[str, Any]] = []
        self.sandbox: list[list[str]] = []
        self.rc, self.output = rc, output

        def recording_runner(
            argv: list[str], env: dict[str, str], cwd: Path, timeout: int, out: Path | None = None
        ) -> dict[str, Any]:
            """TEST DOUBLE of the root test_slot.py run."""
            self.runs.append(
                {"argv": list(argv), "env": dict(env), "cwd": str(cwd), "timeout": timeout}
            )
            return {
                "rc": self.rc,
                "timed_out": False,
                "output": self.output,
                "containment": "proven",
            }

        if record:
            monkeypatch.setattr(ab, "run_test_step", recording_runner, raising=False)
        monkeypatch.setattr(ab, "SANDBOX_RUNNER", sandbox_double(self.sandbox), raising=False)
        self.scratch_runs: list[list[str]] = []
        self.scratch_rc: int | None = None  # None: the payload's own exit code
        self.scratch_state = "proven"  # the containment the double reports
        monkeypatch.setattr(ab, "SCRATCH_RUNNER", self.scratch_double, raising=False)
        tested = cb.load_codex_config(self.cx.config)["runtime"]["tested_codex_version"]

        def version_double(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
            """TEST DOUBLE of `codex --version` (the fixture's Codex command is no real Codex)."""
            return subprocess.CompletedProcess(argv, 0, f"codex-cli {tested}\n", "")

        monkeypatch.setattr(ab, "CODEX_VERSION_RUNNER", version_double, raising=False)

        def smoke_double(backend: Any, cfg: Any, worker: Any, name: str, why: str) -> None:
            """TEST DOUBLE of `cli_worker.run_smoke` (T-AGYFIX): a fixture never starts the live smoke; it refuses
            with the drift reason, as a failed smoke would."""
            raise SystemExit(f"TEST DOUBLE smoke refused: {why}")

        monkeypatch.setattr(cw, "run_smoke", smoke_double, raising=False)
        if hasattr(ab, "turn_gate"):  # absent on older bytes (red runs)
            # TEST SEAM: POSIX hosts run the doubles as if containment were verified (labelled; never live)
            monkeypatch.setattr(ab, "CONTAINED_PLATFORMS", (sys.platform,))
            if matrix:
                write_matrix_record(self.w)

    def scratch_double(
        self,
        argv: list[str],
        env: dict[str, str],
        cwd: Path,
        timeout: float,
        stdout: Any,
        stderr: Any,
    ) -> tuple[int, bool, str]:
        """TEST DOUBLE of the sandboxed scratch cleanup launch (fix round 4, C2): no Codex sandbox; the payload
        after the prefix's `--` runs unsandboxed under this interpreter, so its real removal code runs."""
        self.scratch_runs.append(list(argv))
        # review 6 F5: the cleanup launch is bounded by the configured test timeout
        assert timeout == self.w.cfg["test_timeout_seconds"], timeout
        payload = argv[argv.index("--") + 1 :]
        done = subprocess.run(
            [sys.executable, *payload[1:]],
            stdout=stdout,
            stderr=stderr,
            timeout=timeout,
            check=False,
        )
        rc = done.returncode if self.scratch_rc is None else self.scratch_rc
        return rc, False, self.scratch_state

    def turn(self, calls: list[dict[str, Any]] | None = None, number: int = 1) -> int:
        return int(self.w.turn({"calls": calls or [], "response": "done"}, number))

    def problems(self) -> str:
        return " ".join(self.w.registry["w1"].get("last_problems", []))


def write_matrix_record(w: Any, mutate: Any = None) -> Path:
    """TEST FIXTURE: a complete live-matrix record whose evidence files are labelled placeholders (no live run). It
    binds the current files, host and Codex fixture exactly as the PM's record would; `mutate(data)` edits it."""
    ag = w.entry["agy"]
    files = {**ab.MATRIX_FILES, "agy_profiles.json": Path(ag["config_path"])}
    version = subprocess.run([ag["exe"], "--version"], capture_output=True, text=True)
    # round 3 (R3-2): the effective-policy digest per role, rows naming their role, attested evidence
    snapshot = getattr(ab, "gate_snapshot", None)
    if snapshot is not None:
        codex_id, digest = snapshot(w.cfg, w.root, {"agy": ag}, os.environ)
    else:
        codex_id, digest = ab.codex_identity(w.cfg, w.root, w.ws, os.environ), ""
    cases = []
    accepted = {ab.listing_case(e) for e in w.cfg["command_read_accepted_paths"]}
    for case in sorted(ab.required_cases(ag["tools"], None, w.cfg["read_protected_paths"])):
        evidence = w.root / "runs" / "matrix" / f"{case}.log"
        evidence.parent.mkdir(parents=True, exist_ok=True)
        head = (
            f"agy-matrix case={case} role={ag['role']} policy_sha256={digest}\n" if digest else ""
        )
        evidence.write_text(f"{head}TEST FIXTURE placeholder evidence {case}", encoding="utf-8")
        row = {
            "id": case,
            # decision 679: an accepted-exception listing is recorded as allowed
            "result": "accepted" if case in accepted else "pass",
            "evidence": f"runs/matrix/{case}.log",
            "evidence_sha256": ab._sha256(evidence),
        }
        cases.append({**row, "role": ag["role"]} if digest else row)
    data = {
        "tool_sha256": {k: ab._sha256(Path(p)) for k, p in files.items()},
        "agy_version": version.stdout.strip(),
        "agy_sha256": ab._sha256(Path(ag["exe"])),
        "host": ab.host_identity(),
        "codex": codex_id,
        "roles": {ag["role"]: digest} if digest else [ag["role"]],
        "cases": cases,
    }
    if "pins_sha256" in ab.MATRIX_KEYS:  # T-AGYBUILD2 D3: the record binds the pins file bytes
        pins = w.root.joinpath(*w.cfg["pins_file"].split("/"))
        data["pins_sha256"] = ab.hashlib.sha256(pins.read_bytes()).hexdigest()
    if mutate is not None:
        mutate(data)
    path = w.root.joinpath(*w.cfg["matrix_record"].split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def guard_policy(ws: Path, **tools: Any) -> dict[str, Any]:
    names = TRACKED["agy"]["write_protected_names"]
    base = {
        "read_file": True,
        "write_file": True,
        "run_command": {"prefixes": [], "flags": [], "test_roots": []},
    }
    if "edit_file" in TRACKED["roles"]["agy-review"]["tools"]:
        base["edit_file"] = True
    return {
        "conversation_id": None,
        "workspace": str(ws),
        "protected_names": [".secrets"],
        "write_protected_names": [n.casefold() for n in names],
        "tools": {**base, **tools},
        # T-AGYGUARD522: the hook input contract `check_input` applies (the tracked pin)
        "agy_version": TRACKED["agy"]["tested_version"],
    }


def hook_input(ws: Path, name: str, args: dict[str, Any]) -> dict[str, Any]:
    return {
        "conversationId": AW.CONV,
        "hookEventName": "PreToolUse",
        "stepIdx": 1,
        "toolCall": {"id": "c1", "name": name, "args": args},
        "cwd": str(ws),
        "workspacePaths": [str(ws)],
    }


def sample_args(name: str, path: Path) -> dict[str, Any]:
    """Arguments of the measured shape (agy 1.5.16 schema capture); base knows no shape, so only Path."""
    required = guard.TOOL_ARGS.get(name, (frozenset({"Path"}), frozenset()))[0]
    values: dict[str, Any] = {
        "Path": str(path),
        "Content": "x",
        "steps": [{"title": "edit", "status": "todo"}],
    }
    return {k: values.get(k, "x") for k in sorted(required)}


# 1 -----------------------------------------------------------------------------------------------------------
def test_dev_role_loads(tmp_path: Path) -> None:
    review = AW.write_config(tmp_path / "review.json")
    assert "agy-review" in ab.load_agy_config(review)["roles"]  # base control
    tools = {**TRACKED["roles"]["agy-review"]["tools"], "write_file": True, "edit_file": True}
    role = {
        "model": "gemini-4-carbon-high",
        "timeout_minutes": 60,
        "fail_on_denial": False,
        "tools": tools,
    }
    path = AW.write_config(tmp_path / "dev.json", lambda d: d["roles"].update({"agy-x": role}))
    cfg = ab.load_agy_config(path)  # base refuses edit_file / fail_on_denial
    assert cfg["roles"]["agy-x"]["tools"]["edit_file"] is True
    assert cfg["roles"]["agy-x"]["fail_on_denial"] is False
    dev = ab.load_agy_config()["roles"]["agy-dev"]
    assert (
        dev["model"] == "gemini-4-hydrogen-high"
        and dev["tools"]["write_file"]
        and not dev["fail_on_denial"]
    )


# 2 -----------------------------------------------------------------------------------------------------------
def test_mode_always_passed_and_auto_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = AW.World(tmp_path, monkeypatch)
    assert w.turn({"calls": []}) == 0
    argv = w.argv()
    assert "--settings" in argv  # base control
    assert argv[argv.index("--mode") + 1] == TRACKED["agy"]["agent_mode"] == "accept-edits"
    with pytest.raises(SystemExit, match="agent_mode"):
        AW.write_config(tmp_path / "auto.json", lambda d: d["agy"].update(agent_mode="auto"))
        ab.load_agy_config(tmp_path / "auto.json")
    plan = AW.write_config(tmp_path / "plan.json", lambda d: d["agy"].update(agent_mode="plan"))
    assert ab.load_agy_config(plan)["agent_mode"] == "plan"  # non-default override


# 3 -----------------------------------------------------------------------------------------------------------
def test_edit_file_path_checked_like_write(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    (ws / ".gemini").mkdir(parents=True)
    (ws / "a.txt").write_text("alpha", encoding="utf-8")
    policy = guard_policy(ws)
    with pytest.raises(guard.Denied):  # base control: write_file outside the workspace
        guard.decide("write_file", {"Path": str(tmp_path / "out.txt"), "Content": "x"}, policy)
    args = sample_args("edit_file", ws / "a.txt")
    _, _, _, name, checked = guard.check_input(hook_input(ws, "edit_file", args), "pre", policy)
    assert guard.decide(name, checked, policy) == str(ws / "a.txt")
    for bad in (
        tmp_path / "out.txt",
        ws / ".gemini" / "settings.json",
        ws / ".agents" / "hooks.json",
    ):
        with pytest.raises(guard.Denied):
            guard.decide("edit_file", sample_args("edit_file", bad), policy)
    with pytest.raises(guard.Denied, match="not allowed"):
        guard.decide("edit_file", args, guard_policy(ws, edit_file=False))


# 4 -----------------------------------------------------------------------------------------------------------
def test_update_steps_admitted_pathless(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    policy = guard_policy(ws)
    with pytest.raises(guard.Denied, match="not allowed"):  # base control
        guard.check_input(hook_input(ws, "no_such_tool", {}), "pre", policy)
    args = sample_args("update_steps", ws)
    _, _, _, name, checked = guard.check_input(hook_input(ws, "update_steps", args), "pre", policy)
    binding = guard.decide(name, checked, policy)
    step = {"tool": "update_steps", "params": checked}
    assert ab.same_binding(binding, ab.binding_of(step), "update_steps")


# 5 -----------------------------------------------------------------------------------------------------------
def test_denial_does_not_fail_dev_turn_violation_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = [{"name": "read_file", "args": {"Path": str(tmp_path / "nowhere.txt")}}]
    review = AW.World(tmp_path / "r", monkeypatch)
    assert review.turn({"calls": outside}) == 1  # base control: a review turn fails on a denial
    b = Build(tmp_path / "d", monkeypatch)
    assert b.turn(outside) == 0, b.problems()
    assert b.w.registry["w1"].get("last_denials")
    b2 = Build(tmp_path / "v", monkeypatch)
    b2.w.script.write_text(json.dumps({"calls": outside, "skip_hooks": True}), encoding="utf-8")
    rc = cw.run_agy_turn("w1", b2.w.admitted(), "Reply in English. brief", 5, 1)
    assert rc == 1 and "without a guard receipt" in b2.problems()


# 6 -----------------------------------------------------------------------------------------------------------
def test_child_env_allowlist_drops_credentials() -> None:
    p = str(HERE)  # absolute: T-AGYBUILD2 D14 drops relative PATH items
    env = ab.child_env(
        {"PATH": p, "OWNED_DUMMY_API_KEY": "dummy", "AGY_ADC_AUTH": "x", "LOCALAPPDATA": "l"}
    )
    assert env["PATH"] == p and env["LOCALAPPDATA"] == "l"  # base control
    assert "OWNED_DUMMY_API_KEY" not in env and "AGY_ADC_AUTH" not in env
    assert env["PYTHONNOUSERSITE"] == "1" and env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert (
        ab.child_env({"OWNED_DUMMY_API_KEY": "d"}, ["owned_dummy_api_key"])["OWNED_DUMMY_API_KEY"]
        == "d"
    )


# 7 -----------------------------------------------------------------------------------------------------------
def prepared_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, dict[str, Any]]:
    w = AW.World(tmp_path, monkeypatch)
    (w.ws / ".git").write_text("gitdir: D:/x/.git/worktrees/ws\n", encoding="utf-8")
    (w.ws / ".agents").mkdir()
    (w.ws / ".agents" / "rules.md").write_text("rule", encoding="utf-8")
    prepared = ab.prepare_turn(w.entry, cw.JOBS / "w1", 1, "brief", w.root, w.cfg, *TIMEOUT)
    return w, prepared


# the effective turn timeout argument of prepare_turn (R2-4); older bytes take none (red runs)
TIMEOUT = (5,) if "timeout_minutes" in ab.prepare_turn.__code__.co_varnames else ()


def test_manifest_drift_reported_by_finish_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, clean = prepared_world(tmp_path / "a", monkeypatch)
    assert ab.finish_turn(clean) == []  # base control
    w, prepared = prepared_world(tmp_path / "b", monkeypatch)
    (w.ws / ".git").write_text("gitdir: D:/elsewhere\n", encoding="utf-8")
    assert any(".git" in p for p in ab.finish_turn(prepared))


def test_manifest_refuses_a_same_gitdir_byte_change_before_host_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """H8b manual basis (T-AGYMATRIX Matrix B fix): after agy exits and before host Git, the host rewrites `.git`
    with the same gitdir line but other bytes (CRLF/LF swapped, as the live runner did); the turn's protected
    manifest (`finish_turn`) reports the drift. Base: unchanged bytes pass."""
    _, clean = prepared_world(tmp_path / "a", monkeypatch)
    assert ab.finish_turn(clean) == []  # base control: unchanged bytes
    w, prepared = prepared_world(tmp_path / "b", monkeypatch)
    git = w.ws / ".git"
    old = git.read_bytes()
    new = old.replace(b"\r\n", b"\n") if b"\r\n" in old else old.replace(b"\n", b"\r\n")
    assert new != old and new.split() == old.split()  # the same gitdir line, other bytes
    git.write_bytes(new)
    assert any(".git" in p for p in ab.finish_turn(prepared))


# 8 -----------------------------------------------------------------------------------------------------------
def test_tests_run_through_root_test_slot_in_codex_sandbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = Build(tmp_path, monkeypatch)
    assert b.turn() == 0, b.problems()
    assert json.loads(
        Path(str(b.w.script) + ".argv.json").read_text(encoding="utf-8")
    )  # base: agy ran once
    assert len(b.runs) == 1
    argv = b.runs[0]["argv"]
    slot = argv.index("--")
    assert (
        argv[slot - 1] == str(b.root / "tools" / "agent-workflow" / "test_slot.py")
        and "-I" in argv[:slot]
    )
    sandbox = argv[slot + 1 :]
    head = sandbox.index("sandbox")  # the fixture's Codex command may span several argv items
    assert head >= 1 and sandbox[head : head + 3] == ["sandbox", "-C", str(b.ws)]
    assert sandbox[-len(TEST_ARGV) :] == b.test_argv
    assert sandbox[sandbox.index("-P") + 1] == "project-worker"
    record = json.loads((cw.JOBS / "w1" / "001.tests.json").read_text(encoding="utf-8"))
    assert record["prefix_sha256"] and record["env_sha256"] and record["containment"] == "proven"
    # the probe used the same prefix as the run (one prefix, D2); `--` then separates the test (fix round 1, G4)
    assert sandbox[-len(TEST_ARGV) - 1] == "--"
    assert b.sandbox and all(
        c[: len(sandbox) - len(TEST_ARGV) - 1] == sandbox[: -len(TEST_ARGV) - 1] for c in b.sandbox
    )


# 9 -----------------------------------------------------------------------------------------------------------
def test_startup_check_failure_blocks_test_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = Build(tmp_path, monkeypatch)

    def readable(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        """TEST DOUBLE: the sandbox lets the canary read through (H7a-live)."""
        return subprocess.CompletedProcess(
            argv, 0, cb.CONTROL_TOKEN if argv[-1] == "echo" else "README", ""
        )

    monkeypatch.setattr(ab, "SANDBOX_RUNNER", readable, raising=False)
    rc = b.turn()
    assert "startup check" in b.problems()
    assert rc == 1 and b.runs == []
    b.w.entry["agy"]["conversation_id"] = None  # H7a-static: a profile without the deny is refused
    monkeypatch.setattr(ab, "SANDBOX_RUNNER", sandbox_double([]), raising=False)
    real = ab.resolve_test_runner

    def weakened(*a: Any, **k: Any) -> dict[str, Any]:
        cx = real(*a, **k)
        cx["deny"] = [d for d in cx["deny"] if not d.endswith(".secrets")]
        return cx

    monkeypatch.setattr(ab, "resolve_test_runner", weakened)
    if hasattr(ab, "gate_snapshot"):
        # R3-2 refuses the weakened table at the gate first; a record measured under it reaches the startup
        # check, the independent second layer under test here
        write_matrix_record(b.w)
    assert b.turn(number=2) == 1 and "does not deny" in b.problems() and b.runs == []


# 10 ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("feedback", [0, 4096])
def test_feedback_bytes_zero_sends_status_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, feedback: int
) -> None:
    text = (
        "FAILED test_x.py::test_a - AssertionError: SECRETLIKE-OUTPUT\n1 failed, 2 passed in 0.10s"
    )
    b = Build(
        tmp_path,
        monkeypatch,
        agy={"test_feedback_bytes": feedback, "auto_fix_turns": 1},
        rc=1,
        output=text,
    )
    b.turn()
    assert (cw.JOBS / "w1" / "001.prompt.md").is_file()  # base control: the first brief was written
    second = (cw.JOBS / "w1" / "002.prompt.md").read_text(encoding="utf-8")
    assert "rc=1" in second and "failed=1" in second and "passed=2" in second
    assert ("SECRETLIKE-OUTPUT" in second) is (feedback > 0)
    assert (
        len(b.runs) == 2 and not (cw.JOBS / "w1" / "003.prompt.md").exists()
    )  # auto_fix_turns bounds the loop


# 11 ----------------------------------------------------------------------------------------------------------
GRANDCHILD = """
import os, subprocess, sys
beat = sys.argv[1]
code = "import time,sys\\nwhile True:\\n open(sys.argv[1],'a').write('.')\\n time.sleep(0.2)\\n"
flags = 0x00000008 if os.name == "nt" else 0  # DETACHED_PROCESS
# the base interpreter: a detached venv launcher starts the real python with a visible console of its own
base = getattr(sys, "_base_executable", sys.executable)
p = subprocess.Popen([base, "-c", code, beat], creationflags=flags, close_fds=True)
open(beat + ".pid", "w").write(str(p.pid))
"""


def test_launch_kills_detached_grandchild(tmp_path: Path) -> None:
    beat = tmp_path / "beat.txt"
    script = tmp_path / "child.py"
    script.write_text(GRANDCHILD, encoding="utf-8")
    quiet = [sys.executable, "-c", "pass"]
    run = getattr(ab, "run_test_step", None)

    def start(argv: list[str]) -> int:
        if run is None:  # base: no contained runner exists; a plain run is what the host had
            return subprocess.run(argv, timeout=60, check=False).returncode
        return int(run(argv, dict(os.environ), tmp_path, 60)["rc"])

    assert start(quiet) == 0  # base control
    try:
        assert start([sys.executable, str(script), str(beat)]) == 0
        deadline = time.monotonic() + 10
        while not (beat.is_file() and beat.stat().st_size) and time.monotonic() < deadline:
            time.sleep(0.1)
        time.sleep(1.0)
        size = beat.stat().st_size if beat.is_file() else 0
        time.sleep(1.5)
        assert (beat.stat().st_size if beat.is_file() else 0) == size, "grandchild still alive"
    finally:
        pid_file = Path(str(beat) + ".pid")
        if pid_file.is_file():  # stop the recorded grandchild by PID only (base run)
            pid = int(pid_file.read_text(encoding="utf-8"))
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/F"], capture_output=True, check=False
                )
            else:
                with __import__("contextlib").suppress(OSError):
                    os.kill(pid, 9)


# 12 ----------------------------------------------------------------------------------------------------------
def test_test_profile_denies_protected_worktree_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = Build(tmp_path, monkeypatch)
    codex = CXW.worker_dict(b.cx)["codex"]
    assert '".secrets"="deny"' in cb.filesystem_table(codex)  # base control
    b.turn()
    table = next(
        a for a in b.runs[0]["argv"] if a.startswith("permissions.project-worker.filesystem=")
    )
    for name in (".gemini", ".claude", ".codex"):
        assert cb.toml_string(str(b.ws / name)) + '="deny"' in table
    # fix round 1 (b): readable, never writable, in the test sandbox
    for name in (".agents", ".git"):
        assert cb.toml_string(str(b.ws / name)) + '="read"' in table


# 13 ----------------------------------------------------------------------------------------------------------
def test_write_protected_agent_config_names(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    policy = guard_policy(ws)
    with pytest.raises(guard.Denied, match="protected"):  # base control
        guard.check_path(str(ws / ".agents" / "hooks.json"), policy, write=True)
    for name in (".gemini", ".claude", ".codex"):
        with pytest.raises(guard.Denied, match="protected"):
            guard.check_path(str(ws / name / "settings.json"), policy, write=True)


# 14 ----------------------------------------------------------------------------------------------------------
def test_test_profile_has_no_grant_and_network_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = Build(tmp_path, monkeypatch)
    codex = CXW.worker_dict(b.cx)["codex"]
    assert any(
        p.endswith("locks") for p in codex["write"]
    )  # base control: the Codex builder has the grant
    b.turn()
    argv = b.runs[0]["argv"]
    item = next(a for a in argv if a.startswith("permissions.project-worker.filesystem="))
    table = tomllib.loads("t=" + item.split("=", 1)[1])["t"]
    # T-AGYTMP: exactly one write entry, the runner's own short TEMP leaf outside the worktree (no slot grant)
    tmp = ab.test_tmp_path(b.w.cfg, b.root, "w1")
    assert [p for p, access in table.items() if access == "write"] == [str(tmp.resolve())]
    assert not tmp.resolve().is_relative_to(b.ws.resolve())
    assert b.runs[0]["env"]["TEMP"] == str(tmp.resolve())
    assert "permissions.project-worker.network.enabled=false" in argv
    extra = Build(tmp_path / "x", monkeypatch)
    extra.cx.write_config(lambda c: c["runtime"].update(extra_write_paths=["data"]))
    # round 2 (R2-1): the builder gate resolves the test runner before launch, so the grant refuses the turn there
    with pytest.raises(SystemExit, match="extra_write_paths"):
        extra.turn()
    assert extra.runs == []


# 15 ----------------------------------------------------------------------------------------------------------
def test_missing_canary_in_any_protected_root_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = CXW.worker_dict(CXW.World(tmp_path / "c", monkeypatch))
    for target in (Path(worker["cwd"]), Path(worker["codex"]["project_root"])):
        (target / ".secrets" / "README.md").unlink()
    with pytest.raises(SystemExit, match="no tracked"):  # base control: zero canaries refuse
        cb.startup_check(worker, Path(worker["codex"]["project_root"]), {}, sandbox_double([]))
    b = Build(tmp_path / "b", monkeypatch, canary=False)
    assert b.turn() == 1
    assert "canary" in b.problems() and b.runs == []
    # a hard-linked canary is no proof: a denied read of it says nothing about its other name (mutant M4)
    h = Build(tmp_path / "h", monkeypatch)
    os.link(h.ws / ".secrets" / "README.md", h.ws / "second-name.md")
    assert h.turn() == 1
    assert "single-link" in h.problems() and h.runs == []


# Configuration audit: every new B' key refuses an invalid value and loads a non-default one ---------------------
@pytest.mark.parametrize(
    ("key", "bad", "good"),
    [
        ("test_timeout_seconds", 0, 7200),
        ("test_timeout_seconds", 7201, 1),
        ("test_feedback_bytes", -1, 0),
        ("test_feedback_bytes", 8193, 8192),
        ("auto_fix_turns", 11, 0),
        ("check_dir", "../outside", ".tmp/pm-state/agy-check-b"),
        ("env_allow", ["AGY_ADC_AUTH"], ["OWNED_DUMMY_VAR"]),
    ],
)
def test_new_agy_keys_refuse_invalid_and_load_override(
    tmp_path: Path, key: str, bad: Any, good: Any
) -> None:
    if not HAS:
        pytest.fail("branch keys absent")  # base: the keys do not exist
    bad_path = AW.write_config(tmp_path / "bad.json", lambda d: d["agy"].update({key: bad}))
    with pytest.raises(SystemExit, match=f"agy.{key}"):
        ab.load_agy_config(bad_path)
    path = AW.write_config(tmp_path / "good.json", lambda d: d["agy"].update({key: good}))
    assert ab.load_agy_config(path)[key] == good


# 16 ----------------------------------------------------------------------------------------------------------
def make_junction(link: Path, target: Path) -> None:
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def test_probe_writes_only_fresh_pm_dir_never_through_junction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = Build(tmp_path, monkeypatch)
    outside = tmp_path / "outside"
    outside.mkdir()
    cfg = cb.load_codex_config(b.cx.config)
    scratch = b.ws / cfg["runtime"]["scratch_dir"]
    cx, _, _ = cb.resolve_worker(
        cfg, "codex-dev", b.root, b.ws, "agy-test-w1", b.cx.config, os.environ
    )
    worker_dir = cb.prepare_scratch(cx, b.ws)
    assert worker_dir.parent == scratch.resolve()
    make_junction(worker_dir / "check", outside)
    b.turn()
    assert list(outside.iterdir()) == []  # base control (and the hole stays closed)
    readers = [Path(c[-2] if c[-1] == "echo" else c[-1]) for c in b.sandbox]
    scripts = {Path(c[c.index("-S") + 1]) for c in b.sandbox}
    base = b.root / ".tmp" / "pm-state" / "agy-check"
    assert readers and scripts and all(s.parent.parent == base for s in scripts)
    assert not any(base.iterdir())  # removed after the probe


# 17 ----------------------------------------------------------------------------------------------------------
def test_test_run_wall_timeout_kills_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    b = Build(tmp_path, monkeypatch, agy={"test_timeout_seconds": 1}, record=False)
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
    monkeypatch.setattr(ab, "test_step_argv", lambda *a: sleeper, raising=False)
    started = time.monotonic()
    rc = b.turn()
    assert json.loads(
        Path(str(b.w.script) + ".argv.json").read_text(encoding="utf-8")
    )  # base: agy ran
    assert "timeout" in b.problems()
    assert rc == 1 and time.monotonic() - started < 25


# 18 ----------------------------------------------------------------------------------------------------------
def test_manifest_refuses_hardlink_and_reparse_before_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, clean = prepared_world(tmp_path / "a", monkeypatch)
    assert ab.finish_turn(clean) == []  # base control
    w, prepared = prepared_world(tmp_path / "b", monkeypatch)
    os.link(w.ws / ".agents" / "rules.md", tmp_path / "b-link.md")
    assert any("link" in p for p in ab.finish_turn(prepared))
    w, prepared = prepared_world(tmp_path / "c", monkeypatch)
    (tmp_path / "c-out").mkdir()
    make_junction(w.ws / ".agents" / "j", tmp_path / "c-out")
    assert any("link" in p or "reparse" in p for p in ab.finish_turn(prepared))


# 19 ----------------------------------------------------------------------------------------------------------
def test_check_dir_default_unchanged_for_codex(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression guard (not a red test): without check_dir, startup_check writes its probe where it always did."""
    world = CXW.World(tmp_path, monkeypatch)
    worker = CXW.worker_dict(world)
    calls: list[list[str]] = []
    cb.startup_check(worker, world.root, {}, sandbox_double(calls))
    scratch = Path(worker["codex"]["scratch"]) / "check"
    assert {Path(c[c.index("-S") + 1]) for c in calls} == {scratch / "reader.py"}
    assert calls[0][-2] == str(scratch / "control.txt")
    assert not any(a.startswith("permissions.project-worker.network") for a in calls[0])
