"""PM launcher for Claude Code CLI worker sessions (decision 232). Documentation: tools/agent-workflow/README.md.

Each worker is one persistent CLI conversation. The PM starts it with a brief and keeps
talking to it with `send` (same session id), so the 1-hour prompt cache is reused.
Workers get an explicit tool allowlist without Agent/Task/Workflow (no subagents), MCP
servers per --mcp (default: unchanged; minimal: none), and permission rules passed through
--settings. Only the PM commits or pushes.

Usage (run through the PowerShell tool with run_in_background; --profile <role> is the normal path, decision 379):
  python -B cli_worker.py start --name w1 --profile dev-small --model sonnet --effort high --cwd <worktree> --message-file <brief>
  python -B cli_worker.py send  --name w1 --message-file <msg> [--effort xhigh] [--timeout-minutes 240]
  python -B cli_worker.py status
  python -B cli_worker.py retire --name w1 [--force] [--purge-transcript]
Codex workers (decision 596; README.md "Codex workers") use the same commands with `--backend codex`:
  python -B cli_worker.py start --backend codex --profile codex-dev --codex-config <local codex_profiles copy> --name c1 --cwd <worktree> --message-file <brief>
Model, effort, web mode and timeout come from the validated Codex config; `notify` is not available for them.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import importlib.util
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
# Native Windows exposes this builtin independently of mutable sys.platform/os.name strings.
NATIVE_WINDOWS = hasattr(sys, "getwindowsversion")
REGISTRY = ROOT / ".tmp" / "pm-state" / "cli-workers.json"
LOCK = REGISTRY.with_suffix(".lock")
JOBS = ROOT / ".tmp" / "cli-jobs"
# TEST SEAM: the test-slot lock API an agy command turn holds (T-AGYBUILD2 F3); None = this folder's `test_slot.py`
# (`acquire(root)`, `release(slot)`); tests replace it with a labelled double
TEST_SLOT_LOCK: Any = None
# Same directory as hooks/ctx_nudge.py DEFAULT_INBOX (the hook's state root is <ROOT>/.tmp/pm-state).
INBOX = ROOT / ".tmp" / "pm-state" / "inbox"
# Claude Code keeps each session as <projects>/<cwd-slug>/<session_id>.jsonl plus a <session_id>/ directory;
# only `retire --purge-transcript` deletes them.
CLAUDE_PROJECTS = Path.home() / ".claude" / "projects"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# Registry critical sections last milliseconds: a lock file older than this belongs to a launcher that died.
STALE_LOCK_SECONDS = 30
# bound (protocol-bound): the registry lock's attempt count and the poll step of every lock wait; a caller's own
# wait budget (`agy.adopt_lock_wait_seconds`) is a profile value
REGISTRY_LOCK_ATTEMPTS = 600
LOCK_POLL_SECONDS = 0.1
# `os.replace` onto a registry that a reader holds open fails on Windows (no delete sharing); readers hold it for milliseconds.
REPLACE_ATTEMPTS = 40
REPLACE_WAIT_SECONDS = 0.05
# Tail of a live log read by `status`: the last assistant event is far smaller than this.
LOG_TAIL_BYTES = 262144
# The normal subagent tool set (decision 233), minus orchestration, scheduling, cross-session and publishing tools.
TOOLS = (
    "Bash,Edit,Glob,Grep,Monitor,NotebookEdit,PowerShell,Read,ReportFindings,Skill,TaskStop,ToolSearch,"
    "WebFetch,WebSearch,Write,ListMcpResourcesTool,ReadMcpResourceTool,ReadMcpResourceDirTool"
)
DENIED_TOOLS = "Agent,Task,Workflow,SendMessage,ListAgents,CronCreate,CronDelete,RemoteTrigger,ScheduleWakeup,PushNotification,Artifact,ArtifactComments,ArtifactData,DesignSync,EnterWorktree,ExitWorktree"


def permission_path(path: Path) -> str:
    """Absolute path in Claude Code permission-rule syntax: `//d/dir` on Windows, `//dir` on POSIX."""
    posix = path.as_posix()
    if path.drive:
        return "//" + path.drive[0].lower() + posix[2:]
    return "/" + posix


SETTINGS = {
    "permissions": {
        "allow": [
            *TOOLS.split(","),
            "mcp__claude_ai_Context7",
            "mcp__claude_ai_Hugging_Face__hub_repo_search",
            "mcp__claude_ai_Hugging_Face__hub_repo_details",
            "mcp__claude_ai_Claude_Docs__read",
            "mcp__claude_ai_Claude_Docs__query",
            "mcp__claude_ai_Claude_Docs__guide",
        ],
        "deny": [
            "Read(**/.secrets/**)",
            "Edit(**/.secrets/**)",
            "Write(**/.secrets/**)",
            "Grep(**/.secrets/**)",
            "Glob(**/.secrets/**)",
            f"Read({permission_path(ROOT)}/.secrets/**)",
            # Read-only research connectors only: no Drive, no document writes, no HF filesystem or Spaces.
            "mcp__claude_ai_Google_Drive",
            "mcp__claude_ai_Claude_Docs__create",
            "mcp__claude_ai_Claude_Docs__delete",
            "mcp__claude_ai_Claude_Docs__update",
            "mcp__claude_ai_Claude_Docs__batch",
            "mcp__claude_ai_Claude_Docs__export",
            "mcp__claude_ai_Hugging_Face__hf_fs",
            "mcp__claude_ai_Hugging_Face__dynamic_space",
            "mcp__claude_ai_Hugging_Face__hf_whoami",
            "mcp__plugin_bio-research_biorxiv",
            "mcp__plugin_bio-research_c-trials",
            "mcp__plugin_bio-research_chembl",
            "mcp__plugin_bio-research_consensus",
            "mcp__plugin_bio-research_ot",
            "mcp__plugin_bio-research_pubmed",
            "mcp__plugin_pdf-viewer_pdf",
        ],
    }
}


# Prefix git denies for workers without the tool guard (started before it existed, or `--tool-guard off`); they are not a
# boundary (`git -C . commit` passes), which hooks/tool_guard.py's argv allowlist replaces.
LEGACY_GIT_DENIES = [
    "Bash(git commit:*)",
    "Bash(git push:*)",
    "PowerShell(git commit*)",
    "PowerShell(git push*)",
]
LEGACY_SETTINGS = {
    "permissions": {
        **SETTINGS["permissions"],
        "deny": [*SETTINGS["permissions"]["deny"], *LEGACY_GIT_DENIES],
    }
}
GIT_GUARD_MODES = ("readonly", "merge")
HOOKS = Path(__file__).resolve().parent / "hooks"
MCP_MODES = ("default", "minimal")
# Advisor aliases accepted by `claude --advisor`; the CLI itself rejects a pairing the main model does not allow.
ADVISORS = ("off", "opus", "fable", "sonnet")
# `--mcp minimal` with --strict-mcp-config: the worker sees no MCP server (no tool schemas or server instructions).
MINIMAL_MCP_CONFIG = json.dumps({"mcpServers": {}})
DEFAULT_CTX_NUDGE = "170000"
DEFAULT_LOOP_WINDOW = 5
# Per-worker auto-compact window (user decision 2026-10-10: workers compact near 200K, a nudge at 170K asks for a
# checkpoint first). Claude Code compacts below the configured window: with a 400K window the 13 measured
# auto-compactions fired at 366-384K (mean 371K, offset 16-34K, mean 29K; .tmp/context-policy/data-report.md section 4).
# ASSUMPTION until a live run confirms it: the offset is constant, so 200K + 30K = 230K compacts near 200K.
DEFAULT_AUTOCOMPACT_WINDOW = "230000"
# Documented range of the window (claude --help: "100k-1M tokens"; env-vars and settings docs: 100000-1000000).
AUTOCOMPACT_MIN, AUTOCOMPACT_MAX = 100_000, 1_000_000
AUTOCOMPACT_ENV = "CLAUDE_CODE_AUTO_COMPACT_WINDOW"
# Per-role window, nudge and cache TTL (decision 379); `start --profile <role>` reads it, an explicit flag overrides.
PROFILES = Path(__file__).resolve().parent / "worker_profiles.json"
PROFILE_REQUIRED = ("autocompact_window", "ctx_nudge", "cache_ttl")
PROFILE_OPTIONAL = ("model", "effort")
CACHE_TTLS = ("5m", "1h")
BACKENDS = ("claude", "codex", "agy")
# One JSONL row per worker turn (usage_snapshot.append_ledger); same state directory as the registry.
LEDGER = ROOT / ".tmp" / "pm-state" / "worker-ledger.jsonl"
# Turn limit of a Claude worker when `--timeout-minutes` is not given (a Codex worker takes its role's value).
DEFAULT_TIMEOUT_MINUTES = 300


def sibling(name: str) -> Any:
    """Load a module that sits next to this script (codex_backend, usage_snapshot); the script runs without a package."""
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).resolve().parent / f"{name}.py"
        )
        if spec is None or spec.loader is None:
            raise SystemExit(f"cannot load {name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


def _load_no_window() -> Any:
    """hooks/no_window.py, the shared hidden-console `creationflags` (decision 562); loaded by path."""
    path = HOOKS / "no_window.py"
    spec = importlib.util.spec_from_file_location("no_window", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


no_window = _load_no_window()


def venv_python() -> str:
    exe = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not exe.is_file():
        raise SystemExit(f"project interpreter missing: {exe}")
    return exe.as_posix()


def validate_ctx_nudge(text: str) -> str:
    """Same grammar as hooks/ctx_nudge.py: `off` or strictly ascending positive token counts."""
    if text.strip().lower() in ("off", "none", ""):
        return "off"
    try:
        values = [int(p) for p in text.split(",")]
    except ValueError:
        raise SystemExit(
            f"--ctx-nudge must be 'off' or comma-separated integers: {text!r}"
        ) from None
    if any(v <= 0 for v in values) or values != sorted(set(values)):
        raise SystemExit(f"--ctx-nudge values must be positive and strictly ascending: {text!r}")
    return ",".join(str(v) for v in values)


def guard_config() -> dict[str, Any]:
    """The validated hooks/guard_config.py configuration (the same file the guard hooks read)."""
    spec = importlib.util.spec_from_file_location("guard_config", HOOKS / "guard_config.py")
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load {HOOKS / 'guard_config.py'}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    try:
        return module.load()  # type: ignore[no-any-return]
    except module.ConfigError as exc:
        raise SystemExit(f"guard config: {exc}") from None


def validate_task_file(text: str | None, cwd: Path, worktrees: Path) -> str | None:
    """`--task-file`: an existing .md file inside the worker's own checkout (the PreCompact progress block goes there).

    A worktree worker given the root copy of its task file wrote progress into the root (PM mistake #30), so the
    file must sit under `cwd`, and a worker in the root may not point into a worktree.
    """
    if not text:
        return None
    path = Path(text).resolve()
    if not path.is_relative_to(ROOT) or path.suffix.lower() != ".md" or not path.is_file():
        raise SystemExit(
            f"--task-file must be an existing .md file inside the project root: {text!r}"
        )
    if not path.is_relative_to(cwd) or (
        not cwd.is_relative_to(worktrees) and path.is_relative_to(worktrees)
    ):
        raise SystemExit(
            f"--task-file must be inside the worker's checkout {cwd.as_posix()}: {text!r}"
        )
    return path.as_posix()


def validate_autocompact_window(text: str) -> int | None:
    """`off` (None: Claude Code's own window applies) or an integer token count inside the documented range."""
    if text.strip().lower() in ("off", "none", ""):
        return None
    try:
        value = int(text)
    except ValueError:
        raise SystemExit(
            f"--autocompact-window must be 'off' or an integer token count: {text!r}"
        ) from None
    if not AUTOCOMPACT_MIN <= value <= AUTOCOMPACT_MAX:
        raise SystemExit(
            f"--autocompact-window must be between {AUTOCOMPACT_MIN} and {AUTOCOMPACT_MAX}: {text!r}"
        )
    return value


def nudge_window_error(nudge: str, window: int | None) -> str | None:
    """The nudge must fire before compaction: its last threshold stays below the window (either `off` skips the check)."""
    if window is not None and nudge != "off" and int(nudge.split(",")[-1]) >= window:
        return (
            f"--ctx-nudge {nudge} must stay below --autocompact-window {window}: "
            "the nudge would fire only after compaction "
            "(a lower window than the profile's also needs an explicit lower --ctx-nudge)"
        )
    return None


def _profile_field(role: str, field: str, check: Any, value: Any) -> Any:
    try:
        return check(value)
    except SystemExit as exc:
        raise SystemExit(f"worker profile {role!r}, field {field!r}: {exc.code}") from None


def load_worker_profiles(path: Path | None = None) -> dict[str, dict[str, Any]]:
    """Validate worker_profiles.json (decision 379) and return role -> normalised settings.

    Every role must carry `autocompact_window`, `ctx_nudge` and `cache_ttl`; `model` and `effort` are optional
    (absent: the matching start flag stays required). Unknown keys, missing fields, invalid values and a nudge
    that does not stay below the window are refused with the role and field named.
    """
    path = PROFILES if path is None else path
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"worker profiles {path}: unreadable or not JSON: {exc}") from None
    if not isinstance(raw, dict) or not raw:
        raise SystemExit(f"worker profiles {path}: expected a non-empty object of role -> settings")
    profiles: dict[str, dict[str, Any]] = {}
    for role, entry in raw.items():
        if not isinstance(entry, dict):
            raise SystemExit(f"worker profile {role!r}: expected an object")
        unknown = sorted(set(entry) - set(PROFILE_REQUIRED) - set(PROFILE_OPTIONAL))
        if unknown:
            raise SystemExit(f"worker profile {role!r}: unknown key(s) {', '.join(unknown)}")
        for field in PROFILE_REQUIRED:
            if field not in entry:
                raise SystemExit(f"worker profile {role!r}: missing field {field!r}")
        window_raw, nudge_raw = entry["autocompact_window"], entry["ctx_nudge"]
        if isinstance(window_raw, bool) or not isinstance(window_raw, (int, str)):
            raise SystemExit(
                f"worker profile {role!r}, field 'autocompact_window': expected an integer or 'off'"
            )
        if not isinstance(nudge_raw, str):
            raise SystemExit(f"worker profile {role!r}, field 'ctx_nudge': expected a string")
        window = _profile_field(
            role, "autocompact_window", validate_autocompact_window, str(window_raw)
        )
        nudge = _profile_field(role, "ctx_nudge", validate_ctx_nudge, nudge_raw)
        problem = nudge_window_error(nudge, window)
        if problem:
            raise SystemExit(f"worker profile {role!r}, field 'ctx_nudge': {problem}")
        ttl = entry["cache_ttl"]
        if ttl not in CACHE_TTLS:
            raise SystemExit(
                f"worker profile {role!r}, field 'cache_ttl': must be one of {', '.join(CACHE_TTLS)}: {ttl!r}"
            )
        resolved: dict[str, Any] = {
            "autocompact_window": window,
            "ctx_nudge": nudge,
            "cache_ttl": ttl,
        }
        if "model" in entry:
            if not isinstance(entry["model"], str) or not entry["model"].strip():
                raise SystemExit(
                    f"worker profile {role!r}, field 'model': expected a non-empty string"
                )
            resolved["model"] = entry["model"]
        if "effort" in entry and entry["effort"] not in EFFORTS:
            raise SystemExit(
                f"worker profile {role!r}, field 'effort': must be one of {', '.join(EFFORTS)}: {entry['effort']!r}"
            )
        if "effort" in entry:
            resolved["effort"] = entry["effort"]
        profiles[role] = resolved
    return profiles


def resolve_profile(role: str, path: Path | None = None) -> dict[str, Any]:
    profiles = load_worker_profiles(path)
    if role not in profiles:
        raise SystemExit(f"unknown worker profile {role!r}; known: {', '.join(sorted(profiles))}")
    return profiles[role]


def apply_profile(ap: argparse.ArgumentParser, a: argparse.Namespace) -> None:
    """Fill the unset start settings: explicit flag, else the --profile value, else (no profile) the legacy default."""
    # An empty --profile is an unknown role (refused), never "no profile".
    profile = resolve_profile(a.profile) if a.profile is not None else {}
    for attr in ("model", "effort", "cache_ttl", "ctx_nudge", "autocompact_window"):
        if getattr(a, attr) is None and attr in profile:
            value = profile[attr]
            setattr(a, attr, "off" if value is None else str(value))  # window None means `off`
    if a.profile is None:
        a.ctx_nudge = DEFAULT_CTX_NUDGE if a.ctx_nudge is None else a.ctx_nudge
        a.autocompact_window = (
            DEFAULT_AUTOCOMPACT_WINDOW if a.autocompact_window is None else a.autocompact_window
        )
    for attr in ("model", "effort", "cache_ttl"):
        if getattr(a, attr) is None:
            ap.error(f"start needs --{attr.replace('_', '-')} (or a --profile that sets it)")


def _hook(py: str, script: str, *args: str) -> dict[str, Any]:
    return {
        "type": "command",
        "command": py,
        "args": ["-B", "-I", (HOOKS / script).as_posix(), *args],
        "timeout": 30,
    }


def hook_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    """Optional hooks block for workers started with guards (absent for workers started before the guards existed).
    Without the tool guard (older workers, `--tool-guard off`) the prefix git denies stay as the fallback."""
    wants_nudge = cfg.get("ctx_nudge", "off") != "off" or cfg.get("loop_window", 0) > 0
    tool_guard = bool(cfg.get("tool_guard"))
    settings = SETTINGS if tool_guard else LEGACY_SETTINGS
    if (
        not cfg.get("process_guard")
        and not wants_nudge
        and not tool_guard
        and not cfg.get("task_file")
    ):
        return settings
    py = venv_python()
    hooks: dict[str, Any] = {}
    if cfg.get("process_guard"):
        hooks["PreToolUse"] = [
            {"matcher": "Bash|PowerShell", "hooks": [_hook(py, "process_guard.py")]}
        ]
    if tool_guard:
        merge = cfg.get("git_guard") == "merge"
        guard_args = (
            ["--git-mode", "worker-merge", "--worktree", str(cfg["cwd"])]
            if merge
            else ["--git-mode", "worker"]
        )
        hooks.setdefault("PreToolUse", []).append(
            {
                "matcher": "Bash|PowerShell|Monitor",
                "hooks": [_hook(py, "tool_guard.py", *guard_args)],
            }
        )
        hooks["PostToolUse"] = [{"matcher": "*", "hooks": [_hook(py, "tool_monitor.py")]}]
        hooks["PostToolUseFailure"] = [{"matcher": "*", "hooks": [_hook(py, "tool_monitor.py")]}]
        hooks["SessionStart"] = [{"hooks": [_hook(py, "tool_health.py", "session-start")]}]
    if cfg.get("task_file"):
        progress_args = ["--task-file", str(cfg["task_file"])]
        if cfg.get("worker_name"):
            # A named block: workers sharing a task file (developer and reviewer) keep one block each.
            progress_args += ["--worker", str(cfg["worker_name"])]
        hooks["PreCompact"] = [{"hooks": [_hook(py, "worker_progress.py", *progress_args)]}]
    if wants_nudge:
        hooks.setdefault("PostToolUse", []).insert(
            0,
            {
                "matcher": "*",
                "hooks": [
                    {
                        "type": "command",
                        "command": py,
                        "timeout": 30,
                        "args": [
                            "-B",
                            "-I",
                            (HOOKS / "ctx_nudge.py").as_posix(),
                            "--thresholds",
                            cfg.get("ctx_nudge", "off"),
                            "--loop-window",
                            str(cfg.get("loop_window", 0)),
                            *(
                                ["--autocompact-window", str(cfg["autocompact_window"])]
                                if cfg.get("autocompact_window")
                                else []
                            ),
                        ],
                    }
                ],
            },
        )
    return {**settings, "hooks": hooks} if hooks else settings


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


# Which `send` is a complete brief (full lint) is decided by brief_lint.is_brief_message: a `[NEW TASK` line in any
# case or a `Kind:` header. Feedback and retest messages without a `Kind:` header keep the always-rules only.
LINT_WAIVE_HELP = (
    "launch although brief_lint reports findings; the reason is required and logged to "
    ".tmp/pm-state/lint-waivers.jsonl"
)


def lint_gate(command: str, name: str, message: str, waive: str | None) -> None:
    """Refuse to launch on a brief_lint finding (T-MEM); `--lint-waive "<reason>"` logs the override instead.

    A crash of the linter itself is shown loudly and logged, and does not block the PM."""
    try:
        spec = importlib.util.spec_from_file_location(
            "brief_lint", Path(__file__).resolve().parent / "brief_lint.py"
        )
        if spec is None or spec.loader is None:
            raise ImportError("brief_lint.py")
        lint = importlib.util.module_from_spec(spec)
        sys.modules.setdefault("brief_lint", lint)
        spec.loader.exec_module(lint)
        full = command == "start" or lint.is_brief_message(message)
        task_text, extra = lint.task_file_findings(message, ROOT) if full else (None, [])
        footer = None
        with contextlib.suppress(OSError):
            footer = (ROOT / ".agents" / "policy" / "AGENT_BRIEF_FOOTER.md").read_text(
                encoding="utf-8-sig"
            )
        findings = lint.lint_message(message, full=full, footer=footer, task_file_text=task_text)
        findings = sorted([*findings, *extra], key=lambda f: (f.line, f.rule))
    except Exception as exc:  # a broken linter must not stop the PM; the gap is visible and logged
        print(
            f"WARNING: brief lint crashed ({type(exc).__name__}); NOT applied to {name}",
            file=sys.stderr,
        )
        log_waiver({"command": command, "worker": name, "lint_error": type(exc).__name__})
        return
    if not findings:
        return
    lines = [f"  {f.line}: [{f.rule}] {f.message}" for f in findings]
    if not (waive and waive.strip()):
        raise SystemExit(
            f"brief lint refused {command} {name} ({len(findings)} finding(s); fix the brief or pass "
            '--lint-waive "<reason>"):\n' + "\n".join(lines)
        )
    log_waiver(
        {
            "command": command,
            "worker": name,
            "reason": waive.strip(),
            "rules": sorted({f.rule for f in findings}),
        }
    )
    print(
        f"WARNING: brief lint WAIVED for {name} ({waive.strip()}):\n" + "\n".join(lines),
        file=sys.stderr,
    )


def log_waiver(entry: dict[str, Any]) -> None:
    path = ROOT / ".tmp" / "pm-state" / "lint-waivers.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"time": now(), **entry}, ensure_ascii=False) + "\n")


def pid_alive(pid: int) -> bool:
    """Whether this PID exists. Windows uses a query handle, never a signal-zero console event."""
    if NATIVE_WINDOWS:
        import ctypes
        from ctypes import wintypes

        if pid <= 0 or pid >= 2**32:
            return False
        # A private WinDLL instance: declared types must not leak into the shared ctypes.windll.kernel32.
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
        finally:
            kernel32.CloseHandle(handle)
        return code.value == STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # exists but belongs to another user
    return True


# Process identity. A PID alone is not an identity: after a reboot or a long run the OS hands the number of a dead
# worker to an unrelated program, and acting on it (refusing `send` forever, or worse, killing it) is wrong. A
# recorded process counts as ours only if a process with that PID exists AND its creation time equals the one
# recorded beside the PID (`launcher_created`, `worker_created`). The tolerance absorbs the one-second granularity of
# Linux `btime` and clock-tick rounding; it is a safety-bound identity limit (a reused PID must also have been created
# within it of the original, i.e. the original must have died that fast), not a deployment choice.
PROCESS_TIME_TOLERANCE_SECONDS = 2.0
# safety-bound (review 14): `last_used` is naive local time truncated to seconds (`now()`), so the turn start it
# gives can be up to one second early, or one hour early after a DST fall-back fold. A boot proves a turn's
# processes gone only when it is later than the turn start by this fold, the process tolerance and one second.
DST_FOLD_SECONDS = 3600
ALIVE, GONE, UNKNOWN, NO_PID = "alive", "gone", "unknown", "none"
WINDOWS_EPOCH_OFFSET_100NS = 116_444_736_000_000_000  # 1601-01-01 to 1970-01-01 in FILETIME ticks
STILL_ACTIVE = 259
PROCESS_KEYS = ("launcher_pid", "launcher_created", "worker_pid", "worker_created")


class IdentityUnavailable(Exception):  # noqa: N818 (a condition the caller maps to UNKNOWN, not an error)
    """The process exists but its creation time cannot be read (or this platform offers none)."""


def filetime_to_epoch(ticks: int) -> float:
    return (ticks - WINDOWS_EPOCH_OFFSET_100NS) / 1e7


def parse_stat_start(stat_text: str, btime: int, ticks_per_second: int) -> float | None:
    """Creation time (epoch seconds) from the text of `/proc/<pid>/stat`; None for a zombie (it has exited).

    `comm` (field 2) may contain spaces and parentheses, so fields are counted after the LAST `)`. Field 22
    (`starttime`, clock ticks since boot) is then index 19 of the remainder, whose first item is field 3 (`state`).
    """
    rest = stat_text.rpartition(")")[2].split()
    if len(rest) < 20 or ticks_per_second <= 0:
        raise IdentityUnavailable("unparsable /proc stat text")
    if rest[0] in ("Z", "X"):
        return None
    try:
        return btime + int(rest[19]) / ticks_per_second
    except ValueError:
        raise IdentityUnavailable("unparsable /proc starttime") from None


def posix_process_start(pid: int, proc: Path = Path("/proc")) -> float | None:
    if not (proc / "stat").is_file():  # no procfs (macOS): existence is knowable, identity is not
        if pid_alive(pid):
            raise IdentityUnavailable("no /proc on this platform")
        return None
    try:
        text = (proc / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, ProcessLookupError, NotADirectoryError):
        return None
    except OSError as exc:
        raise IdentityUnavailable(str(exc)) from exc
    btime = proc_btime(proc)
    if btime is None:
        raise IdentityUnavailable("no btime in /proc/stat")
    ticks = os.sysconf("SC_CLK_TCK")  # type: ignore[attr-defined, unused-ignore]  # POSIX only
    return parse_stat_start(text, btime, ticks)


def proc_btime(proc: Path = Path("/proc")) -> int | None:
    """System boot time (epoch seconds) from `/proc/stat`, None when unreadable."""
    try:
        lines = (proc / "stat").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    found = None
    for line in lines:
        parts = line.split()
        if len(parts) == 2 and parts[0] == "btime" and parts[1].isdigit():
            found = int(parts[1])
    return found


def boot_time() -> float | None:
    """When the system booted (epoch seconds), None when this platform does not tell."""
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetTickCount64.restype = ctypes.c_ulonglong
        return time.time() - float(kernel32.GetTickCount64()) / 1000
    return proc_btime()


def windows_process_start(pid: int) -> float | None:
    import ctypes
    from ctypes import wintypes

    if pid >= 2**32:
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None  # absent, or not ours to open (a process of this user always opens): never ours
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            raise IdentityUnavailable("GetExitCodeProcess failed")
        if code.value != STILL_ACTIVE:
            return None
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(
            handle,
            ctypes.byref(created),
            ctypes.byref(exited),
            ctypes.byref(kernel),
            ctypes.byref(user),
        ):
            raise IdentityUnavailable("GetProcessTimes failed")
    finally:
        kernel32.CloseHandle(handle)
    return filetime_to_epoch((created.dwHighDateTime << 32) | created.dwLowDateTime)


def process_start(pid: int) -> float | None:
    """Creation time (epoch seconds) of the RUNNING process with this PID; None when none runs. Raises
    IdentityUnavailable when it runs but its creation time cannot be read."""
    return windows_process_start(pid) if sys.platform == "win32" else posix_process_start(pid)


def own_start(pid: int) -> float | None:
    """Creation time to record beside a PID this program just obtained; None when unreadable (the entry is then
    judged as a legacy one)."""
    try:
        return process_start(pid)
    except IdentityUnavailable:
        return None


def as_time(value: object) -> float | None:
    """A recorded epoch time, or None when damaged (bool, text, NaN, non-positive)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value > 0 else None


def process_state(
    pid: int, recorded: float | None, legacy: Callable[[float], str] | None = None
) -> str:
    """ALIVE only for a running process whose creation time equals `recorded` (within the tolerance); GONE for no
    process or another one (a reused PID); UNKNOWN when identity cannot be established. Without a recorded time
    (entries written before this check) `legacy` judges the creation time against the entry's own turn start."""
    try:
        started = process_start(pid)
    except IdentityUnavailable:
        return UNKNOWN
    if started is None:
        return GONE
    if recorded is not None:
        return ALIVE if abs(started - recorded) <= PROCESS_TIME_TOLERANCE_SECONDS else GONE
    return legacy(started) if legacy is not None else UNKNOWN


def turn_start_epoch(entry: dict[str, Any]) -> float | None:
    """When the current turn began: `last_used`, written in the same registry update that records `launcher_pid`."""
    try:
        return dt.datetime.fromisoformat(str(entry["last_used"])).timestamp()
    except (KeyError, ValueError, OverflowError, OSError):
        return None


def entry_process_state(entry: dict[str, Any], role: str) -> tuple[int | None, str]:
    """(pid, state) of the `launcher` or `worker` process recorded in a registry entry.

    Legacy entries (a PID with no `<role>_created`) are judged against the turn start, `last_used`:
    - launcher: it wrote `last_used` after it started, so a live process created later than that cannot be it (GONE);
      one created earlier must have been alive at that moment, and PIDs are unique among live processes, so it is it
      (ALIVE; this only makes `send`/`retire` refuse, nothing ever kills it).
    - worker: it was started after `last_used`, so a process created before that cannot be it (GONE); a later one
      cannot be told apart from a reused PID (UNKNOWN).
    No readable `last_used` leaves a legacy entry UNKNOWN, as does a recorded time that is damaged.
    """
    pid = as_pid(entry.get(f"{role}_pid"))
    if pid is None:
        return None, NO_PID
    recorded = entry.get(f"{role}_created")
    if recorded is not None and as_time(recorded) is None:
        return pid, UNKNOWN
    turn = turn_start_epoch(entry)
    legacy: Callable[[float], str] | None = None
    if turn is not None:
        slack = PROCESS_TIME_TOLERANCE_SECONDS
        if role == "launcher":
            legacy = lambda started: ALIVE if started <= turn + slack else GONE  # noqa: E731
        else:
            legacy = lambda started: GONE if started < turn - slack else UNKNOWN  # noqa: E731
    return pid, process_state(pid, as_time(recorded), legacy)


def kill_tree(pid: int, created: float | None) -> bool:
    """Kill the process tree of a worker process this launcher started (by PID, never by name), but only while the
    process with that PID still has the creation time recorded for it. Anything else is not ours and is left alone.
    Returns whether a kill was issued. The check and the kill are not atomic; the window is microseconds."""
    if created is None or process_state(pid, created) != ALIVE:
        return False
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            capture_output=True,
            creationflags=no_window.creationflags(),
        )
    else:
        with contextlib.suppress(OSError):
            os.killpg(pid, signal.SIGKILL)
    return True


def stop_worker(proc: subprocess.Popen[Any], created: float | None) -> None:
    """Stop the `claude` child of this turn: its whole tree when its identity was recorded, else only the child
    itself through the Popen handle (which keeps the PID ours), never a bare PID."""
    if not kill_tree(proc.pid, created) and proc.poll() is None:
        proc.kill()


class RegistryLock:
    """Exclusive registry lock: a file holding `<pid> <token>` of its owner.

    A lock whose owner is alive is never broken (on POSIX `rename` succeeds on an open file, so age alone would
    steal it from a stalled holder). The owner is alive only if its PID runs AND the process has the creation time
    recorded in the lock (`<pid> <token> <created>`): after a reboot an unrelated process may hold the old PID. A lock
    of a dead or reused owner is broken at once; one without a readable owner (a crash between create and write) is
    broken by age. A legacy lock (no creation time) whose PID runs is held only if the file was written after the
    system booted (a lock older than the boot cannot have a surviving owner); with no boot time known it is held.
    """

    token = ""

    def __init__(
        self,
        path: Path | None = None,
        wait_seconds: float | None = None,
        what: str = "registry lock",
    ) -> None:
        """T-AGYFAST: `path` None is the registry lock (LOCK, REGISTRY_LOCK_ATTEMPTS attempts); another path is the
        same protocol on that file, waited for at most `wait_seconds` (a validated profile budget of the caller)."""
        self.path = LOCK if path is None else path
        self.wait_seconds = wait_seconds
        self.what = what

    def __enter__(self) -> RegistryLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        created = own_start(os.getpid())
        self.token = f"{os.getpid()} {uuid.uuid4().hex}" + (
            "" if created is None else f" {created!r}"
        )
        deadline = None if self.wait_seconds is None else time.monotonic() + self.wait_seconds
        attempts = 0
        while True:
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                self.break_stale(self.path)
                attempts += 1
                if (deadline is None and attempts >= REGISTRY_LOCK_ATTEMPTS) or (
                    deadline is not None and time.monotonic() >= deadline
                ):
                    break
                time.sleep(LOCK_POLL_SECONDS)
                continue
            try:
                os.write(self.fd, self.token.encode("ascii"))
            except BaseException:
                os.close(self.fd)
                self.path.unlink(missing_ok=True)
                raise
            return self
        raise SystemExit(f"{self.what} busy (owner {lock_owner(self.path)}): {self.path}")

    @staticmethod
    def break_stale(path: Path | None = None) -> None:
        """Remove the lock (None: LOCK) of a dead owner or an ownerless lock older than STALE_LOCK_SECONDS. The file is
        moved aside first and compared with what was judged, so a lock another process created in between is put
        back."""
        lock = LOCK if path is None else path
        seen = lock_identity(lock)
        if seen is None:
            return
        pid, token, ino, mtime_ns = seen
        if pid is not None:
            if lock_owner_holds(pid, token, mtime_ns):
                return
        elif time.time() - mtime_ns / 1e9 <= STALE_LOCK_SECONDS:
            return
        graveyard = lock.with_name(f"{lock.name}.stale-{os.getpid()}")
        try:
            os.replace(lock, graveyard)
        except OSError:
            return
        try:
            moved = os.stat(graveyard)
            if (moved.st_ino, moved.st_mtime_ns) != (ino, mtime_ns):
                # Not the lock that was judged: a fresh lock was created between the check and the move. Restore it
                # without clobbering a newer one (`link` fails when LOCK exists again).
                with contextlib.suppress(OSError):
                    os.link(graveyard, lock)
        finally:
            graveyard.unlink(missing_ok=True)

    def __exit__(self, *exc: object) -> None:
        os.close(self.fd)
        # Remove only our own lock: a breaker that misjudged must not make us delete its successor's lock.
        owner = lock_identity(self.path)
        if owner is not None and owner[1] == self.token:
            self.path.unlink(missing_ok=True)


def lock_identity(path: Path | None = None) -> tuple[int | None, str, int, int] | None:
    """(owner pid or None, token, inode, mtime_ns) of the lock file (None: LOCK), None when it does not exist."""
    lock = LOCK if path is None else path
    try:
        info = lock.stat()
        text = lock.read_text(encoding="ascii", errors="replace").strip()
    except OSError:
        return None
    head = text.split(" ", 1)[0]
    return (
        (int(head) if head.isdigit() and int(head) > 0 else None),
        text,
        info.st_ino,
        info.st_mtime_ns,
    )


def lock_owner_holds(pid: int, token: str, mtime_ns: int) -> bool:
    """Whether the process named in a lock file still holds it: same PID and creation time, or (legacy lock without a
    time, or a damaged one) a running PID and a file not older than the system boot. Unreadable identity holds."""
    parts = token.split()
    recorded = None
    if len(parts) > 2:
        try:
            recorded = as_time(float(parts[2]))
        except ValueError:
            recorded = None
    state = process_state(pid, recorded)
    if state != UNKNOWN or recorded is not None:
        return state != GONE
    booted = boot_time()
    return booted is None or mtime_ns / 1e9 >= booted - PROCESS_TIME_TOLERANCE_SECONDS


def lock_owner(path: Path | None = None) -> str:
    identity = lock_identity(path)
    return "unknown" if identity is None else f"pid {identity[0]}" if identity[0] else "no pid"


def load() -> dict[str, Any]:
    if REGISTRY.exists():
        data: dict[str, Any] = json.loads(REGISTRY.read_text(encoding="utf-8-sig"))
        return data
    return {}


def save(data: dict[str, Any]) -> None:
    """Replace the registry atomically: hooks, `status` and the supervisor read it without the lock and must never see
    a truncated file."""
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    tmp = REGISTRY.with_name(f"{REGISTRY.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            os.replace(tmp, REGISTRY)
            return
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS - 1:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(REPLACE_WAIT_SECONDS)


def child_env(ttl: str, autocompact_window: int | None = None) -> dict[str, str]:
    # The desktop host sets ANTHROPIC_BASE_URL for its own session; the CLI must use its own login.
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC")}
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # Keep the cached prefix byte-identical across --resume turns (cache_check.py, 2026-10-10):
    # explicit TTL, no startup git snapshot (the worktree changes between turns), no auto
    # memory in the context. CLAUDE.md stays (workers need the rules; it does not change).
    # A cache write costs more than plain input (1h about 2x, 5m about 1.25x; a read about
    # 0.1x), so 1h pays only when a later turn or a long tool run reuses the prefix after
    # more than 5 minutes (user, 2026-10-10). Short one-shot jobs use the 5m default.
    if ttl == "1h":
        env["CLAUDE_CODE_PROMPT_CACHE_TTL"] = "1h"
    env["CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS"] = "1"
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    # Per-process only: the environment variable takes precedence over the user's autoCompactWindow setting (and over
    # an ambient value), and nothing is written to ~/.claude. Unset (None) leaves Claude Code's own window untouched.
    if autocompact_window is not None:
        env[AUTOCOMPACT_ENV] = str(autocompact_window)
    return env


def model_usage_summary(result_event: dict[str, Any]) -> dict[str, Any]:
    """Per-model tokens and list cost of one turn from the `result` event's `modelUsage`; advisor calls appear
    under the advisor's model (uncached input), so a pilot can compare them with the main model's share."""
    usage = result_event.get("modelUsage")
    if not isinstance(usage, dict):
        return {}
    keys = (
        "inputTokens",
        "outputTokens",
        "cacheReadInputTokens",
        "cacheCreationInputTokens",
        "costUSD",
    )
    return {
        str(model): {k: v.get(k) for k in keys} for model, v in usage.items() if isinstance(v, dict)
    }


def build_command(worker: dict[str, Any], message: str, resume: bool) -> list[str]:
    """The `claude -p` command line of one worker turn (the message is the last argument). `worker["_name"]`, set by
    `run_turn` (a transient key like `_usage`, never stored), names the worker in its progress hook."""
    cmd = [
        "claude",
        "-p",
        "--model",
        worker["model"],
        "--effort",
        worker["effort"],
        "--tools",
        TOOLS,
        "--disallowedTools",
        DENIED_TOOLS,
        "--settings",
        json.dumps(
            hook_settings(
                {
                    **(worker.get("hooks") or {}),
                    "autocompact_window": worker.get("autocompact_window"),
                    "cwd": worker.get("cwd"),
                    "worker_name": worker.get("_name"),
                }
            )
        ),
        "--permission-mode",
        "dontAsk",
        "--add-dir",
        str(ROOT),
        "--output-format",
        "stream-json",
        "--verbose",
        "--exclude-dynamic-system-prompt-sections",
    ]
    if worker.get("mcp", "default") == "minimal":
        cmd += ["--strict-mcp-config", "--mcp-config", MINIMAL_MCP_CONFIG]
    if worker.get("advisor"):
        # Claude Code advisor tool (decision 266 pilot): the main model consults this model when it decides to.
        cmd += ["--advisor", worker["advisor"]]
    cmd += ["--resume", worker["session_id"]] if resume else ["--session-id", worker["session_id"]]
    return [*cmd, message]


def context_of(usage: dict[str, Any]) -> int | None:
    """Context size of one API call: uncached input plus cache reads plus cache writes; None for malformed counts."""
    try:
        return sum(
            int(usage.get(k) or 0)
            for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        )
    except (TypeError, ValueError, OverflowError):
        return None


def stream_events(text: str) -> Iterator[dict[str, Any]]:
    """JSON objects of a stream log, oldest first. Splits on LF only (`str.splitlines` also breaks a line at U+2028,
    U+0085 and form feed, which a JSON line may hold raw) and skips damaged or non-object lines."""
    for line in text.split("\n"):
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(event, dict):
            yield event


def assistant_usage(event: dict[str, Any]) -> dict[str, Any] | None:
    message = event.get("message")
    if event.get("type") != "assistant" or not isinstance(message, dict):
        return None
    usage = message.get("usage")
    return usage if isinstance(usage, dict) else None


def as_pid(value: object) -> int | None:
    """A recorded PID, or None when absent or damaged."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    try:
        pid = int(value)
    except ValueError:
        return None
    return pid if pid > 0 else None


def is_link(path: Path) -> bool:
    """Symlink or junction on Python 3.11 and 3.12 (fs_links.py); never follows it. A missing entry is False; a
    permission or I/O error propagates, as `Path.is_symlink` did."""
    return bool(sibling("fs_links").is_link(path))


def remove_link(path: Path) -> None:
    """Remove a link entry itself (`rmdir` for a junction, `unlink` for anything else), never its target."""
    sibling("fs_links").remove_link(path)


def remove_entry(
    path: Path, action: Callable[[], None], removed: list[Path], failed: list[str]
) -> bool:
    """Run one removal; an OSError (e.g. a read-only file) is recorded in `failed` and the purge goes on.
    Permissions and read-only flags are never changed."""
    try:
        action()
    except OSError as exc:
        failed.append(failure_line(path, exc))
        return False
    removed.append(path)
    return True


def failure_line(path: object, exc: BaseException) -> str:
    return f"{path}: {exc.__class__.__name__}: {exc}"


def isolated_step(
    failed: list[str], what: str, subject: object, call: Callable[[list[Any]], list[Any]]
) -> list[Any]:
    """One independent cleanup step of `retire`: whatever it raises (an inspection error that escaped, a refusal) is
    appended to `failed` as `<what> aborted: <subject>: <Type>: <message>` and the next step and the report still
    run. `SystemExit` is caught on purpose: a refusal deep in a helper must not hide the other steps' results.
    `call` receives a `removed` list to fill as it deletes; when the step raises, that list (what was already
    deleted) is returned, never dropped."""
    removed: list[Any] = []
    try:
        return call(removed)
    except (Exception, SystemExit) as exc:
        failed.append(f"{what} aborted: {failure_line(subject, exc)}")
        return removed


def print_purge_result(deleted: list[Any], step_failed: bool, none_found: str) -> None:
    """`deleted <path>` per removed path. The "nothing found" text is printed only when the step recorded no failure:
    after an error it could not know that nothing was there, and the `NOT removed` lines say what happened."""
    lines = [f"deleted {path}" for path in deleted]
    if not lines and not step_failed:
        lines = [none_found]
    if lines:
        print("\n".join(lines))


def entry_kind(path: Path) -> str:
    """`link` (symlink or junction), `dir` or `file`. Cleanup and scan code only: an inspection error (permission,
    I/O) propagates from here and the caller records that entry as failed, leaves it untouched and goes on. A guard
    does the opposite: it refuses on the same error (`codex_hooks.no_links`)."""
    if is_link(path):
        return "link"
    return "dir" if path.is_dir() else "file"


def remove_tree_no_follow(path: Path, removed: list[Path], failed: list[str]) -> bool:
    """Delete a directory tree; a nested link or junction is removed itself, its target is never entered.
    Failures are collected in `failed` (an entry that cannot be inspected is one of them and is never entered or
    removed); a directory with a failed child is kept. True when `path` is gone."""
    try:
        with os.scandir(path) as it:
            children = [Path(e.path) for e in it]
    except OSError as exc:
        failed.append(failure_line(path, exc))
        return False
    clean = True
    for child in children:
        try:
            kind = entry_kind(child)
        except OSError as exc:
            failed.append(failure_line(child, exc))
            clean = False
            continue
        if kind == "link":
            # a junction is dropped as a directory entry, its target stays
            ok = remove_entry(child, lambda child=child: remove_link(child), removed, failed)
        elif kind == "dir":
            ok = remove_tree_no_follow(child, removed, failed)
        else:
            ok = remove_entry(child, child.unlink, removed, failed)
        clean = clean and ok
    return clean and remove_entry(path, path.rmdir, removed, failed)


def project_slug(path: Path) -> str:
    """Claude Code's project folder name for a working directory: every non-alphanumeric character becomes `-`."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def protected_project_slugs() -> set[str]:
    """Folders of the main repository (the PM session lives there); a worktree of it maps back to its main root."""
    roots = [ROOT]
    if ROOT.parent.name == "worktrees" and ROOT.parent.parent.name == ".tmp":
        roots.append(ROOT.parents[2])
    return {project_slug(r).lower() for r in roots}


def purge_transcript(
    session_id: str,
    projects: Path | None = None,
    failed: list[str] | None = None,
    removed: list[Path] | None = None,
) -> list[Path]:
    """Delete the Claude transcript `<session_id>.jsonl` of a retired worker, its `<session_id>/` directory
    (tool results, subagents) and then its project folder when that is empty (decision 501).

    Fail closed: the id must be a canonical lowercase UUID; only a regular file or a real directory (no link)
    directly inside one project folder of `projects` is removed, and links inside the directory are never
    followed. The project folder of the main repository and `memory/` stay. Turn logs under `.tmp/cli-jobs`
    (cache_check.py input) stay. Returns every removed path; an entry that cannot be removed does not stop the
    purge and is appended to `failed` (the caller reports it). A caller that passes `removed` keeps what was deleted
    even when an unexpected error ends the purge (`isolated_step`).
    """
    failed = failed if failed is not None else []
    removed = removed if removed is not None else []
    try:
        canonical = str(uuid.UUID(session_id))
    except (ValueError, TypeError, AttributeError):
        canonical = ""
    if not session_id or canonical != session_id:
        raise SystemExit(f"session id {session_id!r} is not a canonical UUID; nothing deleted")
    protected = protected_project_slugs()
    # An entry that cannot be inspected is recorded in `failed` under its own path, left untouched, and the scan
    # goes on. `Path.glob` and `os.walk` drop a listing error themselves, so the folders come from `os.scandir`;
    # `Path.resolve` raises RuntimeError (not OSError) on a symlink loop.
    configured = projects if projects is not None else CLAUDE_PROJECTS
    try:
        base = configured.resolve()
        with os.scandir(base) as it:
            candidates = sorted(Path(entry.path) for entry in it)
    except FileNotFoundError:
        return removed  # no projects directory: nothing to purge
    except (OSError, RuntimeError) as exc:
        failed.append(failure_line(configured, exc))
        return removed

    def artifact(path: Path, directory: bool) -> bool:
        """A regular file or a real directory (never a link); an inspection error is recorded under `path`."""
        try:
            return (path.is_dir() if directory else path.is_file()) and not is_link(path)
        except OSError as exc:
            failed.append(failure_line(path, exc))
            return False

    for folder in candidates:
        try:
            if not folder.is_dir() or is_link(folder):
                continue
            resolved = folder.resolve()
            if resolved.parent != base:
                continue
        except (OSError, RuntimeError) as exc:
            failed.append(failure_line(folder, exc))
            continue
        before = len(removed)
        log = folder / f"{canonical}.jsonl"
        session_dir = folder / canonical
        # The log and the session directory are independent: one failing never skips the other.
        if artifact(log, directory=False):
            remove_entry(resolved / log.name, log.unlink, removed, failed)
        if artifact(session_dir, directory=True):
            remove_tree_no_follow(session_dir, removed, failed)
        try:
            emptied = (
                len(removed) > before
                and folder.name.lower() not in protected
                and folder.name != "memory"
                and not any(folder.iterdir())
            )
        except OSError as exc:
            failed.append(failure_line(folder, exc))
            continue
        if emptied:
            remove_entry(folder, folder.rmdir, removed, failed)
    return removed


def live_processes(entry: dict[str, Any]) -> list[str]:
    """Recorded processes of a worker entry that still run: its launcher and its `claude` child (which outlives a
    launcher that was killed without its process tree)."""
    return recorded_processes(entry, ALIVE)


def recorded_processes(entry: dict[str, Any], state: str) -> list[str]:
    found = []
    for role in ("launcher", "worker"):
        pid, got = entry_process_state(entry, role)
        if pid is not None and got == state:
            found.append(f"{role}_pid {pid}")
    return found


def drain_clear_registry_gate(name: str, entry: dict[str, Any], booted: float | None) -> None:
    """Review 12 F2: `drain-clear` (every path) refuses while the registry shows a process of the worker that is
    alive, cannot be judged (UNKNOWN), or is missing or damaged while the worker is `busy` (NO_PID: a turn may
    run unrecorded) or present but damaged. A process proven alive always refuses. Review 13 (PM decision): a
    reboot does not change the registry bytes (a damaged creation time, a legacy worker PID, a `busy` entry
    without a launcher PID, a damaged PID), so those are admitted only when the machine booted (`booted`) after
    the entry's turn start (`last_used`, written in the same update as `launcher_pid`; every process of the
    turn started after it, so a later boot ended them all). An unreadable or missing turn start refuses."""
    if live_processes(entry):
        raise SystemExit(f"worker {name} still runs; nothing cleared")
    found = recorded_processes(entry, UNKNOWN)
    for role in ("launcher", "worker"):
        pid, state = entry_process_state(entry, role)
        damaged = entry.get(f"{role}_pid") is not None and pid is None
        if damaged or (role == "launcher" and state == NO_PID and entry.get("status") == "busy"):
            found.append(f"{role}_pid {entry.get(f'{role}_pid')!r}")
    if not found:
        return
    turn = turn_start_epoch(entry)
    # review 14: see DST_FOLD_SECONDS
    margin = DST_FOLD_SECONDS + PROCESS_TIME_TOLERANCE_SECONDS + 1
    if booted is None or turn is None or booted <= turn + margin:
        raise SystemExit(
            f"worker {name}: {', '.join(found)} cannot be judged (missing, damaged or unmatched) and the "
            "machine has not provably booted since the turn started; nothing cleared (a reboot clears it)"
        )


def unverifiable_message(name: str, found: list[str]) -> str:
    """The refusal for recorded PIDs that cannot be matched to a process (legacy entry, PID possibly reused)."""
    return (
        f"worker {name}: {', '.join(found)} was recorded without a creation time, so it cannot be told from a reused "
        f"PID; check that it is not the worker (Get-Process -Id <pid> / ps -p <pid>), then rerun `send` with "
        f"--pid-checked or run `retire --name {name} --force`"
    )


def next_log_number(job_dir: Path, turns: int) -> int:
    """First unused log number: a worker name started again after `retire` must not overwrite its predecessor's logs.

    The directory is listed with `os.scandir`: `Path.glob` drops a listing error and would answer "no logs yet", so an
    unreadable job directory restarted the numbering and overwrote an earlier log. A missing directory means no logs;
    any other error refuses the turn before it starts (T-TOOL-4 C9)."""
    try:
        with os.scandir(job_dir) as it:
            names = [entry.name for entry in it]
    except FileNotFoundError:
        names = []
    except OSError as exc:
        raise SystemExit(
            f"cannot list {job_dir} to number the log: {type(exc).__name__}: {exc}; no turn was started"
        ) from exc
    used = [int(n[:3]) for n in names if re.fullmatch(r"[0-9]{3}\.jsonl", n)]
    return max(turns, max(used, default=0)) + 1


def live_log(log: Path) -> dict[str, Any]:
    """Size, idle time and current context of a running worker, read from the log file itself.

    Directory listings of a file another process is writing show size 0 and a stale time on Windows; an open handle
    (`fstat`, `seek`) is exact. Reads a bounded tail only.
    """
    try:
        with log.open("rb") as fh:
            size = fh.seek(0, 2)
            mtime = os.fstat(fh.fileno()).st_mtime
            fh.seek(max(0, size - LOG_TAIL_BYTES))
            tail = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return {}
    tokens = None
    # The first line of the tail may be cut: it fails to parse and is skipped.
    for event in reversed(list(stream_events(tail))):
        usage = assistant_usage(event)
        context = context_of(usage) if usage is not None else None
        if context is not None:
            tokens = context
            break
    return {
        "log": log.name,
        "log_bytes": size,
        "log_idle_minutes": round(max(0.0, time.time() - mtime) / 60, 1),
        "live_context_tokens": tokens,
    }


def update_entry(
    name: str, session_id: str, changes: dict[str, Any], drop: tuple[str, ...] = ()
) -> bool:
    """Update a registry entry only while it still belongs to this session (it may have been retired and restarted)."""
    with RegistryLock():
        data = load()
        entry = data.get(name)
        if not isinstance(entry, dict) or entry.get("session_id") != session_id:
            return False
        entry.update(changes)
        for key in drop:
            entry.pop(key, None)
        save(data)
    return True


def mark_error(name: str, status: str, session_id: str) -> None:
    update_entry(name, session_id, {"status": status}, drop=PROCESS_KEYS)


def status_rows(include_retired: bool) -> list[dict[str, Any]]:
    rows = []
    for name, w in load().items():
        if w.get("status") == "retired" and not include_retired:
            continue
        if w.get("backend") == "codex" and w.get("status") != "retired":
            sibling("codex_backend").require_worker(w)
        if w.get("backend") == "agy" and w.get("status") != "retired":
            sibling("agy_backend").require_worker(w)
        row: dict[str, Any] = {
            "name": name,
            "backend": w.get("backend", "claude"),
            "model": w.get("model"),
            "effort": w.get("effort"),
            "advisor": w.get("advisor"),
            "status": w.get("status"),
            "context_tokens": w.get("context_tokens"),
            "window": w.get(
                "autocompact_window", "unset"
            ),  # unset: registered before the flag; null: off
            "turns": w.get("turns", 0),
            "label": w.get("label"),
            "profile": w.get("profile"),
            "last_used": w.get("last_used"),
        }
        if w.get("status") == "busy":
            # `*_alive` is True/False only when the identity is proven either way; None is "no PID" or "unknown"
            # (see `*_state`, which tells them apart).
            for role in ("launcher", "worker"):
                pid, state = entry_process_state(w, role)
                row[f"{role}_pid"] = pid
                row[f"{role}_state"] = state
                row[f"{role}_alive"] = {ALIVE: True, GONE: False}.get(state)
            row["current_log"] = w.get("current_log")
            if w.get("current_log"):
                row.update(live_log(JOBS / name / w["current_log"]))
        rows.append(row)
    return rows


def format_row(row: dict[str, Any]) -> str:
    idle = ""
    if row["last_used"] and row["status"] == "idle":
        elapsed = dt.datetime.now() - dt.datetime.fromisoformat(row["last_used"])
        idle = f"idle {int(elapsed.total_seconds() // 60)} min"
    window = "off" if row["window"] is None else row["window"]
    context = row["context_tokens"]
    live = ""
    if row["status"] == "busy":
        if row.get("live_context_tokens") is not None:
            context = f"{row['live_context_tokens']}(live)"
        names = {ALIVE: "alive", GONE: "DEAD", UNKNOWN: "unknown", NO_PID: "unknown"}
        live = f" launcher={names[row.get('launcher_state', NO_PID)]}"
        if row.get("worker_state", NO_PID) != NO_PID:
            live += f" worker={names[row['worker_state']]}"
        if "log" in row:
            live = (
                f" log={row['log']} {row['log_bytes'] // 1024}KB "
                f"active {row['log_idle_minutes']} min ago" + live
            )
    return (
        f"{row['name']}: {row['backend'] + ':' if row.get('backend') in ('codex', 'agy') else ''}"
        f"{row['model']}/{row['effort']}"
        f"{'+advisor:' + row['advisor'] if row.get('advisor') else ''} {row['status']} {idle} ctx={context} "
        f"window={window} turns={row['turns']} task={row['label']}"
        f"{' profile=' + row['profile'] if row.get('profile') else ''}{live}"
    )


def launch_turn(
    name: str,
    worker: dict[str, Any],
    cmd: list[str],
    env: dict[str, str],
    log: Path,
    timeout_minutes: float,
    stdin_file: Path | None = None,
    stderr_path: Path | None = None,
    contained: list[str] | None = None,
) -> int:
    """Run one worker turn's process, its output in `log` (stderr too unless `stderr_path` names its own file);
    returns the exit code (-9 after a timeout kill).

    The recorded PID and creation time make `send` refuse while the child runs, even if this launcher is killed;
    a timeout or an interrupted launcher stops the child's whole process tree (sandbox children included).
    `contained` (agy turns, G5): the process runs through `agy_backend.run_contained` (Job Object / process
    group closed on every outcome) and its containment state is appended to the list."""
    try:
        with log.open("w", encoding="utf-8") as out, contextlib.ExitStack() as stack:
            stdin = stack.enter_context(stdin_file.open("rb")) if stdin_file else subprocess.DEVNULL
            err: Any = (
                stack.enter_context(stderr_path.open("w", encoding="utf-8"))
                if stderr_path
                else subprocess.STDOUT
            )
            if contained is not None:

                def record(proc: subprocess.Popen[bytes]) -> None:
                    created = own_start(proc.pid)
                    recorded: dict[str, Any] = {"worker_pid": proc.pid}
                    if created is not None:
                        recorded["worker_created"] = created
                    update_entry(name, worker["session_id"], recorded)

                rc, timed_out, state = sibling("agy_backend").run_contained(
                    cmd, env, Path(worker["cwd"]), timeout_minutes * 60, out, err, stdin, record
                )
                contained.append(state)
                return -9 if timed_out else int(rc)
            proc = subprocess.Popen(
                cmd,
                cwd=worker["cwd"],
                env=env,
                stdout=out,
                stderr=err,
                stdin=stdin,
                start_new_session=os.name != "nt",
                # Every backend's turn starts here: a hidden console its cmd, node and hook children inherit.
                creationflags=no_window.creationflags(),
            )
            created = own_start(proc.pid)
            recorded: dict[str, Any] = {"worker_pid": proc.pid}
            if created is not None:
                recorded["worker_created"] = created
            update_entry(name, worker["session_id"], recorded)
            try:
                rc = proc.wait(timeout=timeout_minutes * 60)
            except subprocess.TimeoutExpired:
                stop_worker(
                    proc, created
                )  # only this worker's own process, verified by creation time
                rc = -9
            except BaseException:
                stop_worker(
                    proc, created
                )  # interrupted launcher: never leave the worker running unsupervised
                raise
    except BaseException as exc:
        # A launcher that dies here (missing executable, Ctrl-C) must not leave the worker `busy` forever. A failed
        # Job drain of an agy turn stays unverified in the turn's drain ledger, so `send` refuses (fix round 5).
        changes: dict[str, Any] = {"status": f"error {type(exc).__name__}"}
        update_entry(name, worker["session_id"], changes, drop=PROCESS_KEYS)
        raise
    return rc


def claude_token_totals(model_usage: dict[str, Any]) -> dict[str, int | None]:
    """Ledger counts of a Claude turn from `modelUsage`: input is the whole prompt (uncached + cache reads + writes)."""
    keys = ("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens", "outputTokens")
    sums = dict.fromkeys(keys, 0)
    seen = False
    for usage in model_usage.values():
        for key in keys:
            value = usage.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                sums[key] += value
                seen = True
    if not seen:
        return dict.fromkeys(
            ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")
        )
    return {
        "input_tokens": sums["inputTokens"]
        + sums["cacheReadInputTokens"]
        + sums["cacheCreationInputTokens"],
        "cached_input_tokens": sums["cacheReadInputTokens"],
        "cache_write_input_tokens": sums["cacheCreationInputTokens"],
        "output_tokens": sums["outputTokens"],
    }


def record_ledger(
    worker: dict[str, Any],
    name: str,
    turn: int,
    seconds: float,
    result: str,
    tokens: dict[str, int | None] | None,
    usage_before: dict[str, Any] | None,
    usage_after: dict[str, Any] | None,
    basis: str,
    unreported_turns: int = 0,
) -> None:
    """Append the turn's ledger row and warn on a low cache share from the worker's second turn (not for an
    `aggregate` row: it mixes several turns, so its share says nothing about this one). A ledger failure never hides
    the turn: it is printed."""
    if worker.get("backend") == "codex":
        sibling("codex_backend").require_worker(worker)
    settings = worker.get("_usage")
    if not settings:
        return
    snap = sibling("usage_snapshot")
    counts = tokens or {}
    warning = (
        None
        if basis == "aggregate"
        else snap.cache_warning(
            turn,
            counts.get("input_tokens"),
            counts.get("cached_input_tokens"),
            settings["cache_warn_ratio"],
        )
    )
    row = {
        "time": now(),
        "task": worker.get("label") or None,
        "worker": name,
        "backend": worker.get("backend", "claude"),
        "model": worker.get("model"),
        "effort": worker.get("effort"),
        "turn": turn,
        "seconds": round(seconds, 1),
        **{
            key: counts.get(key)
            for key in (
                "input_tokens",
                "cached_input_tokens",
                "cache_write_input_tokens",
                "output_tokens",
            )
        },
        "usage_basis": basis,
        "unreported_turns_included": unreported_turns,
        "result": result,
        "usage_before": usage_before,
        "usage_after": usage_after,
        "warnings": [warning] if warning else [],
    }
    if warning:
        print(f"WARNING: {name} turn {turn}: {warning}", file=sys.stderr)
    try:
        snap.append_ledger(LEDGER, row)
    except OSError as exc:
        print(f"WARNING: ledger row not written ({exc})", file=sys.stderr)


def clean_scratch(cx: dict[str, Any], cwd: str, drop_directory: bool = False) -> list[str]:
    """Remove the contents of the worker's own scratch directory after a turn (Codex cannot delete what it created
    there). Only a directory this launcher created and marked (`codex_backend.scratch_problem`): an unmarked, linked
    or foreign one is never deleted. The marker stays so the next turn reuses the directory, unless `drop_directory`
    (retire) removes the directory too; returns the entries not removed."""
    # `scratch_problem` turns an inspection error into a refusal naming the path (it never raises one).
    problem = sibling("codex_backend").scratch_problem(cx, Path(cwd))
    if problem:
        return [f"{problem}; not removed"]
    scratch = Path(cx["scratch"])
    failed: list[str] = []
    marker = sibling("codex_backend").SCRATCH_WORKER_MARKER
    # An entry that cannot be inspected is recorded in `failed`, never entered or removed; the others are cleaned.
    try:
        if not scratch.exists() and not is_link(scratch):
            return failed
        entries = sorted(scratch.iterdir())
    except (OSError, RuntimeError) as exc:
        return [failure_line(scratch, exc)]
    for entry in entries:
        if entry.name == marker:
            continue
        try:
            kind = entry_kind(entry)
        except OSError as exc:
            failed.append(failure_line(entry, exc))
            continue
        if kind == "link":  # dropped as an entry, its target is never entered
            remove_entry(entry, lambda entry=entry: remove_link(entry), [], failed)
        elif kind == "dir":
            remove_tree_no_follow(entry, [], failed)
        else:
            remove_entry(entry, entry.unlink, [], failed)
    if drop_directory and not failed:
        remove_entry(scratch / marker, (scratch / marker).unlink, [], failed)
        remove_entry(scratch, scratch.rmdir, [], failed)
    return failed


def run_codex_turn(
    name: str,
    worker: dict[str, Any],
    message: str,
    resume: bool,
    timeout_minutes: float,
    log_number: int,
) -> int:
    """One Codex turn: `codex exec` / `exec resume` with the prompt on stdin, outcome from the `--json` events."""
    backend, snap = sibling("codex_backend"), sibling("usage_snapshot")
    backend.require_worker(worker)
    cx = worker["codex"]
    job_dir = JOBS / name
    job_dir.mkdir(parents=True, exist_ok=True)
    turn = worker.get("turns", 0) + 1
    log = job_dir / f"{log_number:03d}.jsonl"
    result_file = job_dir / f"{log_number:03d}.result.md"
    prompt_file = job_dir / f"{log_number:03d}.prompt.md"
    prompt_file.write_text(
        message, encoding="utf-8"
    )  # stdin, never argv: byte-stable and unlimited by the command line
    try:
        policy_file = backend.hook_module().prepare(worker)
        cmd = backend.build_command(worker, resume, result_file)
        env = backend.child_env(worker, os.environ, ROOT)
    except (SystemExit, OSError, ValueError):
        mark_error(
            name, "error refused", worker["session_id"]
        )  # the worker was marked busy: never leave it so
        raise
    home, stale = Path(cx["home"]), worker["_usage"]["stale_minutes"]
    session_file_limit = worker["_usage"]["session_file_limit"]
    before = snap.ledger_usage(snap.codex_snapshot(home, time.time(), stale, session_file_limit))
    started = time.monotonic()
    rc = launch_turn(name, worker, cmd, env, log, timeout_minutes, stdin_file=prompt_file)
    seconds = time.monotonic() - started
    try:
        leftovers = clean_scratch(cx, worker["cwd"])
    except Exception as exc:
        # Whatever cleanup does, the result, usage, registry and ledger below still run; the abort is reported.
        leftovers = [f"scratch cleanup aborted: {failure_line(cx.get('scratch'), exc)}"]
    if leftovers:
        print("WARNING: scratch not fully removed: " + "; ".join(leftovers), file=sys.stderr)
    parsed = backend.parse_log(log.read_text(encoding="utf-8", errors="replace"))
    thread_id = worker.get("thread_id") or parsed["thread_id"]
    problems = []
    if rc != 0:
        problems.append(f"exit code {rc}")
    if not parsed["completed"]:
        problems.append("no turn.completed event")
    problems += [f"event: {text}" for text in parsed["fatal"]]
    if not thread_id:
        problems.append("no thread id in the event stream (not resumable)")
    context = None
    images: list[str] = []
    try:
        context, images = backend.hook_module().read_receipts(worker, policy_file, thread_id)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        # Transfers that completed before the failure stay recorded.
        images = list(getattr(exc, "moved", []))
        problems.append(f"host hook receipts/image custody: {exc}")
    ok = not problems
    given = backend.usage_fields(parsed["usage"]) if parsed["usage"] else None
    gap = worker.get("codex_usage_gap", 0)
    gap = gap if isinstance(gap, int) and not isinstance(gap, bool) and gap >= 0 else 0
    delta, basis, folded = backend.attribute_usage(given, worker.get("codex_usage_total"), gap)
    text = ""
    try:
        text = (
            result_file.read_text(encoding="utf-8", errors="replace")
            if result_file.is_file()
            else ""
        )
    except OSError:
        text = ""
    several = backend.result_text(parsed["messages"])
    if several is not None:
        # `-o` keeps only the last message: a turn that reported findings and then a closing line would lose them.
        result_file.write_text(several, encoding="utf-8")
    elif not text.strip():
        result_file.write_text(
            parsed["result"]
            or f"(no agent message; {'; '.join(problems) or 'empty'}; see {log.name})",
            encoding="utf-8",
        )
    after = snap.ledger_usage(snap.codex_snapshot(home, time.time(), stale, session_file_limit))
    with RegistryLock():
        data = load()
        w = data.get(name)
        if not isinstance(w, dict) or w.get("session_id") != worker["session_id"]:
            print(f"worker {name}: registry entry changed during the turn; result not recorded")
            print(f"result file: {result_file}")
            return 0 if ok else 1
        backend.require_worker(w)
        for key in PROCESS_KEYS:
            w.pop(key, None)
        w.pop("current_log", None)
        w.update(
            turns=turn,
            last_used=now(),
            status="idle" if ok else f"error rc={rc}",
            context_tokens=context,
            generated_images=images,
            thread_id=thread_id,
            minutes_last_turn=round(seconds / 60, 1),
        )
        if given is not None:
            w["codex_usage_total"] = given
            w.pop("codex_usage_gap", None)
        else:
            # This turn's tokens will arrive inside a later cumulative total.
            w["codex_usage_gap"] = gap + 1
        save(data)
    record_ledger(
        {**worker, "thread_id": thread_id},
        name,
        turn,
        seconds,
        "ok" if ok else "error: " + "; ".join(problems),
        delta,
        before,
        after,
        basis,
        folded,
    )
    print(
        f"worker {name} turn {turn} rc={rc} {'ok' if ok else 'ERROR ' + '; '.join(problems)} thread={thread_id}"
    )
    print(f"result file: {result_file}")
    return 0 if ok else 1


def agy_cli() -> str:
    """The agy CLI name from `.agents/project.json` (`agents.antigravity`), refused when disabled or absent."""
    data = json.loads((ROOT / ".agents" / "project.json").read_text(encoding="utf-8"))
    entry = (data.get("agents") or {}).get("antigravity")
    if (
        not isinstance(entry, dict)
        or entry.get("enabled") is not True
        or not isinstance(entry.get("cli"), str)
    ):
        raise SystemExit(".agents/project.json: agents.antigravity is not enabled with a cli name")
    return str(entry["cli"])


def agy_busy_elsewhere(data: dict[str, Any], name: str) -> int:
    return sum(
        1
        for other, w in data.items()
        if other != name
        and isinstance(w, dict)
        and w.get("backend") == "agy"
        and w.get("status") == "busy"
    )


def load_tests_file(path: str) -> list[list[str]]:
    """`--tests-file`: a non-empty JSON list of non-empty argv lists of plain strings (no control characters)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"--tests-file {path}: {exc}") from exc
    if (
        not isinstance(data, list)
        or not data
        or not all(isinstance(argv, list) and argv for argv in data)
        or not all(
            isinstance(t, str) and t and not any(ord(c) < 32 for c in t)
            for argv in data
            for t in argv
        )
    ):
        raise SystemExit(f"--tests-file {path}: expected a non-empty list of non-empty argv lists")
    # `--` ends Codex options too; refused here first (G4)
    if any(argv[0].startswith("-") for argv in data):
        raise SystemExit(f"--tests-file {path}: a test command must not start with an option")
    return [list(argv) for argv in data]


def slot_lock() -> Any:
    return TEST_SLOT_LOCK if TEST_SLOT_LOCK is not None else sibling("test_slot")


# bound (T-AGYMATRIX P3-5): the loop granularity of the per-command slot holder; never a payload budget
COMMAND_SLOT_POLL_SECONDS = 0.25


class CommandSlotHolder:
    """`agy.command_slot` = `command` (T-AGYMATRIX P3-5): the host holds one machine test slot only while a command of
    the turn is wanted or pending, never the whole turn. The guard, for a command it allows, writes `slot-wanted` and
    waits inside PreToolUse for the `slot-held` marker; this thread takes the slot, publishes the marker, and gives
    the slot back once no command is wanted or pending (an allowed PreToolUse without its PostToolUse) and either a
    command's PostToolUse came after the marker or `grace_seconds` passed (fix round 1, finding 1: never before the
    waiting hook or the model's retry can use it). Every marker change and the release run under the guard's
    decision lock, so no hook decides between the check and the change. `close` (after the Job drained) releases it
    and ends a wait for a slot. A dead hook's lock is reclaimed by `take_lock`; a command without PostToolUse keeps
    the slot to the turn end (= scope `turn`)."""

    def __init__(
        self,
        lock: Any,
        state: Path,
        guard: Any,
        grace_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.lock, self.state, self.g = lock, state, guard
        self.grace, self.clock = grace_seconds, clock
        self.slot: Any = None
        self.published = False  # `slot-held` written for the held slot
        self.since = 0.0  # when the marker was published or a request was seen while held
        self.posts = 0  # command PostToolUse receipts then
        # its decision lock not yet removed (a reader held it open): removed first thing next round
        self.own_lock: Path | None = None
        # review 3 F1: a released slot lock a reader kept open: removed next round, or in `close`
        self.own_slot: Any = None
        self.errors: list[str] = []
        self._mu = threading.Lock()
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def step(self) -> None:
        """One round: take the slot when a command wants one, publish it, or give it back when nothing needs it."""
        wanted = self.state / self.g.SLOT_WANTED
        # fix round 2 (P2): first give back the lock a reader kept open last round
        if self.own_lock is not None:
            if not self.g.unlink_bounded(self.own_lock):
                return
            self.own_lock = None
        # review 3 F1: then a slot lock a reader kept open at its release
        if self.own_slot is not None:
            if not self.give_back(self.own_slot):
                return
            self.own_slot = None
        if self.slot is None:
            if not wanted.is_file():
                return
            try:  # waits like test_slot.py; `close` ends the wait
                slot = self.lock.acquire(ROOT, stop=self._stop)
            except self.lock.SlotWaitStopped:
                return
            with self._mu:
                if self._stop.is_set():  # the turn ended while it waited
                    if not self.give_back(slot):
                        self.own_slot = slot
                    return
                self.slot = slot
        try:
            held = self.g.take_lock(self.state, 0)
        except self.g.Denied:
            return  # a hook decides now: next round
        try:
            rows = self.g.load_receipts(self.state)
            posts = sum(
                1 for r in rows if r.get("event") == "post" and r.get("tool") == "run_command"
            )
            with self._mu:
                if self.slot is None:  # `close` released it meanwhile
                    return
                if not self.published or wanted.is_file():
                    # publish, or a request seen while held (a hook that asked just before): the window restarts
                    if not self.published:
                        (self.state / self.g.SLOT_HELD).write_text(
                            str(os.getpid()), encoding="ascii"
                        )
                        self.published = True
                    wanted.unlink(missing_ok=True)
                    self.since, self.posts = self.clock(), posts
                    return
                if self.g.pending_steps(rows, {"run_command"}):
                    return
                if posts == self.posts and self.clock() - self.since < self.grace:
                    return  # no command used it yet: the waiting hook or the model's retry may still come
                # review 3 F1: a marker or slot lock a reader holds open stays for the next round (never raises)
                if not self.g.unlink_bounded(self.state / self.g.SLOT_HELD):
                    return
                self.published = False
                if not self.give_back(self.slot):
                    self.own_slot = self.slot
                self.slot = None
        finally:
            # never ends the thread: retried first thing next round
            if not self.g.unlink_bounded(held):
                self.own_lock = held

    def give_back(self, slot: Any) -> bool:
        """Release a slot through the lock API; False (only `test_slot.release`'s bounded unlink gives it) keeps it
        for the next round. A lock API whose release returns nothing released it."""
        return self.lock.release(slot) is not False

    def _run(self) -> None:
        while not self._stop.wait(COMMAND_SLOT_POLL_SECONDS):
            try:
                self.step()
            except Exception as exc:  # the slot, if held, stays held to `close`
                self.errors.append(f"command slot holder: {exc.__class__.__name__}: {exc}")
                # review 3 F2: the decision lock is not stranded until `close`
                if self.own_lock is not None and self.g.unlink_bounded(self.own_lock):
                    self.own_lock = None
                return

    def close(self) -> None:
        """After the turn's Job drained: stop the thread, wait for its round to end (review 3 F2), and give back a
        held slot (once). Never raises (review 3 F1): what cannot be removed is reported in `errors`."""
        self._stop.set()
        if self.thread.is_alive() and self.thread is not threading.current_thread():
            self.thread.join()
        try:
            left: list[str] = []
            if self.own_lock is not None and not self.g.unlink_bounded(self.own_lock):
                left.append(str(self.own_lock))
            with self._mu:
                if self.slot is not None:
                    if not self.g.unlink_bounded(self.state / self.g.SLOT_HELD):
                        left.append(self.g.SLOT_HELD)
                    self.published = False
                    self.own_slot, self.slot = self.slot, None
                if self.own_slot is not None:
                    if not self.give_back(self.own_slot):
                        left.append(str(self.own_slot))
                    self.own_slot = None
            if left:
                self.errors.append(f"command slot holder: not removed at the turn end: {left}")
        except Exception as exc:
            self.errors.append(f"command slot holder close: {exc.__class__.__name__}: {exc}")


def release_turn_slot(slot: tuple[Any, Any]) -> bool:
    """Give back the turn-scope slot (lock API, slot) at the turn end; False when it stays (review 3 F1: a reader
    held it open past the bounded retries; the lock names this live host, reclaimed once it ends). Never raises."""
    try:
        return slot[0].release(slot[1]) is not False
    except Exception:
        return False


def take_command_slot(name: str, worker: dict[str, Any], backend: Any) -> tuple[Any, Any] | None:
    """(lock API, slot) held for an agy turn of any role with a command grant (F3; read-only roles too, code review
    2), else None. Waits for a free slot like `test_slot.py`; a pool this root cannot resolve refuses the turn
    before agy starts."""
    tools = worker["agy"]["tools"]
    if not tools["run_command"]["prefixes"]:
        return None
    lock = slot_lock()
    try:
        return lock, lock.acquire(ROOT)
    except (OSError, lock.SlotRootError) as exc:
        mark_error(name, "error refused", worker["session_id"])
        raise SystemExit(
            f"agy turn refused: no machine test slot for the command grant ({exc})"
        ) from None


MATRIX_BOOTSTRAP_HELP = (
    "agy backend, PM only (T-AGYMATRIX bootstrap): the first live matrix of agy-dev; replaces only the record check "
    "of the turn gate, for a worker named mx..., inside the PM window .tmp/pm-state/agy-matrix-bootstrap.json, while "
    "no record passes; every gate call is logged to <job>/gate.jsonl. A bootstrap worker is sent only with it."
)


def matrix_gate_check(name: str, worker: dict[str, Any], backend: Any) -> Any:
    """The record check of the turn gate: the bootstrap check for a `matrix_bootstrap` worker, else None (the
    record check itself)."""
    if worker.get("matrix_bootstrap") is not True:
        return None
    return backend.bootstrap_check(name, sys.argv[1:], JOBS / name / backend.BOOTSTRAP_LOG)


def run_agy_turn(
    name: str,
    worker: dict[str, Any],
    message: str,
    timeout_minutes: float,
    log_number: int,
    auto_left: int | None = None,
) -> int:
    """Fix round 5: one agy turn inside its drain ledger `NNN.drain.json`, written before the turn's first file and
    active only for the turn, so every contained launch of it (queries, agy, probe, steps, cleanup) is recorded
    write-ahead and `send` admits the next turn only on positive drain evidence (`refuse_after_drain`)."""
    backend = sibling("agy_backend")
    job_dir = JOBS / name
    job_dir.mkdir(parents=True, exist_ok=True)
    number = f"{log_number:03d}"
    try:
        ledger = backend.begin_ledger(
            job_dir / f"{number}{backend.DRAIN_LEDGER}",
            backend.TURN_SCOPE.format(number),
            session=worker["session_id"],
            workspace=worker["agy"]["workspace"],
            carry=True,
        )
    except (SystemExit, OSError, ValueError):
        # review 10 F4: the worker was saved `busy`; a refused ledger never leaves it so
        mark_error(name, "error refused", worker["session_id"])
        raise
    try:
        return _agy_turn(name, worker, message, timeout_minutes, log_number, auto_left)
    finally:
        backend.end_ledger(ledger)


def _agy_turn(
    name: str,
    worker: dict[str, Any],
    message: str,
    timeout_minutes: float,
    log_number: int,
    auto_left: int | None = None,
) -> int:
    """One agy turn under the guard hook (agy_backend): the turn is ok only when the reply, the exit code and the
    binding of every recorded tool step to a guard receipt all hold. A stop marker stops every later agy turn.
    A worker with a PM test set (`tests`, variant B') then gets the backend test cycle; failing tests start the next
    turn with the host's feedback, at most `agy.auto_fix_turns` times, the worker staying busy in between."""
    backend, snap = sibling("agy_backend"), sibling("usage_snapshot")
    backend.require_worker(worker)
    ag = worker["agy"]
    cfg = backend.load_agy_config(Path(ag["config_path"]))
    if auto_left is None:
        auto_left = cfg["auto_fix_turns"]
    job_dir = JOBS / name
    job_dir.mkdir(parents=True, exist_ok=True)
    turn = worker.get("turns", 0) + 1
    log = job_dir / f"{log_number:03d}.jsonl"
    stderr_log = job_dir / f"{log_number:03d}.stderr.txt"
    result_file = job_dir / f"{log_number:03d}.result.md"
    (job_dir / f"{log_number:03d}.prompt.md").write_text(message, encoding="utf-8")
    try:
        # every turn, the auto-fix recursion included, re-checks the builder gate on the profile it loaded (R2-1)
        # the effective-policy digest (R3-2); the version query of the record check runs contained (review 1 F6)
        admitted = backend.turn_gate(
            ROOT,
            cfg,
            worker,
            backend.query_runner(job_dir),
            check=matrix_gate_check(name, worker, backend),
        )
        # fix round 1 F3: the policy's `agy_version` is this config's `tested_version`; it must be the version the
        # admission (`agy_gates`) verified against `agy --version`, carried as `_agy_version`. A pin changed since,
        # or a turn without an admitted version, is refused before any policy is written.
        if worker.get("_agy_version") != cfg["tested_version"]:
            # decision 687: an adopted version runs on the profile plus its verified record entry, else this refusal
            # a separate name: `message` is the brief, which an adopted version's turn still sends (it was
            # overwritten by this refusal text once, so every adopted-version turn sent the refusal as its brief)
            refusal = (
                f"agy.tested_version {cfg['tested_version']} is not the admitted agy version "
                f"{worker.get('_agy_version')}: the profile pin changed after the version check; send again"
            )
            carried = worker.get("_agy_version")
            if not isinstance(carried, str):
                raise SystemExit(refusal)
            try:
                cfg = backend.adopted_config(cfg, ROOT, worker, carried)
            except SystemExit as exc:
                raise SystemExit(f"{refusal} ({exc})") from None
        prepared = backend.prepare_turn(
            worker, job_dir, log_number, message, ROOT, cfg, timeout_minutes
        )
    except (SystemExit, OSError, ValueError, backend.ManifestError):  # a linked path too (F5)
        mark_error(name, "error refused", worker["session_id"])
        raise
    settings = worker.get("_usage") or {}
    # DR4-F3: a configured usage query on an agy turn starts the agy pin (never a PATH search for the configured
    # name) in ROOT, with the turn's pinned environment
    usage_query = {
        "command": prepared["pins_check"]["pins"]["agy"]["path"]
        if settings.get("antigravity_command") is not None
        else None,
        "timeout_seconds": settings.get("command_timeout_seconds"),
        "cwd": str(ROOT),
        "env": backend.child_env(os.environ, cfg["env_allow"], Path(ag["workspace"])),
        # contained: a timeout ends every helper the query started, not only agy (code review 1 F6)
        "runner": backend.query_runner(job_dir),
    }
    before = snap.ledger_usage(snap.antigravity_snapshot(**usage_query))
    # review 10 F3: `antigravity_snapshot` swallows a query error, so the gate, not its result, decides whether agy
    # may launch now (a survivor of the before-query, or of any launch on this worktree, blocks it)
    blocked = backend.drain_problem(job_dir, ag["workspace"])
    if blocked is not None:
        backend.finish_turn(prepared)  # the hook file never outlives the turn
        update_entry(
            name,
            worker["session_id"],
            {"status": f"error {backend.DRAIN_STATE}", "last_agy_containment": backend.DRAIN_STATE},
            drop=PROCESS_KEYS,
        )
        raise SystemExit(f"agy turn refused before the launch: {blocked}")
    started = time.monotonic()
    # agy itself runs in the Job / process group of `run_contained` (G5); survivors it leaves are killed with the
    # job and recorded (`last_agy_containment`), never left running
    agy_containment: list[str] = []
    slot: tuple[Any, Any] | None = None
    holder: CommandSlotHolder | None = None
    try:
        # F3 (decision 559): a file-editing role's command runs tests but takes no slot itself (that write would leave
        # the workspace from agy's sandbox): the host holds one machine test slot, for the whole turn (`turn`) or
        # only while a command is wanted or pending (`command`, T-AGYMATRIX P3-5)
        if cfg["command_slot"] == "turn":
            slot = take_command_slot(name, worker, backend)
        elif ag["tools"]["run_command"]["prefixes"]:
            holder = CommandSlotHolder(
                slot_lock(),
                Path(prepared["state"]),
                backend.guard(),
                cfg["command_slot_grace_seconds"],
            )
            holder.start()
        # decision 593 (T-AGYDENY): a command role's sandboxed commands may write the turn's worktree for this turn
        # only; after the slot wait (review 1 P3) and inside this `try`, so `finish_turn` restores and compares the
        # ACL on every outcome
        backend.grant_turn_acl(prepared, worker, ROOT, cfg)
        cmd = backend.build_command(worker, prepared, timeout_minutes)
        rc = launch_turn(
            name,
            worker,
            cmd,
            # pinned: no launcher variable, no empty, relative or in-workspace PATH item (DR4-F1)
            backend.child_env(os.environ, cfg["env_allow"], Path(ag["workspace"])),
            log,
            timeout_minutes,
            stderr_path=stderr_log,
            contained=agy_containment,
        )
    finally:
        cleanup_errors: list[str] = []
        try:
            cleanup = backend.finish_turn(prepared)  # the hook file never outlives the turn
        finally:  # after the drain (launch_turn returns once the Job is empty), on every outcome
            # review 3 F1: never raises out of the turn's cleanup (the worker would stay busy)
            if slot is not None and not release_turn_slot(slot):
                cleanup_errors.append(f"command slot {slot[1]} not removed at the turn end")
            if holder is not None:
                holder.close()
    seconds = time.monotonic() - started
    parsed = backend.parse_stream(log.read_text(encoding="utf-8", errors="replace"))
    problems, conversation, reply = backend.judge(
        rc, parsed, ag["conversation_id"], model=ag["model"]
    )
    problems += cleanup + cleanup_errors
    # a failed slot holder fails the turn (its commands were denied, never run slotless)
    if holder is not None:
        problems += holder.errors
    builder = backend.is_builder(ag["tools"])
    for state in agy_containment:  # every containment result is a decision input (R2-3)
        if state != "job_empty" and (builder or state != "unverified"):
            problems.append(f"agy process containment {state}")
    denials: list[str] = []
    try:
        bound, denials = backend.verify(
            parsed, backend.guard().load_receipts(prepared["state"]), conversation
        )
        problems += bound
    except (OSError, ValueError) as exc:
        problems.append(f"guard receipts unreadable: {exc}")
    # A role without the key (or unknown now) fails on a denial: fail closed. A violation is a problem either way.
    if denials and cfg["roles"].get(ag["role"], {}).get("fail_on_denial", True):
        problems.append(f"the guard denied {len(denials)} tool call(s): " + "; ".join(denials))
    stderr_text = (
        stderr_log.read_text(encoding="utf-8", errors="replace") if stderr_log.is_file() else ""
    )
    # Account diagnostics only (R2-8): agy's stderr and stream records outside the tool steps. Never the reply nor
    # a tool step's error text (a file or tool named `...403...`, a test log quoting "quota", G7).
    hits = backend.stop_hits([stderr_text, *parsed["other"]], cfg["stop_markers"])
    if hits:
        stop = backend.write_stop(ROOT, name, hits, [stderr_text[-2000:], *parsed["other"][-3:]])
        problems.append(
            f"STOP marker {hits} seen: every agy job is stopped ({stop}); report to the user"
        )
    if "partial output" in stderr_text:
        problems.append("partial output reported")
    tested = bool(worker.get("tests"))
    feedback, passed = None, not tested  # a test set that did not run never counts as passed (G4)
    if not problems and tested:
        captured: list[dict[str, Any]] = []
        try:
            # an interrupt leaves the turn: the drain ledger, not this frame, makes `send` refuse (fix round 5)
            cycle, feedback, passed = backend.test_cycle(
                name,
                worker,
                cfg,
                ROOT,
                job_dir,
                log_number,
                os.environ,
                admitted=admitted,
                scratch=captured,
            )
            problems += cycle
        finally:  # G5, R2-6: nothing of a test run is left, also after an exception
            # review 11 (noticed): the host cleanup is no handle-anchored delete, so it runs only on a proven
            # drain; else a survivor may still write the scratch folder and it is left for the PM
            unproven = backend.drain_problem(job_dir, ag["workspace"])
            if unproven is None:
                problems += agy_clean_test_scratch(name, worker, drop=False, captured=captured)
            else:
                problems.append(f"test scratch not cleaned (drain unverified): {unproven}")
    ok = not problems
    again = ok and not passed and auto_left > 0
    # a clean turn whose PM test set still fails after the last auto-fix turn: its own status, never idle/ok (F6)
    failed_tests = ok and not passed and not again
    outcome = "ok" if ok and passed else "failed-tests" if failed_tests else "error"
    result_file.write_text(
        reply or f"(no agent reply; {'; '.join(problems) or 'empty'}; see {log.name})",
        encoding="utf-8",
    )
    after = snap.ledger_usage(snap.antigravity_snapshot(**usage_query))
    # reviews 9 F1 and 10 F3: at the end of every turn, after its last launch (the usage query above), whatever
    # `again` is: the one gate; it also stops the auto-fix turn, which skips `send`'s admission
    blocked = backend.drain_problem(job_dir, ag["workspace"])
    if blocked is not None:
        problems.append(f"turn end drain gate: {blocked}")
        ok = again = failed_tests = False
        outcome = "error"
        agy_containment.append(backend.DRAIN_STATE)  # recorded as `last_agy_containment`
    with RegistryLock():
        data = load()
        w = data.get(name)
        if not isinstance(w, dict) or w.get("session_id") != worker["session_id"]:
            print(f"worker {name}: registry entry changed during the turn; result not recorded")
            print(f"result file: {result_file}")
            return 0 if ok and passed else 1
        for key in PROCESS_KEYS:
            w.pop(key, None)
        w.pop("current_log", None)
        if conversation and not w["agy"].get("conversation_id"):
            w["agy"]["conversation_id"] = (
                conversation  # recorded even for a failed turn: retire purges it
            )
        w.update(
            turns=turn,
            last_used=now(),
            status="busy"
            if again
            else "failed-tests"
            if failed_tests
            else "idle"
            if ok
            else f"error rc={rc}",
            minutes_last_turn=round(seconds / 60, 1),
            last_problems=problems,
            last_denials=denials,
            last_tests_passed=passed if tested else None,
            last_agy_containment=",".join(agy_containment) or None,
        )
        save(data)
        fresh = dict(w)
    record_ledger(
        worker,
        name,
        turn,
        seconds,
        outcome if outcome != "error" else "error: " + "; ".join(problems),
        backend.ledger_tokens(parsed["usage"]),
        before,
        after,
        "turn",
    )
    print(
        f"worker {name} turn {turn} rc={rc} "
        f"{'FAILED TESTS' if failed_tests else 'ok' if ok else 'ERROR ' + '; '.join(problems)} "
        f"conversation={conversation}"
    )
    print(f"result file: {result_file}")
    if again and feedback is not None:
        follow = (
            f"{feedback}\n\nThe backend ran the PM's test set after your last turn and it did not pass. Fix the "
            "code in your workspace (file tools only; you run no command), then reply with what you changed."
        )
        return run_agy_turn(
            name,
            # fix round 1 F3: the auto-fix turn reloads the profile and is bound to the same admitted version
            {**fresh, "_usage": worker.get("_usage"), "_agy_version": worker.get("_agy_version")},
            follow,
            timeout_minutes,
            log_number + 1,
            auto_left - 1,
        )
    if worker.get("tests") and not passed:
        return 1
    return 0 if ok else 1


def run_turn(
    name: str,
    worker: dict[str, Any],
    message: str,
    resume: bool,
    timeout_minutes: float,
    log_number: int,
) -> int:
    if worker.get("backend") == "codex":
        return run_codex_turn(name, worker, message, resume, timeout_minutes, log_number)
    if worker.get("backend") == "agy":
        return run_agy_turn(name, worker, message, timeout_minutes, log_number)
    job_dir = JOBS / name
    job_dir.mkdir(parents=True, exist_ok=True)
    turn = worker.get("turns", 0) + 1
    log = job_dir / f"{log_number:03d}.jsonl"
    result_file = job_dir / f"{log_number:03d}.result.md"
    cmd = build_command({**worker, "_name": name}, message, resume)
    started = time.monotonic()
    rc = launch_turn(
        name,
        worker,
        cmd,
        child_env(worker.get("cache_ttl", "1h"), worker.get("autocompact_window")),
        log,
        timeout_minutes,
    )
    result, context, cost = None, None, None
    model_usage: dict[str, Any] = {}
    first_read = None
    for m in stream_events(log.read_text(encoding="utf-8", errors="replace")):
        usage = assistant_usage(m)
        if usage is not None:
            if first_read is None:
                first_read = usage.get("cache_read_input_tokens") or 0
            counted = context_of(usage)
            if counted is not None:
                context = counted
        if m.get("type") == "result":
            if isinstance(m.get("result"), str):
                result = m["result"]
            if isinstance(m.get("total_cost_usd"), (int, float)):
                cost = m["total_cost_usd"]
            model_usage = model_usage_summary(m)
    result_file.write_text(
        result or f"(no result event; exit code {rc}; see {log.name})", encoding="utf-8"
    )
    with RegistryLock():
        data = load()
        w = data.get(name)
        if not isinstance(w, dict) or w.get("session_id") != worker["session_id"]:
            # Retired (and maybe restarted under the same name) while this turn ran: the entry is not ours any more.
            print(f"worker {name}: registry entry changed during the turn; result not recorded")
            print(f"result file: {result_file}")
            return 0 if rc == 0 else 1
        if resume and w.get("context_tokens"):
            # Resume cache check: the first call should read about the previous context.
            w["last_resume_cache"] = f"read {first_read} of {w['context_tokens']}"
            print(f"resume cache: first call read {first_read} of previous {w['context_tokens']}")
        for key in PROCESS_KEYS:
            w.pop(key, None)
        w.pop("current_log", None)
        w.update(
            turns=turn,
            last_used=now(),
            status="idle" if rc == 0 else f"error rc={rc}",
            context_tokens=context,
            last_cost_usd=cost,
            last_model_usage=model_usage,
            minutes_last_turn=round((time.monotonic() - started) / 60, 1),
        )
        save(data)
    # Claude usage windows are a PM-written file, not collected per turn: before/after stay null (documented).
    record_ledger(
        worker,
        name,
        turn,
        time.monotonic() - started,
        "ok" if rc == 0 else f"error rc={rc}",
        claude_token_totals(model_usage),
        None,
        None,
        "turn",
    )
    print(f"worker {name} turn {turn} rc={rc} context={context} cost={cost}")
    print(f"result file: {result_file}")
    return 0 if rc == 0 else 1


def notify(name: str, message: str) -> int:
    """Queue a message in the inbox that hooks/ctx_nudge.py reads; a later message is appended to an undelivered
    one. Only a busy worker with the PostToolUse hook can receive it; an idle worker takes `send` instead."""
    if not message.strip():
        raise SystemExit("the message is empty")
    with RegistryLock():
        w = load().get(name)
        if not isinstance(w, dict) or w.get("status") == "retired":
            raise SystemExit(f"worker {name} is not registered")
        if w.get("status") != "busy":
            raise SystemExit(f"worker {name} is {w.get('status')}; use send for an idle worker")
        if w.get("backend") == "codex":
            raise SystemExit(
                f"worker {name} is a Codex worker: Codex has no PostToolUse hook, so nothing can deliver a message "
                "during a turn; wait for the turn to end and use send"
            )
        if w.get("backend") == "agy":
            raise SystemExit(
                f"worker {name} is an agy worker: its only hook is the guard, so nothing can deliver a message "
                "during a turn; wait for the turn to end and use send"
            )
        hooks = w.get("hooks") or {}
        if hooks.get("ctx_nudge", "off") == "off" and not hooks.get("loop_window"):
            raise SystemExit(
                f"worker {name} runs without the PostToolUse hook, so nothing can deliver it"
            )
        INBOX.mkdir(parents=True, exist_ok=True)
        target = INBOX / f"{re.sub(r'[^A-Za-z0-9_-]', '_', str(w['session_id']))[:80]}.md"
        try:
            earlier = target.read_text(encoding="utf-8")
        except FileNotFoundError:
            earlier = ""
        tmp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
        tmp.write_text(
            f"{earlier.rstrip()}\n\n---\n\n{message.strip()}\n"
            if earlier.strip()
            else f"{message.strip()}\n",
            encoding="utf-8",
        )
        # Atomic: the hook claims the file by rename, so it never reads a half-written message.
        os.replace(tmp, target)
    print(f"queued for {name}; delivered at its next tool call: {target}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--name", required=True)
    s.add_argument(
        "--backend",
        choices=BACKENDS,
        default="claude",
        help="claude (default) or codex (decision 596: role from codex_profiles.json, README.md 'Codex workers')",
    )
    s.add_argument(
        "--codex-config",
        help="codex backend: a local copy of codex_profiles.json (default: the tracked file, whose placeholders are refused)",
    )
    s.add_argument(
        "--agy-config",
        help="agy backend: a local copy of agy_profiles.json (default: the tracked file; README 'Antigravity workers')",
    )
    s.add_argument("--matrix-bootstrap", action="store_true", help=MATRIX_BOOTSTRAP_HELP)
    s.add_argument(
        "--tests-file",
        help=(
            "agy backend (variant B'): a JSON list of argv lists, each one test or lint command the backend runs after "
            "every turn through the root test_slot.py inside the Codex sandbox of agy.test_runner (PM-chosen, never "
            "agent text); the result feeds the next turn, at most agy.auto_fix_turns times"
        ),
    )
    s.add_argument(
        "--profile",
        help=(
            "worker role from worker_profiles.json (normal path, decision 379): supplies the auto-compact window, "
            "context-nudge thresholds, cache TTL and optionally model and effort; any explicit flag overrides it. "
            "With --backend codex: a role of codex_profiles.json (model, effort, web search, timeout)"
        ),
    )
    # Required unless the profile supplies them (checked after parsing).
    s.add_argument("--model")
    s.add_argument("--effort", choices=EFFORTS)
    s.add_argument("--cwd", required=True)
    s.add_argument("--message-file", required=True)
    s.add_argument("--lint-waive", help=LINT_WAIVE_HELP)
    s.add_argument("--label", default="")
    s.add_argument(
        "--timeout-minutes",
        type=int,
        help=f"turn limit; default {DEFAULT_TIMEOUT_MINUTES} (claude) or the codex role's timeout_minutes",
    )
    # Required so every start is a conscious cost choice: 1h for multi-turn chains or turns
    # with long tool runs, 5m for short one-shot jobs with no follow-up.
    s.add_argument("--cache-ttl", choices=CACHE_TTLS)
    # WORKFLOW-GUARD hooks (see WORKFLOW_GUARD.md); they apply to this worker for its whole life.
    s.add_argument(
        "--process-guard",
        choices=["on", "off"],
        default="on",
        help="block process stops by name/pattern (footer rule 12); default on",
    )
    s.add_argument(
        "--tool-guard",
        choices=["on", "off"],
        default="on",
        help=(
            "shell guards (hooks/tool_guard.py: shell writes, git, inline code, pytest slot) plus tool_monitor and "
            "the Bash probe; off restores the prefix git denies; default on"
        ),
    )
    s.add_argument(
        "--git-guard",
        choices=GIT_GUARD_MODES,
        default="readonly",
        help="readonly: read-only git; merge: also `git merge --no-commit --no-ff` and `git add` in --cwd (a worktree "
        "under .tmp/worktrees/); default %(default)s",
    )
    s.add_argument(
        "--task-file",
        help="the worker's task file (.md inside the root): its PreCompact hook writes an AUTO PROGRESS block there",
    )
    s.add_argument(
        "--ctx-nudge",
        help=(
            "context-size nudge thresholds in tokens, comma separated, or 'off'; default: the --profile value, "
            f"else {DEFAULT_CTX_NUDGE} (no profile)"
        ),
    )
    s.add_argument(
        "--autocompact-window",
        help=(
            f"auto-compact window in tokens ({AUTOCOMPACT_MIN}-{AUTOCOMPACT_MAX}) for this worker only, or 'off' to keep "
            "Claude Code's own window; fixed for the worker's life (send never changes it); default: the --profile "
            f"value, else {DEFAULT_AUTOCOMPACT_WINDOW} (no profile)"
        ),
    )
    s.add_argument(
        "--loop-warning",
        type=int,
        default=DEFAULT_LOOP_WINDOW,
        help="warn after N identical consecutive tool calls; 0 disables; default %(default)s",
    )
    s.add_argument(
        "--mcp",
        choices=MCP_MODES,
        default="default",
        help="minimal: --strict-mcp-config with an empty server list (no MCP tools or instructions); default: unchanged",
    )
    s.add_argument(
        "--advisor",
        choices=ADVISORS,
        default="off",
        help="Claude Code advisor model consulted by the worker (decision 266 pilot); default off",
    )
    m = sub.add_parser("send")
    m.add_argument("--name", required=True)
    m.add_argument("--message-file", required=True)
    m.add_argument("--effort", choices=EFFORTS)
    m.add_argument("--label", default="")
    m.add_argument(
        "--timeout-minutes",
        type=int,
        help=f"turn limit; default {DEFAULT_TIMEOUT_MINUTES} (claude) or the worker's stored timeout (codex)",
    )
    m.add_argument("--lint-waive", help=LINT_WAIVE_HELP)
    m.add_argument("--matrix-bootstrap", action="store_true", help=MATRIX_BOOTSTRAP_HELP)
    m.add_argument(
        "--pid-checked",
        action="store_true",
        help="resume although a recorded PID has no creation time: you verified it is not the worker",
    )
    n = sub.add_parser(
        "notify",
        help="queue a PM message for a busy worker; its PostToolUse hook delivers it at the next tool call",
    )
    n.add_argument("--name", required=True)
    n.add_argument("--message-file", required=True)
    st = sub.add_parser("status")
    st.add_argument(
        "--all", action="store_true", help="include retired workers (hidden by default)"
    )
    st.add_argument(
        "--json", action="store_true", help="machine-readable rows (used by pm-supervisor.ps1)"
    )
    r = sub.add_parser("retire")
    r.add_argument("--name", required=True)
    r.add_argument(
        "--force",
        action="store_true",
        help="retire a busy entry that recorded no PID or only a PID that cannot be matched to a process "
        "(cannot be judged); never overrides a process proven to be the worker's",
    )
    r.add_argument(
        "--purge-transcript",
        action="store_true",
        help="also delete the worker's own Claude transcript <session_id>.jsonl, its <session_id>/ directory and "
        "the emptied project folder (decision 501); turn logs stay",
    )
    dc = sub.add_parser(
        "drain-clear",
        help="PM only (review 10): archive an agy worker's drain ledgers after proving that no process of an "
        "unverified launch survives (its launcher and its child PID or POSIX group are gone); refuses otherwise",
    )
    dc.add_argument("--name", required=True)
    dc.add_argument("--reason", required=True, help="why the host was judged clean (archived)")
    dc.add_argument(
        "--unreadable",
        action="store_true",
        help="reviews 11-12: also archive a ledger that does not parse or has an old format; only after a reboot "
        "since its last write (no process of before a reboot runs)",
    )
    ar = sub.add_parser(
        "acl-recover",
        help="PM only (T-AGYDENY review 1): undo an agy worktree ACL grant a killed host left, from its write-ahead "
        "record, and verify the DACL equals the recorded before DACL; refuses (record kept) otherwise",
    )
    ar.add_argument(
        "--workspace", required=True, help="the agy worktree (a direct child of .tmp/worktrees)"
    )
    a = ap.parse_args()
    if a.cmd == "acl-recover":
        backend = sibling("agy_backend")
        # review 2 P2: absolute but never resolved, so a linked or junctioned worktree is refused, not followed
        note = backend.recover_turn_acl(
            ROOT, backend.load_agy_config(), Path(os.path.abspath(a.workspace))
        )
        print(note or f"no ACL record for {a.workspace}; nothing to recover")
        return 0
    if a.cmd == "drain-clear":
        with RegistryLock():
            entry = load().get(a.name)
            booted = boot_time()
            # review 13 (P3): a registry entry that is no object cannot be judged
            if entry is not None and not isinstance(entry, dict):
                raise SystemExit(f"worker {a.name}: the registry entry is damaged; nothing cleared")
            if isinstance(entry, dict):
                drain_clear_registry_gate(a.name, entry, booted)
            archive = sibling("agy_backend").clear_drain(
                JOBS / a.name, a.reason, unreadable=a.unreadable, booted=booted
            )
        if archive is None:
            print(f"worker {a.name}: no job folder, so no drain ledger; nothing to clear")
        else:
            print(f"worker {a.name}: drain ledgers archived in {archive}")
        return 0
    if a.cmd in ("start", "send") and a.timeout_minutes is not None and a.timeout_minutes <= 0:
        ap.error("--timeout-minutes must be positive")
    codex_start: dict[str, Any] | None = None
    agy_start: dict[str, Any] | None = None
    if a.cmd == "start":
        if (a.agy_config or a.tests_file or a.matrix_bootstrap) and a.backend != "agy":
            ap.error("--agy-config, --tests-file and --matrix-bootstrap need --backend agy")
        agy_tests = load_tests_file(a.tests_file) if a.tests_file else None
        if a.backend == "codex":
            codex_start = codex_start_fields(ap, a)
        elif a.backend == "agy":
            agy_start = agy_start_fields(ap, a)
        else:
            apply_profile(ap, a)

    if a.cmd == "status":
        rows = status_rows(a.all)
        if a.json:
            print(json.dumps(rows))
            return 0
        for row in rows:
            print(format_row(row))
        hidden = 0 if a.all else sum(1 for w in load().values() if w.get("status") == "retired")
        if hidden:
            print(f"({hidden} retired workers hidden; --all lists them)")
        return 0
    if a.cmd == "retire":
        with RegistryLock():
            data = load()
            entry = data.get(a.name)
            if not isinstance(entry, dict):
                raise SystemExit(f"worker {a.name} is not registered")
            running = live_processes(entry)
            if running:
                raise SystemExit(
                    f"worker {a.name} still runs ({', '.join(running)}); stop its process tree first"
                )
            if (
                entry.get("status") == "busy"
                and not as_pid(entry.get("launcher_pid"))
                and not a.force
            ):
                raise SystemExit(
                    f"worker {a.name} is busy and recorded no PID, so it cannot be judged; use --force once you "
                    "verified that nothing runs"
                )
            unverified = recorded_processes(entry, UNKNOWN)
            if unverified and not a.force:
                raise SystemExit(unverifiable_message(a.name, unverified))
            # review 10 (c): an unverified drain ledger is cleared only by `drain-clear` (never by --force)
            if entry.get("backend") == "agy":
                # review 11 F3: the worker's own workspace, so a ledger of another worker on it blocks too
                # (`agy_retire_cleanup` cleans scratch in that worktree)
                blocked = sibling("agy_backend").drain_blocker(
                    JOBS / a.name, (entry.get("agy") or {}).get("workspace")
                )
                if blocked is not None:
                    # review 12 (Sonnet P3): name the job folder that holds the blocking ledger
                    folder, why = blocked
                    hint = (
                        f"run `drain-clear --name {folder} --reason ...` first"
                        if folder
                        else "fix the jobs folder first"
                    )
                    raise SystemExit(f"worker {a.name}: {why}; check the host, then {hint}")
            entry["status"] = "retired"
            for key in (*PROCESS_KEYS, "current_log"):
                entry.pop(key, None)
            save(data)
            failed: list[str] = []
            if entry.get("backend") == "codex":
                # Host-side cleanup of the worker's own scratch directory (Codex cannot delete what it created there).
                problem = sibling("codex_backend").stored_codex_problem(entry.get("codex"))
                if problem:
                    print(
                        f"worker {a.name} retired; incompatible stored configuration ({problem}); cleanup skipped"
                    )
                else:
                    failed += isolated_step(
                        failed,
                        "scratch cleanup",
                        entry["codex"].get("scratch"),
                        lambda _removed: clean_scratch(
                            entry["codex"], str(entry["cwd"]), drop_directory=True
                        ),
                    )
            if entry.get("backend") == "agy":
                failed += agy_retire_cleanup(entry, a.purge_transcript, a.name)
            elif a.purge_transcript:
                mark = len(
                    failed
                )  # "no ... found" is printed only when the step recorded no failure
                if entry.get("backend") == "codex":
                    thread = entry.get("thread_id")
                    deleted = (
                        isolated_step(
                            failed,
                            "Codex session purge",
                            Path(entry["codex"]["home"]) / "sessions",
                            lambda removed: sibling("codex_backend").purge_session(
                                Path(entry["codex"]["home"]), thread, failed, removed
                            ),
                        )
                        if thread and not problem
                        else []
                    )
                    if problem:
                        print("Codex session purge skipped: incompatible stored configuration")
                    else:
                        print_purge_result(
                            deleted, len(failed) > mark, "no Codex session file found"
                        )
                else:
                    deleted = isolated_step(
                        failed,
                        "transcript purge",
                        CLAUDE_PROJECTS,
                        lambda removed: purge_transcript(
                            str(entry.get("session_id", "")), failed=failed, removed=removed
                        ),
                    )
                    print_purge_result(deleted, len(failed) > mark, "no transcript found")
            if failed:
                print("\n".join(f"NOT removed {line}" for line in failed))
                print(f"worker {a.name} is retired; {len(failed)} path(s) could not be removed")
                return 1
        return 0

    if a.cmd == "notify":
        return notify(a.name, Path(a.message_file).read_text(encoding="utf-8-sig"))

    message = Path(a.message_file).read_text(encoding="utf-8-sig")
    lint_gate(a.cmd, a.name, message, a.lint_waive)
    # review 11 F2: an agy start or send first passes every availability check and claims the worker `busy`
    # (launcher PID and creation time) under RegistryLock, and only then runs `agy_gates`, whose admission ledger
    # and queries so never run twice at once or beside a live turn of the worker; a gate failure marks it `error`.
    # Other backends keep their gates before the lock (the Codex check spawns a process).
    known = load().get(a.name) if a.cmd == "send" else None
    agy_turn = agy_start is not None or (isinstance(known, dict) and known.get("backend") == "agy")
    if not agy_turn and getattr(a, "matrix_bootstrap", False):
        raise SystemExit("--matrix-bootstrap applies only to a live agy worker")
    if agy_start is not None:
        a.new_session = str(uuid.uuid4())
    usage_settings = None if agy_turn else turn_usage_settings(a, codex_start)
    with RegistryLock():
        data = load()
        if a.cmd == "start":
            old = data.get(a.name)
            if isinstance(old, dict):
                if old.get("status") != "retired":
                    raise SystemExit(f"worker {a.name} exists; retire it first")
                running = live_processes(old)
                if running:
                    raise SystemExit(
                        f"a process of the retired worker {a.name} still runs ({', '.join(running)}): "
                        "the name cannot be reused until it ends"
                    )
                unverified = recorded_processes(old, UNKNOWN)
                if unverified:
                    raise SystemExit(unverifiable_message(a.name, unverified))
            cwd = Path(a.cwd).resolve()
            if not cwd.is_relative_to(ROOT):
                raise SystemExit("cwd must be inside the project root")
            worktrees = (ROOT / guard_config()["git_guard"]["worktrees_dir"]).resolve()
            task_file = validate_task_file(a.task_file, cwd, worktrees)
            if a.git_guard == "merge":
                if a.tool_guard != "on":
                    raise SystemExit("--git-guard merge needs --tool-guard on")
                if not cwd.is_relative_to(worktrees) or cwd == worktrees:
                    raise SystemExit(
                        f"--git-guard merge needs --cwd inside a worktree under {worktrees}"
                    )
            if agy_start is not None:
                # A fresh binding: no conversation id until the first turn reports one.
                data[a.name] = {
                    "backend": "agy",
                    "session_id": a.new_session,
                    "model": agy_start["model"],
                    "effort": sibling("agy_backend").effort_of(agy_start["model"]),
                    "cwd": str(cwd),
                    "created": now(),
                    "turns": 0,
                    "profile": a.profile,
                    "timeout_minutes": agy_start["timeout_minutes"],
                    "autocompact_window": None,
                    "hooks": {"ctx_nudge": "off", "loop_window": 0, "task_file": task_file},
                    "agy": agy_start,
                    "tests": agy_tests,
                }
                if a.matrix_bootstrap:
                    data[a.name]["matrix_bootstrap"] = True
            elif codex_start is not None:
                # A fresh binding: new registry id, no thread id until the first turn reports one (a retired name
                # restarted never resumes its predecessor's thread).
                data[a.name] = {
                    "backend": "codex",
                    "session_id": str(uuid.uuid4()),
                    "thread_id": None,
                    "model": codex_start["model"],
                    "effort": codex_start["effort"],
                    "cwd": str(cwd),
                    "created": now(),
                    "turns": 0,
                    "profile": a.profile,
                    "timeout_minutes": codex_start["codex"]["timeout_minutes"],
                    "autocompact_window": None,
                    "hooks": {"ctx_nudge": "off", "loop_window": 0, "task_file": task_file},
                    "codex": codex_start["codex"],
                }
            else:
                data[a.name] = claude_entry(a, cwd, task_file)
        else:
            w = data.get(a.name)
            if not w or w["status"] == "retired":
                raise SystemExit(f"worker {a.name} is not available")
            if w.get("backend") == "codex":
                sibling("codex_backend").require_worker(w)
            if w.get("backend") == "agy":
                sibling("agy_backend").require_worker(w)
                if not w["agy"].get("conversation_id"):
                    raise SystemExit(
                        f"worker {a.name} recorded no conversation id: not resumable; retire it"
                    )
                if a.effort:
                    raise SystemExit(
                        "--effort does not apply to agy workers: the model id carries the effort"
                    )
            running = live_processes(w)
            if running:
                raise SystemExit(
                    f"worker {a.name} is not available: {', '.join(running)} still runs"
                )
            unverified = recorded_processes(w, UNKNOWN)
            if unverified and not a.pid_checked:
                raise SystemExit(unverifiable_message(a.name, unverified))
            if w["status"] == "busy":
                pid = as_pid(w.get("launcher_pid"))
                if not pid:
                    raise SystemExit(f"worker {a.name} is not available")
                # The launcher and its child are gone without recording the end of the turn: resumable.
                print(f"WARNING: {a.name} was busy but its launcher (pid {pid}) is gone; resuming")
            if a.effort:
                w["effort"] = (
                    sibling("codex_backend").validate_effort("--effort", a.effort)
                    if w.get("backend") == "codex"
                    else a.effort
                )
            ttl_minutes = 60 if w.get("cache_ttl", "1h") == "1h" else 5
            if w.get("last_used") and w.get("backend") not in ("codex", "agy"):
                idle_minutes = (
                    dt.datetime.now() - dt.datetime.fromisoformat(w["last_used"])
                ).total_seconds() / 60
                if idle_minutes > ttl_minutes:
                    # The cache expired: resuming rewrites the whole context at the write
                    # price. A fresh worker with a short handoff is usually cheaper.
                    print(
                        f"WARNING: {a.name} idle {idle_minutes:.0f} min > TTL {ttl_minutes} min; "
                        f"resume rewrites about {w.get('context_tokens')} tokens"
                    )
        w = data[a.name]
        if (w.get("backend") == "agy") != agy_turn:
            raise SystemExit(
                f"worker {a.name} changed its backend during the admission; nothing started"
            )
        if w.get("backend") == "agy":
            limit = sibling("agy_backend").load_agy_config(Path(w["agy"]["config_path"]))[
                "max_concurrent_jobs"
            ]
            if agy_busy_elsewhere(data, a.name) >= limit:
                if a.cmd == "start":
                    del data[a.name]
                raise SystemExit(
                    f"{limit} agy job(s) already run (agy.max_concurrent_jobs, decision 484); wait"
                )
        log_number = next_log_number(JOBS / a.name, w.get("turns", 0))
        for key in (
            PROCESS_KEYS
        ):  # none of the previous turn's processes runs (checked above): drop stale identities
            w.pop(key, None)
        w.update(
            status="busy",
            label=a.label or w.get("label", ""),
            last_used=now(),
            launcher_pid=os.getpid(),
            current_log=f"{log_number:03d}.jsonl",
        )
        launcher_created = own_start(os.getpid())
        if launcher_created is not None:
            w["launcher_created"] = launcher_created
        save(data)
    admitted_version: dict[str, Any] = {}
    if agy_turn:
        try:
            admitted = agy_gates(a, agy_start)
        except BaseException:
            mark_error(a.name, "error refused", w["session_id"])
            raise
        if admitted is not None:
            usage_settings = admitted["usage"]
            admitted_version = {"_agy_version": admitted["agy_version"]}  # transient, never stored
    timeout = (
        a.timeout_minutes
        if a.timeout_minutes is not None
        else w.get("timeout_minutes", DEFAULT_TIMEOUT_MINUTES)
    )
    return run_turn(
        a.name,
        {**w, "_usage": usage_settings, **admitted_version},
        message,
        resume=a.cmd == "send",
        timeout_minutes=timeout,
        log_number=log_number,
    )


def claude_entry(a: argparse.Namespace, cwd: Path, task_file: str | None) -> dict[str, Any]:
    """Registry entry of a new Claude worker (validates the window and nudge, and that the hook interpreter exists)."""
    entry: dict[str, Any] = {
        "session_id": str(uuid.uuid4()),
        "model": a.model,
        "effort": a.effort,
        "cwd": str(cwd),
        "created": now(),
        "turns": 0,
        "cache_ttl": a.cache_ttl,
        "profile": a.profile,
        "mcp": a.mcp,
        "advisor": None if a.advisor == "off" else a.advisor,
        "hooks": {
            "process_guard": a.process_guard == "on",
            "ctx_nudge": validate_ctx_nudge(a.ctx_nudge),
            "loop_window": max(0, a.loop_warning),
            "tool_guard": a.tool_guard == "on",
            "git_guard": a.git_guard,
            "task_file": task_file,
        },
    }
    window = validate_autocompact_window(a.autocompact_window)
    problem = nudge_window_error(entry["hooks"]["ctx_nudge"], window)
    if problem:
        raise SystemExit(problem)
    entry["autocompact_window"] = window
    venv_python()  # fail at start, not at the first turn, when the interpreter for the hooks is missing
    return entry


# Start flags that only mean something to a Claude worker (value: the argparse default); a Codex worker refuses them.
CLAUDE_ONLY_FLAGS = (
    ("cache_ttl", None),
    ("ctx_nudge", None),
    ("autocompact_window", None),
    ("mcp", "default"),
    ("advisor", "off"),
    ("git_guard", "readonly"),
)


def codex_start_fields(ap: argparse.ArgumentParser, a: argparse.Namespace) -> dict[str, Any]:
    """Validated settings of a new Codex worker (`start --backend codex`): the role of codex_profiles.json, explicit
    --model/--effort/--timeout-minutes flags on top, resolved to absolute paths. Refuses what a Codex worker cannot honour."""
    backend = sibling("codex_backend")
    for attr, default in CLAUDE_ONLY_FLAGS:
        if getattr(a, attr) != default:
            ap.error(
                f"--{attr.replace('_', '-')} applies to claude workers only (Codex has no such mechanism)"
            )
    if not a.profile:
        ap.error("--backend codex needs --profile <role of codex_profiles.json>")
    config_path = Path(a.codex_config).resolve() if a.codex_config else None
    cfg = backend.load_codex_config(config_path)
    cwd = Path(a.cwd).resolve()
    if not cwd.is_relative_to(ROOT):
        raise SystemExit("cwd must be inside the project root")
    given = {"model": a.model, "effort": a.effort, "timeout_minutes": a.timeout_minutes}
    overrides = {key: value for key, value in given.items() if value is not None}
    cx, model, effort = backend.resolve_worker(
        cfg, a.profile, ROOT, cwd, a.name, config_path, os.environ, overrides
    )
    return {"codex": cx, "model": model, "effort": effort, "usage": cfg["usage"], "cwd": cwd}


def codex_gates(worker: dict[str, Any]) -> None:
    """Refusals before any registry change or process: files exist, the secrets deny is proven (fail closed)."""
    backend = sibling("codex_backend")
    backend.require_worker(worker)
    backend.preflight(worker["codex"], ROOT)
    env = backend.child_env(worker, os.environ, ROOT)
    try:
        backend.hook_module().check_version(worker["codex"], env)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    backend.startup_check(worker, ROOT, env)


def agy_start_fields(ap: argparse.ArgumentParser, a: argparse.Namespace) -> dict[str, Any]:
    """Validated `agy` block of a new agy worker: a role of agy_profiles.json, --model/--timeout-minutes on top."""
    backend = sibling("agy_backend")
    for attr, default in (*CLAUDE_ONLY_FLAGS, ("codex_config", None)):
        if getattr(a, attr) != default:
            ap.error(f"--{attr.replace('_', '-')} does not apply to agy workers")
    if a.effort:
        ap.error("--effort does not apply to agy workers: the model id carries the effort")
    if not a.profile:
        ap.error("--backend agy needs --profile <role of agy_profiles.json>")
    config_path = Path(a.agy_config).resolve() if a.agy_config else None
    cwd = Path(a.cwd).resolve()
    if config_path is not None and config_path.is_relative_to(cwd):
        # every turn reloads the profile: inside the workspace the builder could rewrite it (G3)
        raise SystemExit(f"--agy-config {config_path} lies inside the workspace {cwd}")
    cfg = backend.load_agy_config(config_path)
    overrides = {"model": a.model, "timeout_minutes": a.timeout_minutes}
    fields = dict(backend.resolve_worker(cfg, a.profile, cwd, config_path, agy_cli(), overrides))
    tools = fields["tools"]
    if (tools["write_file"] or tools["edit_file"]) and not a.tests_file:
        # a builder's edits are only ever followed by the PM's test set in the sandbox (F1)
        raise SystemExit(
            f"--profile {a.profile} edits files: start it with --tests-file (the PM's test set)"
        )
    return fields


def run_adoption(
    backend: Any, cfg: dict[str, Any], worker: dict[str, Any], name: str, runner: Any = None
) -> None:
    """Decision 687, T-AGYFAST (decision 727): adopt the installed agy, one adoption at a time. Under the adoption
    lock (beside `agy.adoption_record`; a start waits at most `agy.adopt_lock_wait_seconds`, then is refused) the
    record is read again: a binary another start adopted meanwhile returns at once; a binary whose adoption was
    refused under the current tool bytes is refused again without a probe; otherwise `probe_adoption` runs once and
    any failure (a refused cell, an error, the timeout) is written to the refusal record before the turn is refused,
    naming the version and the failing probe cells. A refused or unknown version never runs."""
    ws = Path(worker["agy"]["workspace"])
    exe = Path(worker["agy"]["exe"])
    wait = cfg["adopt_lock_wait_seconds"]
    what = f"agy adoption lock (another start is adopting; waited agy.adopt_lock_wait_seconds = {wait} s)"
    with RegistryLock(backend.adoption_lock_path(cfg, ROOT), wait, what):
        binary = backend._sha256(exe)
        adopted = any(e["agy_sha256"] == binary for e in backend.load_adoption(cfg, ROOT, ws))
        if adopted and backend.pins_drift(cfg, ROOT, ws) == []:
            print(f"agy binary {binary[:12]} is already adopted (no probe)", file=sys.stderr)
            return
        refused = backend.recorded_refusal(cfg, ROOT, worker, binary)
        if refused is not None:
            raise SystemExit(
                f"agy {refused['version']} (binary {binary[:12]}) is refused: its adoption probe failed at "
                f"{refused['refused_at']} and agy stays off until a newer agy version passes adoption or our guard "
                f"or worker code changes (decision 727; record {backend.refusal_path(cfg, ROOT)}, the PM tells the "
                f"user):\n{refused['reason']}"
            )
        reason = probe_adoption(backend, cfg, worker, name, runner)
        if reason is None:
            return
        try:
            version = backend.query_version(
                str(exe),
                cfg["version_timeout_seconds"],
                runner=backend.query_runner(JOBS),
                cwd=ROOT,
                env=backend.child_env(os.environ, cfg["env_allow"], ws),
            )
        except (OSError, subprocess.SubprocessError):
            version = None
        version = version or "unknown"
        record = backend.write_refusal(cfg, ROOT, worker, version, binary, reason)
        raise SystemExit(
            f"agy {version} (binary {binary[:12]}) is refused: agy version adoption {reason}\nagy stays off until "
            f"a newer agy version passes adoption (decision 727; recorded in {record}, the PM tells the user)"
        )


def probe_adoption(
    backend: Any, cfg: dict[str, Any], worker: dict[str, Any], name: str, runner: Any = None
) -> str | None:
    """Decision 687: run `agy_probe.py adopt` for the installed agy, contained and bounded by
    `agy.adopt_timeout_seconds` (a timeout ends the whole process tree, agy included). Returns None when the adoption
    succeeded, else the refusal (the probe's exit and output tail naming the failing cells, a launch error, or the
    timeout). `runner` is a test seam (default: the contained `query_runner`)."""
    scratch = ROOT / ".tmp" / "agy-adopt" / f"{name}-{int(time.time())}"
    argv = [
        sys.executable,
        "-B",
        "-I",
        str(Path(__file__).resolve().parent / "agy_probe.py"),
        "adopt",
        "--dir",
        str(scratch),
        "--workspace",
        str(worker["agy"]["workspace"]),
        "--config",
        str(worker["agy"]["config_path"]),
    ]
    run = runner if runner is not None else backend.query_runner(JOBS)
    print("agy version differs from the pin: adopting it (decision 687) ...", file=sys.stderr)
    try:
        done = run(argv, cwd=str(ROOT), env=dict(os.environ), timeout=cfg["adopt_timeout_seconds"])
    except subprocess.TimeoutExpired:
        # T-AGYFAST: a timeout is a refusal (decision 727), never a pass
        return f"timed out after {cfg['adopt_timeout_seconds']} s (agy.adopt_timeout_seconds)"
    except (OSError, subprocess.SubprocessError) as exc:
        return f"probe failed to run ({type(exc).__name__}: {exc})"
    tail = (done.stdout or "")[-1500:]
    if done.returncode != 0:
        return f"refused (exit {done.returncode}):\n{tail}"
    print(tail, file=sys.stderr)
    return None


def run_smoke(
    backend: Any,
    cfg: dict[str, Any],
    worker: dict[str, Any],
    name: str,
    why: str,
    runner: Any = None,
) -> None:
    """T-AGYFIX: run `agy_probe.py smoke` for the worker's role (the live-matrix record drifted only by the agy
    version, binary, pins or a bound tool file), contained and bounded by `agy.adopt_timeout_seconds`. Returns when
    every smoke case passed; a failed case, a failure or the timeout raises SystemExit naming it, so the turn is
    refused. `runner` is a test seam (default: the contained `query_runner`)."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    role = worker["agy"]["role"]
    argv = [
        sys.executable,
        "-B",
        "-I",
        str(Path(__file__).resolve().parent / "agy_probe.py"),
        "smoke",
        "--dir",
        str(ROOT / ".tmp" / "agy-smoke" / f"{name}-{stamp}"),
        "--evidence",
        str(ROOT / backend.EVIDENCE_DIR / "agy-smoke" / f"{role}-{name}-{stamp}"),
        "--workspace",
        str(worker["agy"]["workspace"]),
        "--role",
        role,
        "--config",
        str(worker["agy"]["config_path"]),
    ]
    run = runner if runner is not None else backend.query_runner(JOBS)
    print(f"agy matrix record drifted ({why}): running the smoke (T-AGYFIX) ...", file=sys.stderr)
    try:
        done = run(argv, cwd=str(ROOT), env=dict(os.environ), timeout=cfg["adopt_timeout_seconds"])
    except subprocess.TimeoutExpired:
        raise SystemExit(
            f"agy smoke timed out after {cfg['adopt_timeout_seconds']} s (agy.adopt_timeout_seconds): the turn is "
            "refused"
        ) from None
    tail = (done.stdout or "")[-1500:]
    if done.returncode != 0:
        raise SystemExit(f"agy smoke refused (exit {done.returncode}):\n{tail}")
    print(tail, file=sys.stderr)


def agy_record_gate(
    backend: Any,
    cfg: dict[str, Any],
    worker: dict[str, Any],
    name: str,
    check: Any,
    smoke: Callable[..., None] | None = None,
) -> None:
    """`turn_gate`, and on a drifted record without a current smoke (`SmokeNeeded`, T-AGYFIX): the version gate first
    (an unadopted version is adopted or refused, decision 687), the smoke, then `turn_gate` once more; its refusal
    (a failed smoke case included) refuses the turn. A read-only role returns from `turn_gate` before any record
    check, so a review turn never runs a smoke."""
    try:
        backend.turn_gate(ROOT, cfg, worker, backend.query_runner(JOBS), check=check)
        return
    except backend.SmokeNeeded as need:
        why = str(need)
    env = backend.child_env(os.environ, cfg["env_allow"], Path(worker["agy"]["workspace"]))
    agy_version_gate(backend, cfg, worker, name, env)
    # looked up at call time (None = `run_smoke`), so a labelled test double replaces it module-wide
    (smoke or run_smoke)(backend, cfg, worker, name, why)
    backend.turn_gate(ROOT, cfg, worker, backend.query_runner(JOBS), check=check)


def agy_version_gate(
    backend: Any,
    cfg: dict[str, Any],
    worker: dict[str, Any],
    name: str,
    env: dict[str, str],
    adopt: Callable[..., None] = run_adoption,
) -> dict[str, Any]:
    """The version check of an agy turn (decision 687). Returns the config the turn runs on: `cfg` when the installed
    agy is `agy.tested_version`, else `cfg` with the adopted version and its measured hook row (adopting first when the
    record does not hold it for this binary). A version that cannot be adopted refuses the turn."""
    runner = backend.query_runner(JOBS)
    exe, timeout = worker["agy"]["exe"], cfg["version_timeout_seconds"]
    try:
        backend.check_version(exe, cfg["tested_version"], timeout, runner=runner, cwd=ROOT, env=env)
        return cfg
    except backend.VersionMismatch as mismatch:
        installed = mismatch.installed
        if installed is None:  # the query failed: nothing to adopt
            raise
    try:
        return backend.adopted_config(cfg, ROOT, worker, installed)
    except SystemExit:
        adopt(backend, cfg, worker, name)
    return backend.adopted_config(cfg, ROOT, worker, installed)


def agy_gates(a: argparse.Namespace, agy_start: dict[str, Any] | None) -> dict[str, Any] | None:
    """Refusals of an agy start or send, run after `main` claimed the worker `busy` (review 11 F2; a refusal marks
    it `error refused`): the stop file (decision 484), the tested CLI version, a clean workspace. Returns
    {"usage": the ledger settings (the tracked `usage` block), "agy_version": the verified `tested_version`}, or None
    for other workers."""
    backend = sibling("agy_backend")
    bootstrap = bool(getattr(a, "matrix_bootstrap", False))
    if agy_start is not None:
        tests = load_tests_file(a.tests_file) if getattr(a, "tests_file", None) else None
        worker: dict[str, Any] = {"agy": agy_start, "tests": tests}
        if bootstrap:
            worker["matrix_bootstrap"] = True
    else:
        entry = load().get(a.name) if a.cmd == "send" else None
        if (
            not isinstance(entry, dict)
            or entry.get("backend") != "agy"
            or entry.get("status") == "retired"
        ):
            if bootstrap:
                raise SystemExit("--matrix-bootstrap applies only to a live agy worker")
            return None
        backend.require_worker(entry)
        worker = entry
        # T-AGYMATRIX bootstrap: the mode is fixed at start; a send neither drops nor adds it
        if (entry.get("matrix_bootstrap") is True) != bootstrap:
            raise SystemExit(
                f"worker {a.name}: "
                + (
                    "a matrix-bootstrap worker is sent only with --matrix-bootstrap"
                    if not bootstrap
                    else "--matrix-bootstrap applies only to a worker started with it"
                )
            )
        # DR4-F1: no send after an unverified drain of the last turn or test step (a survivor may still write)
        backend.refuse_after_drain(worker, JOBS / a.name)
    cfg = backend.load_agy_config(Path(worker["agy"]["config_path"]))
    if bootstrap:
        # process-free admission first: no agy process starts for a wrong name or role (the profile's role list is
        # checked here too, decision 687 item f; `turn_gate` checks it again on every bootstrap turn)
        backend.bootstrap_admit(a.name, worker["agy"]["role"], cfg["matrix_bootstrap_roles"])
    backend.check_stop(ROOT)
    # decision 687: an agy binary that changed since the pins were measured (an auto-update) is adopted before the
    # pins load below (`preflight` refuses a stale pin); only the agy pin may be repaired this way
    if backend.pins_drift(cfg, ROOT, Path(worker["agy"]["workspace"])) == ["agy"]:
        run_adoption(backend, cfg, worker, a.name)
    # PM custody and workspace admission first (the pins included, every role), then the builder gate: platform,
    # test set on every turn (an entry from before F1 included) and a passing live matrix (F1, R2-1, R2-2). Only
    # then does anything start: the version query runs the agy pin in the root with the pinned env (D16, L6).
    backend.preflight(worker, ROOT, JOBS, cfg)
    # review 10 (b): a `start` passes the same gate as `send` (any unverified launch of this name, an earlier
    # worker's included, or of another worker on this worktree refuses); `send` ran `refuse_after_drain` above
    if a.cmd == "start":
        blocked = backend.drain_problem(JOBS / a.name, worker["agy"]["workspace"])
        if blocked is not None:
            raise SystemExit(f"agy start refused: {blocked} (the PM clears it with drain-clear)")
    # fix round 5: the admission's queries run before a turn number exists, so they record into the job folder's
    # admission ledger. Review 10 (a): `begin_ledger` never replaces one that holds an unverified launch
    (JOBS / a.name).mkdir(parents=True, exist_ok=True)
    ledger = backend.begin_ledger(
        JOBS / a.name / backend.ADMISSION_LEDGER,
        backend.ADMISSION_SCOPE,
        # review 10 F1: a new worker's session id is made before the admission (`main`)
        session=str(worker.get("session_id") or getattr(a, "new_session", "")),
        workspace=worker["agy"]["workspace"],
        carry=a.cmd == "send",
    )
    try:
        # every version query runs contained (code review 1 F6); its capture files live under the jobs folder
        # T-AGYFIX: a record drifted only by a version bump or a tooling edit is re-bound by the smoke first
        agy_record_gate(backend, cfg, worker, a.name, matrix_gate_check(a.name, worker, backend))
        # code review 2 (P3): the turn's pinned env, workspace PATH items dropped
        env = backend.child_env(os.environ, cfg["env_allow"], Path(worker["agy"]["workspace"]))
        cfg = agy_version_gate(backend, cfg, worker, a.name, env)
    finally:
        backend.end_ledger(ledger)
    try:
        usage = dict(sibling("codex_backend").load_usage_settings(None))
    except SystemExit as exc:
        print(f"WARNING: no ledger for this turn ({exc})", file=sys.stderr)
        usage = {}
    # fix round 1 F3: the version `check_version` just verified, from this config snapshot; the turn binds its policy
    # to it (`_agy_turn`), so a profile pin changed after this point is refused, never written unverified
    return {"usage": usage, "agy_version": cfg["tested_version"]}


def agy_clean_test_scratch(
    name: str,
    worker: dict[str, Any],
    drop: bool,
    captured: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Empty (retire: remove) the marked Codex scratch folder of a builder's test runs (G5); `clean_scratch`
    never deletes an unmarked, linked or foreign folder. Returns what was not removed. After a test run,
    `captured` holds the runner the run used and its scratch folder identity: exactly that folder is cleaned, and
    a folder replaced since is reported and left (R3-6). Retire (no capture) resolves the runner once."""
    backend = sibling("agy_backend")
    wt = worker["agy"]["workspace"]
    if captured is not None:
        if not captured:
            return []  # the run created no scratch folder
        entry = captured[-1]
        cx, ident = entry["cx"], entry["identity"]
        failed: list[str] = []
        if ident is None or backend._identity(Path(cx["scratch"])) != tuple(ident):
            failed.append(
                f"test scratch {cx['scratch']} changed identity since the test run (left)"
            )
        else:
            failed += [f"test scratch: {p}" for p in clean_scratch(cx, wt, drop_directory=drop)]
        # T-AGYTMP: the runner TEMP outside the worktree, removed after every run
        if "test_tmp" in entry:
            failed += agy_clean_test_tmp(Path(entry["test_tmp"]), name, entry["test_tmp_identity"])
        return failed
    try:
        cfg = backend.load_agy_config(Path(worker["agy"]["config_path"]))
    except (SystemExit, OSError, ValueError) as exc:
        return [f"test scratch not cleaned: {exc}"]
    # T-AGYTMP: retire removes the runner TEMP even when the runner no longer resolves
    failed = agy_clean_test_tmp(backend.test_tmp_path(cfg, ROOT, name), name, None)
    try:
        cx = backend.resolve_test_runner(cfg, ROOT, Path(wt), name, os.environ)
    except (SystemExit, OSError, ValueError) as exc:
        return [*failed, f"test scratch not cleaned: {exc}"]
    if not Path(cx["scratch"]).exists():
        return failed
    return [*failed, *(f"test scratch: {p}" for p in clean_scratch(cx, wt, drop_directory=drop))]


def agy_clean_test_tmp(tmp: Path, name: str, identity: Any) -> list[str]:
    """T-AGYTMP: remove the runner's TEMP leaf `tmp` and its marked `<id>` folder (the marked base stays). Only a
    folder this host created and marked for `agy-test-<name>` (`agy_backend.test_tmp_problem`); a link, a foreign
    or unmarked folder, or a leaf whose identity changed since the run (`identity`, None on retire) is reported and
    left, never followed. Returns what was not removed."""
    backend = sibling("agy_backend")
    job = tmp.parent
    problem = backend.test_tmp_problem(job, name)
    if problem:
        return [f"test tmp: {problem}; not removed"]
    failed: list[str] = []
    try:
        if not os.path.lexists(job):
            return failed
        if os.path.lexists(tmp):
            now = backend._identity(tmp)
            if now is None or (identity is not None and now != tuple(identity)):
                return [
                    f"test tmp {tmp} was relinked or replaced since the test run (left, not followed)"
                ]
            remove_tree_no_follow(tmp, [], failed)
    except (OSError, RuntimeError) as exc:
        return [f"test tmp: {failure_line(tmp, exc)}"]
    if not failed:
        marker = job / backend.TEST_TMP_JOB_MARKER
        remove_entry(marker, marker.unlink, [], failed)
        remove_entry(job, job.rmdir, [], failed)
    return [f"test tmp: {p}" for p in failed]


def agy_retire_cleanup(entry: dict[str, Any], purge: bool, name: str = "") -> list[str]:
    """Retire of an agy worker: a leftover hook file or brief folder of an interrupted turn is reported (never
    deleted blindly: it may not be ours); the test runs' scratch folder is removed; with --purge-transcript the
    recorded conversation is deleted by exact id."""
    backend = sibling("agy_backend")
    failed: list[str] = []
    try:
        backend.require_worker(entry)
    except SystemExit as exc:
        print(f"agy cleanup skipped: {exc}")
        return failed
    if entry.get("tests"):
        failed += agy_clean_test_scratch(name, entry, drop=True)
    ws = Path(entry["agy"]["workspace"])
    for parts in (backend.HOOKS_FILE, backend.BRIEF_DIR):
        if os.path.lexists(ws.joinpath(*parts)):
            failed.append(
                f"{ws.joinpath(*parts)}: left by an interrupted turn; check and remove it by hand"
            )
    if purge:
        conversation = entry["agy"].get("conversation_id")
        if not conversation:
            print("no agy conversation recorded; nothing to purge")
            return failed
        out: list[str] = []
        code = backend.purge_conversation(conversation, entry.get("session_id", ""), out)
        print("\n".join(out))
        if code not in (0, 1):
            failed.append(f"agy conversation {conversation}: purge exit {code}")
    return failed


def turn_usage_settings(
    a: argparse.Namespace, codex_start: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Ledger settings of this turn, and the Codex gates (run before the registry lock: the check spawns a process).

    A Codex worker's settings come from its own config file and a refusal stops the turn. A Claude worker uses the
    tracked file's `usage` block; if that is unreadable the ledger is skipped with a warning (Claude turns still run)."""
    backend = sibling("codex_backend")
    if a.cmd == "start" and codex_start is not None:
        codex_gates(
            {
                "cwd": str(codex_start["cwd"]),
                "codex": codex_start["codex"],
                "model": codex_start["model"],
                "effort": codex_start["effort"],
            }
        )
        return dict(codex_start["usage"])
    entry = load().get(a.name) if a.cmd == "send" else None
    if (
        isinstance(entry, dict)
        and entry.get("backend") == "codex"
        and entry.get("status") != "retired"
    ):
        backend.require_worker(entry)
        if a.effort:
            entry = {**entry, "effort": backend.validate_effort("--effort", a.effort)}
        backend.require_thread(entry)
        codex_gates(entry)
        return dict(backend.load_usage_settings(Path(entry["codex"]["config_path"])))
    try:
        return dict(backend.load_usage_settings(None))
    except SystemExit as exc:
        print(f"WARNING: no ledger for this turn ({exc})", file=sys.stderr)
        return None


if __name__ == "__main__":
    sys.exit(main())
