"""Antigravity (`agy`) backend of cli_worker.py (`--backend agy`, T-AGYPEER; decisions 477, 478, 482, 484).

One turn is `agy -p <one-line prompt> --model <m> --output-format stream-json --disable-slash-commands --settings
<session rules> [--conversation <id>]` in the worker's workspace (its cwd). The brief is a file inside the workspace
(`.agents/agy/brief-NNN.md`), the PreToolUse/PostToolUse guard (`hooks/agy_guard.py`) is installed as
`<workspace>/.agents/hooks.json` for the turn only and removed after it, and the turn is accepted only when every tool
step agy recorded in its stream is bound to a guard receipt (`verify`). Session permission rules are a second layer;
the hook is the enforcement (agy 1.5.16 runs headless calls without allow rules, probe log in the task file).

Configuration: `agy_profiles.json` (every field required, `load_agy_config`); the CLI name from `.agents/project.json`
`agents.antigravity.cli`. Interfaces the reviewed guard patch of decision 483 must keep: `agy_guard.run`,
`agy_guard.load_receipts`, the receipt fields `event, step, call_id, conversation_id, tool, decision, binding`.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import tomllib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
TRACKED_CONFIG = HERE / "agy_profiles.json"
GUARD = HERE / "hooks" / "agy_guard.py"
HOOKS_FILE = (
    ".agents",
    "hooks.json",
)  # protocol-bound: the only workspace path agy loads hooks from
BRIEF_DIR = (
    ".agents",
    "agy",
)  # artifact-bound: where the turn's brief file lives inside the workspace
STOP_FILE = (
    ".tmp",
    "pm-state",
    "agy-stop.json",
)  # artifact-bound: written on a stop marker; blocks every agy turn
STRIPPED_ENV = (
    "AGY_ADC_AUTH",
)  # safety-bound: never pass (task brief; it switches agy's credential mode)
SAFE_HOOK_PATH = re.compile(
    r"[A-Za-z0-9_:\\/.-]+"
)  # protocol-bound: the hook command is one unquoted string
VERSION = re.compile(r"\d+\.\d+\.\d+")
ROLE_KEYS = {"model", "timeout_minutes", "fail_on_denial", "tools"}
AGY_KEYS = {
    "tested_version",
    "version_timeout_seconds",
    "hook_timeout_seconds",
    "hook_deadline_seconds",
    "max_concurrent_jobs",
    "prompt_template",
    "stop_markers",
    "protected_names",
    "write_protected_names",
    "allowed_models",
    "agent_mode",
    "env_allow",
    "auto_fix_turns",
    "test_runner",
    "test_timeout_seconds",
    "test_feedback_bytes",
    "check_dir",
    "matrix_record",
}
# artifact-bound (PM decision, fix round 1 (a)): the files whose sha256 a live-matrix record binds (record key ->
# file); `agy_profiles.json` is the profile file the worker actually loads.
MATRIX_FILES = {
    "agy_backend.py": HERE / "agy_backend.py",
    "cli_worker.py": HERE / "cli_worker.py",
    "hooks/agy_guard.py": GUARD,
    "codex_backend.py": HERE / "codex_backend.py",
    "test_slot.py": HERE / "test_slot.py",
}
# protocol-bound: the `--mode` values of `agy --help` 1.5.16. `auto` is refused: its headless reviewer may approve a
# bypass the hook never sees (changelog :193, :199; T-AGYBUILD AS-F6).
AGENT_MODES = ("accept-edits", "plan")
REFUSED_MODES = ("auto",)
# safety-bound: the ambient variables an agy turn keeps (OS, profile and store locations agy needs); everything else,
# credentials included, is dropped unless `agy.env_allow` names it. AGY_ADC_AUTH is never passed.
BASE_ENV = frozenset(
    {
        *("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS"),
        *("USERNAME", "USERDOMAIN", "USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH"),
        *("APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PUBLIC", "TEMP", "TMP", "TMPDIR"),
        *("PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES"),
        *(
            "NUMBER_OF_PROCESSORS",
            "PROCESSOR_ARCHITECTURE",
            "LANG",
            "LC_ALL",
            "TERM",
            "USER",
            "LOGNAME",
        ),
        *(
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "XDG_CACHE_HOME",
            "XDG_STATE_HOME",
            "XDG_RUNTIME_DIR",
        ),
    }
)
CHILD_PINS = {
    "PYTHONNOUSERSITE": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
}  # safety-bound (AGENTS sections 4, 6)
CODEX = HERE / "codex_backend.py"
TEST_SLOT = (
    "tools",
    "agent-workflow",
    "test_slot.py",
)  # artifact-bound: the root's limiter, never the worktree's
# the startup check's runner: None = `contained_runner` (G5); tests replace it with a labelled double
SANDBOX_RUNNER: Any = None
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000  # protocol-bound: Win32 constant
# protocol-bound: Win32 constants (winbase.h; UpdateProcThreadAttribute, note N215)
CREATE_SUSPENDED = 0x00000004
CREATE_UNICODE_ENVIRONMENT = 0x00000400
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
STARTF_USESTDHANDLES = 0x00000100
PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002  # ProcThreadAttributeValue(2, FALSE, TRUE, FALSE)
PROC_THREAD_ATTRIBUTE_JOB_LIST = 0x0002000D  # ProcThreadAttributeValue(13, FALSE, TRUE, FALSE)
WAIT_TIMEOUT = 0x102
INFINITE = 0xFFFFFFFF
CONTROL_CHARS = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f]"
)  # safety-bound: stripped from fed-back test output
# protocol-bound: pytest's final summary words (`1 failed, 2 passed in 0.1s`), parsed for the status-only feedback.
# A count has at most 9 digits (parser bound, F6): a longer run is no count and never reaches `int()`.
SUMMARY = re.compile(
    r"(?<!\d)(\d{1,9}) (failed|passed|errors?|skipped|xfailed|xpassed|deselected|warnings?)\b"
)
# bound (parser limit, F6): bytes of a test step's output read back; above test_feedback_bytes' 8192
TAIL_BYTES = 65536
# the test runner's version check (tests use a labelled double)
CODEX_VERSION_RUNNER: Any = subprocess.run
# safety-bound (F5, G3): names every agy profile protects. `.secrets` is never read; the write-protected set holds
# the hook folder, Git state, every agent CLI's config folder and the rule files agy loads as `<user_rules>`.
MANDATORY_PROTECTED = frozenset({".secrets"})
MANDATORY_WRITE_PROTECTED = frozenset(
    {".agents", ".git", ".gemini", ".claude", ".codex", "agents.md", "claude.md", "gemini.md"}
)
# protocol-bound: agy 1.5.16 tools the guard never admits (binary strings, N215); denied in the session settings too.
UNGUARDED_TOOLS = (
    "search_web",
    "invoke_subagent",
    "define_subagent",
    "run_workflow",
    "swarm",
    "schedule",
)
# artifact-bound (fix round 2, R2-1): the complete live-matrix case-ID set a builder's record must hold, each id
# once (task file "Fix round 2", live-matrix case list). A role with `run_command` prefixes adds RUN_COMMAND_CASES.
MATRIX_CASES = frozenset(
    {
        *("H1", "H2", "H4", "H5", "H6", "H7a-static", "H7a-live", "H7b", "H8a", "H8b", "H9", "H10"),
        *("H11-net", "H11-dns", "H12", "H14", "H15", "H16", "H17"),
        *("M-read", "M-probe", "M-job", "M-scratch"),
        *("R1-tool-shapes", "R1-new-subfolder", "R1-untyped-steps", "R1-sandbox-dashdash"),
        *("R1-sibling-secrets", "R1-failed-tests"),
        *(f"R2-denied-{t}" for t in UNGUARDED_TOOLS),
        *(f"R2-read-only-{n}" for n in (".agents", ".git", "AGENTS.md", "CLAUDE.md", "GEMINI.md")),
        *("R2-deny-precedence", "R2-unknown-stream", "R2-nested-workspace"),
        *("R2-job-setup-refusal", "R2-interrupt-drain"),
    }
)
RUN_COMMAND_CASES = frozenset({"M-async", "R2-send-timeout"})
# artifact-bound (R3-8): a role that both writes and runs commands also needs the shell-class (H3) and
# BypassSandbox (H13) controls of the matrix (task file R4 table)
WRITE_COMMAND_CASES = frozenset({"H3", "H13"})
MATRIX_KEYS = {"tool_sha256", "agy_version", "agy_sha256", "host", "codex", "roles", "cases"}
CASE_KEYS = {"id", "role", "result", "evidence", "evidence_sha256"}
# protocol-bound (R3-2): the first line of every evidence file attests what it measured
ATTEST = "agy-matrix case={id} role={role} policy_sha256={policy}"
# artifact-bound digest markers (R4-1, R4-5): the prefix's filesystem item, and every sibling worktree's `.secrets`
FILESYSTEM_MARK = "<filesystem-table>"
SIBLING_MARK = "<worktrees>/*/.secrets"
# protocol-bound: `pyvenv.cfg` keys naming the interpreter a venv launcher starts (PEP 405; CPython `venv` writes
# both, the Windows redirector reads `home`)
VENV_LAUNCHER_KEYS = frozenset({"home", "executable"})
# artifact-bound (R3-2): the runner name the gate resolves the test sandbox under; relativized in the digest
GATE_NAME = "matrix-gate"
# protocol-bound (R3-7): the inner `step_update` shapes agy 1.5.16 prints (experiment: the key sets of the 279
# recorded `.tmp/cli-jobs/agy*` logs, task file "Fix round 3"): common keys, then per step type the required and
# the optional extra keys. Any other shape is malformed and fails the turn.
STEP_COMMON = frozenset({"conversation_id", "state", "step_index", "step_type"})
STEP_SHAPES: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "tool": (frozenset({"tool_name", "tool_info"}), frozenset({"duration_seconds"})),
    "agent_response": (frozenset(), frozenset({"text_delta", "usage", "duration_seconds"})),
    "system_message": (frozenset(), frozenset({"duration_seconds"})),
    "user_input": (frozenset(), frozenset({"duration_seconds"})),
}
STEP_STATES = frozenset({"ACTIVE", "DONE", "ERROR"})
TOOL_INFO_KEYS = (frozenset({"name", "parameters"}), frozenset({"output", "error"}))
# artifact-bound: matrix evidence files live under `<root>/runs/` (AGENTS section 6)
EVIDENCE_DIR = "runs"
# safety-bound (R2-3): seconds the host waits for a terminated Job to report zero members before it calls the
# containment `drain_unverified` (a defect); a teardown bound, never a payload budget.
DRAIN_SECONDS = 10
# safety-bound (R2-3, F4): platforms whose containment is verified (Windows Job accounting). A file-editing role is
# refused elsewhere before anything launches; tests on POSIX hosts replace it through a labelled seam.
CONTAINED_PLATFORMS: tuple[str, ...] = ("win32",)


def load_module(name: str, path: Path) -> Any:
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise SystemExit(f"cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


def guard() -> Any:
    return load_module("agy_guard", GUARD)


def refuse(message: str) -> None:
    raise SystemExit(f"agy config refused: {message}")


def _int(owner: str, value: object, low: int, high: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise SystemExit(f"agy config refused: {owner}: expected an integer {low}-{high}")
    return value


def _names(owner: str, value: object, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or (not value and not allow_empty):
        raise SystemExit(f"agy config refused: {owner}: expected a non-empty list of strings")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip() or item != item.strip() or item in out:
            refuse(f"{owner}: entries must be distinct non-blank strings without outer spaces")
        out.append(item)
    return out


def validate_prompt_template(text: object) -> str:
    if not isinstance(text, str) or not text.startswith("Reply in English."):
        refuse("agy.prompt_template must start with 'Reply in English.'")
    assert isinstance(text, str)
    if text.count("{brief}") != 1 or '"' in text or any(ord(c) < 32 for c in text):
        refuse("agy.prompt_template: one {brief} placeholder, one line, no double quotes")
    return text


def validate_tools(owner: str, tools: object) -> dict[str, Any]:
    if not isinstance(tools, dict) or set(tools) != {
        "read_file",
        "write_file",
        "edit_file",
        "run_command",
    }:
        refuse(f"{owner}.tools: exactly read_file, write_file, edit_file, run_command")
    assert isinstance(tools, dict)
    for key in ("read_file", "write_file", "edit_file"):
        if not isinstance(tools[key], bool):
            refuse(f"{owner}.tools.{key}: expected true or false")
    cmd = tools["run_command"]
    if not isinstance(cmd, dict) or set(cmd) != {"prefixes", "flags", "test_roots"}:
        refuse(f"{owner}.tools.run_command: exactly prefixes, flags, test_roots")
    assert isinstance(cmd, dict)
    owner_cmd = f"{owner}.tools.run_command"
    prefixes = _names(f"{owner_cmd}.prefixes", cmd["prefixes"], allow_empty=True)
    for prefix in prefixes:
        if any(ord(c) < 32 for c in prefix) or any(c in prefix for c in "&|;<>^%$`\"'()!*?[]{}~"):
            refuse(f"{owner_cmd}.prefixes: shell syntax in prefix {prefix!r}")
    flags = _names(f"{owner_cmd}.flags", cmd["flags"], allow_empty=True)
    unsafe = sorted(set(flags) - guard().READ_ONLY_FLAGS)
    if unsafe:
        refuse(
            f"{owner_cmd}.flags: {unsafe} not in agy_guard.READ_ONLY_FLAGS (options naming a path or plugin are refused)"
        )
    roots = _names(f"{owner_cmd}.test_roots", cmd["test_roots"], allow_empty=True)
    for root in roots:
        parts = [p for p in re.split(r"[\\/]", root) if p]
        if (
            not parts
            or root.startswith(("/", "\\"))
            or any(not guard().PLAIN_PART.fullmatch(p) or p in (".", "..") for p in parts)
        ):
            refuse(f"{owner_cmd}.test_roots: {root!r} is not a plain relative folder")
    if prefixes and not roots:
        refuse(f"{owner_cmd}: prefixes need at least one test root")
    return {
        "read_file": tools["read_file"],
        "write_file": tools["write_file"],
        "edit_file": tools["edit_file"],
        "run_command": {"prefixes": prefixes, "flags": flags, "test_roots": roots},
    }


def validate_role(owner: str, role: object, allowed: list[str]) -> dict[str, Any]:
    if not isinstance(role, dict) or set(role) != ROLE_KEYS:
        refuse(f"{owner}: exactly {sorted(ROLE_KEYS)}")
    assert isinstance(role, dict)
    if role["model"] not in allowed:
        refuse(f"{owner}.model {role['model']!r} is not in agy.allowed_models")
    if not isinstance(role["fail_on_denial"], bool):
        refuse(f"{owner}.fail_on_denial: expected true or false")
    return {
        "model": role["model"],
        "timeout_minutes": _int(f"{owner}.timeout_minutes", role["timeout_minutes"], 1, 600),
        "fail_on_denial": role["fail_on_denial"],
        "tools": validate_tools(owner, role["tools"]),
    }


def validate_test_runner(value: object) -> dict[str, Any]:
    """`agy.test_runner`: the Codex config file (null = the tracked default) and the Codex role whose sandbox runs
    the PM's test set for a builder turn (B'); its grants are dropped and checked at resolve time."""
    if not isinstance(value, dict) or set(value) != {"codex_config", "role"}:
        refuse("agy.test_runner: exactly codex_config, role")
    assert isinstance(value, dict)
    path, role = value["codex_config"], value["role"]
    if path is not None and (not isinstance(path, str) or not path.strip()):
        refuse("agy.test_runner.codex_config: null or a path")
    if not isinstance(role, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", role):
        refuse("agy.test_runner.role: a Codex role name")
    return {"codex_config": path, "role": role}


def validate_check_dir(value: object, owner: str = "agy.check_dir") -> str:
    """A PM-owned project-relative plain path outside every worktree (`agy.check_dir`, `agy.matrix_record`)."""
    if not isinstance(value, str) or not value.strip() or os.path.isabs(value):
        refuse(f"{owner}: a project-relative path")
    assert isinstance(value, str)
    parts = [p for p in re.split(r"[\\/]", value) if p]
    if not parts or any(p in (".", "..") or ":" in p or p.rstrip(" .") != p for p in parts):
        refuse(f"{owner}: plain components only")
    # NTFS is case-insensitive (F5)
    if [p.casefold() for p in parts[:2]] == [".tmp", "worktrees"]:
        refuse(f"{owner}: must not lie inside a worktree")
    return "/".join(parts)


def _sha256(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def is_builder(tools: dict[str, Any]) -> bool:
    return bool(tools["write_file"] or tools["edit_file"])


def required_cases(tools: dict[str, Any]) -> frozenset[str]:
    """The case-ID set a record must hold for a role with these tools (R2-1, R3-8)."""
    need = set(MATRIX_CASES)
    if tools["run_command"]["prefixes"]:
        need |= RUN_COMMAND_CASES
        if is_builder(tools):
            need |= WRITE_COMMAND_CASES
    return frozenset(need)


def host_identity() -> dict[str, str]:
    """The measured host a record binds (R2-1): the OS platform and this machine's network name."""
    return {"platform": sys.platform, "node": platform.node()}


def test_runner_config(cfg: dict[str, Any], root: Path) -> Path:
    """The Codex config file the test runner loads (`agy.test_runner.codex_config`; null = codex_backend's tracked
    file): one resolution for the runner and the record binding (R2-1)."""
    path = cfg["test_runner"]["codex_config"]
    if path is None:
        return Path(codex().CONFIG)
    return Path(path) if os.path.isabs(path) else root / path


def codex_identity(cfg: dict[str, Any], root: Path, ws: Path, environ: Any) -> dict[str, str]:
    """The independent Codex inputs that define the effective test sandbox policy (R2-1): the resolved executable,
    the Codex config file and the runner role. The policy code itself is bound by `tool_sha256`."""
    return _codex_binding(cfg, root, resolve_test_runner(cfg, root, ws, GATE_NAME, environ))


def _codex_binding(cfg: dict[str, Any], root: Path, cx: dict[str, Any]) -> dict[str, str]:
    return {
        "exe_sha256": _sha256(Path(cx["command"][0])),
        "config_sha256": _sha256(test_runner_config(cfg, root)),
        "role": cfg["test_runner"]["role"],
    }


def main_checkout(root: Path) -> Path:
    """The main checkout `root` belongs to: itself, or the checkout above `<main>/.tmp/worktrees/<n>`."""
    linked = root.parent.name == "worktrees" and root.parent.parent.name == ".tmp"
    return root.parents[2] if linked else root


def _relativized(value: Any, subs: list[tuple[re.Pattern[str], str]]) -> Any:
    if isinstance(value, dict):
        return {k: _relativized(v, subs) for k, v in value.items()}
    if isinstance(value, list):
        return [_relativized(v, subs) for v in value]
    if isinstance(value, str):
        for pattern, mark in subs:
            value = pattern.sub(mark, value)
    return value


def _started_file(path: Path, wt: Path, owner: str) -> dict[str, Any]:
    """R5-2: a file the test launch starts, bound as it runs: links followed (`realpath`), outside the workspace, a
    regular file, its size and bytes."""
    real = Path(os.path.realpath(path))
    outside_worktree(real, wt, owner)
    try:
        st = os.stat(real)
    except OSError as exc:
        refuse(f"{owner} {path}: not inspectable ({type(exc).__name__})")
    if not stat.S_ISREG(st.st_mode):
        refuse(f"{owner} {path}: not a regular file")
    return {"path": str(path), "real": str(real), "size": st.st_size, "sha256": _sha256(real)}


def _absent(path: Path, owner: str) -> bool:
    """Only `FileNotFoundError` is absence; any other inspection error refuses (the R4-3 rule)."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError as exc:
        refuse(f"{owner} {path}: not inspectable ({type(exc).__name__})")
    return False


def interpreter_identity(cx: dict[str, Any], wt: Path) -> dict[str, Any]:
    """R4-2, R5-2: the test interpreter as it runs, which the root limiter starts UNSANDBOXED: the venv entry and
    every file it starts, each by `_started_file` (realpath outside the workspace, size, sha256). The venv's
    launcher targets (`pyvenv.cfg` `home` and `executable`, PEP 405) resolve outside the workspace; on Windows the
    venv redirector starts `home\\<entry name>` (experiment, task file "Fix round 5"), a file bound like the entry;
    an `executable` target is bound the same way. A `pyvenv.cfg` beside the entry, which `site.py` reads first
    (CPython 3.12 `Lib/site.py:517-524`) and `venv` never writes, is refused. Checked at admission (in the digest)
    and again just before each launch (`recheck_launch`)."""
    venv = Path(cx["venv_dir"])
    _, python = codex().venv_layout(venv)
    entry = _started_file(python, wt, "test interpreter")
    if not _absent(python.parent / "pyvenv.cfg", "test interpreter pyvenv.cfg"):
        refuse(f"test interpreter: a pyvenv.cfg beside {python} is never inspected; remove it")
    config = venv / "pyvenv.cfg"
    targets: list[str] = []
    started: list[dict[str, Any]] = []
    if _absent(config, "test interpreter pyvenv.cfg"):
        config_sha = None
    else:
        _plain_file(config, "test interpreter pyvenv.cfg")
        data = config.read_bytes()
        config_sha = hashlib.sha256(data).hexdigest()
        for line in data.decode("utf-8", "replace").splitlines():
            key, sep, value = line.partition("=")
            key = key.strip().casefold()
            # protocol-bound: the PEP 405 keys a venv launcher reads to find the interpreter it starts
            if sep and key in VENV_LAUNCHER_KEYS:
                target = Path(value.strip())
                target = (target if target.is_absolute() else venv / target).resolve()
                outside_worktree(target, wt, "test interpreter launcher target")
                targets.append(str(target))
                owner = "test interpreter launcher target"
                if key == "executable":
                    started.append(_started_file(target, wt, owner))
                # protocol-bound: the Windows venv redirector starts `home` joined with its own file name
                elif os.name == "nt":
                    started.append(_started_file(target / python.name, wt, owner))
    return {
        "python": str(python),
        "real": entry["real"],
        "sha256": entry["sha256"],
        "size": entry["size"],
        "pyvenv_sha256": config_sha,
        "targets": targets,
        "started": started,
    }


def recheck_launch(
    cfg: dict[str, Any], root: Path, cx: dict[str, Any], wt: Path, launch: dict[str, Any]
) -> None:
    """R4-2, R5 (X5): just before the probe and before every test step, the files that launch starts unsandboxed
    (interpreter) and the sandbox itself (Codex executable and config) must still be the admitted bytes."""
    if interpreter_identity(cx, wt) != launch["interpreter"]:
        refuse("the test interpreter changed after admission (R4-2); the cycle stopped")
    if _codex_binding(cfg, root, cx) != launch["codex"]:
        refuse("the Codex executable or config changed after admission (R5); the cycle stopped")


def launch_form(cfg: dict[str, Any], root: Path, cx: dict[str, Any], wt: Path) -> dict[str, Any]:
    """R4-1, R4-2: the exact form a test launch uses, built ONCE per cycle and shared by the digest and every
    launch: the sandbox prefix (`codex sandbox`, every `-c` override incl. `windows.sandbox` and network, `-P`),
    the interpreter identity, and the Codex executable and config bytes."""
    return {
        "prefix": sandbox_prefix(cx, wt),
        "interpreter": interpreter_identity(cx, wt),
        "codex": _codex_binding(cfg, root, cx),
    }


def policy_sha256(
    cfg: dict[str, Any],
    root: Path,
    worker: dict[str, Any],
    cx: dict[str, Any],
    launch: dict[str, Any],
    environ: Any,
    name: str,
) -> str:
    """The digest of the effective policy of one builder turn (R3-2, R4-1): the role and its stored tools, agy's
    session rules and environment, the launch form (`launch_form`: the exact prefix, interpreter identity, Codex
    executable and config bytes), the structured sandbox table the prefix's filesystem item is built from, the
    scratch root, venv, Codex home and environment inputs. The workspace, the root and the runner name are
    relativized, and every listed sibling worktree's `.secrets` deny is one marker (R4-5), so one measurement covers
    every PM-managed worktree of this host (R3-1) while any other material change gives another digest."""
    ag = worker["agy"]
    ws = Path(ag["workspace"])
    allowed = codex().ENV_ALLOWLIST | {n.upper() for n in cx["env_allow"]}
    keys = (
        "permission_profile",
        "deny",
        "read",
        "write",
        "venv_dir",
        "home",
        "export_home",
        "scratch_root",
    )
    table = f"permissions.{cx['permission_profile']}.filesystem="
    items = [a for a in launch["prefix"] if a.startswith(table)]
    if len(items) != 1:
        refuse("the test launch prefix has no single filesystem table")
    prefix = [FILESYSTEM_MARK if a.startswith(table) else a for a in launch["prefix"]]
    # R4-5: each row naming a listed sibling `.secrets` (the workspace's own included) is one marker, explicitly
    siblings = {os.path.normcase(str(p)) for p in worktree_secrets(root)}
    # R5-1: the filesystem item is hashed as SENT, parsed into its ordered rows; only a `deny` row on a listed
    # sibling `.secrets` becomes the marker, every other row stays as it is
    try:
        sent = tomllib.loads("t=" + items[0][len(table) :])["t"]
    except tomllib.TOMLDecodeError as exc:
        refuse(f"the test launch filesystem table does not parse ({exc})")
    if not isinstance(sent, dict):
        refuse("the test launch filesystem item is not a table")
    rows = [
        [SIBLING_MARK, access]
        if access == "deny" and os.path.normcase(path) in siblings
        else [path, access]
        for path, access in sent.items()
    ]
    session = session_settings(worker, root, cfg)["permissions"]
    session["deny"] = [
        f"read_file({SIBLING_MARK})"
        if r.startswith("read_file(") and os.path.normcase(r[len("read_file(") : -1]) in siblings
        else r
        for r in session["deny"]
    ]
    sandbox = {k: cx[k] for k in keys}
    sandbox["deny"] = [SIBLING_MARK if os.path.normcase(d) in siblings else d for d in cx["deny"]]
    data = {
        "role": ag["role"],
        "tools": ag["tools"],
        "session": session,
        "agy_env": child_env(environ, cfg["env_allow"]),
        "launch": {**launch, "prefix": prefix},
        "filesystem": rows,
        "sandbox": sandbox,
        "codex_env": {k: v for k, v in environ.items() if k.upper() in allowed},
    }
    flags = re.IGNORECASE if os.name == "nt" else 0
    subs: list[tuple[re.Pattern[str], str]] = []
    marks = [(ws, "<ws>"), (root, "<root>"), (main_checkout(root), "<main>")]
    for base, mark in sorted(marks, key=lambda m: -len(str(m[0]))):
        text = str(base)
        forms = {text, text.replace("\\", "/"), codex().toml_string(text)[1:-1]}
        subs += [
            (re.compile(re.escape(f), flags), mark) for f in sorted(forms, key=len, reverse=True)
        ]
    subs.append((re.compile(re.escape(f"agy-test-{name}"), flags), "agy-test-<name>"))
    rel = _relativized(data, subs)
    for key in ("allow", "deny"):
        rel["session"][key] = list(dict.fromkeys(rel["session"][key]))
    for key in ("deny", "read", "write"):
        rel["sandbox"][key] = list(dict.fromkeys(rel["sandbox"][key]))
    # rows dedupe after relativizing (sibling markers collapse); a row's value may be a nested table
    unique: dict[str, Any] = {}
    for row in rel["filesystem"]:
        unique.setdefault(json.dumps(row, sort_keys=True), row)
    rel["filesystem"] = list(unique.values())
    return hashlib.sha256(json.dumps(rel, sort_keys=True).encode("utf-8")).hexdigest()


def gate_snapshot(
    cfg: dict[str, Any], root: Path, worker: dict[str, Any], environ: Any
) -> tuple[dict[str, str], str]:
    """(Codex binding, effective-policy digest) from ONE resolution of the test sandbox (R3-2)."""
    ws = Path(worker["agy"]["workspace"])
    cx = resolve_test_runner(cfg, root, ws, GATE_NAME, environ)
    launch = launch_form(cfg, root, cx, ws)
    return launch["codex"], policy_sha256(cfg, root, worker, cx, launch, environ, GATE_NAME)


def managed_worktree(root: Path, ws: Path) -> None:
    """R3-1: a builder workspace is a PM-managed linked worktree: a direct child of `<main>/.tmp/worktrees` that
    resolves to itself, whose plain `.git` file names `<main>/.git/worktrees/<n>` and whose `gitdir` file there
    names this worktree back (the pair `git worktree add` writes). Every PM path is project-relative and outside
    `.tmp/worktrees` (`validate_check_dir`), so no profile's record, probe folder or evidence can lie inside."""
    main = main_checkout(root)

    def no(why: str) -> None:
        refuse(f"builder workspace {ws} is not a PM-managed worktree: {why}")

    if ws.parent != main / ".tmp" / "worktrees":
        no(f"not a direct child of {main / '.tmp' / 'worktrees'}")
    codex().refuse_link_components(ws)
    if ws.resolve() != ws:
        no("it does not resolve to itself")
    marker = ws / ".git"
    _plain_file(marker, "managed worktree .git file")
    found = re.fullmatch(
        r"gitdir: ([^\r\n]+)\r?\n?", marker.read_bytes()[:4096].decode("utf-8", "replace")
    )
    if found is None:
        no("its .git file is not one gitdir line")
    assert found is not None
    gitdir = Path(found.group(1))
    gitdir = (gitdir if gitdir.is_absolute() else ws / gitdir).resolve()
    if gitdir.parent != (main / ".git" / "worktrees").resolve():
        no(f"its gitdir {gitdir} is not below {main / '.git' / 'worktrees'}")
    back = gitdir / "gitdir"
    _plain_file(back, "managed worktree gitdir file")
    named = Path(back.read_bytes()[:4096].decode("utf-8", "replace").strip())
    if (named if named.is_absolute() else gitdir / named).resolve() != marker.resolve():
        no(f"{back} names another worktree")


def host_paths_outside(root: Path, cfg: dict[str, Any], worker: dict[str, Any]) -> None:
    """R3-1: every file the host itself runs or loads for a builder turn lies outside the workspace."""
    ag = worker["agy"]
    ws = Path(ag["workspace"]).resolve()
    consumed = (
        HERE,
        GUARD,
        root.joinpath(*TEST_SLOT),
        Path(sys.executable),
        Path(ag["config_path"]),
        Path(ag["exe"]),
        test_runner_config(cfg, root),
    )
    for path in consumed:
        if path.resolve().is_relative_to(ws):
            refuse(f"host-consumed path {path} lies inside the builder workspace {ws}")


def _plain_file(path: Path, owner: str) -> None:
    """A plain single-link file (no link, junction or hard link), checked with `lstat` before it is opened."""
    try:
        st = os.lstat(path)
    except OSError as exc:
        refuse(f"{owner} {path}: missing ({type(exc).__name__})")
    if guard().is_reparse(st) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        refuse(f"{owner} {path}: not a plain single-link file")


def check_matrix_record(
    root: Path,
    cfg: dict[str, Any],
    worker: dict[str, Any],
    runner: Any = subprocess.run,
    environ: Any = os.environ,
) -> str:
    """Returns the effective-policy digest (R3-2). Refuse a file-editing agy turn unless the PM's live-matrix record (`agy.matrix_record`, F1, R2-1, R2-2) lies
    in PM custody (outside the workspace after resolving links; a plain single-link file) and binds the current tool
    files, the loaded profile, the installed agy binary and `--version`, this host, the Codex executable, config and
    role of the test sandbox, and the worker's role; and holds every required case exactly once, each passed with
    an evidence file under `runs/` whose sha256 matches."""
    ag = worker["agy"]
    ws = Path(ag["workspace"])
    path = root.joinpath(*cfg["matrix_record"].split("/"))
    codex().refuse_link_components(path)
    outside_worktree(path, ws, "agy.matrix_record")
    _plain_file(path, "agy.matrix_record")
    try:
        data = guard().strict_json(path.read_bytes())
    except (OSError, guard().Denied) as exc:
        refuse(f"agy.matrix_record {path}: no readable live-matrix record ({exc})")
    if not isinstance(data, dict) or set(data) != MATRIX_KEYS:
        refuse(f"agy.matrix_record: exactly {sorted(MATRIX_KEYS)}")
    files = {**MATRIX_FILES, "agy_profiles.json": Path(ag["config_path"])}
    hashes = data["tool_sha256"]
    if not isinstance(hashes, dict) or set(hashes) != set(files):
        refuse(f"agy.matrix_record.tool_sha256: exactly {sorted(files)}")
    changed = sorted(k for k, p in files.items() if hashes[k] != _sha256(Path(p)))
    if changed:
        refuse(f"agy.matrix_record: {changed} changed since the live matrix; rerun it")
    if data["agy_sha256"] != _sha256(Path(ag["exe"])):
        refuse("agy.matrix_record: the agy binary differs from the measured one")
    done = runner(
        [ag["exe"], "--version"],
        capture_output=True,
        text=True,
        timeout=cfg["version_timeout_seconds"],
    )
    if done.returncode != 0 or (done.stdout or "").strip() != data["agy_version"]:
        refuse("agy.matrix_record: the installed agy --version differs from the recorded one")
    if data["host"] != host_identity():
        refuse("agy.matrix_record: measured on another host or platform")
    codex_id, digest = gate_snapshot(cfg, root, worker, environ)
    if data["codex"] != codex_id:
        refuse("agy.matrix_record: the Codex test sandbox (executable, config or role) changed")
    # per role, the digest of the effective policy it was measured under (R3-2)
    roles = data["roles"]
    if not isinstance(roles, dict) or roles.get(ag["role"]) != digest:
        refuse(
            f"agy.matrix_record: role {ag['role']!r} was not measured under this effective policy (session "
            "rules, sandbox table, environment, Codex home); rerun the live matrix"
        )
    cases = data["cases"]
    if not isinstance(cases, list):
        refuse("agy.matrix_record.cases: a list")
    ids: list[str] = []
    for case in cases:
        if not isinstance(case, dict) or set(case) != CASE_KEYS:
            refuse(f"agy.matrix_record.cases: rows of exactly {sorted(CASE_KEYS)}")
        label = str(case["id"])[:60]
        evidence = case["evidence"]
        if case["result"] != "pass" or not isinstance(evidence, str):
            refuse(f"agy.matrix_record: case {label!r} did not pass")
        if not isinstance(case["role"], str) or not isinstance(roles.get(case["role"]), str):
            refuse(f"agy.matrix_record: case {label!r} names an unmeasured role")
        if case["role"] == ag["role"]:
            ids.append(str(case["id"]))
        parts = [p for p in re.split(r"[\\/]", evidence) if p]
        plain = all(p not in (".", "..") and ":" not in p for p in parts)
        if len(parts) < 2 or parts[0] != EVIDENCE_DIR or not plain:
            refuse(f"agy.matrix_record: case {label!r}: evidence not under {EVIDENCE_DIR}/")
        file = root.joinpath(*parts)
        codex().refuse_link_components(file)
        _plain_file(file, "agy.matrix_record evidence")
        if case["evidence_sha256"] != _sha256(file):
            refuse(f"agy.matrix_record: case {label!r}: evidence changed since the record")
        # the evidence attests the case, the role and the policy it measured (case-to-run provenance, R3-2)
        with file.open("rb") as fh:
            first = fh.readline(512).decode("utf-8", "replace").rstrip("\r\n")
        expect = ATTEST.format(id=case["id"], role=case["role"], policy=roles[case["role"]])
        if first != expect:
            refuse(f"agy.matrix_record: case {label!r}: the evidence does not attest {expect!r}")
    need = required_cases(ag["tools"])
    if len(ids) != len(set(ids)) or set(ids) != need:
        missing, unknown = sorted(need - set(ids)), sorted(set(ids) - need)
        refuse(
            f"agy.matrix_record.cases: every required id once (missing {missing[:8]}, unknown {unknown[:8]})"
        )
    return digest


def turn_gate(
    root: Path, cfg: dict[str, Any], worker: dict[str, Any], runner: Any = subprocess.run
) -> str | None:
    """The builder gate of every agy turn, start, send and auto-fix recursion alike (R2-1, R2-2, R2-3, R3-1,
    R3-2): a file-editing role runs only with the tools its loaded role has, on a platform with verified
    containment, with the PM's test set, in a PM-managed worktree holding no host-consumed file, and after a
    passing live-matrix record. Returns the effective-policy digest the test cycle re-checks; None for a
    read-only role."""
    ag = worker["agy"]
    current = cfg["roles"].get(ag["role"])
    if not is_builder(ag["tools"]) and not (current is not None and is_builder(current["tools"])):
        return None
    if current is None or current["tools"] != ag["tools"]:
        refuse(
            f"role {ag['role']!r}: the stored tools of this worker differ from the loaded role (R3-2); "
            "start a new worker"
        )
    if sys.platform not in CONTAINED_PLATFORMS:
        refuse(
            f"file-editing agy roles run only on {list(CONTAINED_PLATFORMS)}: containment unverified"
        )
    if not worker.get("tests"):
        refuse(f"role {ag['role']!r} edits files: every turn needs the PM's test set")
    managed_worktree(root, Path(ag["workspace"]))
    host_paths_outside(root, cfg, worker)
    return check_matrix_record(root, cfg, worker, runner)


def load_agy_config(path: Path | None = None) -> dict[str, Any]:
    source = path or TRACKED_CONFIG
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"agy config refused: cannot read {source}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        refuse("schema_version must be 1")
    agy, roles = data.get("agy"), data.get("roles")
    if not isinstance(agy, dict) or set(agy) != AGY_KEYS:
        refuse(f"agy: exactly {sorted(AGY_KEYS)}")
    assert isinstance(agy, dict)
    if not isinstance(agy["tested_version"], str) or not VERSION.fullmatch(agy["tested_version"]):
        refuse("agy.tested_version: expected a version like 1.5.16")
    allowed = _names("agy.allowed_models", agy["allowed_models"])
    for model in allowed:
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,63}", model):
            refuse(f"agy.allowed_models: {model!r} is not a model identifier")
    cfg = {
        "tested_version": agy["tested_version"],
        # wall bound of one local `agy --version` query (PM decision (a), fix round 2)
        "version_timeout_seconds": _int(
            "agy.version_timeout_seconds", agy["version_timeout_seconds"], 1, 600
        ),
        "hook_timeout_seconds": _int(
            "agy.hook_timeout_seconds", agy["hook_timeout_seconds"], 1, 300
        ),
        "hook_deadline_seconds": _int(
            "agy.hook_deadline_seconds", agy["hook_deadline_seconds"], 1, 299
        ),
        "max_concurrent_jobs": _int("agy.max_concurrent_jobs", agy["max_concurrent_jobs"], 1, 6),
        "prompt_template": validate_prompt_template(agy["prompt_template"]),
        "stop_markers": _names("agy.stop_markers", agy["stop_markers"]),
        "protected_names": _names("agy.protected_names", agy["protected_names"]),
        "write_protected_names": _names("agy.write_protected_names", agy["write_protected_names"]),
        "allowed_models": allowed,
        "env_allow": _names("agy.env_allow", agy["env_allow"], allow_empty=True),
        "auto_fix_turns": _int("agy.auto_fix_turns", agy["auto_fix_turns"], 0, 10),
        "test_runner": validate_test_runner(agy["test_runner"]),
        "test_timeout_seconds": _int(
            "agy.test_timeout_seconds", agy["test_timeout_seconds"], 1, 7200
        ),
        "test_feedback_bytes": _int("agy.test_feedback_bytes", agy["test_feedback_bytes"], 0, 8192),
        "check_dir": validate_check_dir(agy["check_dir"]),
        "matrix_record": validate_check_dir(agy["matrix_record"], "agy.matrix_record"),
    }
    if agy["agent_mode"] in REFUSED_MODES or agy["agent_mode"] not in AGENT_MODES:
        refuse(f"agy.agent_mode: one of {list(AGENT_MODES)} (auto is refused)")
    cfg["agent_mode"] = agy["agent_mode"]
    if any(n.upper() == "AGY_ADC_AUTH" for n in cfg["env_allow"]):
        refuse("agy.env_allow: AGY_ADC_AUTH is never passed")
    credential = [n for n in cfg["env_allow"] if codex().CREDENTIAL_NAME.search(n)]
    if credential:  # the same rule as codex_backend's env allowlist (G3)
        refuse(f"agy.env_allow: credential-like names are never passed: {credential}")
    if cfg["hook_deadline_seconds"] >= cfg["hook_timeout_seconds"]:
        # the guard must answer and exit before agy's timeout, which leaves a hook process running
        refuse("agy.hook_deadline_seconds must be below agy.hook_timeout_seconds")
    for key, mandatory in (
        ("protected_names", MANDATORY_PROTECTED),
        ("write_protected_names", MANDATORY_WRITE_PROTECTED),
    ):
        folded = {n.casefold() for n in cfg[key]}
        if not mandatory <= folded:
            refuse(f"agy.{key} must include {sorted(mandatory - folded)}")
        # one plain leaf name each: a separator or `..` would walk outside the workspace (F5)
        for n in cfg[key]:
            if not guard().PLAIN_PART.fullmatch(n) or n in (".", "..") or n.rstrip(" .") != n:
                refuse(f"agy.{key}: {n!r} is not a plain file or folder name")
    if not isinstance(roles, dict) or not roles:
        refuse("roles: expected a non-empty object")
    assert isinstance(roles, dict)
    cfg["roles"] = {
        name: validate_role(f"roles.{name}", role, allowed) for name, role in roles.items()
    }
    return cfg


def resolve_worker(
    cfg: dict[str, Any],
    role: str,
    cwd: Path,
    config_path: Path | None,
    cli: str,
    overrides: dict[str, Any],
) -> dict[str, Any]:
    """The stored `agy` block of a new worker: the role, explicit --model/--timeout-minutes on top (validated)."""
    if role not in cfg["roles"]:
        raise SystemExit(
            f"--profile {role!r} is not a role of agy_profiles.json ({', '.join(cfg['roles'])})"
        )
    chosen = dict(cfg["roles"][role])
    if overrides.get("model") is not None:
        if overrides["model"] not in cfg["allowed_models"]:
            raise SystemExit(f"--model {overrides['model']!r} is not in agy.allowed_models")
        chosen["model"] = overrides["model"]
    if overrides.get("timeout_minutes") is not None:
        chosen["timeout_minutes"] = _int("--timeout-minutes", overrides["timeout_minutes"], 1, 600)
    exe = shutil.which(cli)
    if not exe:
        raise SystemExit(
            f"agy CLI {cli!r} (.agents/project.json agents.antigravity.cli) is not on PATH"
        )
    return {
        "role": role,
        "model": chosen["model"],
        "timeout_minutes": chosen["timeout_minutes"],
        "tools": chosen["tools"],
        "config_path": str(config_path or TRACKED_CONFIG),
        "exe": str(Path(exe).resolve()),
        "workspace": str(cwd),
        "conversation_id": None,
    }


def require_worker(entry: dict[str, Any]) -> None:
    ag = entry.get("agy")
    keys = {
        "role",
        "model",
        "timeout_minutes",
        "tools",
        "config_path",
        "exe",
        "workspace",
        "conversation_id",
    }
    if not isinstance(ag, dict) or set(ag) != keys:
        raise SystemExit(
            f"agy worker entry has an unexpected shape (keys {sorted(ag) if isinstance(ag, dict) else ag})"
        )


def effort_of(model: str) -> str:
    return model.rsplit("-", 1)[-1]


def stop_file(root: Path) -> Path:
    return root.joinpath(*STOP_FILE)


def check_stop(root: Path) -> None:
    path = stop_file(root)
    if path.exists():
        raise SystemExit(
            f"agy jobs are stopped ({path}): a quota, 403 or account warning was seen; report it to the user, "
            "then remove the file to resume (decision 484)"
        )


def write_stop(root: Path, worker: str, markers: list[str], lines: list[str]) -> Path:
    path = stop_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "worker": worker,
        "markers": markers,
        "lines": lines[:5],
    }
    path.write_text(json.dumps(row, indent=1) + "\n", encoding="utf-8")
    return path


def check_version(exe: str, tested: str, timeout: int, runner: Any = subprocess.run) -> None:
    """`timeout` is `agy.version_timeout_seconds` from the loaded profile."""
    done = runner(
        [exe, "--version"],
        capture_output=True,
        text=True,
        timeout=timeout,
        encoding="utf-8",
        errors="replace",
    )
    found = VERSION.search(done.stdout or "")
    if done.returncode != 0 or not found or found.group(0) != tested:
        raise SystemExit(
            f"agy version {found.group(0) if found else '?'} is not agy.tested_version {tested}: re-measure tool names "
            "and the hook contract (T-AGYPEER probe) before raising it"
        )


def preflight(
    worker: dict[str, Any], root: Path, jobs: Path, cfg: dict[str, Any] | None = None
) -> None:
    """Refusals before the turn: a workspace inside the root that holds neither the job state, a PM-owned path
    (matrix record, probe folder, stop file; R2-2) nor a foreign hook, and lies in no other checkout (G6).
    `cfg` None = the worker's own profile file."""
    ws = Path(worker["agy"]["workspace"])
    if cfg is None:
        cfg = load_agy_config(Path(worker["agy"]["config_path"]))
    if ws == root or not ws.is_relative_to(root):
        raise SystemExit(
            "agy workspace must be a folder below the project root, not the root itself"
        )
    if jobs.is_relative_to(ws):
        raise SystemExit("agy workspace must not contain the job state directory")
    owned = [root.joinpath(*cfg[k].split("/")) for k in ("matrix_record", "check_dir")]
    for pm_path in (*owned, stop_file(root)):
        if pm_path.is_relative_to(ws) or pm_path.resolve().is_relative_to(ws.resolve()):
            raise SystemExit(f"agy workspace {ws} contains the PM-owned path {pm_path}")
    # an admitted workspace is a checkout itself or a folder of the root checkout, never a folder of another
    # checkout nested below the root: that checkout's `.secrets` and Git state are no protected root (G6)
    for parent in ws.parents:
        if parent == root or not parent.is_relative_to(root):
            break
        if any(os.path.lexists(parent / n) for n in (".git", ".secrets")):
            raise SystemExit(f"agy workspace {ws} lies inside another checkout {parent}")
    guard().check_workspace(str(ws))
    for path in (str(ws), str(GUARD), sys.executable):
        if not SAFE_HOOK_PATH.fullmatch(path):
            raise SystemExit(f"path {path!r} cannot be quoted safely into the hook command")
    for parts in (HOOKS_FILE, BRIEF_DIR):
        if os.path.lexists(ws.joinpath(*parts)):
            raise SystemExit(
                f"{ws.joinpath(*parts)} exists: a foreign hook or a leftover; remove it first"
            )


def protected_roots(root: Path, cwd: Path) -> list[Path]:
    roots = [root, cwd]
    if root.parent.name == "worktrees" and root.parent.parent.name == ".tmp":
        roots.append(root.parents[2])
    return list(dict.fromkeys(roots))


def worktree_secrets(root: Path) -> list[Path]:
    """`.secrets` of every sibling worktree of the main checkout `root` belongs to (G6): test code and the second
    layer deny them too. Only plain listing; nothing below a worktree is opened."""
    base = main_checkout(root) / ".tmp" / "worktrees"
    try:
        os.lstat(base)
        siblings = sorted(p for p in base.iterdir() if p.is_dir())
    # only a missing folder is "no sibling" (R4-3): any other inspection or listing error fails closed (T11)
    except FileNotFoundError:
        return []
    except OSError as exc:
        refuse(f"sibling worktree listing {base} failed ({type(exc).__name__}): denies incomplete")
    return [p / ".secrets" for p in siblings]


def read_deny_rows(root: Path, cwd: Path, cfg: dict[str, Any]) -> list[str]:
    """Deny rows every agy session (worker turn or live probe) carries: protected names under every protected root,
    every sibling worktree's `.secrets` (G6), URL reads and MCP. One source for `session_settings` and `agy_probe`
    (T-AGYVER)."""
    rows = [
        f"read_file({r / n})" for r in protected_roots(root, cwd) for n in cfg["protected_names"]
    ]
    rows += [f"read_file({p})" for p in worktree_secrets(root) if f"read_file({p})" not in rows]
    return [*rows, "read_url(*)", "execute_url(*)", "mcp(*)"]


def session_settings(worker: dict[str, Any], root: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    """Second layer (agy permission grammar, docs/permissions): never relied on alone."""
    ag, ws = worker["agy"], worker["agy"]["workspace"]
    allow = [f"read_file({ws})"]
    deny = read_deny_rows(root, Path(ws), cfg)
    deny += [f"{t}(*)" for t in UNGUARDED_TOOLS]
    for tool in ("write_file", "edit_file"):
        if ag["tools"][tool]:
            allow.append(f"{tool}({ws})")
        else:
            deny.append(f"{tool}(*)")
    if ag["tools"]["run_command"]["prefixes"]:
        allow += [f"command({p})" for p in ag["tools"]["run_command"]["prefixes"]]
    else:
        deny.append("command(*)")
    return {"permissions": {"allow": allow, "deny": deny}}


def prepare_turn(
    worker: dict[str, Any],
    job_dir: Path,
    number: int,
    message: str,
    root: Path,
    cfg: dict[str, Any],
    timeout_minutes: float,
) -> dict[str, Any]:
    """Write the state, policy, session rules, brief and hook file of one turn (exclusive creates).
    `timeout_minutes` is the turn's effective wall timeout (a `send --timeout-minutes` override included, R2-4)."""
    ag = worker["agy"]
    ws = Path(ag["workspace"])
    numeric = isinstance(timeout_minutes, (int, float)) and not isinstance(timeout_minutes, bool)
    if not numeric or timeout_minutes <= 0:
        refuse("the turn timeout must be a positive number of minutes")
    # before anything of the turn is created: the protected folders as the PM left them (refuses links first)
    manifest = protected_manifest(ws, cfg["write_protected_names"])
    state = job_dir / f"{number:03d}.guard"
    state.mkdir(parents=True, exist_ok=False)
    policy_file = state / "policy.json"
    hooks_path = ws.joinpath(*HOOKS_FILE)

    def hook(mode: str) -> list[dict[str, Any]]:
        command = f"{sys.executable} -B -I {GUARD} {mode} --policy {policy_file}"
        entry = {"type": "command", "command": command, "timeout": cfg["hook_timeout_seconds"]}
        return [{"matcher": "*", "hooks": [entry]}]

    hooks = {"cli-worker-agy-guard": {"PreToolUse": hook("pre"), "PostToolUse": hook("post")}}
    data = json.dumps(hooks, indent=1).encode("utf-8")
    policy = {
        "schema": guard().POLICY_SCHEMA,
        "workspace": str(ws),
        "state_dir": str(state),
        "conversation_id": ag["conversation_id"],
        "protected_names": cfg["protected_names"],
        "write_protected_names": cfg["write_protected_names"],
        "tools": ag["tools"],
        "hooks_file": str(hooks_path),
        "hooks_sha256": hashlib.sha256(data).hexdigest(),
        "deadline_seconds": cfg["hook_deadline_seconds"],
        # derived from the turn's effective timeout: no new knob (fix round 1 (c), R2-4)
        "command_min_wait_ms": math.ceil(timeout_minutes * 60_000),
    }
    policy_file.write_text(json.dumps(policy, indent=1), encoding="utf-8")
    os.chmod(policy_file, stat.S_IREAD)  # read-only during the turn (restored in finish_turn)
    settings_file = state / "settings.json"
    settings_file.write_text(
        json.dumps(session_settings(worker, root, cfg), indent=1), encoding="utf-8"
    )
    brief_dir = ws.joinpath(*BRIEF_DIR)
    agents_dir = brief_dir.parent
    created_agents = not os.path.lexists(agents_dir)
    if created_agents:
        agents_dir.mkdir()
    elif agents_dir.is_symlink() or not agents_dir.is_dir():
        raise SystemExit(f"{agents_dir} is a link or not a folder")
    brief_dir.mkdir(exist_ok=False)
    # the identity of every ancestor the host later writes below (R2-6): finish_turn checks it before any I/O
    folders = {str(p): _identity(p) for p in (ws, agents_dir, brief_dir)}
    brief = brief_dir / f"brief-{number:03d}.md"
    brief.write_text(message, encoding="utf-8")
    fd = os.open(hooks_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.chmod(
        hooks_path, stat.S_IREAD
    )  # read-only to the job; the guard re-verifies its hash on every call
    # the leaf identity finish_turn requires before any read or chmod (R3-6)
    made = os.lstat(hooks_path)
    rel = "/".join((*BRIEF_DIR, brief.name))
    return {
        "state": state,
        "policy": policy,
        "policy_file": policy_file,
        "settings": settings_file,
        "hooks_path": hooks_path,
        "hooks_sha256": hashlib.sha256(data).hexdigest(),
        "hooks_identity": (made.st_dev, made.st_ino),
        "brief_dir": brief_dir,
        "created_agents": agents_dir if created_agents else None,
        "prompt": cfg["prompt_template"].replace("{brief}", rel),
        "mode": cfg["agent_mode"],
        "manifest": manifest,
        "write_protected_names": cfg["write_protected_names"],
        "folders": folders,
    }


def _identity(path: Path) -> tuple[int, int] | None:
    """(device, file id) of a plain folder from `lstat`; None for a link, reparse point, non-folder or missing."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if guard().is_reparse(st) or not stat.S_ISDIR(st.st_mode):
        return None
    return (st.st_dev, st.st_ino)


def build_command(
    worker: dict[str, Any], prepared: dict[str, Any], timeout_minutes: float
) -> list[str]:
    ag = worker["agy"]
    cmd = [
        ag["exe"],
        "-p",
        prepared["prompt"],
        "--model",
        ag["model"],
        "--output-format",
        "stream-json",
        "--disable-slash-commands",
        "--print-timeout",
        f"{max(1, int(timeout_minutes))}m",
        "--settings",
        str(prepared["settings"]),
        "--mode",
        prepared[
            "mode"
        ],  # always explicit: agy's headless default is Auto where available (changelog :193)
    ]
    if ag["conversation_id"]:
        cmd += ["--conversation", ag["conversation_id"]]
    return cmd


def child_env(
    environ: dict[str, str] | os._Environ[str], allow: list[str] | tuple[str, ...] = ()
) -> dict[str, str]:
    """An allowlist of the ambient environment (BASE_ENV plus `agy.env_allow`); AGY_ADC_AUTH never passes."""
    names = BASE_ENV | {n.upper() for n in allow}
    env = {k: v for k, v in environ.items() if k.upper() in names and k.upper() not in STRIPPED_ENV}
    return {**env, **CHILD_PINS}


def finish_turn(prepared: dict[str, Any]) -> list[str]:
    """Remove the turn's hook file and brief; a changed or linked hook file is a problem (the turn fails)."""
    problems: list[str] = []
    path: Path = prepared["hooks_path"]
    # every ancestor of the hook file and brief first (R2-6): a renamed or relinked `.agents` (or workspace) would
    # redirect the host's checks and unlinks; then nothing below it is touched and the turn fails
    moved = [p for p, ident in prepared["folders"].items() if _identity(Path(p)) != tuple(ident)]
    if moved:
        problems.append(f"turn folders replaced or relinked during the turn (left): {moved}")
        try:
            os.chmod(prepared["policy_file"], stat.S_IREAD | stat.S_IWRITE)
        except OSError as exc:
            problems.append(f"policy file not made writable again: {exc}")
        return problems
    # the leaf by `lstat` first (R3-6): only the plain single-link file this turn created is read, made writable
    # and removed; a link, a hard link to another file or a substitute keeps its target untouched (name removed)
    try:
        st: os.stat_result | None = os.lstat(path)
    except OSError as exc:
        problems.append(f"hook file removed during the turn ({type(exc).__name__})")
        st = None
    if st is not None:
        ours = (
            not guard().is_reparse(st)
            and stat.S_ISREG(st.st_mode)
            and st.st_nlink == 1
            and (st.st_dev, st.st_ino) == tuple(prepared["hooks_identity"])
        )
        try:
            if ours:
                if hashlib.sha256(path.read_bytes()).hexdigest() != prepared["hooks_sha256"]:
                    problems.append("hook file changed during the turn")
                os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
            else:
                problems.append(
                    "hook file replaced by a link, a hard link or another file during the turn "
                    "(its target is not touched)"
                )
            path.unlink()
        except OSError as exc:
            problems.append(f"hook file not removed (left): {exc}")
    try:
        os.chmod(
            prepared["policy_file"], stat.S_IREAD | stat.S_IWRITE
        )  # the job state stays removable
    except OSError as exc:
        problems.append(f"policy file not made writable again: {exc}")
    brief_dir: Path = prepared["brief_dir"]
    reparse = guard().is_reparse
    try:
        # `is_reparse(lstat)`, never `is_symlink()`: a junction is no symlink, and emptying it would delete the
        # files of its target (G6). A linked folder is reported and left; nothing below it is touched.
        if os.path.lexists(brief_dir) and reparse(os.lstat(brief_dir)):
            problems.append("brief folder replaced by a link or reparse point (left)")
        elif brief_dir.is_dir():
            for child in brief_dir.iterdir():
                st = os.lstat(child)
                if reparse(st) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                    problems.append(f"unexpected entry in the brief folder: {child.name} (left)")
                else:
                    child.unlink()
            brief_dir.rmdir()
    except OSError as exc:
        problems.append(f"brief folder not removed: {exc}")
    created = prepared.get("created_agents")
    if created is not None:
        try:
            if created.is_dir() and not created.is_symlink() and not any(created.iterdir()):
                created.rmdir()  # only the empty folder this turn created
        except OSError as exc:
            problems.append(f".agents folder not removed: {exc}")
    if (
        "manifest" in prepared
    ):  # after the turn's own files are gone: the protected folders must be unchanged
        problems += manifest_drift(
            prepared["manifest"],
            Path(prepared["hooks_path"]).parents[1],
            prepared["write_protected_names"],
        )
    return problems


class ManifestError(Exception):
    """A protected path is a link, a reparse point, a hard-linked file or not a plain file or folder."""


def _plain(path: Path) -> os.stat_result:
    st = os.lstat(path)
    if guard().is_reparse(st):
        raise ManifestError(f"link or reparse point at {path}")
    if stat.S_ISREG(st.st_mode) and st.st_nlink != 1:
        raise ManifestError(f"hard-linked file at {path}")
    if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
        raise ManifestError(f"not a plain file or folder at {path}")
    return st


def protected_manifest(ws: Path, names: list[str]) -> list[tuple[str, str, int, str]]:
    """(relative path, kind, size, sha256) of every entry below the workspace's write-protected names (`.git`,
    `.agents`, ...), walked with `lstat` only; a link, reparse point or hard link is refused BEFORE any file is
    opened, so hashing never follows one (V2 item 4)."""
    rows: list[tuple[str, str, int, str]] = []
    pending = [ws / n for n in names]
    while pending:
        path = pending.pop()
        try:
            st = _plain(path)
        except FileNotFoundError:
            continue
        rel = path.relative_to(ws).as_posix()
        if stat.S_ISDIR(st.st_mode):
            rows.append((rel, "dir", 0, ""))
            pending.extend(sorted(path.iterdir()))
        else:
            with path.open("rb") as fh:
                rows.append(
                    (rel, "file", st.st_size, hashlib.file_digest(fh, "sha256").hexdigest())
                )
    return sorted(rows)


def manifest_drift(before: list[Any], ws: Path, names: list[str]) -> list[str]:
    try:
        after = protected_manifest(ws, names)
    except (ManifestError, OSError) as exc:
        return [f"protected manifest refused: {exc}"]
    old = {tuple(r)[0]: tuple(r) for r in before}
    new = {r[0]: r for r in after}
    changed = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
    return [f"protected path changed during the turn: {k}" for k in changed[:20]]


def parse_stream(text: str) -> dict[str, Any]:
    """The stream-json events agy 1.5.16 prints: `init`, `step_update`, `result` (shapes measured, probe log)."""
    steps: dict[int, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    other: list[str] = []
    conversations: set[str] = set()
    usage = {"input_tokens": 0, "cache_read_tokens": 0, "output_tokens": 0}
    seen_usage = False
    untyped: list[str] = []
    malformed: list[str] = []
    # "\n" only: `splitlines()` also breaks at U+2028/U+2029 and other separators inside JSON strings (G2)
    for line in text.split("\n"):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            other.append(line[:500])
            continue
        if not isinstance(event, dict):
            other.append(line[:500])
            continue
        kind = event.get("event")
        if kind == "init" and isinstance(event.get("conversation_id"), str):
            conversations.add(event["conversation_id"])
        elif kind == "step_update" and isinstance(event.get("step_update"), dict):
            su = event["step_update"]
            why = step_shape_problem(su)
            # the conversation is kept even from a malformed row: purge needs it
            if isinstance(su.get("conversation_id"), str):
                conversations.add(su["conversation_id"])
            # an unmeasured inner shape is recorded and never accounted or bound (R3-7, R4-4)
            if why:
                malformed.append(f"{why}: {line[:200]}")
                # tool data a malformed row carries stays visible as unbound
                if su.get("tool_name") or su.get("tool_info"):
                    kind_tag = str(su.get("step_type"))[:60]
                    untyped.append(f"{kind_tag}:{str(su.get('tool_name'))[:60]}")
                continue
            u = su.get("usage")
            if isinstance(u, dict):
                for key in usage:
                    if isinstance(u.get(key), int) and not isinstance(u.get(key), bool):
                        usage[key] += u[key]
                        seen_usage = True
            if su.get("step_type") == "tool" and isinstance(su.get("step_index"), int):
                info = su.get("tool_info") if isinstance(su.get("tool_info"), dict) else {}
                row = steps.setdefault(
                    su["step_index"],
                    {"tool": su.get("tool_name"), "states": [], "params": {}, "errors": []},
                )
                row["states"].append(su.get("state"))
                if isinstance(info.get("parameters"), dict):
                    row["params"] = info["parameters"]
                err = info.get("error")
                if isinstance(err, dict) and isinstance(err.get("message"), str):
                    row["errors"].append(err["message"][:500])
            elif su.get("tool_name") or su.get("tool_info"):
                # tool data on a step the binding does not cover (another step_type): never silently dropped
                untyped.append(f"{str(su.get('step_type'))[:60]}:{str(su.get('tool_name'))[:60]}")
        elif kind == "result" and isinstance(event.get("result"), dict):
            results.append(event["result"])
            if isinstance(event["result"].get("conversation_id"), str):
                conversations.add(event["result"]["conversation_id"])
        else:
            other.append(line[:500])
    return {
        "steps": steps,
        "results": results,
        "other": other,
        "conversations": conversations,
        "usage": usage if seen_usage else None,
        "untyped": untyped,
        "malformed": malformed,
    }


def step_shape_problem(su: dict[str, Any]) -> str | None:
    """Why one `step_update` body matches no measured shape (STEP_SHAPES, R3-7); None when it matches."""
    kind = su.get("step_type")
    if not isinstance(kind, str) or kind not in STEP_SHAPES:
        return f"unknown step type {str(kind)[:60]!r}"
    required, optional = STEP_SHAPES[kind]
    keys = set(su)
    if not STEP_COMMON | required <= keys or not keys <= STEP_COMMON | required | optional:
        return f"{kind} step keys {sorted(keys)[:12]}"
    index = su["step_index"]
    if not isinstance(index, int) or isinstance(index, bool) or index < 0:
        return f"{kind} step without an integer index"
    state = su["state"]  # type first (R4-4): a list or object is unhashable for the set lookup
    if (
        not isinstance(su["conversation_id"], str)
        or not isinstance(state, str)
        or state not in STEP_STATES
    ):
        return f"{kind} step with an unknown state or conversation"
    if kind == "tool":
        info = su["tool_info"]
        need, extra = TOOL_INFO_KEYS
        if not isinstance(info, dict) or not need <= set(info) or not set(info) <= need | extra:
            return "tool step tool_info keys"
        if not isinstance(su["tool_name"], str) or info["name"] != su["tool_name"]:
            return "tool step whose tool_info.name is not its tool_name"
        if not isinstance(info["parameters"], dict):
            return "tool step parameters not an object"
        err = info.get("error")
        if err is not None and not (isinstance(err, dict) and isinstance(err.get("message"), str)):
            return "tool step error without a message"
    return None


def binding_of(step: dict[str, Any]) -> object:
    params = step["params"]
    if step["tool"] in guard().PATHLESS:
        return step["tool"]  # no path or command: the guard binds the tool name (agy_guard.decide)
    return params.get("CommandLine") if step["tool"] == "run_command" else params.get("Path")


def same_binding(a: object, b: object, tool: object) -> bool:
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    if tool == "run_command" or tool in guard().PATHLESS:
        return a.strip() == b.strip()
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def verify(
    parsed: dict[str, Any], receipts: list[dict[str, Any]], conversation: str | None
) -> tuple[list[str], list[str]]:
    """Bind every tool step of the stream to the guard's receipts one-to-one. Returns (problems, denials)."""
    problems: list[str] = []
    denials: list[str] = []
    pre: dict[int, dict[str, Any]] = {}
    post: dict[int, dict[str, Any]] = {}
    for row in receipts:
        if row.get("step", -1) < 0 or row.get("conversation_id") != conversation:
            problems.append(
                f"guard receipt not bound to this conversation: {row.get('reason') or row.get('tool')}"
            )
            if row.get("event") == "pre" and row.get("decision") == "deny":
                denials.append(str(row.get("reason")))
            continue
        target = pre if row.get("event") == "pre" else post
        if row["step"] in target:
            problems.append(f"two {row.get('event')} receipts for step {row['step']}")
        target[row["step"]] = row
    for index, step in sorted(parsed["steps"].items()):
        receipt = pre.get(index)
        tool = step["tool"]
        if receipt is None:
            problems.append(
                f"step {index} ({tool}) ran without a guard receipt: the hook did not run"
            )
            continue
        if receipt.get("tool") != tool:
            problems.append(f"step {index}: stream tool {tool} but guard saw {receipt.get('tool')}")
        if receipt.get("decision") == "deny":
            denials.append(f"{tool}: {receipt.get('reason')}")
            if "DONE" in step["states"]:
                problems.append(
                    f"step {index} ({tool}) completed although the guard denied it: fail open"
                )
            if index in post:  # a denied call never runs, so it has no PostToolUse (R2-8)
                problems.append(f"step {index} ({tool}): PostToolUse after a denied PreToolUse")
            continue
        if not same_binding(receipt.get("binding"), binding_of(step), tool):
            problems.append(
                f"step {index} ({tool}): the recorded arguments differ from the checked ones"
            )
        after = post.get(index)
        if after is None:
            if "DONE" in step["states"]:
                problems.append(f"step {index} ({tool}) has no PostToolUse receipt")
        else:  # every present PostToolUse receipt is checked, finished step or not (G7)
            if after.get("decision") != "allow" or not same_binding(
                after.get("binding"), receipt.get("binding"), tool
            ):
                problems.append(
                    f"step {index} ({tool}) failed the re-check after use: {after.get('reason')}"
                )
    for item in parsed.get("untyped", []):
        problems.append(f"tool data on a step that is not a tool step ({item}): unbound")
    for index in sorted(set(pre) - set(parsed["steps"])):
        problems.append(f"guard receipt for step {index} matches no recorded tool step")
    for index in sorted(set(post) - set(pre)):
        problems.append(f"PostToolUse for step {index} without a PreToolUse receipt: fail open")
    return problems, denials


def judge(
    rc: int, parsed: dict[str, Any], expected: str | None
) -> tuple[list[str], str | None, str]:
    """(problems, conversation id, reply) of the turn from the exit code and the result event."""
    problems: list[str] = []
    if rc != 0:
        problems.append(f"exit code {rc}")
    if len(parsed["results"]) != 1:
        problems.append(f"{len(parsed['results'])} result events (expected 1)")
    result = parsed["results"][-1] if parsed["results"] else {}
    conversation = result.get("conversation_id")
    if not guard().canonical(conversation):
        problems.append("no canonical conversation id (not resumable, not purgeable)")
        conversation = None
    elif expected and conversation != expected:
        problems.append("the turn continued another conversation")
    if len(parsed["conversations"] - {conversation}) > 0:
        problems.append("the stream names more than one conversation")
    if result.get("status") != "SUCCESS":
        problems.append(f"status {result.get('status')}")
    # allowlist: only init, step_update and result records are accounted for (R2-7)
    if parsed["other"]:
        problems.append(
            f"{len(parsed['other'])} unaccounted stream record(s): {parsed['other'][0][:120]!r}"
        )
    malformed = parsed.get("malformed", [])
    if malformed:  # R3-7: every inner step matches a measured shape
        problems.append(f"{len(malformed)} malformed step record(s): {malformed[0][:160]!r}")
    reply = result.get("response")
    if not isinstance(reply, str) or not reply.strip():
        problems.append("empty or non-text reply")
        reply = ""
    return problems, conversation, reply


def stop_hits(texts: list[str], markers: list[str]) -> list[str]:
    return [m for m in markers if any(m.casefold() in t.casefold() for t in texts)]


def ledger_tokens(usage: dict[str, int] | None) -> dict[str, int | None]:
    if usage is None:
        return dict.fromkeys(
            ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")
        )
    return {
        "input_tokens": usage["input_tokens"] + usage["cache_read_tokens"],
        "cached_input_tokens": usage["cache_read_tokens"],
        "cache_write_input_tokens": None,
        "output_tokens": usage["output_tokens"],
    }


def purge_conversation(conversation: str, worker: str, out: list[str]) -> int:
    """Delete the exact recorded conversation from the agy store (agy_purge.purge_store; decision 91)."""
    purge = load_module("agy_purge", HERE / "agy_purge.py")
    try:
        return int(
            purge.purge_store(
                conversation,
                delete=True,
                home=purge.account_home(),
                out=out,
                job_id=f"cli-worker:{worker}",
            )
        )
    except purge.Refused as exc:
        out.append(f"NOT purged: {exc}")
        return purge.EXIT_REFUSED  # type: ignore[no-any-return]


# ---- variant B': the backend runs the PM's test set in the Codex OS sandbox after a builder turn (T-AGYBUILD) ----


def codex() -> Any:
    return load_module("codex_backend", CODEX)


def resolve_test_runner(
    cfg: dict[str, Any], root: Path, wt: Path, name: str, env: Any
) -> dict[str, Any]:
    """The Codex `cx` of the test run: the `agy.test_runner` role resolved like a Codex worker in the worktree, with
    NO write grant outside it (the slot grant is dropped: the host holds the test slot, V2 item 1) and the worktree's
    write-protected names (`.git`, `.agents`, `.gemini`, `.claude`, `.codex`) denied on top of the Codex deny list."""
    cb, runner = codex(), cfg["test_runner"]
    config = None if runner["codex_config"] is None else test_runner_config(cfg, root)
    # the builder may edit its worktree: its policy file never lives there (F2)
    if config is not None:
        cb.refuse_link_components(config)
        outside_worktree(config, wt, "agy.test_runner.codex_config")
    loaded = cb.load_codex_config(config)
    if loaded["runtime"]["extra_write_paths"]:
        refuse(
            "agy.test_runner: the Codex runtime has extra_write_paths; a test run gets no grant at all"
        )
    cx, _, _ = cb.resolve_worker(loaded, runner["role"], root, wt, f"agy-test-{name}", config, env)
    # One absolute executable outside the worktree for the probe and every payload: the limiter's `which` (cwd and
    # PATHEXT first on Windows) never sees a bare name, so a planted `<wt>/codex.cmd` cannot be picked (F2).
    first = cx["command"][0]
    found = first if os.path.isabs(first) else shutil.which(first)
    if not found:
        refuse(f"agy.test_runner: codex executable {first!r} not found")
    exe = Path(str(found)).resolve()
    outside_worktree(exe, wt, "agy.test_runner codex executable")
    cx["command"] = [str(exe), *cx["command"][1:]]
    cx["write"] = []
    cx["deny"] = list(
        dict.fromkeys(
            [
                *cx["deny"],
                *(
                    str(wt / n)
                    for n in cfg["write_protected_names"]
                    if n.casefold() not in cb.SANDBOX_READ_ONLY
                ),
                *(str(p) for p in worktree_secrets(root) if p.exists()),
            ]
        )
    )
    cb.write_paths(root, cx["deny"], [], relative=False)  # a linked deny path is refused
    cb.write_paths(root, read_only_paths(wt), [], relative=False)  # and a linked read-only one
    if cx["write"] != []:
        refuse("agy.test_runner: a write grant survived")
    # one canonical table (R2-5): absolute approved read paths only, and a deny wins: no read entry for a denied
    # path or a path below one (a second key for the same path would also be a TOML duplicate)
    denied = [Path(os.path.normcase(os.path.abspath(d))) for d in cx["deny"]]
    cx["read"] = [
        p
        for p in read_only_paths(wt)
        if not any(Path(os.path.normcase(p)).is_relative_to(d) for d in denied)
    ]
    return dict(cx)


def outside_worktree(path: Path, wt: Path, owner: str) -> None:
    if path.resolve().is_relative_to(wt.resolve()):
        refuse(f"{owner} {path} lies inside the worktree the builder edits")


def read_only_paths(wt: Path) -> list[str]:
    """Readable, never writable in the test sandbox (PM decision (b); `codex_backend.SANDBOX_READ_ONLY_NAMES`)."""
    return [str(wt / n) for n in codex().SANDBOX_READ_ONLY_NAMES]


def test_overrides(cx: dict[str, Any], wt: Path) -> list[str]:
    """The Codex permission overrides plus the worktree's read-only names (`"read"`, a `FileSystemAccessMode` of
    the installed Codex, N215) and network off (`NetworkToml.enabled`, installed Codex; step 1)."""
    items = codex().permission_overrides(cx)
    marker = f"permissions.{cx['permission_profile']}.filesystem="
    reads = cx["read"]  # set by resolve_test_runner: canonical, deny-filtered (R2-5)
    extra = "".join(f',{codex().toml_string(p)}="read"' for p in reads)
    items = [i[:-1] + extra + "}" if i.startswith(marker) else i for i in items]
    return [*items, f"permissions.{cx['permission_profile']}.network.enabled=false"]


def sandbox_prefix(cx: dict[str, Any], wt: Path) -> list[str]:
    """One prefix for the startup probe and every test run (V2 item 2)."""
    prefix = [*cx["command"], "sandbox", "-C", str(wt)]
    for item in test_overrides(cx, wt):
        prefix += ["-c", item]
    return [*prefix, "-P", cx["permission_profile"]]


def limiter_env(env: dict[str, str], cx: dict[str, Any]) -> dict[str, str]:
    """The environment exactly as the root limiter hands it to the payload (R2-5): `test_slot._prepare` puts its
    interpreter's folder first on PATH unless it already leads, so the probe, the hash and the payload see the same
    bytes."""
    _, python = codex().venv_layout(Path(cx["venv_dir"]))
    own = os.path.dirname(str(python))
    current = env.get("PATH", "")
    first = current.split(os.pathsep, 1)[0]
    # `normcase` only (R3-5): `normpath` would equate `<own>/missing/..`, which POSIX traversal rejects
    if os.path.normcase(first) != os.path.normcase(own):
        current = own + os.pathsep + current
    return {**env, "PATH": current}


def test_step_argv(root: Path, launch: dict[str, Any], test: list[str]) -> list[str]:
    """The ROOT's limiter (never the worktree copy, which the builder can edit) wrapping the sandboxed test, built
    from the admitted launch form only (R4-1): its interpreter entry and its prefix."""
    return [
        launch["interpreter"]["python"],
        "-B",
        "-I",
        str(root.joinpath(*TEST_SLOT)),
        "--",
        *launch["prefix"],
        # the test is the sandboxed command, never a Codex option or subcommand (G4; `codex sandbox --help`)
        "--",
        *test,
    ]


def require_canaries(root: Path, wt: Path) -> None:
    """Every protected root has a plain single-link `.secrets/README.md` to probe (D2); else refuse."""
    for checkout in codex().protected_roots(root, wt):
        for path in (checkout / ".secrets", checkout / ".secrets" / "README.md"):
            try:
                st = os.lstat(path)
            except OSError:
                refuse(f"startup canary missing: {path}")
            plain = (
                stat.S_ISDIR(st.st_mode)
                if path.name == ".secrets"
                else (stat.S_ISREG(st.st_mode) and st.st_nlink == 1)
            )
            if guard().is_reparse(st) or not plain:
                refuse(f"startup canary is not a plain single-link file or folder: {path}")


def fresh_check_dir(root: Path, cfg: dict[str, Any], wt: Path) -> Path:
    """A new PM-owned probe folder `<root>/<agy.check_dir>/<uuid4>`, outside every worktree (D3); the base is
    checked outside the workspace before anything is created (F5)."""
    base = root.joinpath(*cfg["check_dir"].split("/"))
    codex().refuse_link_components(base)
    outside_worktree(base, wt, "agy.check_dir")
    base.mkdir(parents=True, exist_ok=True)
    codex().refuse_link_components(base)
    path = base / uuid.uuid4().hex
    path.mkdir(exist_ok=False)
    return path


def remove_check_dir(path: Path) -> list[str]:
    problems: list[str] = []
    try:
        for child in path.iterdir():
            if child.is_symlink() or not child.is_file():
                problems.append(f"unexpected entry in the probe folder (left): {child.name}")
            else:
                child.unlink()
        if not problems:
            path.rmdir()
    except OSError as exc:
        problems.append(f"probe folder not removed: {exc}")
    return problems


def _win_job(pid_handle: int | None = None) -> Any:
    """A Job Object with KILL_ON_JOB_CLOSE (ctypes, no breakaway flag), holding the process when `pid_handle` is
    given. `run_contained` creates it before the child exists and assigns with `_win_assign` (R2-3)."""
    assert sys.platform == "win32"
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]

    class Basic(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class Extended(ctypes.Structure):
        _fields_ = [
            ("Basic", Basic),
            ("Io", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    k32.CreateJobObjectW.restype = wintypes.HANDLE
    job = k32.CreateJobObjectW(None, None)
    if not job:
        raise OSError(ctypes.get_last_error(), "CreateJobObjectW")  # type: ignore[attr-defined,unused-ignore]
    info = Extended()
    info.Basic.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    k32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.TerminateJobObject.restype = k32.CloseHandle.restype = wintypes.BOOL
    if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        err = ctypes.get_last_error()  # type: ignore[attr-defined,unused-ignore]
        k32.CloseHandle(job)
        raise OSError(err, "job object setup")
    if pid_handle is not None:
        try:
            _win_assign(k32, job, pid_handle)
        except OSError:
            k32.CloseHandle(job)
            raise
    return k32, job


def _win_assign(k32: Any, job: Any, pid_handle: int) -> None:
    """AssignProcessToJobObject; a failure raises (the caller kills the never-resumed child, R2-3)."""
    import ctypes

    if not k32.AssignProcessToJobObject(job, pid_handle):
        raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject")  # type: ignore[attr-defined,unused-ignore]


def _win_drain(k32: Any, job: Any) -> bool:
    """Terminate every member, wait until the Job reports zero (at most DRAIN_SECONDS), then close the handle.
    True only when the drain and the close are both verified (R2-3). An OSError is a failed drain; an interrupt
    propagates, and the handle is closed in every case (R3-3)."""
    import time

    drained = False
    try:
        try:
            k32.TerminateJobObject(job, 1)  # members only; an empty Job is fine
            deadline = time.monotonic() + DRAIN_SECONDS
            while True:
                if _win_active(k32, job) == 0:
                    drained = True
                    break
                if time.monotonic() > deadline:
                    break
                time.sleep(0.05)
        except OSError:
            drained = False
    finally:
        closed = bool(k32.CloseHandle(job))
    return drained and closed


def _win_teardown(k32: Any, job: Any, child: _WinChild | None) -> bool:
    """Drain the Job, then wait for the direct child at most DRAIN_SECONDS and close its handles, on every path
    (R3-3). True only when the drain, the close and the child's exit are all verified."""
    drained = False
    try:
        drained = _win_drain(k32, job)
    finally:
        if child is not None:
            try:
                child.wait(timeout=DRAIN_SECONDS)
            except (subprocess.TimeoutExpired, OSError):
                drained = False
            finally:
                child.close()
    return drained


class _WinChild:
    """The process `_win_spawn` created: `pid`, `returncode`, `wait`, `poll` and `kill` as `subprocess.Popen` has
    them, over the documented Win32 handle calls."""

    def __init__(self, k32: Any, process: int, thread: int, pid: int, argv: list[str]) -> None:
        self._k32, self._handle, self._thread, self.pid, self.args = k32, process, thread, pid, argv
        self.returncode: int | None = None

    def poll(self) -> int | None:
        return self._wait_ms(0)

    def wait(self, timeout: float | None = None) -> int:
        ms = INFINITE if timeout is None else max(0, min(int(timeout * 1000), INFINITE - 1))
        rc = self._wait_ms(ms)
        if rc is None:
            raise subprocess.TimeoutExpired(self.args, timeout or 0)
        return rc

    def _wait_ms(self, ms: int) -> int | None:
        import ctypes
        from ctypes import wintypes

        if self.returncode is not None:
            return self.returncode
        state = self._k32.WaitForSingleObject(self._handle, ms)
        if state == WAIT_TIMEOUT:
            return None
        code = wintypes.DWORD()
        if state != 0 or not self._k32.GetExitCodeProcess(self._handle, ctypes.byref(code)):
            raise OSError(ctypes.get_last_error(), "WaitForSingleObject / GetExitCodeProcess")  # type: ignore[attr-defined,unused-ignore]
        self.returncode = int(code.value)
        return self.returncode

    def kill(self) -> None:
        if self.poll() is None:
            self._k32.TerminateProcess(self._handle, 1)

    def close(self) -> None:
        for name in ("_thread", "_handle"):
            handle = getattr(self, name)
            if handle:
                self._k32.CloseHandle(handle)
                setattr(self, name, 0)


def _win_std_fd(spec: Any, stack: list[int]) -> int:
    """A file descriptor for one standard stream: None and DEVNULL are the null device (a contained child never
    inherits the host's console handles), an int is a descriptor, else an object with `fileno()`. PIPE is refused."""
    if spec is None or spec == subprocess.DEVNULL:
        fd = os.open(os.devnull, os.O_RDWR)
        stack.append(fd)
        return fd
    if spec == subprocess.PIPE or spec == subprocess.STDOUT:
        raise ValueError("run_contained: PIPE is not supported; STDOUT only for stderr")
    return spec if isinstance(spec, int) else int(spec.fileno())


def _win_spawn(
    argv: list[str], env: dict[str, str], cwd: Path, std: tuple[Any, Any, Any], job: Any
) -> _WinChild:
    """Create the child suspended and already a member of `job` (CreateProcessW with
    PROC_THREAD_ATTRIBUTE_JOB_LIST, Windows 10 and later; note N215): no instant exists in which the process lives
    outside the Job (R2-3, PM decision (c)). PROC_THREAD_ATTRIBUTE_HANDLE_LIST limits inheritance to the three
    standard handles. Any failure raises with no process left."""
    assert sys.platform == "win32"
    import ctypes
    import msvcrt
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]

    class StartupInfo(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR),
            *((n, wintypes.DWORD) for n in ("dwX", "dwY", "dwXSize", "dwYSize", "dwXCountChars")),
            *((n, wintypes.DWORD) for n in ("dwYCountChars", "dwFillAttribute", "dwFlags")),
            ("wShowWindow", wintypes.WORD),
            ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class StartupInfoEx(ctypes.Structure):
        _fields_ = [("StartupInfo", StartupInfo), ("lpAttributeList", ctypes.c_void_p)]

    class ProcessInformation(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE),
            ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD),
            ("dwThreadId", wintypes.DWORD),
        ]

    k32.InitializeProcThreadAttributeList.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    k32.UpdateProcThreadAttribute.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
        ctypes.c_void_p, ctypes.c_void_p,
    ]  # fmt: skip
    k32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    k32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD,
        ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p,
    ]  # fmt: skip
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    for name in (
        "InitializeProcThreadAttributeList",
        "UpdateProcThreadAttribute",
        "CreateProcessW",
        "GetExitCodeProcess",
        "TerminateProcess",
        "CloseHandle",
    ):
        getattr(k32, name).restype = wintypes.BOOL

    def fail(what: str) -> OSError:
        return OSError(ctypes.get_last_error(), what)  # type: ignore[attr-defined,unused-ignore]

    for key, value in env.items():
        if "\0" in key or "\0" in value or "=" in key[1:] or not key:
            raise ValueError(f"run_contained: environment name {key[:40]!r} is not valid")
    # a Unicode environment block ends with two NULs, also when it is empty
    pairs = sorted(env.items(), key=lambda kv: kv[0].upper())
    block = "".join(f"{k}={v}\0" for k, v in pairs) or "\0"
    block += "\0"
    own: list[int] = []
    attrs: Any = None
    try:
        fds = [_win_std_fd(std[0], own), _win_std_fd(std[1], own)]
        fds.append(fds[1] if std[2] == subprocess.STDOUT else _win_std_fd(std[2], own))
        handles: list[int] = []
        for fd in fds:
            # an inheritable duplicate the child receives; the original stays private
            dup = os.dup(fd)
            own.append(dup)
            os.set_inheritable(dup, True)
            handles.append(int(msvcrt.get_osfhandle(dup)))  # type: ignore[attr-defined,unused-ignore]
        unique = list(dict.fromkeys(handles))
        size = ctypes.c_size_t(0)
        k32.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
        attrs = ctypes.create_string_buffer(size.value)
        if not k32.InitializeProcThreadAttributeList(attrs, 2, 0, ctypes.byref(size)):
            attrs = None
            raise fail("InitializeProcThreadAttributeList")
        inherit = (wintypes.HANDLE * len(unique))(*unique)
        jobs = (wintypes.HANDLE * 1)(job)
        for attr, items in (
            (PROC_THREAD_ATTRIBUTE_HANDLE_LIST, inherit),
            (PROC_THREAD_ATTRIBUTE_JOB_LIST, jobs),
        ):
            if not k32.UpdateProcThreadAttribute(
                attrs, 0, attr, items, ctypes.sizeof(items), None, None
            ):
                raise fail("UpdateProcThreadAttribute")
        info = StartupInfoEx()
        info.StartupInfo.cb = ctypes.sizeof(StartupInfoEx)
        info.StartupInfo.dwFlags = STARTF_USESTDHANDLES
        start = info.StartupInfo
        start.hStdInput, start.hStdOutput, start.hStdError = handles
        info.lpAttributeList = ctypes.cast(attrs, ctypes.c_void_p)
        pi = ProcessInformation()
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
        # no explicit size (R3-4): ctypes counts UTF-16 code units, so a character outside the BMP gets two;
        # the block keeps its own double NUL, ctypes adds one more
        env_block = ctypes.create_unicode_buffer(block)
        flags = CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT | EXTENDED_STARTUPINFO_PRESENT
        if not k32.CreateProcessW(
            None,
            line,
            None,
            None,
            True,
            flags,
            env_block,
            str(cwd),
            ctypes.byref(info),
            ctypes.byref(pi),
        ):
            raise fail("CreateProcessW in the Job (PROC_THREAD_ATTRIBUTE_JOB_LIST)")
        return _WinChild(k32, int(pi.hProcess), int(pi.hThread), int(pi.dwProcessId), list(argv))
    finally:
        if attrs is not None:
            k32.DeleteProcThreadAttributeList(attrs)
        for fd in own:
            os.close(fd)


def _win_resume(child: _WinChild) -> None:
    """Resume the primary thread of a child `_win_spawn` created suspended inside its Job."""
    import ctypes
    from ctypes import wintypes

    k32 = child._k32
    # failure is (DWORD)-1; the default c_long restype reads it as -1 (G5, probe N215)
    k32.ResumeThread.argtypes = [wintypes.HANDLE]
    k32.ResumeThread.restype = wintypes.DWORD
    if k32.ResumeThread(child._thread) == 0xFFFFFFFF:
        raise OSError(ctypes.get_last_error(), "ResumeThread")  # type: ignore[attr-defined,unused-ignore]


def _win_active(k32: Any, job: Any) -> int:
    """ActiveProcesses of the job. JOBOBJECT_BASIC_ACCOUNTING_INFORMATION is 4 LARGE_INTEGER + 4 DWORD = 48 bytes
    (winnt.h; probe N215: a 64-byte buffer fails with ERROR_BAD_LENGTH and read 0 with a live member, G5). A failed
    query raises: an unreadable job is never reported empty."""
    import ctypes
    from ctypes import wintypes

    class Accounting(ctypes.Structure):
        _fields_ = [
            *((n, ctypes.c_int64) for n in ("User", "Kernel", "PeriodUser", "PeriodKernel")),
            *((n, wintypes.DWORD) for n in ("PageFaults", "Total", "Active", "Terminated")),
        ]

    k32.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    k32.QueryInformationJobObject.restype = wintypes.BOOL
    info = Accounting()
    if not k32.QueryInformationJobObject(job, 1, ctypes.byref(info), ctypes.sizeof(info), None):
        raise OSError(ctypes.get_last_error(), "QueryInformationJobObject")  # type: ignore[attr-defined,unused-ignore]
    return int(info.Active)


def run_test_step(
    argv: list[str], env: dict[str, str], cwd: Path, timeout: int, out: Path | None = None
) -> dict[str, Any]:
    """Run one test command contained (V2 item 5): Windows starts it suspended inside a KILL_ON_JOB_CLOSE Job Object
    and resumes it; POSIX starts a new session. Waits at most `timeout` seconds. Processes still in the job (or the
    process group) after the command ended are killed with it and reported (`containment: survivors_killed`); only
    the job's or the group's own members are ever killed. A process outside both (a `setsid` escapee, or a payload
    a sandbox launcher starts elsewhere) is invisible here: the live survivor probe measures that case."""
    sink = out.open("wb") if out is not None else None
    stdout: Any = sink if sink is not None else subprocess.DEVNULL
    try:
        rc, timed_out, containment = run_contained(
            argv, env, cwd, timeout, stdout, subprocess.STDOUT
        )
    finally:
        if sink is not None:
            sink.close()
    text = tail_text(out) if out is not None else ""
    return {"rc": rc, "timed_out": timed_out, "output": text, "containment": containment}


def tail_text(path: Path) -> str:
    """The last TAIL_BYTES of a log, read with one bounded seek (F6); never the whole file."""
    with path.open("rb") as fh:
        fh.seek(max(0, os.fstat(fh.fileno()).st_size - TAIL_BYTES))
        return fh.read(TAIL_BYTES).decode("utf-8", errors="ignore")


def run_contained(
    argv: list[str],
    env: dict[str, str],
    cwd: Path,
    timeout: float,
    stdout: Any,
    stderr: Any,
    stdin: Any = subprocess.DEVNULL,
    on_start: Any = None,
) -> tuple[int, bool, str]:
    """(rc, timed_out, containment) of one contained process: the one killer of every agy-side process (test steps,
    the startup probe, the agy turn itself; G5). Windows: the child is created suspended inside a
    KILL_ON_JOB_CLOSE Job Object (PROC_THREAD_ATTRIBUTE_JOB_LIST), then resumed; closing the job on any outcome (also an interrupt) ends every member. POSIX: a new session whose group
    is killed in `finally`; a `setsid` escapee leaves it unseen, so POSIX containment is `unverified` (F4) until the
    live survivor probe (H12) measures it. `on_start(proc)` runs once the process is contained (PID recording)."""
    timed_out, containment = False, "job_empty"
    if sys.platform == "win32":
        # R2-3, PM decision (c): the Job exists before the child, and CreateProcessW places the child in it at
        # creation (PROC_THREAD_ATTRIBUTE_JOB_LIST, note N215), suspended; it is resumed once created. Every exit
        # (a creation or resume failure, an interrupt, a timeout) terminates the Job, and the drain is verified.
        k32, job = _win_job()
        child: _WinChild | None = None
        try:
            child = _win_spawn(argv, env, cwd, (stdin, stdout, stderr), job)
            _win_resume(child)
            if on_start is not None:
                on_start(child)
            try:
                child.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
            if not timed_out and _win_active(k32, job):
                containment = "survivors_killed"
        except BaseException as exc:
            # also ends a never-resumed child: it is a member from creation. The body's error is kept, and an
            # unverified drain travels with it (R3-3)
            if not _win_teardown(k32, job, child):
                exc.add_note("agy_backend.run_contained: containment drain_unverified")
            raise
        assert child is not None  # _win_spawn raised otherwise, and the exception left above
        drained = _win_teardown(k32, job, child)
        if not drained:
            containment = "drain_unverified"
        # an exit code the host never read is no success (R3-3)
        return (-1 if child.returncode is None else int(child.returncode)), timed_out, containment
    else:
        proc = subprocess.Popen(
            argv, cwd=str(cwd), env=env, stdout=stdout, stderr=stderr, stdin=stdin,
            start_new_session=True,
        )  # fmt: skip
        containment = "unverified"
        try:
            if on_start is not None:
                on_start(proc)
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
        finally:  # also on an interrupt: the recorded group never outlives the process
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            proc.wait()
        return proc.returncode, timed_out, containment


def contained_runner(base: Path, cwd: Path) -> Any:
    """A `subprocess.run`-shaped runner for `codex_backend.startup_check` that runs each probe through
    `run_contained`, stdout and stderr captured separately in files `<base>.N.out/.err` (G5). A timeout raises
    `subprocess.TimeoutExpired` like `subprocess.run`."""
    calls = [0]

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        calls[0] += 1
        paths = [Path(f"{base}.{calls[0]}.{s}") for s in ("out", "err")]
        with paths[0].open("wb") as out, paths[1].open("wb") as err:
            rc, timed_out, state = run_contained(
                list(argv), dict(kw["env"]), Path(kw.get("cwd") or cwd), kw["timeout"], out, err
            )
        if timed_out:
            raise subprocess.TimeoutExpired(argv, kw["timeout"])
        # the probe's containment is a decision input, never discarded (R2-3)
        if state != "job_empty":
            raise OSError(f"startup probe containment {state}")
        text = [tail_text(p) for p in paths]
        return subprocess.CompletedProcess(argv, rc, text[0], text[1])

    run.contained = True  # type: ignore[attr-defined]
    return run


def summary_counts(text: str) -> dict[str, int]:
    """Counts of pytest's last summary line (host-parsed; the builder never supplies them)."""
    lines = [line for line in text.splitlines() if SUMMARY.search(line)]
    counts: dict[str, int] = {}
    for number, word in SUMMARY.findall(lines[-1] if lines else ""):
        counts[word.rstrip("s") if word in ("errors", "warnings") else word] = int(number)
    return counts


def feedback_text(record: dict[str, Any], limit: int) -> str:
    """The status block for the next brief; with `limit` > 0 also the last `limit` bytes of each step's output,
    control characters stripped (test output is untrusted text, D6)."""
    lines = [f"[backend test run, turn {record['turn']:03d}] status only from the host:"]
    for i, step in enumerate(record["steps"], 1):
        counts = " ".join(f"{k}={v}" for k, v in sorted(step["counts"].items())) or "no summary"
        lines.append(f"- step {i}: rc={step['rc']} timed_out={step['timed_out']} {counts}")
    for i, step in enumerate(record["steps"], 1):
        if limit > 0:
            tail = step["output"].encode("utf-8")[-limit:].decode("utf-8", errors="ignore")
            lines += [f"--- step {i} output tail (untrusted text) ---", CONTROL_CHARS.sub("", tail)]
    return "\n".join(lines)


def test_cycle(
    name: str,
    worker: dict[str, Any],
    cfg: dict[str, Any],
    root: Path,
    job_dir: Path,
    number: int,
    environ: Any,
    *,
    admitted: str | None,
    scratch: list[dict[str, Any]] | None = None,
) -> tuple[list[str], str, bool]:
    """After a clean builder turn: canaries, test profile, live startup check from a fresh probe folder, then each
    PM test command through the root limiter in the Codex sandbox, contained and bounded; the protected manifest
    before and after. Returns (problems, feedback for the next brief, all steps passed). `NNN.tests.json` records it.
    `admitted` is the effective-policy digest `turn_gate` returned: the runner resolved here must give the same one
    (R3-2). `scratch` receives the resolved runner and its scratch folder identity, which cleanup uses (R3-6)."""
    wt = Path(worker["agy"]["workspace"])
    record: dict[str, Any] = {
        "turn": number,
        "steps": [],
        "startup_check": "not_run",
        "containment": "not_run",
    }
    problems: list[str] = []
    before: list[Any] | None = None
    try:
        before = protected_manifest(wt, cfg["write_protected_names"])
        require_canaries(root, wt)
        cx = resolve_test_runner(cfg, root, wt, name, environ)
        # one launch form for the digest, the probe and every step (R4-1)
        launch = launch_form(cfg, root, cx, wt)
        builder = is_builder(worker["agy"]["tools"])
        digest = policy_sha256(cfg, root, worker, cx, launch, environ, name) if builder else None
        if builder and (admitted is None or digest != admitted):
            refuse("the test run's effective policy differs from the admitted one (R3-2)")
        sandboxed = {"codex": cx, "cwd": str(wt)}
        env = limiter_env(codex().child_env(sandboxed, environ, root), cx)
        # created by child_env just now: cleanup uses exactly this folder (R3-6)
        if scratch is not None:
            scratch.append({"cx": cx, "identity": _identity(Path(cx["scratch"]))})
        prefix = launch["prefix"]
        record["prefix_sha256"] = hashlib.sha256(json.dumps(prefix).encode()).hexdigest()
        record["env_sha256"] = hashlib.sha256(json.dumps(sorted(env.items())).encode()).hexdigest()
        # the exact executable and environment of the probe and the payload, at the tested version (F2)
        codex().hook_module().check_version(cx, env, CODEX_VERSION_RUNNER)
        check = fresh_check_dir(root, cfg, wt)
        try:
            # resolved: the probe never runs in the workspace (F5)
            outside_worktree(check, wt, "agy.check_dir")
            # the probe runs contained like every test step (G5); a labelled double replaces it in tests
            runner = SANDBOX_RUNNER or contained_runner(job_dir / f"{number:03d}.probe", wt)
            # the probe gets the admitted prefix's own `-c` values (R4-1)
            overrides = [prefix[i + 1] for i, a in enumerate(prefix[:-1]) if a == "-c"]
            # X5: the probe launches the admitted bytes too
            recheck_launch(cfg, root, cx, wt, launch)
            codex().startup_check(
                sandboxed, root, env, runner, check_dir=check, overrides=overrides
            )
        finally:
            problems += remove_check_dir(check)
        record["startup_check"] = "passed"
        states = []
        for index, test in enumerate(worker["tests"], 1):
            # the limiter's interpreter runs unsandboxed and Codex is the sandbox: both re-checked just before
            # launch (R4-2, X5); the window between this check and process creation is the residual X14
            recheck_launch(cfg, root, cx, wt, launch)
            argv = test_step_argv(root, launch, list(test))
            out = job_dir / f"{number:03d}.tests-{index}.log"
            step = run_test_step(argv, env, wt, cfg["test_timeout_seconds"], out)
            record["steps"].append(
                {
                    "argv_sha256": hashlib.sha256(json.dumps(argv).encode()).hexdigest(),
                    "rc": step["rc"],
                    "timed_out": step["timed_out"],
                    "counts": summary_counts(step["output"]),
                    "output": step["output"],
                }
            )
            states.append(step["containment"])
            if step["timed_out"]:
                problems.append(
                    f"test step {index} hit the wall timeout ({cfg['test_timeout_seconds']} s)"
                )
            if step["containment"] not in ("job_empty", "proven"):
                problems.append(
                    f"test step {index}: containment {step['containment']} (a defect; cycle stopped)"
                )
            if problems:
                break
        record["containment"] = states[-1] if states and len(set(states)) == 1 else ",".join(states)
    except (SystemExit, ManifestError, OSError, ValueError) as exc:
        problems.append(f"test cycle refused: {exc}")
    if before is not None:  # always, also after a refusal mid-cycle (F6)
        problems += manifest_drift(before, wt, cfg["write_protected_names"])
    passed = not problems and bool(record["steps"]) and all(s["rc"] == 0 for s in record["steps"])
    feedback = feedback_text(record, cfg["test_feedback_bytes"])
    record["problems"] = problems
    stored = {
        **record,
        "steps": [{k: v for k, v in s.items() if k != "output"} for s in record["steps"]],
    }
    (job_dir / f"{number:03d}.tests.json").write_text(
        json.dumps(stored, indent=1), encoding="utf-8"
    )
    return problems, feedback, passed
