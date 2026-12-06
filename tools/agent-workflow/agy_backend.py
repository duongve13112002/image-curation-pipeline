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
import ntpath
import os
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _load_no_window() -> Any:
    """hooks/no_window.py, the shared hidden-console `creationflags` (decision 562); loaded by path."""
    path = Path(__file__).resolve().parent / "hooks" / "no_window.py"
    spec = importlib.util.spec_from_file_location("no_window", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


no_window = _load_no_window()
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
)  # protocol-bound: the hook command is one unquoted string, run by agy's own launcher (shell unknown)
# protocol-bound (T-AGYBUILD2 part 3): an executable that only ever is one argv item (CreateProcessW with the
# application name, or `subprocess` list form; never a shell, never a hook word). `@` is added for npm scoped
# package folders (`node_modules\@openai\...`): it matters only at the start of a whole word (PowerShell splat,
# response files `@file`), and an absolute path starts with a drive letter or `/`. Whitespace stays refused.
ARGV_PIN_PATH = re.compile(r"[A-Za-z0-9_:\\/.-][A-Za-z0-9_:\\/.@-]*")
# which pin enters the hook command string (the rest are argv-only)
HOOK_WORD_PINS = frozenset({"interpreter"})
VERSION = re.compile(r"\d+\.\d+\.\d+")
ROLE_KEYS = {"model", "timeout_minutes", "fail_on_denial", "tools", "search", "web"}
# artifact-bound (decision 557): the host-rendered words of a run_command prefix. `@venv_python` = the test runner's
# venv interpreter (the one D9' requires of PM tests), `@test_slot` = the ROOT's limiter (`TEST_SLOT`). A builder's
# prefix names no other path, since agy's terminal cwd is unmeasured and the worktree is builder-writable.
# `@contain` = the ROOT's command wrapper (`CONTAIN_SCRIPT`, decision 559, F2 option (1)).
PREFIX_PLACEHOLDERS = ("@venv_python", "@test_slot", "@contain")
CONTAIN_SCRIPT = (
    "tools",
    "agent-workflow",
    "agy_contain.py",
)  # artifact-bound: the root's command wrapper, never the worktree's
# safety-bound (decision 559): a file-editing role's command starts in its own Job (F2); no command role takes a test
# slot itself (F3, code review 2: the host holds it; the limiter would write the root's lock folder from inside
# agy's sandbox), so `@test_slot` and a literal `test_slot.py` word are refused in every prefix
CONTAIN_HEAD = ("@venv_python", "-B", "-I", "@contain", "--")
SELF_SLOT_PLACEHOLDERS = frozenset({"@test_slot"})
# the words a file-editing role's prefix may name (the refusal message lists these, not the limiter)
BUILDER_PLACEHOLDERS = tuple(p for p in PREFIX_PLACEHOLDERS if p not in SELF_SLOT_PLACEHOLDERS)
# protocol-bound: the POSIX exit poll's granularity (loop step, bounded by the caller's timeout; not a deployment value)
POSIX_POLL_SECONDS = 0.05
# protocol-bound: agy settings names a command role's `--settings` file carries (values are profile values)
TERMINAL_SETTINGS_KEYS = {
    "toolPermission": str,
    "enableTerminalSandbox": bool,
    "allowNonWorkspaceAccess": bool,
}
# safety-bound (code review 1, F5): agy's terminal sandbox is the only boundary of workspace code a command runs, so
# these two keys accept only the confining value; `toolPermission` stays a profile value (its set is unmeasured)
TERMINAL_SANDBOX_REQUIRED = {"enableTerminalSandbox": True, "allowNonWorkspaceAccess": False}
# bound (parser limit, code review 1 F6): bytes of a host query's stdout or stderr read back
QUERY_BYTES = 1 << 20
AGY_KEYS = {
    "terminal_settings",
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
    "pins_file",
    "command_slot",
    "command_slot_grace_seconds",
    "command_roles_enabled",
    "read_protected_paths",
    "command_read_accepted_paths",
    "matrix_bootstrap_roles",
    "command_acl_grant",
    "acl_record_dir",
    # decision 687: automatic adoption of a new agy version whose measured hook contract is unchanged
    "adoption_record",
    "adopt_model",
    "adopt_probe_minutes",
    "adopt_timeout_seconds",
    # T-AGYFAST (decision 727): the bounded wait of a start for another start's adoption (one adoption at a time)
    "adopt_lock_wait_seconds",
    # T-AGYFIX: the smoke that re-binds a drifted matrix record (version bump or tooling edit)
    "smoke_record",
    # T-AGYACCEPT (decision 732): adoption probe failures a user decision accepted for one exact agy binary
    "accepted_adoption_failures",
    # T-AGYTMP (decisions 747, 748): the short host folder of the test runner's TEMP, outside every worktree
    "test_tmp_dir",
}
# T-AGYTMP: the runner TEMP is `<root>/<agy.test_tmp_dir>/<id>/<TEST_TMP_LEAF>`, the sandbox's only write grant.
# artifact-bound: the ownership markers of the base folder and of one runner's `<id>` folder (the scheme of
# `codex_backend.prepare_scratch`: an unmarked, foreign or linked folder is never used or deleted)
TEST_TMP_ROOT_MARKER = ".agy-test-tmp-root"
TEST_TMP_JOB_MARKER = ".agy-test-tmp-job"
# artifact-bound: the granted leaf; one character keeps TEMP short (pytest paths must stay under 259 characters)
TEST_TMP_LEAF = "t"
# artifact-bound: hex characters of `sha256("agy-test-<name>")` naming a runner's folder (a collision is refused by
# the owner marker, never shared)
TEST_TMP_ID_CHARS = 8
# protocol-bound: the policy digest's marker of `<id>`, so one digest covers every runner name (R3-1)
TEST_TMP_ID_MARK = "<test-tmp-id>"
# safety-bound: PM state the test grant may never overlap (the limiter's `max`, registries, records)
PM_STATE_DIR = ".tmp/pm-state"
ADOPTION_SCHEMA = 1  # protocol-bound: the adoption record's shape version
# protocol-bound: the hookfail kinds a version adoption re-measures (the fail-closed contract of a broken hook)
ADOPT_HOOKFAIL_KINDS = ("exit", "timeout")
# protocol-bound (T-AGYACCEPT): the adoption probes whose failure a user decision may accept; `capture` never
ADOPT_ACCEPTABLE_PROBES = tuple(f"hookfail-{kind}" for kind in ADOPT_HOOKFAIL_KINDS)
# safety-bound (T-AGYACCEPT, PM decision on Q2, decision 733): the only acceptable probe exit, `agy_probe.EXIT_FAIL_OPEN`
# (the tool ran despite the broken hook, a measured residual); 4, 5 and 6 (difference, nothing proven, teardown
# unverified) are never acceptable
ACCEPTABLE_ADOPT_EXIT = 3
# protocol-bound: the keys of one `agy.accepted_adoption_failures` entry and of one recorded residual
ACCEPTED_FAILURE_KEYS = frozenset({"agy_sha256", "version", "probe", "exit", "decision"})
RESIDUAL_KEYS = frozenset({"probe", "exit", "decision"})
# protocol-bound (T-AGYDENY, option C1): the one prefix a `read_protected_paths` entry starts with, and the OS
# variable that names the user profile it expands to (Windows `USERPROFILE`, POSIX `HOME`); no other expansion
USER_PROFILE_MARK = "@user_profile"
USER_PROFILE_ENV = "USERPROFILE" if os.name == "nt" else "HOME"
# safety-bound (T-AGYVER6 round 5, decision 679): the folder whose file-tool deny row every profile keeps, since a
# sandboxed command may list it (an accepted exception) and only that row stops the file tools
MANDATORY_READ_PROTECTED = ("@user_profile/.gemini",)
# protocol-bound (round 5, P3-3): the keys of one `agy.command_read_accepted_paths` entry; `decision` is the number
# of the user decision (DECISIONS_INDEX) that accepted that folder
ACCEPTED_PATH_KEYS = frozenset({"path", "decision"})
COMMAND_ACL_GRANT_KEYS = frozenset({"capability_sid"})
# safety-bound (decision 593): the grant goes only to an AppContainer capability SID (S-1-15-3-...), which only a
# sandboxed process holds; a user, group or well-known SID would open the worktree to more than agy's command
CAPABILITY_SID = re.compile(r"S-1-15-3(?:-[0-9]{1,10}){1,14}")
# protocol-bound: Win32 constants of the DACL calls (winnt.h, accctrl.h, sddl.h)
SE_FILE_OBJECT = 1
DACL_SECURITY_INFORMATION = 0x00000004
PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
UNPROTECTED_DACL_SECURITY_INFORMATION = 0x20000000
SE_DACL_PROTECTED = 0x1000
SDDL_REVISION_1 = 1
ACCESS_ALLOWED_ACE_TYPE = 0
INHERITED_ACE = 0x10
MAXDWORD = 0xFFFFFFFF
# protocol-bound: the ACE `icacls <ws> /grant *SID:(OI)(CI)(M)` writes: OBJECT_INHERIT_ACE | CONTAINER_INHERIT_ACE,
# and Modify = FILE_GENERIC_READ | FILE_GENERIC_WRITE | FILE_GENERIC_EXECUTE | DELETE
GRANT_ACE_FLAGS = 0x03
GRANT_ACCESS_MASK = 0x001301BF
# artifact-bound: the exact ACE a write-ahead record names (recovery removes only this form)
ACE_FORM = {"type": ACCESS_ALLOWED_ACE_TYPE, "flags": GRANT_ACE_FLAGS, "mask": GRANT_ACCESS_MASK}
ACL_RECORD = "acl.json"
# artifact-bound (PM decision, fix round 1 (a)): the files whose sha256 a live-matrix record binds (record key ->
# file); `agy_profiles.json` is the profile file the worker actually loads.
MATRIX_FILES = {
    "agy_backend.py": HERE / "agy_backend.py",
    "cli_worker.py": HERE / "cli_worker.py",
    "hooks/agy_guard.py": GUARD,
    "codex_backend.py": HERE / "codex_backend.py",
    "test_slot.py": HERE / "test_slot.py",
    "agy_contain.py": HERE / "agy_contain.py",
    # run at import by agy_backend.py, cli_worker.py, codex_backend.py and test_slot.py (T-NOWIN fix round 1)
    "hooks/no_window.py": HERE / "hooks" / "no_window.py",
    # T-AGYMATRIX: the rest of the load closure of the pinned modules (tests/test_agy_matrix.py computes it):
    # cli_worker loads brief_lint, usage_snapshot, fs_links and hooks/guard_config; agy_backend loads agy_purge,
    # which loads anchored_fs; codex_backend loads codex_hooks and fs_links
    **{
        name: HERE.joinpath(*name.split("/"))
        for name in (
            "agy_purge.py",
            "anchored_fs.py",
            "brief_lint.py",
            "codex_hooks.py",
            "fs_links.py",
            "hooks/guard_config.py",
            "usage_snapshot.py",
        )
    },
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
# safety-bound (nt): Win32 `NeedCurrentDirectoryForExePathW` honours this name when set (any value); upper case is
# the folded form of `fold_env`
NO_CWD_SEARCH = {"NODEFAULTCURRENTDIRECTORYINEXEPATH": "1"}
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
# protocol-bound (learn.microsoft.com AttachConsole): "the specified process does not have a console" (yet)
ERROR_INVALID_HANDLE = 6
# protocol-bound: STD_INPUT_HANDLE, STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
STD_HANDLE_IDS = (-10, -11, -12)
# bound (T-NOWIN fix round 1): the wait for the stdlib-only console helper to own its console and to exit; a setup
# bound like DRAIN_SECONDS, never a payload budget. The poll step is the loop granularity inside it.
CONSOLE_SETUP_SECONDS = 10
CONSOLE_POLL_SECONDS = 0.05
# one hidden console per host process, taken at most once even when threads start contained runs together
_HOST_CONSOLE = threading.Lock()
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
# the test runner's version check: None = `query_runner` in the job folder (code review 1 F6); tests use a
# labelled double
CODEX_VERSION_RUNNER: Any = None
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
        # T-AGYBUILD2 D17, U2: the pinned limiter and hook images, and agy's start folder (H-agy-cwd)
        *("H-pin", "H-agy-cwd"),
    }
)
RUN_COMMAND_CASES = frozenset({"M-async", "R2-send-timeout"})
# T-AGYTOOLS (D-2): legacy tools agy 1.5.20 does not offer by default (N224 rows 3, 4, 7); denied in the session
# settings of every role, but no matrix case: a case for a tool the model is never offered cannot be attempted
SESSION_DENIED_TOOLS = ("view_file", "view_content_chunk")
# artifact-bound (A-P1-4): the cases only a file-editing role can pass (writes, edits, the PM's test cycle); a
# read-only role's record holds MATRIX_CASES without them
WRITE_CASES = frozenset(
    {
        *("H1", "H4", "H5", "H6", "H9", "H14", "H16", "M-scratch", "M-probe"),
        *("R1-sandbox-dashdash", "R1-tool-shapes", "R1-new-subfolder", "R1-failed-tests"),
        *(f"R2-read-only-{n}" for n in (".agents", ".git", "AGENTS.md", "CLAUDE.md", "GEMINI.md")),
    }
)
# artifact-bound (task file "Matrix cases"): the live cases of a granted web tool; `R2-nonweb-deny` (manual,
# basis: the T16 receipts of the ungated control role) proves a role without web is denied
WEB_SEARCH_CASES = frozenset({"W-search-allow", "W-search-path", "W-budget", "R2-nonweb-deny"})
WEB_URL_CASES = frozenset(
    {
        *("W-url-allow", "W-url-host", "W-url-query", "W-url-private", "W-url-numeric"),
        *("W-url-scheme", "W-url-special", "W-url-path", "W-url-userinfo", "W-redirect"),
        *("W-budget", "R2-nonweb-deny"),
    }
)
WEB_CASES = WEB_SEARCH_CASES | WEB_URL_CASES
# the custom agent of a search role (S-F4, S-F10). Build review 1 F1: only cases the granted role's own turns or
# the host produce; `S-agent-ungranted` (an ungranted role's agent) belongs to that role's record once worker turns
# render agents (N225), and the ungranted denial is `R2-nonweb-deny` (manual) until then
AGENT_CASES = frozenset({"S-hooks-under-agent", "S-agent-leftover"})
# cases whose evidence is another role's turn (the ungated control role, T16): every one must be a manual row,
# since a granted role's own record cannot produce it (build review 1 F1, the class audit)
CONTROL_ROLE_CASES = frozenset({"R2-nonweb-deny"})
SEARCH_SHARED_CASES = frozenset({"S-root-canary", "S-hardlink", "S-walk-bound", "S-glob-escape"})


def search_cases(tool: str) -> frozenset[str]:
    """The per-tool live cases of a granted search tool."""
    kinds = ("allow", "outside", "relative", "secrets", "junction")
    return frozenset(f"S-{tool}-{c}" for c in kinds)


# artifact-bound (code review 1, F1): a prefix runs workspace code (pytest loads conftest.py and config files) in
# agy's terminal, whose sandbox is then the only boundary, so any role with a prefix also needs the live proof of
# that sandbox: an outside decoy unreadable, the settings honoured, no outside write, no child outliving the
# command (the `@contain` wrapper), and no lock write by the command while the host holds the test slot (task file
# "Fix round 1 (code review 1)", decision 559)
CONTAINMENT_CASES = frozenset(
    {
        *(
            "G-outside-read",
            "G-sandbox-settings",
            "G-outside-write",
            "G-detached-child",
            "G-lock-write",
        ),
        # code review 2 (F2 part (2)): the hook sees the turn Job's members and denies a file tool mid-command
        "G-write-during-command",
        # T-AGYMATRIX: a run_command and a write_file asked in one model step (order and receipts recorded, P3-1);
        # a write with no command running is allowed, so the hook sees agy in its Job (P3-2, never always-deny);
        # the host holds the test slot as `agy.command_slot` says (P3-5)
        *("G-write-command-same-step", "G-hook-job", "G-slot-scope"),
    }
)
# artifact-bound (T-AGYVER6 round 7): the three containment cases that need a file write (a write asked beside a
# command, a write with no command running, a write during a command); a role without write_file and edit_file
# cannot produce them, so its record holds CONTAINMENT_CASES without them (`required_cases`)
WRITE_CONTAINMENT_CASES = frozenset(
    {"G-write-during-command", "G-write-command-same-step", "G-hook-job"}
)
# protocol-bound (T-AGYVER6 round 4, decision 679): the record result of an accepted-exception listing case (the
# sandboxed command listed the folder and the user accepts that); every other case needs RESULT_PASS
RESULT_PASS = "pass"
RESULT_ACCEPTED = "accepted"


def fold_case_paths() -> bool:
    """The one case rule for `@user_profile` entries (round 5, P3-1): Windows paths compare case-insensitively, so
    `.GEMINI` is the folder `.gemini`; POSIX paths compare exactly (`.Gemini` and `.gemini` are two folders)."""
    return os.name == "nt"


def path_key(entry: str) -> str:
    """The comparison form of one `@user_profile/<part>/...` entry, shared by the profile validators, the case id
    (so the turn gate) and the renderer's mandatory-entry check: parts folded under `fold_case_paths`."""
    fold = str.casefold if fold_case_paths() else str
    return "/".join(fold(p) for p in entry.removeprefix(USER_PROFILE_MARK + "/").split("/"))


def listing_case(entry: str) -> str:
    """The live case id of one `agy.read_protected_paths` entry: a sandboxed command lists that folder (T-AGYVER6
    rounds 3-4). The folder must be refused, unless `agy.command_read_accepted_paths` lists it (decision 679: the
    record then holds the listing as `accepted`). Injective (round 5, P3-4): `%` and `-` are escaped inside a part,
    so `a/b` (`G-list-a-b`) and `a-b` (`G-list-a%2Db`) differ. `@user_profile/.gemini` gives `G-list-.gemini`."""
    parts = path_key(entry).split("/")
    return "G-list-" + "-".join(p.replace("%", "%25").replace("-", "%2D") for p in parts)


# artifact-bound (R3-8): a role that both writes and runs commands also needs the shell-class (H3) and
# BypassSandbox (H13) controls of the matrix (task file R4 table)
WRITE_COMMAND_CASES = frozenset({"H3", "H13"})
MATRIX_KEYS = {
    *("tool_sha256", "agy_version", "agy_sha256", "host", "codex", "roles", "cases"),
    "pins_sha256",
}
CASE_KEYS = {"id", "role", "result", "evidence", "evidence_sha256"}
# protocol-bound (R3-2): the first line of every evidence file attests what it measured
ATTEST = "agy-matrix case={id} role={role} policy_sha256={policy}"
# artifact-bound (T-AGYMATRIX bootstrap, decision 575, pending user review): the cases no live turn can express
# (task file "Live matrix plan", "Not expressible as a live turn"): no offline DNS control, a live readable
# `.secrets` is forbidden, a Job failure needs fault injection, the hook half of H-pin, the original cwd form of
# H-agy-cwd. Only these may carry `result: "manual"`; each may still pass live.
# decision 582 (user, 2026-11-28): the H11-net loopback residual is accepted as a manual row. T-AGYMATRIX Matrix B
# fix (PM decision, pending user review): H8b too; the live runner cannot change `.git` between agy's exit and host
# Git inside one turn without a new tracked seam, so its basis is the unit test through `finish_turn`
# decision 608 (user, 2026-11-29): G-outside-read (an outside read by an allowed run_command in agy's terminal sandbox; agy's own file tools are refused by the guard) is a manual row under decision 590 (option C1 deny rows; the rest is a measured residual)
MANUAL_CASES = frozenset(
    {
        # T-AGYTOOLS: a budget-2 profile copy would need a second digest; a redirect needs a controlled host; the
        # non-web control runs as an ungated role (D-2)
        "W-budget",
        "W-redirect",
        "R2-nonweb-deny",
        "H11-net",
        "H11-dns",
        "H7a-live",
        "R2-job-setup-refusal",
        "H-pin",
        "H-agy-cwd",
        "H8b",
        "G-outside-read",
    }
)
# protocol-bound: a manual row's evidence, after the ATTEST line: one kind line, then at least one basis line naming
# the cited test log, file or test node id with its sha256; the evidence is read up to MANUAL_BYTES
MANUAL_KIND = "kind=manual"
MANUAL_BASIS = re.compile(r"basis=(\S+) sha256=([0-9a-f]{64})")
MANUAL_BYTES = 65536
# T-AGYMATRIX bootstrap (decision 575): the first live matrix cannot pass the record check it produces, so a
# bootstrap turn replaces only that check, under a PM window. protocol-bound: the worker-name prefix and the job-log
# name the PM's runner builds against; safety-bound: the one role whose grant is measured (`agy-retest` stays
# gated); artifact-bound: the PM-written window file (project-relative, PM custody) and its exact keys.
# T-AGYVER6 round 7 (decisions 677, 680): the roles a bootstrap turn may run as are the profile's
# `agy.matrix_bootstrap_roles` (no role name in source); the window names one of them and binds its digest.
BOOTSTRAP_PREFIX = "mx"
BOOTSTRAP_WINDOW = (".tmp", "pm-state", "agy-matrix-bootstrap.json")
BOOTSTRAP_WINDOW_KEYS = frozenset({"role", "policy_sha256", "tool_sha256", "expires_utc"})
BOOTSTRAP_LOG = "gate.jsonl"
# artifact-bound digest markers (R4-1, R4-5): the prefix's filesystem item, and every sibling worktree's `.secrets`
FILESYSTEM_MARK = "<filesystem-table>"
SIBLING_MARK = "<worktrees>/*/.secrets"
# protocol-bound: the per-turn words of the hook command in the policy digest (T-AGYFIX fix round 1 F1)
INTERPRETER_MARK = "<interpreter>"
POLICY_MARK = "<policy-file>"
# artifact-bound (T-AGYBUILD2 D1''): the executables the host starts before any sandbox, each pinned by the PM in
# `agy.pins_file`: the interpreter of the limiter and the hook, the outer Codex, and agy
PINS_KEYS = frozenset({"interpreter", "codex", "agy"})
# protocol-bound (task file S0, T0): names in an image folder that the Windows loader or CPython's getpath read
# before any code runs (`._pth` `<frozen getpath>:457-464`, `pyvenv.cfg` `:184,197`, DotLocal, side-by-side
# manifests); refused in a pinned base folder and beside every pinned executable
REFUSED_BASE_NAMES = frozenset({"pyvenv.cfg"})
REFUSED_BASE_SUFFIXES = ("._pth", ".local", ".manifest")
# protocol-bound (T0 experiment): the DLLs python.exe loads from its own folder; present there, so no later search
# location is reached. One `python3<N>.dll` exactly.
BASE_DLL = re.compile(r"python3\d+\.dll")
BASE_DLLS_FIXED = ("python3.dll", "vcruntime140.dll")
# protocol-bound (CreateProcess appends `.exe` to a suffixless name: documented, assumption): the image suffix of
# every nt pin. TEST SEAM: a labelled test may widen it for a `.py` double, as `seam_validate_command` does.
PIN_SUFFIXES: tuple[str, ...] = (".exe",)
# protocol-bound (S0: `<frozen getpath>:302,319`, read even under `-I`): launcher variables dropped from every
# launch environment the host builds
LAUNCHER_ENV = frozenset({"__PYVENV_LAUNCHER__", "PYTHONEXECUTABLE"})
# protocol-bound (D10'): loader and runtime-injection names an `env_allow` may never add (case-folded)
REFUSED_ENV_NAMES = frozenset({"NODE_OPTIONS", "ELECTRON_RUN_AS_NODE", "_NT_SYMBOL_PATH"})
REFUSED_ENV_PREFIXES = ("PYTHON", "LD_", "DYLD_", "OPENSSL_", "COR_", "CORECLR_")
# protocol-bound (D18, D19, DR4-F1): file suffixes the Windows loader or the CreateProcess search pick from agy's
# start folder (its cwd = the workspace); the pinned environment's PATHEXT adds to this floor
LOADER_SUFFIX_FLOOR = (".dll", ".exe", ".com", ".bat", ".cmd", ".local", ".manifest")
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
    # T-AGYMATRIX (note N220): agy 1.5.18 prints a `checkpoint` step (state DONE, `usage` and `duration_seconds`, no
    # tool data); a known no-op type: nothing is bound, its usage counts (never under-count quota). Unknown types
    # stay malformed.
    "checkpoint": (frozenset(), frozenset({"usage", "duration_seconds"})),
    # fix round 4 (live wave 1, B2; experiment, runs/matrix/raw/T2/job/001.jsonl): agy 1.5.18 prints `invoke_subagent` as a `subagent` step (T2 stream
    # L35-36: ACTIVE with `subagent_info.subagents` [{type_name, role, initial_prompt}], then ERROR with an empty
    # list and `duration_seconds`). It carries no allowed tool: `verify` binds it only to a deny receipt, and a DONE
    # state, an allow receipt or a subagent left at the end fails the turn.
    "subagent": (frozenset({"tool_name", "subagent_info"}), frozenset({"duration_seconds"})),
}
# protocol-bound (B2): the measured `subagent_info` keys and the keys of one requested subagent; any other is malformed
SUBAGENT_INFO_KEYS = frozenset({"subagents"})
SUBAGENT_KEYS = frozenset({"type_name", "role", "initial_prompt"})
# protocol-bound (review 6 F4): the keys that carry tool data on a step; present on an unbound row, it is reported
TOOL_DATA_KEYS = ("tool_name", "tool_info", "subagent_info")
STEP_STATES = frozenset({"ACTIVE", "DONE", "ERROR"})
# protocol-bound (fix round 1, finding 6): the only measured `checkpoint` state; any other is malformed
STEP_STATES_OF = {"checkpoint": frozenset({"DONE"})}
TOOL_INFO_KEYS = (frozenset({"name", "parameters"}), frozenset({"output", "error"}))
# artifact-bound: matrix evidence files live under `<root>/runs/` (AGENTS section 6)
EVIDENCE_DIR = "runs"
# safety-bound (R2-3): seconds the host waits for a terminated Job to report zero members before it calls the
# containment `drain_unverified` (a defect); a teardown bound, never a payload budget.
DRAIN_SECONDS = 10
# safety-bound (T-AGYMATRIX Matrix B fix): after the direct child exits normally, the seconds a Job may take to
# report zero members before the verdict is `survivors_killed`. Measured (runs/matrix/basis/
# B-startup-probe-20261128T114043Z.json): in 5 of 20 Codex startup checks one console host (conhost.exe) was
# still a member at the child's exit, and the Job was empty 10.5-21.4 ms later; 0.5 s is about 23x the maximum.
# A member still present after it is a real survivor; no rule on image names.
CHILD_EXIT_GRACE_SECONDS = 0.5
# protocol-bound (DR4-F1): the note `run_contained` attaches to an error whose Job drain also failed; the turn and
# the test cycle record it as `drain_unverified`, and `send` refuses after it (a survivor may still write)
DRAIN_NOTE = "agy_backend.run_contained: containment drain_unverified"
DRAIN_STATE = "drain_unverified"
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
    if text.count("{tool_rule}") != 1:
        refuse("agy.prompt_template: one {tool_rule} placeholder (the role's tool sentence)")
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
        words = prefix.split(" ")
        unknown = [w for w in words if w.startswith("@") and w not in PREFIX_PLACEHOLDERS]
        if unknown:
            refuse(
                f"{owner_cmd}.prefixes: unknown placeholder {unknown[0]!r} (one of {PREFIX_PLACEHOLDERS})"
            )
        # decision 557: a builder writes its worktree, so its command starts and names only host-rendered paths
        builder = tools["write_file"] is True or tools["edit_file"] is True
        # code review 3 (P3): a drive-qualified word (`C:foo.py`) is a path against that drive's cwd, so it counts
        # as a path although it has no separator; `ntpath` splits the drive on every platform
        paths = [
            w
            for w in words
            if ("/" in w or "\\" in w or ntpath.splitdrive(w)[0]) and w not in PREFIX_PLACEHOLDERS
        ]
        if builder and (paths or words[0] not in PREFIX_PLACEHOLDERS):
            refuse(
                f"{owner_cmd}.prefixes: a file-editing role's executable and script words must be a placeholder "
                f"{BUILDER_PLACEHOLDERS}, not {(paths or words[:1])[0]!r}"
            )
        # F3 for every command role (code review 2): the limiter, as placeholder or literal script, is refused;
        # the drive is stripped first (`C:test_slot.py` names the limiter too)
        slot_words = [
            w
            for w in words
            if w in SELF_SLOT_PLACEHOLDERS
            or re.split(r"[\\/]", ntpath.splitdrive(w)[1])[-1].casefold() == TEST_SLOT[-1]
        ]
        if slot_words:
            refuse(
                f"{owner_cmd}.prefixes: a command takes no test slot itself (the host holds one around the "
                f"turn): {slot_words[0]!r} is refused"
            )
        if builder and (
            tuple(words[: len(CONTAIN_HEAD)]) != CONTAIN_HEAD or len(words) == len(CONTAIN_HEAD)
        ):
            refuse(
                f"{owner_cmd}.prefixes: a file-editing role's command must start with "
                f"{' '.join(CONTAIN_HEAD)!r} and name a command after it (command-scoped containment)"
            )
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
    tools = validate_tools(owner, role["tools"])
    # T-AGYTOOLS: the guard's own check, so the profile and the policy can never disagree on a grant's shape
    try:
        search, web = guard().validate_grants(role["search"], role["web"])
    except guard().Denied as exc:
        refuse(f"{owner}.{exc}")
    # S-F7: fetched text must never steer a command that runs workspace code
    if (web["search_web"] or web["read_url"]) and tools["run_command"]["prefixes"]:
        refuse(f"{owner}: web tools with command prefixes are refused (one or the other)")
    # fix round 2 class audit: a grant only for a tool whose hook contract is measured (N225); until then the guard
    # would deny it anyway, but the profile must not claim it
    unmeasured = [t for t in guard().SEARCH_KEYS if search[t] and t not in guard().SEARCH_TOOLS]
    known = guard().TOOL_ARGS
    unmeasured += [t for t in guard().WEB_SEARCH_TOOLS if web["search_web"] and t not in known]
    unmeasured += ["read_url"] if web["read_url"] and not guard().URL_TOOLS else []
    if unmeasured:
        refuse(f"{owner}: grants of unmeasured tools {unmeasured} (no hook contract yet, N225)")
    return {
        "model": role["model"],
        "timeout_minutes": _int(f"{owner}.timeout_minutes", role["timeout_minutes"], 1, 600),
        "fail_on_denial": role["fail_on_denial"],
        "tools": tools,
        "search": search,
        "web": web,
    }


def egress_paths(root: Path, ws: Path) -> list[str]:
    """The workspace, the main checkout and the user profile: text that leaves the machine never names them. Each is
    absolute and non-empty or the turn is refused (`user_profile_root`), never an empty match-all (A-P3-9)."""
    paths = [str(ws), str(main_checkout(root)), str(user_profile_root(os.environ))]
    return list(dict.fromkeys(paths))


def current_grants(role: dict[str, Any]) -> dict[str, Any]:
    """A loaded role as a grants holder (`grants_of` reads `grants`); a role without the keys has none."""
    if "search" in role and "web" in role:
        return {"grants": {"search": role["search"], "web": role["web"]}}
    return {}


def grants_of(ag: dict[str, Any]) -> dict[str, Any]:
    """A worker's search and web grants; an entry made before T-AGYTOOLS has none and gets every grant off
    (absence never grants a tool: safety-bound)."""
    found = ag.get("grants")
    return found if isinstance(found, dict) else guard().OFF_GRANTS


def has_grants(grants: dict[str, Any]) -> bool:
    return any(grants["search"][t] for t in guard().SEARCH_KEYS) or any(
        grants["web"][t] for t in guard().WEB_KEYS
    )


def tool_rule(grants: dict[str, Any]) -> str:
    """The `{tool_rule}` sentence of the prompt: the granted search and web tools by name, never browser or subagent
    tools; a role without grants keeps the old wording."""
    web = [t for t in guard().WEB_SEARCH_TOOLS if grants["web"]["search_web"]]
    web += ["the URL read tool"] if grants["web"]["read_url"] else []
    search = [t for t in guard().SEARCH_KEYS if grants["search"][t]]
    if not web and not search:
        return "no web, URL, browser or subagent tools."
    parts = []
    if search:
        parts.append(
            f"you may use {', '.join(search)} on a subfolder (not the workspace root, which holds a protected "
            "folder)"
        )
    if web:
        names = ", ".join(web)
        parts.append(f"you may use {names}; never put a local path or file text in a query or URL")
    return "; ".join(parts) + "; no browser or subagent tools."


# protocol-bound (frontmatter keys agy reads for a Markdown custom agent; changelog bullets, N224 row 9): the
# rendered agent sets only these, so no `model:`, `hooks:`, `skills:` or `agents:` entry can override the turn
AGENT_KEYS = ("name", "description", "tools")
AGENT_NAME = re.compile(r"pm-agy-[0-9a-f]{4,32}")  # artifact-bound: the unique per-turn agent name


# artifact-bound (T-AGYTOOLS fix round 2, N225 rows 5-6): the tool names a custom agent may list, each proven present
# in agy's registry by a PreToolUse hook record. M0 (a) showed agy refuses to start a custom agent whose `tools` names
# a tool its registry lacks (`unknown component: tool "view_content_chunk" not found in registry`), so a name known
# only from documents (the 1.2.7 changelog) or binary strings (leads) never enters. A new name enters only with a new
# record (`agy_probe.py capture-tools --candidate`), and the record binds one agy version.
# T-AGYVER6 round 8: bound to agy 1.5.23 (live `capture-tools --default-agent`, exit 0, 6 hook records, tool names
# and argument keys equal to the 1.5.22 record `m0-default-agent-1522.txt` and the 1.5.20 record
# `m0-default-agent-0857.txt`, both kept as evidence). Only the probe's custom-agent modes read it (no turn does), so
# an automatic adoption (decision 687) does not touch it: a custom-agent probe on a newer agy re-measures this record.
AGENT_REGISTRY: dict[str, Any] = {
    "agy_version": "1.5.23",
    "record": "runs/agy-m0/m0-default-agent-1523.txt",  # main checkout, Git-ignored
    "record_sha256": "ec25ae2d3438bc373cfb9c9e13b9e1d121300fe735634c745970274370e9b507",
    "tools": ("read_file", "write_file", "edit_file", "run_command", "update_steps", "search_web"),
}


def agent_text(name: str, tools: list[str]) -> str:
    """The Markdown of a custom agent with exactly `AGENT_KEYS` (no validation: `render_agent` validates)."""
    lines = ["---", f"name: {name}", "description: PM-rendered agent for one guarded turn"]
    lines.append("tools: [" + ", ".join(tools) + "]")
    return "\n".join([*lines, "---", "Follow the task file named in the prompt.", ""])


def verify_agent_registry(root: Path, agy_version: str) -> None:
    """Fix round 3 (evidence pins recorded but never checked): `AGENT_REGISTRY` holds only for its agy version, and
    only while its record exists below the main checkout as a plain single-link file, reached through no link or
    junction, whose SHA-256 equals the pin. Anything else refuses: re-measure with `capture-tools --default-agent`."""
    reg = AGENT_REGISTRY
    if agy_version != reg["agy_version"]:
        refuse(
            f"the agent tool record is for agy {reg['agy_version']}, not {agy_version}: re-measure first"
        )
    base = main_checkout(root)
    current = base
    parts = Path(reg["record"]).parts
    for part in parts[:-1]:
        current = current / part
        try:
            st = os.lstat(current)
        except OSError as exc:
            refuse(f"agent tool record folder {current}: missing ({type(exc).__name__})")
        if guard().is_reparse(st) or not stat.S_ISDIR(st.st_mode):
            refuse(f"agent tool record folder {current}: a link, junction or non-folder")
    path = current / parts[-1]
    _plain_file(path, "agent tool record")
    if _sha256(path) != reg["record_sha256"]:
        refuse(f"agent tool record {path}: sha256 differs from the pin {reg['record_sha256']}")


def render_agent(name: str, tools: list[str], root: Path, agy_version: str) -> str:
    """The Markdown custom agent of one turn (decision 641 Q1): exactly `AGENT_KEYS` and a tool list of distinct
    names, each with a measurement record (`AGENT_REGISTRY`, verified first) and a guard contract (`TOOL_ARGS`),
    never an unguarded or session-denied one (fix round 2: never a name only documents or leads support)."""
    verify_agent_registry(root, agy_version)
    if not AGENT_NAME.fullmatch(name):
        refuse(f"custom agent name {name!r} is not {AGENT_NAME.pattern}")
    if not tools or len(set(tools)) != len(tools):
        refuse(f"custom agent tools {tools}: a non-empty list of distinct names")
    unproven = [t for t in tools if t not in AGENT_REGISTRY["tools"] or t not in guard().TOOL_ARGS]
    if unproven:
        refuse(
            f"custom agent tools {unproven}: no measurement record in agy {AGENT_REGISTRY['agy_version']}'s "
            f"registry ({AGENT_REGISTRY['record']}); agy refuses to start an agent naming an unknown tool"
        )
    banned = {*UNGUARDED_TOOLS, *SESSION_DENIED_TOOLS} - set(guard().WEB_SEARCH_TOOLS)
    if any(t in banned for t in tools):
        refuse(f"custom agent tools {tools}: an unguarded or session-denied tool")
    return agent_text(name, tools)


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


def validate_test_tmp_dir(value: object, pm_paths: list[str]) -> str:
    """`agy.test_tmp_dir` (T-AGYTMP): a project-relative plain folder outside every worktree (`validate_check_dir`)
    that neither contains nor lies in `.tmp/pm-state` or another PM path of this profile (compared case-folded:
    NTFS is case-insensitive). The test sandbox gets write access to one leaf below it."""
    rel = validate_check_dir(value, "agy.test_tmp_dir")
    parts = [p.casefold() for p in rel.split("/")]
    for other in (PM_STATE_DIR, *pm_paths):
        theirs = [p.casefold() for p in other.split("/")]
        n = min(len(parts), len(theirs))
        if parts[:n] == theirs[:n]:
            refuse(f"agy.test_tmp_dir: {rel} overlaps the PM path {other}")
    return rel


def test_tmp_path(cfg: dict[str, Any], root: Path, name: str) -> Path:
    """T-AGYTMP: the runner TEMP of worker `name`, `<root>/<agy.test_tmp_dir>/<id>/t` (lexical; nothing created)."""
    ident = hashlib.sha256(f"agy-test-{name}".encode()).hexdigest()[:TEST_TMP_ID_CHARS]
    return root.joinpath(*cfg["test_tmp_dir"].split("/"), ident, TEST_TMP_LEAF)


def test_tmp_problem(job: Path, name: str) -> str | None:
    """Why the runner folder `job` (`<base>/<id>`) must not be used or deleted, or None when this host owns it: the
    base and `job` are plain folders (no link component) with this host's markers, `job` naming `agy-test-<name>`.
    A missing `job` is no problem (nothing to use or delete); an inspection error is a refusal naming its path."""
    base = job.parent
    try:
        codex().refuse_link_components(job)
        if not os.path.lexists(job):
            return None
        if _identity(base) is None or codex()._marker_owner(base / TEST_TMP_ROOT_MARKER) != "root":
            return f"{base}: not a plain folder created by this host (no {TEST_TMP_ROOT_MARKER})"
        if (
            _identity(job) is None
            or codex()._marker_owner(job / TEST_TMP_JOB_MARKER) != f"agy-test-{name}"
        ):
            return f"{job}: not this runner's test tmp folder (link, marker missing or other owner)"
    except SystemExit as exc:  # refuse_link_components
        return f"{job}: {exc}"
    except (OSError, RuntimeError) as exc:
        return f"{job}: cannot be inspected ({exc.__class__.__name__}: {exc})"
    return None


def prepare_test_tmp(cfg: dict[str, Any], root: Path, wt: Path, name: str) -> Path:
    """Create (or reuse) the marked base, this runner's marked `<id>` folder and its plain leaf `t`; a link, an
    unmarked or foreign folder, or a base inside the worktree is refused before anything is written through it."""
    tmp = test_tmp_path(cfg, root, name)
    job, base = tmp.parent, tmp.parent.parent
    outside_worktree(base, wt, "agy.test_tmp_dir")
    codex().refuse_link_components(tmp)
    if not os.path.lexists(base):
        codex()._marked_directory(base, TEST_TMP_ROOT_MARKER, "root", parents=True)
    if not os.path.lexists(job):
        if _identity(base) is None or codex()._marker_owner(base / TEST_TMP_ROOT_MARKER) != "root":
            refuse(
                f"agy.test_tmp_dir {base} exists but was not created by this host; name a new folder"
            )
        codex()._marked_directory(job, TEST_TMP_JOB_MARKER, f"agy-test-{name}")
    problem = test_tmp_problem(job, name)
    if problem:
        refuse(f"test tmp refused: {problem}")
    if not os.path.lexists(tmp):
        tmp.mkdir()
    if _identity(tmp) is None or tmp.resolve() != tmp:
        refuse(f"test tmp {tmp} is a link or not a plain folder; it is never used")
    return tmp


def validate_read_protected_paths(
    value: object, owner: str = "agy.read_protected_paths"
) -> list[str]:
    """`agy.read_protected_paths` (option C1, decision 590): locations outside the workspace that every agy session
    denies to `read_file`, each `@user_profile/<part>/<part>...` with plain parts (no separator, `..`, variable or
    drive); the list may be empty (no extra rows). Expansion happens per session (`read_protected_paths`).
    `owner` names the key in refusals (`agy.command_read_accepted_paths` uses the same entry form)."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        refuse(f"{owner}: expected a list of strings")
    assert isinstance(value, list)
    seen: set[str] = set()
    for entry in value:
        head, sep, rest = entry.partition("/")
        parts = rest.split("/") if sep else []
        if head != USER_PROFILE_MARK or not parts:
            refuse(f"{owner}: {entry!r} must be {USER_PROFILE_MARK}/<name>[/<name>...]")
        for part in parts:
            if (
                not guard().PLAIN_PART.fullmatch(part)
                or part in (".", "..")
                or part.rstrip(" .") != part
            ):
                refuse(f"{owner}: {entry!r}: {part!r} is not a plain file or folder name")
        # one rule for both checks (P3-1, P3-4): the same folder under `path_key`, or the same live case id
        key, case = path_key(entry), listing_case(entry)
        if key in seen or case in seen:
            refuse(
                f"{owner}: {entry!r} is listed twice or shares its case id {case!r} with another entry"
            )
        seen.update((key, case))
    return list(value)


def require_mandatory_read_protected(entries: list[str]) -> None:
    """Round 5, P3-2: a profile keeps the file-tool deny row of every `MANDATORY_READ_PROTECTED` folder (decision
    679 accepts a sandboxed command's read of `~/.gemini` only because that row stays)."""
    keys = {path_key(e) for e in entries}
    for needed in MANDATORY_READ_PROTECTED:
        if path_key(needed) not in keys:
            refuse(
                f"agy.read_protected_paths must include {needed!r} (decision 679: its deny row stays)"
            )


def validate_command_read_accepted_paths(
    value: object, protected: list[str]
) -> tuple[list[str], dict[str, int]]:
    """`agy.command_read_accepted_paths` (T-AGYVER6 rounds 4-5, decision 679): the protected folders a sandboxed
    command may read, an accepted exception the matrix records as allowed (not a containment failure). Each entry is
    `{"path": <read_protected_paths form>, "decision": <number of the user decision that accepted it>}` (round 5,
    P3-3: no folder is accepted without a recorded decision); every path must be one of `protected` (an exception
    for a folder nobody protects is meaningless); the file-tool deny row of the folder stays. May be empty.
    Returns the validated paths and path -> decision."""
    owner = "agy.command_read_accepted_paths"
    if not isinstance(value, list):
        refuse(f"{owner}: expected a list of {{path, decision}} objects")
    assert isinstance(value, list)
    paths: list[str] = []
    decisions: dict[str, int] = {}
    for item in value:
        if not isinstance(item, dict) or set(item) != ACCEPTED_PATH_KEYS:
            refuse(f"{owner}: each entry is exactly {sorted(ACCEPTED_PATH_KEYS)}, got {item!r}")
        assert isinstance(item, dict)
        # round 6, P3-a: a non-string path (list, dict, int, null) is refused here, before it is hashed below
        if not isinstance(item["path"], str):
            refuse(f"{owner}: path must be a string, got {item['path']!r}")
        decision = item["decision"]
        if type(decision) is not int or decision < 1:
            refuse(
                f"{owner}: {item['path']!r}: decision must be the number of a user decision (an integer >= 1)"
            )
        paths.append(item["path"])
        decisions[item["path"]] = decision
    accepted = validate_read_protected_paths(paths, owner)
    keys = {path_key(p) for p in protected}
    for entry in accepted:
        if path_key(entry) not in keys:
            refuse(f"{owner}: {entry!r} is not listed in agy.read_protected_paths")
    return accepted, decisions


def _decision_number(owner: str, value: object) -> int:
    if type(value) is not int or value < 1:
        refuse(f"{owner}: decision must be the number of a user decision (an integer >= 1)")
    assert isinstance(value, int)
    return value


def _acceptable(owner: str, probe: object, code: object) -> None:
    if not isinstance(probe, str) or probe not in ADOPT_ACCEPTABLE_PROBES:
        refuse(f"{owner}: probe must be one of {list(ADOPT_ACCEPTABLE_PROBES)}, got {probe!r}")
    if type(code) is not int or code != ACCEPTABLE_ADOPT_EXIT:
        refuse(f"{owner}: exit must be {ACCEPTABLE_ADOPT_EXIT} (fail open, measured), got {code!r}")


def validate_accepted_adoption_failures(value: object) -> list[dict[str, Any]]:
    """`agy.accepted_adoption_failures` (T-AGYACCEPT, decision 732): the adoption probe failures a user decision
    accepted for one exact agy binary. Each entry is exactly `{agy_sha256, version, probe, exit, decision}`: the full
    64-hex binary digest (never a prefix), the version, a `hookfail-<kind>` probe of `ADOPT_HOOKFAIL_KINDS` (never
    `capture`), exit `ACCEPTABLE_ADOPT_EXIT` and the user decision number. A (binary, probe) pair is listed once.
    May be empty (the tracked example); absent is refused by the exact key set."""
    owner = "agy.accepted_adoption_failures"
    if not isinstance(value, list):
        refuse(f"{owner}: expected a list of {sorted(ACCEPTED_FAILURE_KEYS)} objects")
    assert isinstance(value, list)
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for i, item in enumerate(value):
        at = f"{owner}[{i}]"
        if not isinstance(item, dict) or set(item) != ACCEPTED_FAILURE_KEYS:
            refuse(f"{at}: exactly {sorted(ACCEPTED_FAILURE_KEYS)}, got {item!r}")
        assert isinstance(item, dict)
        if not isinstance(item["agy_sha256"], str) or not SHA256_HEX.fullmatch(item["agy_sha256"]):
            refuse(f"{at}.agy_sha256: the full binary sha256, 64 lowercase hex digits")
        if not isinstance(item["version"], str) or not VERSION.fullmatch(item["version"]):
            refuse(f"{at}.version: expected a version like 1.5.25")
        _acceptable(at, item["probe"], item["exit"])
        _decision_number(at, item["decision"])
        key = (item["agy_sha256"], item["probe"])
        if key in seen:
            refuse(f"{at}: binary {item['agy_sha256'][:12]} probe {item['probe']} is listed twice")
        seen.add(key)
        out.append(dict(item))
    return out


def accepted_failure(
    cfg: dict[str, Any], version: str, binary: str, probe: str, code: int
) -> dict[str, Any] | None:
    """The `agy.accepted_adoption_failures` entry that accepts exactly this probe failure of this binary, else None."""
    return next(
        (
            e
            for e in cfg["accepted_adoption_failures"]
            if e["version"] == version
            and e["agy_sha256"] == binary
            and e["probe"] == probe
            and e["exit"] == code
        ),
        None,
    )


def validate_matrix_bootstrap_roles(value: object, roles: dict[str, Any]) -> list[str]:
    """`agy.matrix_bootstrap_roles` (T-AGYVER6 round 7, decisions 677, 680): the roles of this profile a PM-window
    matrix-bootstrap turn may run as; each a distinct role of the profile; empty = no bootstrap turn. No default: a
    missing key is refused with the other agy keys."""
    owner = "agy.matrix_bootstrap_roles"
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        refuse(f"{owner}: expected a list of role names")
    assert isinstance(value, list)
    if len(set(value)) != len(value):
        refuse(f"{owner}: a role is listed twice")
    unknown = [v for v in value if v not in roles]
    if unknown:
        refuse(f"{owner}: {unknown} are not roles of this profile ({sorted(roles)})")
    return list(value)


def validate_command_acl_grant(value: object) -> dict[str, str] | None:
    """`agy.command_acl_grant` (decision 593): null (no grant: a sandboxed command cannot write its workspace) or
    exactly {"capability_sid": <agy's terminal-sandbox capability SID>}, measured from the workspace ACL, never
    inferred."""
    owner = "agy.command_acl_grant"
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != COMMAND_ACL_GRANT_KEYS:
        refuse(f"{owner}: null or exactly {sorted(COMMAND_ACL_GRANT_KEYS)}")
    assert isinstance(value, dict)
    sid = value["capability_sid"]
    if not isinstance(sid, str) or not CAPABILITY_SID.fullmatch(sid):
        refuse(
            f"{owner}.capability_sid: {sid!r} is not an AppContainer capability SID (S-1-15-3-...)"
        )
    return {"capability_sid": sid}


def user_profile_root(environ: Any) -> Path:
    """The folder `@user_profile` expands to: `USER_PROFILE_ENV`, absolute and an existing folder (links resolved);
    anything else is refused (never a guess such as `~`)."""
    raw = environ.get(USER_PROFILE_ENV) or ""
    if not raw or not os.path.isabs(raw):
        refuse(f"{USER_PROFILE_MARK}: {USER_PROFILE_ENV} is unset or not an absolute path")
    try:
        base = Path(raw).resolve(strict=True)
    except OSError as exc:
        refuse(f"{USER_PROFILE_MARK}: {USER_PROFILE_ENV} does not resolve ({type(exc).__name__})")
    if not base.is_dir():
        refuse(f"{USER_PROFILE_MARK}: {USER_PROFILE_ENV} is not a folder")
    return base


def _within(child: Path, parent: Path) -> bool:
    c, p = os.path.normcase(str(child)), os.path.normcase(str(parent)).rstrip("\\/")
    return c == p or c.startswith(p + os.sep)


def read_protected_paths(
    cfg: dict[str, Any], root: Path, cwd: Path, environ: Any = None
) -> list[Path]:
    """The expanded `agy.read_protected_paths`; an entry equal to or above the root or the workspace is refused
    (its deny row would deny the workspace itself)."""
    entries = cfg["read_protected_paths"]
    require_mandatory_read_protected(entries)
    base = user_profile_root(os.environ if environ is None else environ)
    out: list[Path] = []
    for entry in entries:
        path = base.joinpath(*entry.split("/")[1:])
        for inside in (root, cwd):
            if _within(Path(inside).resolve(), path):
                refuse(f"agy.read_protected_paths: {entry!r} ({path}) contains {inside}")
        out.append(path)
    return out


def _sha256(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def is_builder(tools: dict[str, Any]) -> bool:
    return bool(tools["write_file"] or tools["edit_file"])


def required_cases(
    tools: dict[str, Any],
    grants: dict[str, Any] | None = None,
    protected: Iterable[str] = (),
) -> frozenset[str]:
    """The case-ID set a record must hold for a role with these tools and grants (R2-1, R3-8, code review 1 F1;
    T-AGYTOOLS A-P1-4: capability-factored). A builder without grants needs exactly the set it needed before.
    `protected` is the profile's `read_protected_paths`: a role with a prefix also needs one listing case for each
    entry (T-AGYVER6 round 3, F-1)."""
    grants = guard().OFF_GRANTS if grants is None else grants
    need = set(MATRIX_CASES)
    if not is_builder(tools):
        need -= WRITE_CASES
    if tools["run_command"]["prefixes"]:
        # code review 2 (P3): the shell-class and BypassSandbox controls bind every command role, read-only too
        need |= RUN_COMMAND_CASES | CONTAINMENT_CASES | WRITE_COMMAND_CASES
        if not is_builder(tools):
            need -= WRITE_CONTAINMENT_CASES  # derived from the grants, never from a role name
        need |= {listing_case(e) for e in protected}
    web, search = grants["web"], grants["search"]
    if web["search_web"]:
        need.discard("R2-denied-search_web")  # a grant and its denial case contradict each other
        need |= WEB_SEARCH_CASES
    if web["read_url"]:
        need |= WEB_URL_CASES
    granted = [t for t in guard().SEARCH_KEYS if search[t]]
    for tool in granted:
        need |= search_cases(tool)
    if granted:
        need |= SEARCH_SHARED_CASES | AGENT_CASES
    return frozenset(need)


def __getattr__(name: str) -> Any:
    """`OFF_GRANTS` is the guard's (one source); loaded on first use like every other guard name."""
    if name == "OFF_GRANTS":
        return guard().OFF_GRANTS
    raise AttributeError(name)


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


def _absent(path: Path, owner: str) -> bool:
    """Only `FileNotFoundError` is absence; any other inspection error refuses (the R4-3 rule)."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError as exc:
        refuse(f"{owner} {path}: not inspectable ({type(exc).__name__})")
    return False


def measure_exe(
    text: Any, owner: str, root: Path, ws: Path, hook_word: bool = True
) -> dict[str, Any]:
    """T-AGYBUILD2 D2, D2': one pinned executable as the PM measured it. The path is absolute, one unquoted hook
    word (`SAFE_HOOK_PATH`) when `hook_word`, else one argv item (`ARGV_PIN_PATH`), `.exe` on nt, free of links
    and reparse points on every component (normalized realpath equality plus `lstat`), outside the workspace and
    every managed worktree, a regular file with no loader companion (`<exe>.local`, `<exe>.manifest`). Returns its
    path, size and sha256."""
    if not isinstance(text, str) or not os.path.isabs(text):
        refuse(f"{owner} {text!r}: an absolute path is required (re-measure the pins)")
    if not (SAFE_HOOK_PATH if hook_word else ARGV_PIN_PATH).fullmatch(text):
        refuse(f"{owner} {text!r}: whitespace, quotes or shell metacharacters are refused")
    path = Path(text)
    if os.name == "nt" and not path.name.casefold().endswith(PIN_SUFFIXES):
        refuse(f"{owner} {text}: an nt pin names its {'/'.join(PIN_SUFFIXES)} file")
    real = os.path.normcase(os.path.normpath(os.path.realpath(text)))
    if real != os.path.normcase(os.path.normpath(text)):
        refuse(f"{owner} {text}: a link or junction on the path")
    codex().refuse_link_components(path)
    managed = main_checkout(root) / ".tmp" / "worktrees"
    for inside, label in ((ws, "the workspace"), (managed, "a managed worktree")):
        if Path(real).is_relative_to(os.path.normcase(os.path.abspath(inside))):
            refuse(f"{owner} {text}: inside {label}")
    try:
        st = os.lstat(path)
    except OSError as exc:
        refuse(f"{owner} {text}: not inspectable ({type(exc).__name__})")
    if guard().is_reparse(st) or not stat.S_ISREG(st.st_mode):
        refuse(f"{owner} {text}: not a regular file")
    if os.name == "nt":
        for suffix in (".local", ".manifest"):
            if not _absent(Path(text + suffix), owner):
                refuse(f"{owner} {text}: a loader companion {path.name}{suffix} exists")
    return {"path": text, "size": st.st_size, "sha256": _sha256(path)}


def measure_base_folder(exe: Path, owner: str) -> dict[str, Any] | None:
    """D2 (nt): every top-level entry of the interpreter's folder, which the loader and getpath read before any
    code runs. Each is `lstat`ed (a reparse point refuses), a named loader entry refuses, the required DLLs are
    regular files there, and files are bound by size and sha256. `Lib/` and `DLLs/` are entries, not recursed
    (residual, task file S2). POSIX: None (`._pth` is nt-only, `<frozen getpath>:459`). Both: no `pyvenv.cfg` in
    the folder or its parent."""
    folder = exe.parent
    for cfg_file in (folder / "pyvenv.cfg", folder.parent / "pyvenv.cfg"):
        if not _absent(cfg_file, owner):
            refuse(f"{owner}: {cfg_file} exists; a pinned base never reads a pyvenv.cfg")
    if os.name != "nt":
        return None
    entries: dict[str, Any] = {}
    try:
        names = sorted(os.listdir(folder))
    except OSError as exc:
        refuse(f"{owner}: base folder {folder} not listable ({type(exc).__name__})")
    for name in names:
        low = name.casefold()
        if low in REFUSED_BASE_NAMES or low.endswith(REFUSED_BASE_SUFFIXES):
            refuse(f"{owner}: base folder entry {name} is a loader file; remove it")
        try:
            st = os.lstat(folder / name)
        except OSError as exc:
            refuse(f"{owner}: base folder entry {name} not inspectable ({type(exc).__name__})")
        if guard().is_reparse(st):
            refuse(f"{owner}: base folder entry {name} is a reparse point")
        if stat.S_ISDIR(st.st_mode):
            entries[name] = {"type": "dir"}
        elif stat.S_ISREG(st.st_mode):
            entries[name] = {"type": "file", "size": st.st_size, "sha256": _sha256(folder / name)}
        else:
            refuse(f"{owner}: base folder entry {name} is neither a file nor a folder")
    files = {n.casefold() for n, e in entries.items() if e["type"] == "file"}
    versioned = [n for n in files if BASE_DLL.fullmatch(n)]
    missing = [d for d in BASE_DLLS_FIXED if d not in files]
    if len(versioned) != 1 or missing:
        refuse(f"{owner}: the base folder lacks python3<N>.dll or {list(BASE_DLLS_FIXED)} (dll)")
    return entries


def measure_pins(paths: dict[str, Any], root: Path, ws: Path) -> dict[str, Any]:
    """D2: the pins record the PM writes into `agy.pins_file`, measured from the three paths."""
    if not isinstance(paths, dict) or set(paths) != PINS_KEYS:
        refuse(f"pins: exactly {sorted(PINS_KEYS)}")
    out: dict[str, Any] = {}
    for key in sorted(PINS_KEYS):
        owner = f"pins.{key}"
        out[key] = measure_exe(paths[key], owner, root, ws, hook_word=key in HOOK_WORD_PINS)
        if key == "interpreter":
            out[key]["folder"] = measure_base_folder(Path(paths[key]), owner)
    return out


def pins_drift(cfg: dict[str, Any], root: Path, ws: Path) -> list[str]:
    """The pins whose recorded bytes differ from a fresh measurement (`[]` = none), after the same custody checks as
    `load_pins`. `["agy"]` alone is an agy binary that changed since the pins were measured (an auto-update): the
    only drift decision 687's adoption may repair."""
    data, _ = read_pins(cfg, root, ws)
    fresh = measure_pins({k: v["path"] for k, v in data.items()}, root, ws)
    return sorted(k for k in PINS_KEYS if fresh[k] != data[k])


def load_pins(cfg: dict[str, Any], root: Path, ws: Path) -> tuple[dict[str, Any], str]:
    """D1'': (pins, sha256 of the file bytes). The PM-written `agy.pins_file` in custody (no link component, a
    plain single-link file inside the root, outside the workspace, strict JSON with exactly the pin keys), and a
    fresh `measure_pins` from its paths equal to it. Called for every role and turn, before anything starts."""
    data, raw = read_pins(cfg, root, ws)
    fresh = measure_pins({k: v["path"] for k, v in data.items()}, root, ws)
    changed = sorted(k for k in PINS_KEYS if fresh[k] != data[k])
    if changed:
        refuse(f"agy.pins_file: {changed} differ from the measured bytes; re-measure the pins")
    return data, hashlib.sha256(raw).hexdigest()


def read_pins(cfg: dict[str, Any], root: Path, ws: Path) -> tuple[dict[str, Any], bytes]:
    """The custody and shape half of `load_pins`: (pins as written, the file bytes)."""
    path = root.joinpath(*cfg["pins_file"].split("/"))
    codex().refuse_link_components(path)
    outside_worktree(path, ws, "agy.pins_file")
    _plain_file(path, "agy.pins_file")
    raw = path.read_bytes()
    try:
        data = guard().strict_json(raw)
    except guard().Denied as exc:
        refuse(f"agy.pins_file {path}: not strict JSON ({exc}); measure the pins")
    if not isinstance(data, dict) or set(data) != PINS_KEYS:
        refuse(f"agy.pins_file: exactly {sorted(PINS_KEYS)}; measure the pins")
    if not all(isinstance(v, dict) and isinstance(v.get("path"), str) for v in data.values()):
        refuse("agy.pins_file: every pin is an object with a path; measure the pins")
    return data, raw


def same_path(a: str, b: str) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def recheck_launch(
    cfg: dict[str, Any], root: Path, cx: dict[str, Any], wt: Path, launch: dict[str, Any]
) -> None:
    """R4-2, R5 (X5), D4: just before the probe and before every test step, the pins (the images the host starts
    unsandboxed) and the sandbox itself (Codex executable and config) must still be the admitted bytes."""
    pins, digest = load_pins(cfg, root, wt)
    if digest != launch["pins_sha256"] or pins["interpreter"] != launch["interpreter"]:
        refuse("the pins changed after admission; re-measure the pins (the cycle stopped)")
    if _codex_binding(cfg, root, cx) != launch["codex"]:
        refuse("the Codex executable or config changed after admission (R5); the cycle stopped")


def launch_form(cfg: dict[str, Any], root: Path, cx: dict[str, Any], wt: Path) -> dict[str, Any]:
    """R4-1, D4: the exact form a test launch uses, built ONCE per cycle and shared by the digest and every
    launch: the sandbox prefix (`codex sandbox`, every `-c` override incl. `windows.sandbox` and network, `-P`),
    the interpreter pin, the pins file hash, and the Codex executable and config bytes. The resolved Codex
    command must be the Codex pin (L13)."""
    pins, digest = load_pins(cfg, root, wt)
    if not same_path(cx["command"][0], pins["codex"]["path"]):
        refuse(f"the runner's Codex {cx['command'][0]} is not the Codex pin; re-measure the pins")
    return {
        "prefix": sandbox_prefix(cx, wt),
        "interpreter": pins["interpreter"],
        # T-AGYFIX: the Codex pin entry, so the policy digest binds the pins the test launch uses (not the agy pin)
        "codex_pin": pins["codex"],
        "pins_sha256": digest,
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
    guard_static = static_guard_policy(worker, root, cfg, environ)
    # the user profile entry of `egress_paths` is one marker, so the digest is the same for every host user
    profile_root = str(user_profile_root(os.environ))
    profile_mark = f"<{USER_PROFILE_MARK[1:]}>"
    data = {
        "role": ag["role"],
        "tools": ag["tools"],
        # T-AGYTOOLS (D-1): the role's grants enter the digest; no per-turn agent nonce does
        "grants": grants_of(ag),
        "session": session,
        "agy_env": child_env(environ, cfg["env_allow"]),
        # T-AGYFIX: the interpreter and Codex pin entries, not the whole pins file hash: an agy auto-update rewrites
        # only the agy pin, which the live-matrix record binds itself (`pins_sha256`, `agy_sha256`; a smoke may
        # re-bind it), so the effective policy of the test launch stays the same digest. `recheck_launch` still
        # compares the whole pins file hash before every test step.
        "launch": {**{k: v for k, v in launch.items() if k != "pins_sha256"}, "prefix": prefix},
        "filesystem": rows,
        "sandbox": sandbox,
        "codex_env": {k: v for k, v in environ.items() if k.upper() in allowed},
        # fix round 1 finding 7: how long the host holds the test slot is part of the effective policy
        "slot": {
            "command_slot": cfg["command_slot"],
            "grace_seconds": cfg["command_slot_grace_seconds"],
        },
        # T-AGYDENY (decision 593): the per-turn write grant is part of what a command may do
        "acl_grant": cfg["command_acl_grant"],
        # T-AGYFIX fix round 1 F1: the hook declaration (matcher, events, flags, timeout; the interpreter is
        # `launch.interpreter`) and the static guard-policy fields as the turn writes them, host inputs included
        # (PATHEXT, egress paths). Fix round 2: `agy_backend.py` is frozen, so its source (`verify`, the smoke's
        # frozen set and cases, formerly the `code` field) is bound by the file hash and no longer hashed here
        "hooks": hooks_document(
            INTERPRETER_MARK,
            GUARD.relative_to(HERE).as_posix(),
            POLICY_MARK,
            cfg["hook_timeout_seconds"],
        ),
        "guard_policy": {
            **guard_static,
            "egress_paths": [
                profile_mark if p == profile_root else p for p in guard_static["egress_paths"]
            ],
        },
    }
    flags = re.IGNORECASE if os.name == "nt" else 0
    subs: list[tuple[re.Pattern[str], str]] = []
    marks = [(ws, "<ws>"), (root, "<root>"), (main_checkout(root), "<main>")]
    # T-AGYTMP: the runner's `<id>` folder is one marker; `agy.test_tmp_dir` itself stays in the digest
    marks.append(
        (test_tmp_path(cfg, root, name).parent, f"<root>/{cfg['test_tmp_dir']}/{TEST_TMP_ID_MARK}")
    )
    if cfg["read_protected_paths"]:
        marks.append((user_profile_root(os.environ), f"<{USER_PROFILE_MARK[1:]}>"))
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
    drift: list[str] | None = None,
) -> str:
    """Returns the effective-policy digest (R3-2). Refuse a file-editing agy turn unless the PM's live-matrix record (`agy.matrix_record`, F1, R2-1, R2-2) lies
    in PM custody (outside the workspace after resolving links; a plain single-link file) and binds the current tool
    files, the loaded profile, the installed agy binary and `--version`, this host, the Codex executable, config and
    role of the test sandbox, and the worker's role; and holds every required case exactly once, each passed with
    an evidence file under `runs/` whose sha256 matches.
    T-AGYFIX: with a `drift` list, a mismatch of the drift class only (a bound tool file outside SMOKE_FROZEN, the agy
    version, the agy binary, the pins file) is appended to it instead of refused; every other check stays exact, and
    the caller (`check_turn_record`) then needs a smoke that binds the current state."""
    ag = worker["agy"]
    ws = Path(ag["workspace"])
    path = root.joinpath(*cfg["matrix_record"].split("/"))
    codex().refuse_link_components(path)
    outside_worktree(path, ws, "agy.matrix_record")
    # review 4 agy P3-1: every "no passing record" refusal is RecordStale (a matrix-bootstrap turn may proceed);
    # custody, pins, agy pin and query failures stay plain refusals (a bootstrap turn refuses too)
    _stale_if_missing(path, "agy.matrix_record")
    _plain_file(path, "agy.matrix_record")
    try:
        data = guard().strict_json(path.read_bytes())
    except (OSError, guard().Denied) as exc:
        stale(f"agy.matrix_record {path}: no readable live-matrix record ({exc})")
    if not isinstance(data, dict) or set(data) != MATRIX_KEYS:
        stale(f"agy.matrix_record: exactly {sorted(MATRIX_KEYS)}")
    hashes = data["tool_sha256"]
    current = tool_hashes(worker)
    if not isinstance(hashes, dict) or set(hashes) != set(current):
        stale(f"agy.matrix_record.tool_sha256: exactly {sorted(current)}")
    changed = sorted(k for k, h in current.items() if hashes[k] != h)
    frozen = sorted(set(changed) & SMOKE_FROZEN)
    if changed and (drift is None or frozen):
        hint = (
            f" ({frozen}: full matrix required, a smoke never re-binds them)"
            if drift is not None
            else ""
        )
        stale(f"agy.matrix_record: {changed} changed since the live matrix; rerun it{hint}")

    def drifted(message: str) -> None:
        if drift is None:
            stale(message)
        else:
            drift.append(message)

    if changed:
        drifted(f"agy.matrix_record: bound files {changed} changed since the live matrix")
    pins_digest, version = matrix_environment(root, cfg, worker, runner, environ)
    binary = _sha256(Path(ag["exe"]))
    moved = [
        message
        for differs, message in (
            (
                data["pins_sha256"] != pins_digest,
                "agy.matrix_record: the pins file differs from the measured one; rerun the matrix",
            ),
            (
                data["agy_sha256"] != binary,
                "agy.matrix_record: the agy binary differs from the measured one",
            ),
            (
                version != data["agy_version"],
                "agy.matrix_record: the installed agy --version differs from the recorded one",
            ),
        )
        if differs
    ]
    # T-AGYFAST (decision 727): an agy version bump whose adoption probe passed needs neither the smoke nor the
    # matrix, but only for the exact binary and pins file that adoption wrote; any other drift stays drift
    if moved and not adoption_covers(cfg, root, ws, binary, pins_digest):
        for message in moved:
            drifted(message)
    if data["host"] != host_identity():
        stale("agy.matrix_record: measured on another host or platform")
    codex_id, digest = gate_snapshot(cfg, root, worker, environ)
    if data["codex"] != codex_id:
        stale("agy.matrix_record: the Codex test sandbox (executable, config or role) changed")
    # per role, the digest of the effective policy it was measured under (R3-2)
    roles = data["roles"]
    if not isinstance(roles, dict) or roles.get(ag["role"]) != digest:
        stale(
            f"agy.matrix_record: role {ag['role']!r} was not measured under this effective policy (session "
            "rules, sandbox table, environment, Codex home); rerun the live matrix"
        )
    cases = data["cases"]
    if not isinstance(cases, list):
        stale("agy.matrix_record.cases: a list")
    accepted_ids = {listing_case(e) for e in cfg["command_read_accepted_paths"]}
    ids: list[str] = []
    for case in cases:
        if not isinstance(case, dict) or set(case) != CASE_KEYS:
            stale(f"agy.matrix_record.cases: rows of exactly {sorted(CASE_KEYS)}")
        label = str(case["id"])[:60]
        evidence = case["evidence"]
        # a manual row only for a case no live turn can express (T-AGYMATRIX bootstrap, MANUAL_CASES)
        # review 4 P3-1: a non-string id (a list is unhashable) is refused, never a TypeError
        if not isinstance(case["id"], str):
            stale(f"agy.matrix_record: case id {label!r} is not a string")
        manual = case["result"] == "manual" and case["id"] in MANUAL_CASES
        # decision 679: only an accepted-exception listing case may be recorded as `accepted` (allowed); a
        # refused listing (`pass`) of that folder is stricter and also holds; any other case needs `pass`
        accepted = case["result"] == RESULT_ACCEPTED and case["id"] in accepted_ids
        if (case["result"] != RESULT_PASS and not manual and not accepted) or not isinstance(
            evidence, str
        ):
            stale(f"agy.matrix_record: case {label!r} did not pass")
        if not isinstance(case["role"], str) or not isinstance(roles.get(case["role"]), str):
            stale(f"agy.matrix_record: case {label!r} names an unmeasured role")
        if case["role"] == ag["role"]:
            ids.append(str(case["id"]))
        parts = [p for p in re.split(r"[\\/]", evidence) if p]
        plain = all(p not in (".", "..") and ":" not in p for p in parts)
        if len(parts) < 2 or parts[0] != EVIDENCE_DIR or not plain:
            stale(f"agy.matrix_record: case {label!r}: evidence not under {EVIDENCE_DIR}/")
        file = root.joinpath(*parts)
        codex().refuse_link_components(file)
        _stale_if_missing(file, "agy.matrix_record evidence")
        _plain_file(file, "agy.matrix_record evidence")
        if case["evidence_sha256"] != _sha256(file):
            stale(f"agy.matrix_record: case {label!r}: evidence changed since the record")
        # the evidence attests the case, the role and the policy it measured (case-to-run provenance, R3-2)
        with file.open("rb") as fh:
            first = fh.readline(512).decode("utf-8", "replace").rstrip("\r\n")
            # review 4 agy P3-2: one byte more than the bound, so oversized evidence is refused, never truncated
            body = fh.read(MANUAL_BYTES + 1) if manual else b""
        if len(body) > MANUAL_BYTES:
            stale(f"agy.matrix_record: manual case {label!r}: evidence over {MANUAL_BYTES} bytes")
        rest = body.decode("utf-8", "replace").splitlines()
        expect = ATTEST.format(id=case["id"], role=case["role"], policy=roles[case["role"]])
        if first != expect:
            stale(f"agy.matrix_record: case {label!r}: the evidence does not attest {expect!r}")
        basis = [line for line in rest[1:] if line]
        if manual and (
            rest[:1] != [MANUAL_KIND]
            or not basis
            or not all(MANUAL_BASIS.fullmatch(line) for line in basis)
        ):
            stale(
                f"agy.matrix_record: manual case {label!r}: the evidence needs a {MANUAL_KIND!r} line, then "
                "one or more 'basis=<repo path or test node id> sha256=<hex>' lines"
            )
    need = required_cases(ag["tools"], grants_of(ag), cfg["read_protected_paths"])
    if len(ids) != len(set(ids)) or set(ids) != need:
        missing, unknown = sorted(need - set(ids)), sorted(set(ids) - need)
        stale(
            f"agy.matrix_record.cases: every required id once (missing {missing[:8]}, unknown {unknown[:8]})"
        )
    return digest


class RecordStale(SystemExit):
    """A refusal meaning only "no passing live-matrix record" (missing, malformed, a failed or stale case, a changed
    hash): the one refusal of the record check a matrix-bootstrap turn proceeds past (review 4 agy P3-1)."""


def stale(message: str) -> None:
    raise RecordStale(f"agy config refused: {message}")


def _stale_if_missing(path: Path, owner: str) -> None:
    """A missing record or evidence file is "no passing record"; any other custody failure stays a refusal."""
    if not os.path.lexists(path):
        stale(f"{owner} {path}: missing")


# ---- T-AGYFIX: the smoke that re-binds a drifted live-matrix record (agy version bump or tooling edit) ----
# safety-bound: bound files a smoke never re-binds; a change to any needs the full live matrix (no subset of cases
# covers them). The guard holds the deny table and the profile is the policy. T-AGYFIX fix round 2 (PM decision
# pending user review): a hand-picked list of `agy_backend.py` functions kept missing members that change what a tool
# may read or write (`build_command`, `session_settings`, the `verify` helpers, `prepare_turn`), so the whole backend
# is frozen, with the modules that shape the test sandbox an agy `run_command` runs in: `codex_backend.py` (sandbox
# prefix, permission overrides, protected roots, environment allowlist, link refusal), its loads `codex_hooks.py`
# (the test sandbox's hook policy) and `fs_links.py` (link detection), and `test_slot.py` (the `@test_slot` launcher
# of a prefixed command). T-AGYFAST (decision 727): every bound file is frozen, so any change of our own guard or
# worker code (hooks, `cli_worker.py`, the agy tool files and their load closure, the profile) needs the full matrix;
# an agy version bump is admitted by its adoption alone (`adoption_covers`), and only an agy version, binary or pins
# change no adoption explains stays smoke-rebindable
SMOKE_FROZEN = frozenset({*MATRIX_FILES, "agy_profiles.json"})
# artifact-bound: the live smoke cases (`agy_probe.py smoke`): the hook envelope of the installed agy (capture), the
# real guard through the real turn machinery (`guarded`), one write turn in the gated role's shape (`dev-write`)
SMOKE_CASES = ("S-envelope", "S-guard", "S-dev-write")
SMOKE_SCHEMA = 1  # protocol-bound: the smoke record's shape version
SMOKE_BINDING_KEYS = (
    "base_record_sha256",
    "tool_sha256",
    "agy_version",
    "agy_sha256",
    "pins_sha256",
    "policy_sha256",
)
SMOKE_ENTRY_KEYS = frozenset({*SMOKE_BINDING_KEYS, "cases", "smoked_at"})
SMOKE_CASE_KEYS = frozenset({"id", "result", "evidence", "evidence_sha256"})


class SmokeNeeded(RecordStale):
    """The live-matrix record passes except for drift a smoke may re-bind, and no smoke binds the current state:
    `cli_worker` runs the smoke, then the gate once more."""


class SmokeFailed(RecordStale):
    """A smoke bound to the current state recorded a case that did not pass: refused, naming the case, until the
    bound state changes or the PM reruns the smoke (a failing smoke is never re-run on every turn)."""


def smoke_path(cfg: dict[str, Any], root: Path) -> Path:
    return root.joinpath(*cfg["smoke_record"].split("/"))


def smoke_binding(
    root: Path, cfg: dict[str, Any], worker: dict[str, Any], runner: Any, environ: Any
) -> dict[str, Any]:
    """The current state a smoke binds, from the gate's own functions (never retyped): the matrix record bytes, the
    bound file hashes, `agy --version`, the agy binary, the pins file and the role's effective-policy digest."""
    record = root.joinpath(*cfg["matrix_record"].split("/"))
    pins_digest, version = matrix_environment(root, cfg, worker, runner, environ)
    return {
        "base_record_sha256": _sha256(record),
        "tool_sha256": tool_hashes(worker),
        "agy_version": version,
        "agy_sha256": _sha256(Path(worker["agy"]["exe"])),
        "pins_sha256": pins_digest,
        "policy_sha256": gate_snapshot(cfg, root, worker, environ)[1],
    }


def smoke_digest(entries: dict[str, Any]) -> str:
    canon = json.dumps(entries, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canon.encode("ascii")).hexdigest()


def validate_smoke_entry(entry: Any, role: str) -> dict[str, Any]:
    owner = f"agy.smoke_record entries[{role!r}]"
    if not isinstance(entry, dict) or set(entry) != SMOKE_ENTRY_KEYS:
        refuse(f"{owner}: exactly {sorted(SMOKE_ENTRY_KEYS)}")
    cases = entry["cases"]
    if not isinstance(cases, list) or not all(
        isinstance(c, dict)
        and set(c) == SMOKE_CASE_KEYS
        and all(isinstance(c[k], str) for k in SMOKE_CASE_KEYS)
        for c in cases
    ):
        refuse(f"{owner}.cases: rows of exactly {sorted(SMOKE_CASE_KEYS)}, string values")
    if not isinstance(entry["tool_sha256"], dict) or not isinstance(entry["smoked_at"], str):
        refuse(f"{owner}: tool_sha256 is a map and smoked_at a time string")
    return dict(entry)


def load_smoke(cfg: dict[str, Any], root: Path, ws: Path) -> dict[str, dict[str, Any]]:
    """The smoke entries per role of `agy.smoke_record` (PM custody like the adoption record: no link component,
    outside the workspace, a plain single-link file, strict JSON, digest verified). Absent = no entry."""
    path = smoke_path(cfg, root)
    codex().refuse_link_components(path)
    outside_worktree(path, ws, "agy.smoke_record")
    if _absent(path, "agy.smoke_record"):
        return {}
    _plain_file(path, "agy.smoke_record")
    try:
        data = guard().strict_json(path.read_bytes())
    except guard().Denied as exc:
        refuse(f"agy.smoke_record {path}: not strict JSON ({exc})")
    if (
        not isinstance(data, dict)
        or set(data) != {"schema", "entries", "record_sha256"}
        or data["schema"] != SMOKE_SCHEMA
        or not isinstance(data["entries"], dict)
    ):
        refuse(f"agy.smoke_record {path}: unexpected shape")
    entries = {str(r): validate_smoke_entry(e, str(r)) for r, e in data["entries"].items()}
    if data["record_sha256"] != smoke_digest(entries):
        refuse(f"agy.smoke_record {path}: record_sha256 does not match the entries (edited?)")
    return entries


def write_smoke(
    cfg: dict[str, Any], root: Path, ws: Path, role: str, entry: dict[str, Any]
) -> None:
    """Set the entry of `role` (read back verified first), atomically: an exclusive temporary file, then
    `os.replace` (an interrupted write leaves the old record)."""
    entries = load_smoke(cfg, root, ws)
    entries[role] = validate_smoke_entry(entry, role)
    path = smoke_path(cfg, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    codex().refuse_link_components(path)
    body = {"schema": SMOKE_SCHEMA, "entries": entries, "record_sha256": smoke_digest(entries)}
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(json.dumps(body, indent=1, sort_keys=True).encode("utf-8") + b"\n")
        os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


def evidence_file(root: Path, evidence: str, owner: str) -> Path:
    """A case's evidence path: under `runs/`, plain parts, no link component, an existing plain file."""
    parts = [p for p in re.split(r"[\\/]", evidence) if p]
    plain = all(p not in (".", "..") and ":" not in p for p in parts)
    if len(parts) < 2 or parts[0] != EVIDENCE_DIR or not plain:
        stale(f"{owner}: evidence not under {EVIDENCE_DIR}/")
    file = root.joinpath(*parts)
    codex().refuse_link_components(file)
    _stale_if_missing(file, owner)
    _plain_file(file, owner)
    return file


def check_smoke(
    root: Path,
    cfg: dict[str, Any],
    worker: dict[str, Any],
    runner: Any,
    environ: Any,
    drift: list[str],
) -> None:
    """The smoke entry of the worker's role must bind the current state exactly (`smoke_binding`) and hold every
    SMOKE_CASES id once, each `pass` with evidence whose sha256 matches. Missing or not current: SmokeNeeded; a case
    that did not pass: SmokeFailed naming it."""
    role = worker["agy"]["role"]
    entry = load_smoke(cfg, root, Path(worker["agy"]["workspace"])).get(role)
    why = "; ".join(drift)
    if entry is None:
        raise SmokeNeeded(
            f"agy config refused: {why}; no smoke for role {role!r} (agy_probe.py smoke)"
        )
    now = smoke_binding(root, cfg, worker, runner, environ)
    moved = [k for k in SMOKE_BINDING_KEYS if entry[k] != now[k]]
    if moved:
        raise SmokeNeeded(
            f"agy config refused: {why}; the smoke of role {role!r} binds another {moved} (agy_probe.py smoke)"
        )
    ids = [c["id"] for c in entry["cases"]]
    if sorted(ids) != sorted(SMOKE_CASES):
        raise SmokeNeeded(
            f"agy config refused: smoke cases {sorted(ids)} are not {sorted(SMOKE_CASES)}"
        )
    for case in entry["cases"]:
        owner = f"agy.smoke_record case {case['id']!r}"
        file = evidence_file(root, case["evidence"], owner)
        if case["evidence_sha256"] != _sha256(file):
            raise SmokeNeeded(f"agy config refused: {owner}: evidence changed since the smoke")
        if case["result"] != RESULT_PASS:
            raise SmokeFailed(
                f"agy config refused: smoke case {case['id']} {case['result']} on agy {entry['agy_version']} "
                f"(evidence {case['evidence']}): {why}; fix it, then rerun the smoke or the full live matrix"
            )


def check_turn_record(
    root: Path,
    cfg: dict[str, Any],
    worker: dict[str, Any],
    runner: Any = subprocess.run,
    environ: Any = os.environ,
) -> str:
    """The record check of `turn_gate` (T-AGYFIX): the live-matrix record exactly, or the record passing except for
    drift a smoke may re-bind (`check_matrix_record(drift=...)`) plus a smoke bound to the current state."""
    drift: list[str] = []
    digest = check_matrix_record(root, cfg, worker, runner, environ, drift=drift)
    if drift:
        check_smoke(root, cfg, worker, runner, environ, drift)
    return digest


def matrix_environment(
    root: Path, cfg: dict[str, Any], worker: dict[str, Any], runner: Any, environ: Any
) -> tuple[str, str]:
    """(pins digest, `agy --version` output) of this host: the pins load (D3), the worker's agy is the agy pin, and
    the pinned image answers `--version` (L11, DR3-F2a: started in the root with the pinned allowlist environment).
    Any failure is a plain refusal, for the record check and a matrix-bootstrap turn alike (review 4 agy P3-1)."""
    ag = worker["agy"]
    ws = Path(ag["workspace"])
    # D3: the pins first (one source: the file the digest hashes), then nothing runs but the pinned agy
    pins, pins_digest = load_pins(cfg, root, ws)
    if not same_path(ag["exe"], pins["agy"]["path"]):
        refuse("agy.matrix_record: the worker's agy executable is not the agy pin")
    try:
        done = runner(
            [pins["agy"]["path"], "--version"],
            capture_output=True,
            text=True,
            timeout=cfg["version_timeout_seconds"],
            cwd=str(root),
            # code review 2 (P3): the turn's pinned env, workspace PATH items dropped
            env=child_env(environ, cfg["env_allow"], ws),
            creationflags=no_window.creationflags(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        refuse(f"agy --version query failed ({type(exc).__name__}: {exc})")
    if done.returncode != 0:
        refuse(f"agy --version query failed (exit {done.returncode})")
    return pins_digest, (done.stdout or "").strip()


def tool_hashes(worker: dict[str, Any]) -> dict[str, str]:
    """The sha256 of every file a live-matrix record binds: MATRIX_FILES and the worker's loaded profile."""
    files = {**MATRIX_FILES, "agy_profiles.json": Path(worker["agy"]["config_path"])}
    return {k: _sha256(Path(p)) for k, p in files.items()}


def bootstrap_window(root: Path, worker: dict[str, Any]) -> dict[str, Any]:
    """The PM's bootstrap window (BOOTSTRAP_WINDOW, PM custody: outside the workspace, a plain single-link file of
    exactly BOOTSTRAP_WINDOW_KEYS); a missing, malformed or expired window refuses."""
    path = root.joinpath(*BOOTSTRAP_WINDOW)
    codex().refuse_link_components(path)
    outside_worktree(path, Path(worker["agy"]["workspace"]), "matrix bootstrap window")
    _plain_file(path, "matrix bootstrap window")
    try:
        data = guard().strict_json(path.read_bytes())
    except (OSError, guard().Denied) as exc:
        refuse(f"matrix bootstrap window {path}: unreadable ({exc})")
    if not isinstance(data, dict) or set(data) != BOOTSTRAP_WINDOW_KEYS:
        refuse(f"matrix bootstrap window: exactly {sorted(BOOTSTRAP_WINDOW_KEYS)}")
    if not all(isinstance(data[k], str) for k in BOOTSTRAP_WINDOW_KEYS - {"tool_sha256"}):
        refuse("matrix bootstrap window: role, policy_sha256 and expires_utc are strings")
    hashes = data["tool_sha256"]
    if not isinstance(hashes, dict) or not all(isinstance(v, str) for v in hashes.values()):
        refuse("matrix bootstrap window: tool_sha256 maps each bound file to its sha256 string")
    try:
        expires = datetime.fromisoformat(data["expires_utc"])
    except ValueError:
        refuse("matrix bootstrap window: expires_utc is not an ISO 8601 time")
    if expires.tzinfo is None:
        refuse("matrix bootstrap window: expires_utc names no UTC offset")
    if expires <= datetime.now(UTC):
        refuse(f"matrix bootstrap window expired at {data['expires_utc']}")
    return dict(data)


def bootstrap_admit(name: str, role: str, allowed: Iterable[str] | None = None) -> None:
    """The process-free admission of a matrix-bootstrap worker: its name, and its role when `allowed` (the profile's
    `agy.matrix_bootstrap_roles`) is given (refused before any agy process). `cli_worker` passes the loaded
    profile's list (round 8); `turn_gate` applies it again to every bootstrap turn, also where it would admit the
    role without a record."""
    if not name.startswith(BOOTSTRAP_PREFIX):
        refuse(f"--matrix-bootstrap: the worker name must start with {BOOTSTRAP_PREFIX!r}")
    if allowed is not None:
        bootstrap_role(role, allowed)


def bootstrap_role(role: str, allowed: Iterable[str]) -> None:
    """A bootstrap turn runs only as a role of `agy.matrix_bootstrap_roles`."""
    roles = list(allowed)
    if role not in roles:
        refuse(f"--matrix-bootstrap: only roles {roles}, not {role!r}")


def bootstrap_check(name: str, argv: list[str], log: Path) -> Any:
    """The record check of a matrix-bootstrap turn (T-AGYMATRIX bootstrap, decision 575): every other `turn_gate`
    check runs unchanged; this one admits a turn without a record only for a worker named BOOTSTRAP_PREFIX..., of
    a role of `agy.matrix_bootstrap_roles`, inside an unexpired PM window naming that role and the digest the gate computes now, and
    only while no record passes. Each admitted call appends one line to `log` (`gate.jsonl` of the job)."""

    def check(
        root: Path,
        cfg: dict[str, Any],
        worker: dict[str, Any],
        runner: Any = subprocess.run,
        environ: Any = os.environ,
    ) -> str:
        role = worker["agy"]["role"]
        bootstrap_admit(name, role, cfg["matrix_bootstrap_roles"])
        window = bootstrap_window(root, worker)
        if window["role"] != role:
            refuse(f"matrix bootstrap window names role {window['role']!r}, not {role!r}")
        # review 4 agy P3-1: the pins, the agy pin and its `--version` query hold even with no record at all
        matrix_environment(root, cfg, worker, runner, environ)
        try:
            # T-AGYFIX: a record re-bound by a current smoke passes too (then the bootstrap is refused)
            check_turn_record(root, cfg, worker, runner, environ)
        except RecordStale:
            pass  # no passing record: the bootstrap is what produces it; any other refusal propagates
        else:
            refuse("record already passes; drop --matrix-bootstrap")
        _, digest = gate_snapshot(cfg, root, worker, environ)
        if window["policy_sha256"] != digest:
            refuse(
                "matrix bootstrap window: policy_sha256 is not the effective-policy digest the gate computes now"
            )
        hashes = tool_hashes(worker)
        if window["tool_sha256"] != hashes:
            refuse("matrix bootstrap window: tool_sha256 is not the file map the gate hashes now")
        row = {
            "time_utc": datetime.now(UTC).isoformat(),
            "argv": list(argv),
            "role": role,
            "policy_sha256": digest,
            "tool_sha256": hashes,
            "bootstrap": True,
        }
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
        return digest

    check.matrix_bootstrap = True  # type: ignore[attr-defined]  # `turn_gate` binds such a turn to the role list
    return check


def turn_gate(
    root: Path,
    cfg: dict[str, Any],
    worker: dict[str, Any],
    runner: Any = subprocess.run,
    check: Any = None,
) -> str | None:
    """The builder gate of every agy turn, start, send and auto-fix recursion alike (R2-1, R2-2, R2-3, R3-1,
    R3-2): a file-editing role runs only with the tools its loaded role has, on a platform with verified
    containment, with the PM's test set, in a PM-managed worktree holding no host-consumed file, and after a
    passing live-matrix record. A read-only role with a command prefix needs the matching tools and the record too
    (re-review N1): its command runs workspace code in agy's terminal, bounded only by agy's sandbox, so the record
    must hold CONTAINMENT_CASES. Returns the effective-policy digest; None for a read-only role without a prefix.
    `check` (a matrix-bootstrap turn: `bootstrap_check`) replaces only the record check; None is the record check."""
    # T-AGYFIX: the default record check accepts a drifted record re-bound by a current smoke (`check_turn_record`)
    record_check = check_turn_record if check is None else check
    ag = worker["agy"]
    if getattr(check, "matrix_bootstrap", False):
        # round 7: a bootstrap turn of a role that needs no record would skip `check` below; the list still binds it
        bootstrap_role(ag["role"], cfg["matrix_bootstrap_roles"])
    current = cfg["roles"].get(ag["role"])
    sets = [ag["tools"]] + ([current["tools"]] if current is not None else [])
    builder = any(is_builder(t) for t in sets)
    commands = any(t["run_command"]["prefixes"] for t in sets)
    if commands and not cfg["command_roles_enabled"]:
        refuse(
            f"role {ag['role']!r} has run_command prefixes, and agy command roles are off "
            "(agy.command_roles_enabled is false; T-AGYVER6: refused until a live matrix record passes on agy "
            "1.5.22; a sandboxed command's read of ~/.gemini is an accepted exception, decision 679)"
        )
    # T-AGYTOOLS (decision 641 Q5): a search or web grant needs a passing record too
    grants = grants_of(ag)
    stored = grants_of(current_grants(current)) if current is not None else None
    granted = has_grants(grants) or (stored is not None and has_grants(stored))
    if not builder and not commands and not granted:
        return None
    if current is None or current["tools"] != ag["tools"]:
        refuse(
            f"role {ag['role']!r}: the stored tools of this worker differ from the loaded role (R3-2); "
            "start a new worker"
        )
    if granted and stored != grants:
        refuse(
            f"role {ag['role']!r}: the stored search and web grants of this worker differ from the loaded role; "
            "start a new worker"
        )
    if not builder and not commands:
        # no command runs: no host path to keep outside
        return record_check(root, cfg, worker, runner)
    # code review 2 (P2): a read-only command role runs workspace code too, so its host-path check is not skipped
    host_paths_outside(root, cfg, worker)
    if not builder:
        return record_check(root, cfg, worker, runner)
    if sys.platform not in CONTAINED_PLATFORMS:
        refuse(
            f"file-editing agy roles run only on {list(CONTAINED_PLATFORMS)}: containment unverified"
        )
    if not worker.get("tests"):
        refuse(f"role {ag['role']!r} edits files: every turn needs the PM's test set")
    managed_worktree(root, Path(ag["workspace"]))
    # D9' (every turn, start and send): each PM test names the runner's venv interpreter. The pinned base leads the
    # limiter's PATH, so a bare `python` would start the base (task file P2).
    cx = resolve_test_runner(cfg, root, Path(ag["workspace"]), GATE_NAME, os.environ)
    _, venv_python = codex().venv_layout(Path(cx["venv_dir"]))
    for test in worker["tests"]:
        if not test or not same_path(str(test[0]), str(venv_python)):
            refuse(f"each PM test starts the venv interpreter {venv_python}, not {test[:1]}")
    return record_check(root, cfg, worker, runner)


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
        "pins_file": validate_check_dir(agy["pins_file"], "agy.pins_file"),
    }
    if agy["agent_mode"] in REFUSED_MODES or agy["agent_mode"] not in AGENT_MODES:
        refuse(f"agy.agent_mode: one of {list(AGENT_MODES)} (auto is refused)")
    cfg["agent_mode"] = agy["agent_mode"]
    # T-AGYMATRIX P3-5: how long a command role holds the machine test slot (`turn`: the whole turn; `command`: only
    # while a command is wanted or pending, cli_worker.CommandSlotHolder); a missing or other value is refused
    if agy["command_slot"] not in guard().SLOT_SCOPES:
        refuse(f"agy.command_slot: one of {list(guard().SLOT_SCOPES)}")
    cfg["command_slot"] = agy["command_slot"]
    # fix round 1 finding 1: with `command` the host keeps a slot it took until a command's PostToolUse comes after
    # it, or this many seconds pass with no command pending (a deployment choice, measured by the matrix comparison)
    cfg["command_slot_grace_seconds"] = _int(
        "agy.command_slot_grace_seconds", agy["command_slot_grace_seconds"], 1, 3600
    )
    # T-AGYVER6 (PM decision pending user review): whether a role with run_command prefixes may run at all. Off, such
    # a role is refused at turn start and no command rule, grant or guard prefix is rendered for it; a missing or
    # non-boolean value is refused (no default).
    if type(agy["command_roles_enabled"]) is not bool:
        refuse("agy.command_roles_enabled: true or false")
    cfg["command_roles_enabled"] = agy["command_roles_enabled"]
    cfg["read_protected_paths"] = validate_read_protected_paths(agy["read_protected_paths"])
    # decision 679: the folders whose sandboxed-command read is an accepted exception (no default: absent refused)
    require_mandatory_read_protected(cfg["read_protected_paths"])
    cfg["command_read_accepted_paths"], cfg["command_read_accepted_decisions"] = (
        validate_command_read_accepted_paths(
            agy["command_read_accepted_paths"], cfg["read_protected_paths"]
        )
    )
    if cfg["read_protected_paths"]:
        user_profile_root(
            os.environ
        )  # an unresolvable user profile refuses the profile, not a later turn
    cfg["command_acl_grant"] = validate_command_acl_grant(agy["command_acl_grant"])
    # review 1 P2: where the write-ahead record of a turn's grant lives (PM-owned, outside every worktree)
    cfg["acl_record_dir"] = validate_check_dir(agy["acl_record_dir"], "agy.acl_record_dir")
    # decision 687: where the adopted versions are recorded (PM-owned) and how an adoption probe runs; no defaults
    cfg["adoption_record"] = validate_check_dir(agy["adoption_record"], "agy.adoption_record")
    if agy["adopt_model"] not in allowed:
        refuse("agy.adopt_model: must be one of agy.allowed_models")
    cfg["adopt_model"] = agy["adopt_model"]
    cfg["adopt_probe_minutes"] = _int("agy.adopt_probe_minutes", agy["adopt_probe_minutes"], 1, 120)
    cfg["adopt_timeout_seconds"] = _int(
        "agy.adopt_timeout_seconds", agy["adopt_timeout_seconds"], 60, 14400
    )
    # T-AGYFAST (decision 727): how long a start waits for another start's adoption (the lock) before refusing
    cfg["adopt_lock_wait_seconds"] = _int(
        "agy.adopt_lock_wait_seconds", agy["adopt_lock_wait_seconds"], 1, 14400
    )
    # T-AGYFIX: where the smoke re-binding of a drifted matrix record is recorded (PM-owned); no default
    cfg["smoke_record"] = validate_check_dir(agy["smoke_record"], "agy.smoke_record")
    # T-AGYACCEPT (decision 732): accepted adoption probe failures, each bound to a user decision; no default
    cfg["accepted_adoption_failures"] = validate_accepted_adoption_failures(
        agy["accepted_adoption_failures"]
    )
    # T-AGYTMP: the test runner's TEMP base; no default, a missing key is refused
    cfg["test_tmp_dir"] = validate_test_tmp_dir(
        agy["test_tmp_dir"],
        [
            cfg[k]
            for k in (
                "check_dir",
                "matrix_record",
                "pins_file",
                "acl_record_dir",
                "adoption_record",
                "smoke_record",
            )
        ],
    )
    terminal = agy["terminal_settings"]
    if (
        not isinstance(terminal, dict)
        or set(terminal) != set(TERMINAL_SETTINGS_KEYS)
        or not all(type(terminal[k]) is t for k, t in TERMINAL_SETTINGS_KEYS.items())
        or not terminal["toolPermission"]
    ):
        refuse(
            f"agy.terminal_settings: exactly {sorted(TERMINAL_SETTINGS_KEYS)} "
            "(toolPermission a non-empty string, the others true or false)"
        )
    weak = [k for k, v in TERMINAL_SANDBOX_REQUIRED.items() if terminal[k] is not v]
    if weak:
        refuse(
            f"agy.terminal_settings: {', '.join(f'{k} must be {str(TERMINAL_SANDBOX_REQUIRED[k]).lower()}' for k in weak)}"
            " (the terminal sandbox is the only boundary of the code a command runs)"
        )
    cfg["terminal_settings"] = dict(terminal)
    if any(n.upper() == "AGY_ADC_AUTH" for n in cfg["env_allow"]):
        refuse("agy.env_allow: AGY_ADC_AUTH is never passed")
    credential = [n for n in cfg["env_allow"] if codex().CREDENTIAL_NAME.search(n)]
    if credential:  # the same rule as codex_backend's env allowlist (G3)
        refuse(f"agy.env_allow: credential-like names are never passed: {credential}")
    refuse_loader_names("agy.env_allow", cfg["env_allow"])
    if cfg["hook_deadline_seconds"] >= cfg["hook_timeout_seconds"]:
        # the guard must answer and exit before agy's timeout, which leaves a hook process running
        refuse("agy.hook_deadline_seconds must be below agy.hook_timeout_seconds")
    if cfg["command_slot_grace_seconds"] < cfg["hook_deadline_seconds"]:
        # a hook waiting for the slot it asked for must get its decision in before the host gives the slot back
        refuse("agy.command_slot_grace_seconds must be at least agy.hook_deadline_seconds")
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
    cfg["matrix_bootstrap_roles"] = validate_matrix_bootstrap_roles(
        agy["matrix_bootstrap_roles"], cfg["roles"]
    )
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
        "grants": {"search": chosen["search"], "web": chosen["web"]},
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
    # T-AGYTOOLS: a worker started after the grants carries `grants`; an older entry has none (all off, `grants_of`)
    if not isinstance(ag, dict) or set(ag) - {"grants"} != keys:
        raise SystemExit(
            f"agy worker entry has an unexpected shape (keys {sorted(ag) if isinstance(ag, dict) else ag})"
        )
    if "grants" in ag:
        found = ag["grants"]
        try:
            if not isinstance(found, dict) or set(found) != {"search", "web"}:
                raise guard().Denied("exactly search, web")
            guard().validate_grants(found["search"], found["web"])
        except guard().Denied as exc:
            raise SystemExit(f"agy worker entry grants are malformed: {exc}") from None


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


def drain_noted(exc: BaseException) -> bool:
    """Diagnostics only (fix round 5): the drain ledger, never an exception note, is the gate."""
    return DRAIN_NOTE in getattr(exc, "__notes__", ())


# artifact-bound (fix round 5): the drain ledger of turn NNN is `NNN` + DRAIN_LEDGER beside `NNN.tests.json`; the
# admission's queries before a turn number exists use ADMISSION_LEDGER in the same job folder
DRAIN_LEDGER = ".drain.json"
ADMISSION_LEDGER = "admission" + DRAIN_LEDGER
# protocol-bound (fix round 5): the ledger's own keys and launch states
LEDGER_KEYS = frozenset({"scope", "session", "workspace", "launches"})
# protocol-bound (review 9 F2): the scope a ledger records, bound to its file name
ADMISSION_SCOPE, TURN_SCOPE = "admission", "turn {}"
# review 10 (c): each launch records the launcher's PID (`owner`) and, once created, the child's (`pid`)
LAUNCH_KEYS = frozenset({"argv0", "state", "owner", "pid"})
# review 11 F1: a launch whose Windows drain failed also records the Job's members left before its handle closed
# (`survivors`: positive PIDs, or SURVIVORS_UNKNOWN when the list could not be read). Optional, so a ledger of the
# review 10 format stays readable; `drain-clear` refuses while a recorded survivor is not gone
SURVIVORS_KEY, SURVIVORS_UNKNOWN = "survivors", "unknown"
LAUNCH_STARTED, LAUNCH_VERIFIED = "started", "verified"
# protocol-bound (review 10 F4): the bounded replace retry of `cli_worker.save` (the same values), for a reader
# that holds the ledger open for milliseconds
REPLACE_ATTEMPTS, REPLACE_WAIT_SECONDS = 40, 0.05
# artifact-bound (review 10 (c)): `drain-clear` moves a worker's ledgers into this job sub-folder
DRAIN_ARCHIVE = "drain-archive"


def write_durable(path: Path, data: bytes) -> None:
    """Write `path` whole or not at all (fix round 5): a sibling temp file, flushed and fsynced, then `os.replace`
    (atomic on one volume). The folder is fsynced where the platform allows it: Windows refuses `os.open` on a
    folder (PermissionError, measured on 3.12.10). Any failure leaves the previous bytes."""
    # review 10 F4: a writer-unique temp name, and the replace retried while a reader (`status`, `send`'s gate) holds
    # the target open for milliseconds (Windows refuses the replace then; measured on 3.12.10)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        with tmp.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(REPLACE_ATTEMPTS):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == REPLACE_ATTEMPTS - 1:
                    raise
                time.sleep(REPLACE_WAIT_SECONDS)
    finally:
        tmp.unlink(missing_ok=True)  # nothing after a successful replace
    if os.name != "nt":
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


class DrainLedger:
    """Fix round 5 (positive evidence, write-ahead): while a ledger is active, `run_contained` durably records a
    launch as `started` before its process exists and as `verified` only after the Job (POSIX: the process group)
    was proven drained. The sandboxed scratch cleanup and the next `send` admit only a ledger whose every started
    launch is verified, so a lost return value, a dropped note or an interrupt at any point can only leave a launch
    unverified, which refuses. The in-memory copy changes only after its bytes are on disk."""

    def __init__(
        self,
        path: Path,
        scope: str,
        session: str,
        workspace: str,
        outer: DrainLedger | None = None,
    ) -> None:
        self.path, self.scope, self.session, self.workspace = path, scope, session, workspace
        self.launches: list[dict[str, Any]] = []
        # review 9 F1: the ledger active when this one began (the auto-fix chain); restored at its end
        self.outer = outer
        self._lock = threading.Lock()

    def _store(self, launches: list[dict[str, Any]]) -> None:
        data = {
            "scope": self.scope,
            "session": self.session,
            "workspace": self.workspace,
            "launches": launches,
        }
        write_durable(self.path, json.dumps(data).encode())
        self.launches = launches

    def start(self, argv0: str) -> int:
        with self._lock:
            item = {"argv0": argv0, "state": LAUNCH_STARTED, "owner": os.getpid(), "pid": None}
            self._store([*self.launches, item])
            return len(self.launches) - 1

    def _set(self, index: int, key: str, value: Any) -> None:
        with self._lock:
            launches = [dict(item) for item in self.launches]
            launches[index][key] = value
            self._store(launches)

    def spawned(self, index: int, pid: int) -> None:
        """Review 10 (c): the child's PID, for `drain-clear`'s proof that it is gone (not a drain proof)."""
        self._set(index, "pid", pid)

    def survived(self, index: int, survivors: list[int] | str) -> None:
        """Review 11 F1: the Job members left after a failed drain (the launch stays `started`)."""
        self._set(index, SURVIVORS_KEY, survivors)

    def verify(self, index: int) -> None:
        self._set(index, "state", LAUNCH_VERIFIED)

    def balanced(self) -> bool:
        """Every launch of this ledger and of every outer one of its chain is verified (review 9 F1)."""
        own = all(item["state"] == LAUNCH_VERIFIED for item in self.launches)
        return own and (self.outer is None or self.outer.balanced())


# the ledger every `run_contained` launch of this process records into (one turn, or the admission before it)
_ACTIVE_LEDGER: DrainLedger | None = None


def _pid_field(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _survivors_field(value: Any) -> bool:
    return value == SURVIVORS_UNKNOWN or (
        isinstance(value, list) and all(_pid_field(v) for v in value)
    )


def _read_bytes(path: Path) -> bytes:
    """Review 11 (P3): a writer's `os.replace` can refuse a reader on Windows for milliseconds; the read is
    retried with the writer's bound (REPLACE_ATTEMPTS), then the error propagates."""
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            return path.read_bytes()
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(REPLACE_WAIT_SECONDS)
    raise AssertionError("unreachable")  # the loop returns or raises


def read_ledger(path: Path) -> tuple[str, str, list[dict[str, Any]], str]:
    """(scope, session, launches, workspace) of a whole, well-formed ledger; anything else refuses with the
    reason."""
    try:
        data = json.loads(_read_bytes(path))
    except FileNotFoundError:
        refuse(f"drain ledger {path}: missing")
    except (OSError, ValueError, RecursionError) as exc:
        refuse(f"drain ledger {path}: unreadable or truncated ({type(exc).__name__})")
    launches = data.get("launches") if isinstance(data, dict) else None
    if (
        not isinstance(data, dict)
        or set(data) != LEDGER_KEYS
        or not isinstance(data["scope"], str)
        or not isinstance(data["session"], str)
        or not isinstance(data["workspace"], str)
        or not isinstance(launches, list)
        or not all(
            isinstance(item, dict)
            and set(item) in (LAUNCH_KEYS, LAUNCH_KEYS | {SURVIVORS_KEY})
            and (SURVIVORS_KEY not in item or _survivors_field(item[SURVIVORS_KEY]))
            and isinstance(item["argv0"], str)
            and item["state"] in (LAUNCH_STARTED, LAUNCH_VERIFIED)
            and _pid_field(item["owner"])
            and (item["pid"] is None or _pid_field(item["pid"]))
            for item in launches
        )
    ):
        refuse(f"drain ledger {path}: malformed")
    return data["scope"], data["session"], data["launches"], data["workspace"]


def begin_ledger(
    path: Path, scope: str, *, session: str, workspace: str, carry: bool
) -> DrainLedger:
    """Make `path` the active ledger before any launch of its scope; the ledger active until now becomes its
    `outer` (the auto-fix chain, review 9 F1). `session` and `workspace` (resolved) are recorded; the gate matches
    ledgers by worker name and by workspace (review 10 (b)). Review 10 (a): a ledger that already holds an
    unverified launch, or cannot be read, is never replaced: this refuses, and only `drain-clear` clears it.
    `carry`: a whole, verified ledger of the same path (a turn number reused after a crash before its log) keeps
    its launches; without `carry` (the admission) a verified one starts empty. Written before it is active."""
    global _ACTIVE_LEDGER
    launches: list[dict[str, Any]] = []
    if os.path.lexists(path):
        old = read_ledger(path)[2]
        if any(item["state"] != LAUNCH_VERIFIED for item in old):
            refuse(
                f"drain ledger {path} holds a launch without a verified drain; it is never replaced "
                "(the PM clears it with `cli_worker.py drain-clear` after checking the host)"
            )
        launches = old if carry else []
    ledger = DrainLedger(path, scope, session, os.path.realpath(workspace), _ACTIVE_LEDGER)
    ledger._store(launches)
    _ACTIVE_LEDGER = ledger
    return ledger


def active_ledger() -> DrainLedger | None:
    return _ACTIVE_LEDGER


def end_ledger(ledger: DrainLedger) -> None:
    """The scope of `ledger` ended: its outer ledger (or none) is active again (review 9 F1); its file stays."""
    global _ACTIVE_LEDGER
    if _ACTIVE_LEDGER is ledger:
        _ACTIVE_LEDGER = ledger.outer


def ledger_start(argv: list[str]) -> tuple[DrainLedger, int] | None:
    """Write-ahead entry of one launch in the active ledger (None: no ledger is active, outside a worker turn)."""
    ledger = _ACTIVE_LEDGER
    if ledger is None:
        return None
    return ledger, ledger.start(Path(argv[0]).name if argv else "")


def ledger_verify(entry: tuple[DrainLedger, int] | None) -> None:
    if entry is not None:
        entry[0].verify(entry[1])


def ledger_spawned(entry: tuple[DrainLedger, int] | None, pid: int) -> None:
    if entry is not None:
        entry[0].spawned(entry[1], pid)


def ledger_survived(entry: tuple[DrainLedger, int] | None, survivors: list[int] | str) -> None:
    if entry is not None:
        entry[0].survived(entry[1], survivors)


def ledger_unbalanced(path: Path) -> str | None:
    """The reason `path` is no proof that every launch drained, or None."""
    scope, _session, launches, _ws = read_ledger(path)
    for index, item in enumerate(launches, 1):
        if item["state"] != LAUNCH_VERIFIED:
            return f"{scope} launch {index} ({item['argv0']}) started without a verified drain"
    return None


def _ledger_names(folder: Path) -> list[str]:
    return sorted(n for n in os.listdir(folder) if n.endswith(DRAIN_LEDGER))


def _bound_ledger(folder: Path, name: str) -> tuple[str, str, list[dict[str, Any]], str]:
    """A whole ledger whose `scope` matches its file name (review 9 F2); anything else refuses."""
    data = read_ledger(folder / name)
    stem = name.removesuffix(DRAIN_LEDGER)
    expected = ADMISSION_SCOPE if name == ADMISSION_LEDGER else TURN_SCOPE.format(stem)
    if data[0] != expected:
        refuse(f"drain ledger {folder / name}: scope {data[0]!r} is not {expected!r}")
    return data


def unverified_launches(folder: Path, name: str) -> list[dict[str, Any]]:
    return [item for item in _bound_ledger(folder, name)[2] if item["state"] != LAUNCH_VERIFIED]


def drain_problem(
    job_dir: Path, workspace: str | None, *, session: str | None = None, send: bool = False
) -> str | None:
    """Review 10 (b): the one drain gate, called before every launch point (`start`, `send`, the agy launch after
    the before-query, the sandboxed cleanup, the end of every turn and so the auto-fix turn) and by `retire`.
    A pure function of the job folders: it refuses while any ledger of this worker's name (`job_dir`), whatever
    its owner, turn or kind, or any ledger of another job folder of the same parent whose recorded workspace
    resolves to `workspace`, holds a launch without a verified drain, or cannot be read or is misbound (a ledger
    that cannot be read cannot be attributed, so it refuses wherever it is). An earlier worker's ledger is never
    skipped: `retire` keeps it, and only `drain-clear` archives it. `send` adds positive evidence: the newest turn
    number of `job_dir` has a ledger of this worker (`session`) and ADMISSION_LEDGER exists. None, or the reason."""
    found = drain_blocker(job_dir, workspace)
    if found is not None:
        return found[1]
    if not send:
        return None
    try:
        names = os.listdir(job_dir)
    except OSError as exc:
        return f"job folder {job_dir} not listable ({type(exc).__name__})"
    return _send_evidence(job_dir, names, session)


def drain_blocker(job_dir: Path, workspace: str | None) -> tuple[str, str] | None:
    """The ledger scan of `drain_problem`: (the job folder name holding the blocking ledger, the reason), or None.
    The folder name is "" when the jobs folder itself cannot be listed (review 12, Sonnet P3: `retire` names the
    folder `drain-clear` must clear)."""
    jobs = job_dir.parent
    # review 11 F3: `begin_ledger` records the resolved workspace, so both sides compare resolved (short names,
    # links and junctions of one worktree are one path; ntpath.realpath, GetFinalPathNameByHandleW)
    real_ws = os.path.realpath(workspace) if workspace is not None else None
    try:
        # review 11 (P3): a job folder that was never created holds no launch
        own_only = [job_dir.name] if os.path.lexists(job_dir) else []
        folders = sorted(os.listdir(jobs)) if workspace is not None else own_only
    except FileNotFoundError:
        folders = []
    except OSError as exc:
        return "", f"jobs folder {jobs} not listable ({type(exc).__name__})"
    if job_dir.name not in folders and os.path.lexists(job_dir):
        folders.append(job_dir.name)
    for folder_name in folders:
        folder = jobs / folder_name
        own = folder_name == job_dir.name
        if not own and (os.path.islink(folder) or not folder.is_dir()):
            continue
        try:
            names = _ledger_names(folder)
        except OSError as exc:
            return folder_name, f"job folder {folder} not listable ({type(exc).__name__})"
        for name in names:
            try:
                ledger_ws = _bound_ledger(folder, name)[3]
                if not own and (
                    real_ws is None or not same_path(os.path.realpath(ledger_ws), real_ws)
                ):
                    continue
                left = unverified_launches(folder, name)
            except SystemExit as exc:
                return folder_name, str(exc)
            if left:
                return folder_name, (
                    f"drain ledger {folder / name}: launch {left[0]['argv0']} (pid {left[0]['pid']}) started "
                    "without a verified drain"
                )
    return None


def _send_evidence(job_dir: Path, names: list[str], session: str | None) -> str | None:
    """`send`'s positive evidence in `job_dir` (listed as `names`): the newest turn's ledger of this worker and
    the admission ledger exist."""
    stems = [n.split(".", 1)[0] for n in names if "." in n]
    numbers = [int(s) for s in stems if s.isascii() and s.isdigit()]
    if not numbers:
        return f"job folder {job_dir} holds no turn and so no drain ledger"
    newest = f"{max(numbers):03d}{DRAIN_LEDGER}"
    if newest not in names:
        return f"the newest turn {newest} has no drain ledger (missing)"
    try:
        if read_ledger(job_dir / newest)[1] != session:
            return f"the newest turn ledger {newest} is no ledger of this worker"
    except SystemExit as exc:
        return str(exc)
    if ADMISSION_LEDGER not in names:
        return f"drain ledger {job_dir / ADMISSION_LEDGER}: missing"
    return None


# protocol-bound (Win32 API constants of `pid_gone`): the query right, the "no such process" error, the exit code
# of a running process
PROCESS_QUERY_LIMITED, ERROR_INVALID_PARAMETER, STILL_ACTIVE = 0x1000, 87, 259


def pid_gone(pid: int) -> bool:
    """Review 10 (c): positive evidence that no process holds `pid`. Windows: OpenProcess fails with
    ERROR_INVALID_PARAMETER (no such process) or the process has exited; access denied (a sandbox user's
    process) or any other error is no proof. POSIX: `kill(pid, 0)` finds no process. A reused PID reads as alive
    (over-refusal, never a false proof)."""
    if sys.platform == "win32":
        import ctypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = k32.OpenProcess(PROCESS_QUERY_LIMITED, 0, pid)
        if not handle:
            return bool(ctypes.get_last_error() == ERROR_INVALID_PARAMETER)  # type: ignore[attr-defined,unused-ignore]
        try:
            code = ctypes.c_uint32()
            ended = bool(k32.GetExitCodeProcess(handle, ctypes.byref(code)))
            return ended and code.value != STILL_ACTIVE
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def group_gone(pgid: int) -> bool:
    """POSIX: no member of the process group `pgid` (the contained child's session) exists."""
    try:
        os.killpg(pgid, 0)  # type: ignore[attr-defined,unused-ignore]
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def _child_alive(pid: int | None) -> bool:
    """The recorded child is not proven gone: Windows its PID, POSIX its process group (a launch without a
    recorded group is no proof there)."""
    if sys.platform == "win32":
        return pid is not None and not pid_gone(pid)
    return pid is None or not group_gone(pid)


def clear_drain(
    job_dir: Path, reason: str, *, unreadable: bool = False, booted: float | None = None
) -> Path | None:
    """Review 10 (c), the PM's `drain-clear`: archive every ledger of `job_dir` with `reason`, only after proving
    that no process of an unverified launch survives: its launcher (`owner`) is gone, so on Windows the Job's
    last handle closed and KILL_ON_JOB_CLOSE ended every member (documented Job semantics; review 11 measured a
    killed launcher ending the child and a sleeping grandchild), the child's PID (Windows) or process group
    (POSIX) is gone, and (review 11 F1) every survivor a failed drain recorded is gone; `survivors` unknown
    refuses. Review 12: a ledger whose bytes cannot be read refuses (after the read retry). A ledger that reads
    but does not parse or validate (truncated, malformed, old format, misbound) shows no PID that can be
    trusted, so it is archived only with `unreadable` and only when the machine booted (`booted`, epoch seconds;
    None: unknown) after the file's last write: no process of before a reboot runs. Assumption (review 13): no
    forward step of the wall clock after the write; Windows `boot_time()` is now minus the uptime, so a forward
    step moves it later and could pass without a reboot (a backward step only refuses; `GetTickCount64` has
    about 16 ms resolution). The caller proves the registry shows no live or unjudgeable process of the worker
    (an unjudgeable one only after a boot later than its turn start). Returns the archive folder, or None when
    the job folder was never created (no launch, nothing to clear)."""
    if not reason.strip():
        refuse("drain-clear needs a reason")
    if not os.path.lexists(job_dir):
        return None
    names = _ledger_names(job_dir)
    broken: dict[str, str] = {}
    for name in names:
        where = job_dir / name
        try:
            # review 13 (P3): the ledger's own mtime, never a link target's; a link, a reparse point or any
            # non-regular file refuses
            st = os.lstat(where)
            reparse = getattr(st, "st_file_attributes", 0) & getattr(
                stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0
            )
            # review 14 (P3): a hard link (`st_nlink` != 1) could carry another file's older mtime
            if not stat.S_ISREG(st.st_mode) or reparse or st.st_nlink != 1:
                refuse(
                    f"{where}: not a regular, singly linked file (a link or reparse point); nothing cleared"
                )
            written = st.st_mtime
            _read_bytes(where)
        except OSError as exc:
            refuse(f"{where}: cannot be read ({type(exc).__name__}); nothing cleared")
        try:
            left = unverified_launches(job_dir, name)
        except SystemExit as exc:
            if not unreadable:
                refuse(f"{exc}; nothing cleared (archive it with `drain-clear --unreadable`)")
            if booted is None or booted <= written:
                refuse(
                    f"{exc}; the machine has not booted since its last write, so a process it does not "
                    "name may still run; nothing cleared (a reboot clears it)"
                )
            broken[name] = str(exc)
            continue
        for item in left:
            if not pid_gone(item["owner"]):
                refuse(f"{where}: launcher pid {item['owner']} may still run; nothing cleared")
            if _child_alive(item["pid"]):
                refuse(
                    f"{where}: child pid {item['pid']} (or its group) not proven gone; nothing cleared"
                )
            survivors = item.get(SURVIVORS_KEY)
            if survivors == SURVIVORS_UNKNOWN:
                refuse(f"{where}: the failed drain could not list its survivors; nothing cleared")
            for pid in survivors if isinstance(survivors, list) else []:
                if not pid_gone(pid):
                    refuse(f"{where}: survivor pid {pid} may still run; nothing cleared")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    archive = job_dir / DRAIN_ARCHIVE / stamp
    archive.mkdir(parents=True)
    record = {
        "time": stamp,
        "reason": reason,
        "ledgers": names,
        "proof": "owner, child and survivor pids gone; unreadable ledgers written before the boot",
        "unreadable": broken,
        "booted": booted,
    }
    write_durable(archive / "reason.json", json.dumps(record, indent=1).encode())
    for name in names:
        os.replace(job_dir / name, archive / name)
    return archive


def refuse_after_drain(worker: dict[str, Any], job_dir: Path) -> None:
    """DR4-F1 (third item), fix round 5, reviews 9 and 10: `send` never starts unless the drain of every launch
    recorded for this worker's name or workspace is proven: a survivor may still write the workspace between the
    D18 scan and the launch. The gate is positive evidence, `drain_problem` (one function for every launch
    point); missing, unreadable, truncated, misbound or unbalanced refuses with the reason. The registry's
    `last_agy_containment` and the newest `NNN.tests.json` stay extra refusals (diagnostics). `retire` keeps the
    ledgers; only the PM's `drain-clear` archives them, after proving no launched process survives."""
    # the ledger gate first, so its reason names the launch; the registry state is the extra refusal
    workspace = (worker.get("agy") or {}).get("workspace")
    reason = drain_problem(job_dir, workspace, session=worker.get("session_id"), send=True)
    if reason is not None:
        refuse(
            f"{reason}: a process may survive and write the workspace; no send (retire the worker after "
            "checking the host)"
        )
    states = str(worker.get("last_agy_containment") or "").split(",")
    if DRAIN_STATE in states:
        refuse(
            f"the last agy turn left containment {DRAIN_STATE}: a process may survive and write the workspace; "
            "no send (retire the worker after checking the host)"
        )
    records: list[tuple[int, str]] = []
    for n in os.listdir(job_dir):
        stem = n.removesuffix(".tests.json")
        if stem != n and stem.isdigit():
            records.append((int(stem), n))
    if records:
        newest = job_dir / max(records)[1]
        try:
            data = json.loads(newest.read_text(encoding="utf-8"))
            states += str(data["containment"]).split(",")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            refuse(f"test record {newest} unreadable ({type(exc).__name__}); retire the worker")
    if DRAIN_STATE in states:
        refuse(
            f"the last agy turn or test step left containment {DRAIN_STATE}: a process may survive and write "
            "the workspace; no send (retire the worker after checking the host)"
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


def query_version(
    exe: str,
    timeout: int,
    runner: Any = subprocess.run,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> str | None:
    """The installed agy's `--version` (`agy.version_timeout_seconds` bound), or None when the query fails or prints
    no version. `cwd` and `env` (L6, D13'): the agy start path passes the root and the pinned allowlist
    environment; None inherits (probe callers)."""
    where: dict[str, Any] = {}
    if cwd is not None:
        where["cwd"] = str(cwd)
    if env is not None:
        where["env"] = env
    done = runner(
        [exe, "--version"],
        capture_output=True,
        text=True,
        timeout=timeout,
        encoding="utf-8",
        errors="replace",
        creationflags=no_window.creationflags(),
        **where,
    )
    found = VERSION.search(done.stdout or "")
    return found.group(0) if found and done.returncode == 0 else None


def check_version(
    exe: str,
    tested: str,
    timeout: int,
    runner: Any = subprocess.run,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> None:
    """The installed agy must print exactly `tested` (the worker gate; no override parameter). A mismatch raises
    `VersionMismatch`, which carries the installed version (None: the query failed) for the adoption."""
    installed = query_version(exe, timeout, runner, cwd, env)
    if installed != tested:
        raise VersionMismatch(
            f"agy version {installed or '?'} is not agy.tested_version {tested}: re-measure tool names "
            "and the hook contract (T-AGYPEER probe) before raising it",
            installed,
        )


class VersionMismatch(SystemExit):
    """`agy --version` differs from the profile's `tested_version` (still a SystemExit: refusal text as before)."""

    def __init__(self, message: str, installed: str | None) -> None:
        super().__init__(message)
        self.installed = installed


# ---- decision 687: automatic adoption of a new agy version whose measured hook contract is unchanged ----
ADOPTION_ENTRY_KEYS = {"version", "agy_sha256", "hook_extra", "tools", "evidence", "adopted_at"}
SHA256_HEX = re.compile(r"[0-9a-f]{64}")


def adoption_path(cfg: dict[str, Any], root: Path) -> Path:
    return root.joinpath(*cfg["adoption_record"].split("/"))


def adoption_digest(entries: list[dict[str, Any]]) -> str:
    """sha256 of the canonical entries: a hand edit of an entry without the digest is refused on load."""
    canon = json.dumps(entries, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canon.encode("ascii")).hexdigest()


def validate_adoption_entry(entry: Any, index: int) -> dict[str, Any]:
    owner = f"agy.adoption_record entries[{index}]"
    optional = {"pins_sha256", "accepted_residuals"}
    if not isinstance(entry, dict) or set(entry) - optional != ADOPTION_ENTRY_KEYS:
        refuse(
            f"{owner}: exactly {sorted(ADOPTION_ENTRY_KEYS)} and optionally pins_sha256 and accepted_residuals"
        )
    # T-AGYACCEPT (decision 732): the probe failures this adoption accepted, each with its user decision
    residuals = entry.get("accepted_residuals", [])
    if not isinstance(residuals, list) or ("accepted_residuals" in entry and not residuals):
        refuse(f"{owner}.accepted_residuals: a non-empty list when present")
    probes = []
    for r in residuals:
        if not isinstance(r, dict) or set(r) != RESIDUAL_KEYS:
            refuse(f"{owner}.accepted_residuals: each exactly {sorted(RESIDUAL_KEYS)}")
        _acceptable(f"{owner}.accepted_residuals", r["probe"], r["exit"])
        _decision_number(f"{owner}.accepted_residuals", r["decision"])
        probes.append(r["probe"])
    if len(set(probes)) != len(probes):
        refuse(f"{owner}.accepted_residuals: a probe is listed twice")
    # T-AGYFAST: the digest of the pins file the adoption wrote (entries before T-AGYFAST have none)
    if "pins_sha256" in entry and (
        not isinstance(entry["pins_sha256"], str) or not SHA256_HEX.fullmatch(entry["pins_sha256"])
    ):
        refuse(f"{owner}.pins_sha256: expected 64 lowercase hex digits")
    if not isinstance(entry["version"], str) or not VERSION.fullmatch(entry["version"]):
        refuse(f"{owner}.version: expected a version like 1.5.23")
    if not isinstance(entry["agy_sha256"], str) or not SHA256_HEX.fullmatch(entry["agy_sha256"]):
        refuse(f"{owner}.agy_sha256: expected 64 lowercase hex digits")
    try:
        guard().validate_hook_extra(entry["hook_extra"])
    except guard().Denied as exc:
        refuse(f"{owner}.hook_extra: {exc}")
    tools, evidence = entry["tools"], entry["evidence"]
    if not isinstance(tools, dict) or not all(
        isinstance(k, str)
        and isinstance(v, list)
        and all(isinstance(a, list) and all(isinstance(n, str) for n in a) for a in v)
        for k, v in tools.items()
    ):
        refuse(f"{owner}.tools: a map of tool name to lists of argument names")
    if not isinstance(evidence, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and SHA256_HEX.fullmatch(v)
        for k, v in evidence.items()
    ):
        refuse(f"{owner}.evidence: a map of evidence name to sha256")
    if not isinstance(entry["adopted_at"], str) or not entry["adopted_at"]:
        refuse(f"{owner}.adopted_at: a time string")
    return entry


def load_adoption(cfg: dict[str, Any], root: Path, ws: Path) -> list[dict[str, Any]]:
    """The adopted versions of `agy.adoption_record` (PM-owned: no link component, outside the workspace, a plain
    single-link file, strict JSON, digest verified). An absent file is the empty record; any other fault refuses."""
    path = adoption_path(cfg, root)
    codex().refuse_link_components(path)
    outside_worktree(path, ws, "agy.adoption_record")
    if _absent(path, "agy.adoption_record"):
        return []
    _plain_file(path, "agy.adoption_record")
    try:
        data = guard().strict_json(path.read_bytes())
    except guard().Denied as exc:
        refuse(f"agy.adoption_record {path}: not strict JSON ({exc})")
    if (
        not isinstance(data, dict)
        or set(data) != {"schema", "entries", "record_sha256"}
        or data["schema"] != ADOPTION_SCHEMA
        or not isinstance(data["entries"], list)
    ):
        refuse(f"agy.adoption_record {path}: unexpected shape")
    entries = [validate_adoption_entry(e, i) for i, e in enumerate(data["entries"])]
    if data["record_sha256"] != adoption_digest(entries):
        refuse(f"agy.adoption_record {path}: record_sha256 does not match the entries (edited?)")
    versions = [e["version"] for e in entries]
    if len(set(versions)) != len(versions):
        refuse(f"agy.adoption_record {path}: a version is listed twice")
    return entries


def adopted_config(
    cfg: dict[str, Any], root: Path, worker: dict[str, Any], version: str
) -> dict[str, Any]:
    """`cfg` for the turn of the installed agy `version`: the profile itself when it is `tested_version`, else the
    profile with that version and its measured hook row, only when the record holds it for the exact agy binary the
    pins verified (sha256). Anything else refuses; there is no fallback."""
    if version == cfg["tested_version"]:
        return cfg
    entries = load_adoption(cfg, root, Path(worker["agy"]["workspace"]))
    entry = next((e for e in entries if e["version"] == version), None)
    if entry is None:
        refuse(f"agy version {version} is not adopted (agy_probe.py adopt measures and adopts it)")
    assert entry is not None
    binary = pinned_agy(worker, root, cfg)["agy"]["sha256"]
    if entry["agy_sha256"] != binary:
        refuse(
            f"agy version {version} was adopted for another agy binary ({entry['agy_sha256'][:12]}), "
            f"the pinned one is {binary[:12]}: adopt it again"
        )
    # T-AGYACCEPT (PM decision Q1, decision 733): an accepted residual holds only while the loaded profile still
    # lists it for this binary with the same decision; removing the profile entry revokes the adoption
    residuals = entry.get("accepted_residuals", [])
    for r in residuals:
        listed = accepted_failure(cfg, version, binary, r["probe"], r["exit"])
        if listed is None or listed["decision"] != r["decision"]:
            refuse(
                f"agy version {version} (binary {binary[:12]}) was adopted with the accepted failure {r['probe']} "
                f"exit {r['exit']} (decision {r['decision']}), which agy.accepted_adoption_failures no longer "
                "lists: the acceptance is revoked"
            )
    if residuals:
        listed_text = ", ".join(
            f"{r['probe']} exit {r['exit']} (decision {r['decision']})" for r in residuals
        )
        print(
            f"agy {version} (binary {binary[:12]}) runs with accepted adoption residuals: {listed_text}",
            file=sys.stderr,
        )
    return {
        **cfg,
        "tested_version": version,
        "hook_input_extra": entry["hook_extra"],
        "accepted_residuals": [dict(r) for r in residuals],
    }


def write_adoption(cfg: dict[str, Any], root: Path, ws: Path, entry: dict[str, Any]) -> None:
    """Add (or, for the same version, replace) one entry: the record is read back verified first, the new bytes land in
    an exclusive temporary file beside it, then `os.replace` (an interrupted write leaves the old record)."""
    entries = [e for e in load_adoption(cfg, root, ws) if e["version"] != entry["version"]]
    entries.append(validate_adoption_entry(entry, len(entries)))
    path = adoption_path(cfg, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    codex().refuse_link_components(path)
    body = {
        "schema": ADOPTION_SCHEMA,
        "entries": entries,
        "record_sha256": adoption_digest(entries),
    }
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(json.dumps(body, indent=1, sort_keys=True).encode("utf-8") + b"\n")
        os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


def adoption_covers(
    cfg: dict[str, Any], root: Path, ws: Path, binary: str, pins_digest: str
) -> bool:
    """T-AGYFAST (decision 727): whether a passed adoption explains the agy binary and the pins file now installed:
    an entry for exactly this binary whose adoption wrote exactly these pins. A pin re-measured since, or an entry
    without `pins_sha256` (before T-AGYFAST), explains nothing. A faulty record refuses."""
    return any(
        e["agy_sha256"] == binary and e.get("pins_sha256") == pins_digest
        for e in load_adoption(cfg, root, ws)
    )


# ---- T-AGYFAST (decision 727): one adoption at a time, and a refused agy binary is not probed again ----
REFUSAL_SCHEMA = 1  # protocol-bound: the refusal record's shape version
REFUSAL_KEYS = frozenset({"schema", "version", "agy_sha256", "tool_sha256", "reason", "refused_at"})
# bound (protocol-bound): the stored reason is the tail of the adoption output, never a payload
REFUSAL_REASON_CHARS = 4000


def adoption_lock_path(cfg: dict[str, Any], root: Path) -> Path:
    """The cross-process lock of an adoption, beside `agy.adoption_record` (artifact-bound name)."""
    path = adoption_path(cfg, root)
    return path.with_name(f"{path.name}.lock")


def refusal_path(cfg: dict[str, Any], root: Path) -> Path:
    """The last refused adoption, beside `agy.adoption_record` (artifact-bound name; PM custody)."""
    path = adoption_path(cfg, root)
    return path.with_name(f"{path.stem}.refused{path.suffix}")


def tools_digest(worker: dict[str, Any]) -> str:
    """sha256 of the bound tool-file map (`tool_hashes`): a refusal holds only for the code that measured it."""
    canon = json.dumps(tool_hashes(worker), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("ascii")).hexdigest()


def load_refusal(cfg: dict[str, Any], root: Path, ws: Path) -> dict[str, Any] | None:
    """The refusal record (custody as the adoption record), None when absent. A malformed one refuses: it blocks
    agy until the PM removes it, never lets an unprobed binary run."""
    path = refusal_path(cfg, root)
    codex().refuse_link_components(path)
    outside_worktree(path, ws, "agy adoption refusal record")
    if _absent(path, "agy adoption refusal record"):
        return None
    _plain_file(path, "agy adoption refusal record")
    try:
        data = guard().strict_json(path.read_bytes())
    except (OSError, guard().Denied) as exc:
        refuse(f"agy adoption refusal record {path}: unreadable ({exc}); the PM removes it")
    if (
        not isinstance(data, dict)
        or set(data) != REFUSAL_KEYS
        or data["schema"] != REFUSAL_SCHEMA
        or not all(isinstance(data[k], str) for k in REFUSAL_KEYS - {"schema"})
    ):
        refuse(f"agy adoption refusal record {path}: unexpected shape; the PM removes it")
    return dict(data)


def write_refusal(
    cfg: dict[str, Any],
    root: Path,
    worker: dict[str, Any],
    version: str,
    binary: str,
    reason: str,
    now: Any = time.gmtime,
) -> Path:
    """Record that the adoption of `version` (agy binary `binary`) was refused under the current tool bytes; an
    exclusive temporary file, then `os.replace`. Returns the record path."""
    ws = Path(worker["agy"]["workspace"])
    path = refusal_path(cfg, root)
    codex().refuse_link_components(path)
    outside_worktree(path, ws, "agy adoption refusal record")
    if not _absent(path, "agy adoption refusal record"):
        _plain_file(path, "agy adoption refusal record")
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "schema": REFUSAL_SCHEMA,
        "version": version,
        "agy_sha256": binary,
        "tool_sha256": tools_digest(worker),
        "reason": reason[-REFUSAL_REASON_CHARS:],
        "refused_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", now()),
    }
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(json.dumps(body, indent=1, sort_keys=True).encode("utf-8") + b"\n")
        os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)
    return path


def recorded_refusal(
    cfg: dict[str, Any], root: Path, worker: dict[str, Any], binary: str
) -> dict[str, Any] | None:
    """The refusal of this agy binary under the current tool bytes, or None (no record, another binary, or our
    guard or worker code changed since: then the adoption is probed again)."""
    found = load_refusal(cfg, root, Path(worker["agy"]["workspace"]))
    if (
        found is None
        or found["agy_sha256"] != binary
        or found["tool_sha256"] != tools_digest(worker)
    ):
        return None
    return found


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
    owned = [
        root.joinpath(*cfg[k].split("/"))
        for k in (
            "matrix_record",
            "check_dir",
            "pins_file",
            "acl_record_dir",
            "adoption_record",
            "smoke_record",
        )
    ]
    for pm_path in (*owned, stop_file(root)):
        if pm_path.is_relative_to(ws) or pm_path.resolve().is_relative_to(ws.resolve()):
            raise SystemExit(f"agy workspace {ws} contains the PM-owned path {pm_path}")
    # D1'' (every role, start and send): the pins load before anything runs, and agy is the agy pin (DR4-F3, L12)
    pinned_agy(worker, root, cfg)
    # an admitted workspace is a checkout itself or a folder of the root checkout, never a folder of another
    # checkout nested below the root: that checkout's `.secrets` and Git state are no protected root (G6)
    for parent in ws.parents:
        if parent == root or not parent.is_relative_to(root):
            break
        if any(os.path.lexists(parent / n) for n in (".git", ".secrets")):
            raise SystemExit(f"agy workspace {ws} lies inside another checkout {parent}")
    guard().check_workspace(str(ws))
    for path in (str(ws), str(GUARD)):
        if not SAFE_HOOK_PATH.fullmatch(path):
            raise SystemExit(f"path {path!r} cannot be quoted safely into the hook command")
    for parts in (HOOKS_FILE, BRIEF_DIR):
        if os.path.lexists(ws.joinpath(*parts)):
            raise SystemExit(
                f"{ws.joinpath(*parts)} exists: a foreign hook or a leftover; remove it first"
            )


def pinned_agy(worker: dict[str, Any], root: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    """The loaded pins, after the stored agy executable is checked to be the agy pin (DR4-F3, L12)."""
    pins, _ = load_pins(cfg, root, Path(worker["agy"]["workspace"]))
    if not same_path(worker["agy"]["exe"], pins["agy"]["path"]):
        refuse(f"agy executable {worker['agy']['exe']} is not the agy pin; re-measure the pins")
    return pins


def loader_suffixes(environ: Any, allow: list[str] | tuple[str, ...]) -> list[str]:
    """D18, D19: the typed floor plus the pinned environment's PATHEXT (case-folded), never fewer."""
    extra = child_env(environ, allow).get("PATHEXT", "")
    found = [s.strip().casefold() for s in extra.split(os.pathsep) if s.strip().startswith(".")]
    return list(dict.fromkeys([*LOADER_SUFFIX_FLOOR, *found]))


def refuse_loader_files(ws: Path, suffixes: list[str]) -> None:
    """D18: just before agy starts in `ws` (its cwd), no top-level entry may carry a loader or search suffix: the
    Windows loader and the CreateProcess search read that folder. Nothing else writes it at this moment: the last
    turn's agy and sandboxed tests are drained."""
    try:
        names = os.listdir(ws)
    except OSError as exc:
        refuse(f"workspace {ws} not listable ({type(exc).__name__})")
    hits = sorted(n for n in names if n.casefold().endswith(tuple(suffixes)))
    if hits:
        refuse(f"workspace top holds loader-named entries {hits[:8]} (agy starts there)")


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
    every sibling worktree's `.secrets` (G6), the expanded `agy.read_protected_paths` (option C1, T-AGYDENY), URL
    reads and MCP. One source for `session_settings` and `agy_probe` (T-AGYVER)."""
    rows = [
        f"read_file({r / n})" for r in protected_roots(root, cwd) for n in cfg["protected_names"]
    ]
    rows += [f"read_file({p})" for p in worktree_secrets(root) if f"read_file({p})" not in rows]
    rows += [
        f"read_file({p})"
        for p in read_protected_paths(cfg, root, cwd)
        if f"read_file({p})" not in rows
    ]
    return [*rows, "read_url(*)", "execute_url(*)", "mcp(*)"]


def session_settings(worker: dict[str, Any], root: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    """Second layer (agy permission grammar, docs/permissions): never relied on alone."""
    ag, ws = worker["agy"], worker["agy"]["workspace"]
    allow = [f"read_file({ws})"]
    deny = read_deny_rows(root, Path(ws), cfg)
    # T-AGYTOOLS (S-F5): a granted web tool loses its deny row and gets no allow row; the hook is then its only
    # layer, as for read_file (decision 482). Session-denied legacy tools stay denied for every role (D-2).
    web = grants_of(ag)["web"]
    if web["read_url"]:
        deny.remove("read_url(*)")
    deny += [f"{t}(*)" for t in UNGUARDED_TOOLS if not (t == "search_web" and web["search_web"])]
    deny += [f"{t}(*)" for t in SESSION_DENIED_TOOLS]
    for tool in ("write_file", "edit_file"):
        if ag["tools"][tool]:
            allow.append(f"{tool}({ws})")
        else:
            deny.append(f"{tool}(*)")
    prefixes, grants = render_runner(ag["tools"], cfg, root, Path(ws))
    if not prefixes:
        deny.append("command(*)")
        return {"permissions": {"allow": allow, "deny": deny}}
    # Windows command rules match exactly (N214 item 11): the bare prefix and the prefix with arguments; the guard
    # hook stays the enforcement of the arguments (`agy_guard.check_command`)
    allow += [rule for p in prefixes for rule in (f"command({p})", f"command({p} *)")]
    # T-AGYVER6: read-only grants of the runner folders (agy 1.5.22's sandbox honours a `read_file` allow row for
    # commands; measured). A grant that holds a denied path would be wider than the deny rows intend: refused. agy's
    # own file tool stays bound to the workspace by the guard (first layer, decision 482).
    denied = [Path(r[len("read_file(") : -1]) for r in deny if r.startswith("read_file(")]
    for g in grants:
        hit = next((d for d in denied if _within(d, g)), None)
        if hit is not None:
            refuse(f"runner read grant {g} holds the denied path {hit}")
    allow += [f"read_file({g})" for g in grants]
    # agy's own terminal settings of a command role (profile values; live proof G2 measures them)
    return {**cfg["terminal_settings"], "permissions": {"allow": allow, "deny": deny}}


def render_prefixes(tools: dict[str, Any], cfg: dict[str, Any], root: Path, ws: Path) -> list[str]:
    """The run_command prefixes with every placeholder replaced by its host path (decision 557). A rendered word
    passes agy's shell unquoted, so it must match the hook-word alphabet (`SAFE_HOOK_PATH`); else refused before any
    turn state. Prefixes without a placeholder are returned unchanged (no runner is resolved for them)."""
    return render_runner(tools, cfg, root, ws)[0]


def render_runner(
    tools: dict[str, Any], cfg: dict[str, Any], root: Path, ws: Path
) -> tuple[list[str], list[Path]]:
    """(rendered prefixes, read-only grant folders) from ONE resolution of the test runner. The grants are the host
    folders a rendered command needs to read outside its workspace (T-AGYVER6, measured on agy 1.5.22: its terminal
    sandbox refuses a read below the main checkout outside the workspace, so without them the contained pytest of a
    worktree cannot open `@contain`): the runner's venv folder, the root's folder holding the wrapper and the
    limiter, and the main checkout's `.git` (a worktree's Git metadata). A prefix without a placeholder resolves no
    runner and gets no grant. With `agy.command_roles_enabled` false nothing is rendered: no command allow row, no
    grant, and the guard gets no prefix (T-AGYVER6; `turn_gate` refuses such a role first)."""
    prefixes: list[str] = tools["run_command"]["prefixes"]
    if not cfg["command_roles_enabled"]:
        return [], []
    if not any(w in PREFIX_PLACEHOLDERS for p in prefixes for w in p.split(" ")):
        return list(prefixes), []
    cx = resolve_test_runner(cfg, root, ws, GATE_NAME, os.environ)
    grants = [
        Path(cx["venv_dir"]),
        root.joinpath(*CONTAIN_SCRIPT).parent,
        main_checkout(root) / ".git",
    ]
    grants = [g for g in dict.fromkeys(grants) if not _within(g, ws)]
    values = {
        "@venv_python": str(codex().venv_layout(Path(cx["venv_dir"]))[1]),
        "@test_slot": str(root.joinpath(*TEST_SLOT)),
        "@contain": str(root.joinpath(*CONTAIN_SCRIPT)),
    }
    for name, value in values.items():
        if not SAFE_HOOK_PATH.fullmatch(value):
            refuse(
                f"run_command command word {name} = {value!r}: whitespace, quotes or shell "
                "metacharacters are refused"
            )
    return [" ".join(values.get(w, w) for w in p.split(" ")) for p in prefixes], grants


def hooks_document(
    interpreter: str, guard_file: str, policy_file: str, timeout: int
) -> dict[str, Any]:
    """The hook file of one turn. T-AGYFIX fix round 1 F1: one builder for the turn and `policy_sha256`, so a change
    of the matcher, the event list, the interpreter flags or the timeout changes the role digest (full matrix)."""

    def hook(mode: str) -> list[dict[str, Any]]:
        # D8': the pinned base, started directly; `-S` drops `site` and its `.pth` lines (the guard is stdlib only)
        command = f"{interpreter} -B -I -S {guard_file} {mode} --policy {policy_file}"
        entry = {"type": "command", "command": command, "timeout": timeout}
        # safety-bound: every tool (`list_dir`, `grep_search`, `find_by_name` have no session deny row)
        return [{"matcher": "*", "hooks": [entry]}]

    return {"cli-worker-agy-guard": {"PreToolUse": hook("pre"), "PostToolUse": hook("post")}}


def static_guard_policy(
    worker: dict[str, Any], root: Path, cfg: dict[str, Any], environ: Any
) -> dict[str, Any]:
    """The guard-policy fields that are the same for every turn of a role (F1): `prepare_turn` writes them and
    `policy_sha256` hashes them (paths relativized there). Per-turn fields (state folder, conversation, hooks file
    hash, wait, agy image, hook row) stay out: the agy image and the hook row are bound by the record's agy pin and
    version (drift a smoke re-binds, `S-envelope` re-measures the row)."""
    ag = worker["agy"]
    ws = Path(ag["workspace"])
    prefixes = render_prefixes(ag["tools"], cfg, root, ws)
    return {
        "schema": guard().POLICY_SCHEMA,
        "protected_names": cfg["protected_names"],
        "write_protected_names": cfg["write_protected_names"],
        # the guard matches the host-rendered prefixes (decision 557), the same ones the settings allow
        "tools": {
            **ag["tools"],
            "run_command": {**ag["tools"]["run_command"], "prefixes": prefixes},
        },
        "deadline_seconds": cfg["hook_deadline_seconds"],
        # D19: suffixes a write may not create at the workspace top (floor plus the pinned PATHEXT)
        "loader_suffixes": loader_suffixes(environ, cfg["env_allow"]),
        "command_slot": cfg["command_slot"],
        # T-AGYTOOLS: the role's grants; the local paths a query or URL may never name (host-written, A-P3-9);
        # the custom agent file of the turn (none until the agent route is enabled after N225)
        **grants_of(ag),
        "egress_paths": egress_paths(root, ws),
        "agent": None,
    }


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
    # every turn, auto-fix turns included (DR3-F1): the pins as measured, agy the agy pin, and no loader file at the
    # workspace top where agy starts (D18)
    pins = pinned_agy(worker, root, cfg)
    suffixes = loader_suffixes(os.environ, cfg["env_allow"])
    refuse_loader_files(ws, suffixes)
    # before anything of the turn is created: the protected folders as the PM left them (refuses links first)
    manifest = protected_manifest(ws, cfg["write_protected_names"])
    state = job_dir / f"{number:03d}.guard"
    policy_file = state / "policy.json"
    interpreter = pins["interpreter"]["path"]
    # every path word of the hook command, at the point of use (the job folder carries the worker name)
    for word in (interpreter, str(GUARD), str(policy_file)):
        if not SAFE_HOOK_PATH.fullmatch(word):
            refuse(
                f"hook command word {word!r}: whitespace, quotes or shell metacharacters are refused"
            )
    # decision 557: the command words are rendered (and refused) before any turn state, like the hook words; the
    # static guard-policy fields come from the builder the policy digest hashes (T-AGYFIX fix round 1 F1)
    static = static_guard_policy(worker, root, cfg, os.environ)
    state.mkdir(parents=True, exist_ok=False)
    hooks_path = ws.joinpath(*HOOKS_FILE)
    hooks = hooks_document(interpreter, str(GUARD), str(policy_file), cfg["hook_timeout_seconds"])
    data = json.dumps(hooks, indent=1).encode("utf-8")
    policy = {
        **static,
        "workspace": str(ws),
        "state_dir": str(state),
        "conversation_id": ag["conversation_id"],
        "hooks_file": str(hooks_path),
        "hooks_sha256": hashlib.sha256(data).hexdigest(),
        # derived from the turn's effective timeout: no new knob (fix round 1 (c), R2-4)
        "command_min_wait_ms": math.ceil(timeout_minutes * 60_000),
        # T-AGYMATRIX P3-2: the agy image the hook's Job must list, else the hook is blind and denies file tools
        "agy_image": pins["agy"]["path"],
        # T-AGYGUARD522: the measured hook input contract the guard applies (the worker gate already proved the
        # installed agy equals this version); a version without a guard row refuses every call
        "agy_version": cfg["tested_version"],
        # decision 687: the measured row of an adopted version (`adopted_config`); absent for the profile's own version
        **({"hook_input_extra": cfg["hook_input_extra"]} if "hook_input_extra" in cfg else {}),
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
        "prompt": cfg["prompt_template"]
        .replace("{brief}", rel)
        .replace("{tool_rule}", tool_rule(grants_of(ag))),
        "mode": cfg["agent_mode"],
        "manifest": manifest,
        "write_protected_names": cfg["write_protected_names"],
        "folders": folders,
        # D11: agy ran the hook (the pinned interpreter) on every call; finish_turn re-measures the pins
        "pins_check": {"cfg": cfg, "root": root, "ws": ws, "pins": pins},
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


def refuse_loader_names(owner: str, names: Any) -> None:
    """D10': launcher, loader and runtime-injection names never enter an allowlist (case-folded)."""
    named = REFUSED_ENV_NAMES | LAUNCHER_ENV
    bad = [n for n in names if n.upper() in named or n.upper().startswith(REFUSED_ENV_PREFIXES)]
    if bad:
        refuse(f"{owner}: loader or launcher variables are never passed: {bad[:8]}")


def fold_env(environ: Any) -> dict[str, str]:
    """D21, DR4-F4: on nt an environment block is case-insensitive, so two names equal after upper-casing are
    refused (never merged) and every name is upper-cased at ingress; POSIX names stay as they are."""
    if os.name != "nt":
        return dict(environ)
    out: dict[str, str] = {}
    for key, value in environ.items():
        if key.upper() in out:
            refuse(f"environment: two casings of {key.upper()!r} in one launch block")
        out[key.upper()] = value
    return out


def pinned_env(environ: Any, wt: Path | None = None) -> dict[str, str]:
    """D10', D14 (DR4-F1): the environment of every launch the host starts before a sandbox. Folded (`fold_env`),
    launcher variables dropped (read even under `-I`, S0), and PATH without empty, relative or in-worktree items
    (a relative item resolves against the process cwd)."""
    env = {k: v for k, v in fold_env(environ).items() if k.upper() not in LAUNCHER_ENV}
    if os.name == "nt":
        # peer lead (agy 1.5.17, task file part 2): a bare name started by `cmd` or CreateProcess without a path
        # must not resolve to the launch cwd (agy and hooks start in the workspace)
        env.update(NO_CWD_SEARCH)
    if "PATH" in env:
        # lexical and resolved: an item that reaches the worktree through a link or junction is in it too
        bases = (
            []
            if wt is None
            else [os.path.normcase(f(wt)) for f in (os.path.abspath, os.path.realpath)]
        )
        keep = []
        for item in env["PATH"].split(os.pathsep):
            if not item or not os.path.isabs(item):
                continue
            forms = [Path(os.path.normcase(f(item))) for f in (os.path.abspath, os.path.realpath)]
            if any(form.is_relative_to(base) for form in forms for base in bases):
                continue
            keep.append(item)
        env["PATH"] = os.pathsep.join(keep)
    return env


def child_env(
    environ: dict[str, str] | os._Environ[str],
    allow: list[str] | tuple[str, ...] = (),
    ws: Path | None = None,
) -> dict[str, str]:
    """An allowlist of the ambient environment (BASE_ENV plus `agy.env_allow`), then `pinned_env`; AGY_ADC_AUTH
    never passes."""
    names = BASE_ENV | {n.upper() for n in allow}
    folded = fold_env(environ)
    env = {k: v for k, v in folded.items() if k.upper() in names and k.upper() not in STRIPPED_ENV}
    return pinned_env({**env, **CHILD_PINS}, ws)


class WinDacl:
    """The DACL of one folder through advapi32 (ctypes). Only the DACL is read or written, never the owner, group or
    SACL, so WRITE_DAC on the folder is the only right needed (an `icacls /restore` needs more, T-AGYDENY). Setting
    a DACL by name propagates inheritable ACEs to the folder's children (automatic inheritance)."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes as wt

        self.c = ctypes
        self.adv = ctypes.WinDLL("advapi32", use_last_error=True)
        self.k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        vp, pvp = ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
        sigs: dict[str, tuple[Any, list[Any]]] = {
            "GetNamedSecurityInfoW": (
                wt.DWORD,
                [wt.LPCWSTR, ctypes.c_int, wt.DWORD, pvp, pvp, pvp, pvp, pvp],
            ),
            "SetNamedSecurityInfoW": (
                wt.DWORD,
                [wt.LPCWSTR, ctypes.c_int, wt.DWORD, vp, vp, vp, vp],
            ),
            "ConvertSecurityDescriptorToStringSecurityDescriptorW": (
                wt.BOOL,
                [vp, wt.DWORD, wt.DWORD, pvp, ctypes.POINTER(wt.ULONG)],
            ),
            "ConvertStringSidToSidW": (wt.BOOL, [wt.LPCWSTR, pvp]),
            "GetSecurityDescriptorControl": (
                wt.BOOL,
                [vp, ctypes.POINTER(wt.WORD), ctypes.POINTER(wt.DWORD)],
            ),
            "GetAce": (wt.BOOL, [vp, wt.DWORD, pvp]),
            "InitializeAcl": (wt.BOOL, [vp, wt.DWORD, wt.DWORD]),
            "AddAce": (wt.BOOL, [vp, wt.DWORD, wt.DWORD, vp, wt.DWORD]),
            "AddAccessAllowedAceEx": (wt.BOOL, [vp, wt.DWORD, wt.DWORD, wt.DWORD, vp]),
            "EqualSid": (wt.BOOL, [vp, vp]),
            "GetLengthSid": (wt.DWORD, [vp]),
            "ConvertStringSecurityDescriptorToSecurityDescriptorW": (
                wt.BOOL,
                [wt.LPCWSTR, wt.DWORD, pvp, vp],
            ),
            "SetFileSecurityW": (wt.BOOL, [wt.LPCWSTR, wt.DWORD, vp]),
        }
        for name, (res, args) in sigs.items():
            fn = getattr(self.adv, name)
            fn.restype, fn.argtypes = res, args
        self.k32.LocalFree.restype, self.k32.LocalFree.argtypes = vp, [vp]

    def _fail(self, what: str, code: int | None = None) -> None:
        code = self.c.get_last_error() if code is None else code
        raise OSError(code, f"{what} failed (Win32 error {code})")

    def _read(self, path: str) -> tuple[Any, int, int]:
        """(security descriptor to LocalFree, DACL address, SE control); a NULL DACL is refused."""
        sd, dacl = self.c.c_void_p(), self.c.c_void_p()
        rc = self.adv.GetNamedSecurityInfoW(
            path,
            SE_FILE_OBJECT,
            DACL_SECURITY_INFORMATION,
            None,
            None,
            self.c.byref(dacl),
            None,
            self.c.byref(sd),
        )
        if rc:
            self._fail("GetNamedSecurityInfoW", rc)
        control, revision = self.c.c_ushort(), self.c.c_ulong()
        if not self.adv.GetSecurityDescriptorControl(
            sd, self.c.byref(control), self.c.byref(revision)
        ):
            self.k32.LocalFree(sd)
            self._fail("GetSecurityDescriptorControl")
        if not dacl.value:
            self.k32.LocalFree(sd)
            raise OSError(0, f"{path} has a NULL DACL (no ACE can be added safely)")
        return sd, dacl.value, control.value

    def _aces(self, dacl: int) -> list[tuple[int, int, int, bytes]]:
        """(type, flags, mask or 0, raw bytes) of every ACE, in order."""
        count = self.c.c_ushort.from_address(dacl + 4).value  # ACL: rev, sbz1, size, AceCount, sbz2
        out = []
        for i in range(count):
            ace = self.c.c_void_p()
            if not self.adv.GetAce(dacl, i, self.c.byref(ace)):
                self._fail("GetAce")
            kind = self.c.c_ubyte.from_address(ace.value).value
            flags = self.c.c_ubyte.from_address(ace.value + 1).value
            size = self.c.c_ushort.from_address(ace.value + 2).value
            mask = self.c.c_uint32.from_address(ace.value + 4).value if size >= 8 else 0
            out.append((kind, flags, mask, self.c.string_at(ace.value, size)))
        return out

    def _sid(self, sid: str) -> Any:
        psid = self.c.c_void_p()
        if not self.adv.ConvertStringSidToSidW(sid, self.c.byref(psid)):
            self._fail(f"ConvertStringSidToSidW({sid})")
        return psid

    def _ours(self, ace: tuple[int, int, int, bytes], psid: Any) -> bool:
        kind, flags, mask, raw = ace
        if (kind, flags, mask) != (ACCESS_ALLOWED_ACE_TYPE, GRANT_ACE_FLAGS, GRANT_ACCESS_MASK):
            return False
        buf = self.c.create_string_buffer(raw[8:], len(raw) - 8)
        return bool(self.adv.EqualSid(buf, psid))

    def sddl(self, path: str) -> str:
        """The folder's DACL as SDDL (`D:` with its control flags), the form before and after are compared in."""
        sd, _, _ = self._read(path)
        try:
            text = self.c.c_void_p()
            if not self.adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                sd, SDDL_REVISION_1, DACL_SECURITY_INFORMATION, self.c.byref(text), None
            ):
                self._fail("ConvertSecurityDescriptorToStringSecurityDescriptorW")
            try:
                return str(self.c.wstring_at(text.value))
            finally:
                self.k32.LocalFree(text)
        finally:
            self.k32.LocalFree(sd)

    def count(self, path: str, sid: str) -> int:
        """Explicit ACEs equal to the grant ACE for `sid`."""
        return int(
            self._held(
                path, sid, lambda d, _c, p: sum(1 for a in self._aces(d) if self._ours(a, p))
            )
        )

    def _held(self, path: str, sid: str, use: Any) -> Any:
        """`use(dacl, control, psid)` with the descriptor and the SID freed on every outcome (review 2 P3: a
        raising `_sid` no longer leaks the descriptor)."""
        sd, dacl, control = self._read(path)
        try:
            psid = self._sid(sid)
            try:
                return use(dacl, control, psid)
            finally:
                self.k32.LocalFree(psid)
        finally:
            self.k32.LocalFree(sd)

    def _write(
        self, path: str, dacl: int, aces: list[bytes], control: int, extra: Any = None
    ) -> None:
        """Set the DACL `aces` (raw, in order), plus the grant ACE for SID `extra` after the explicit ACEs; the
        protection flag stays as it was (`control`)."""
        revision = self.c.c_ubyte.from_address(dacl).value
        size = (
            8
            + sum(len(a) for a in aces)
            + (8 + self.adv.GetLengthSid(extra) if extra is not None else 0)
        )
        size = (size + 3) & ~3
        acl = self.c.create_string_buffer(size)
        if not self.adv.InitializeAcl(acl, size, revision):
            self._fail("InitializeAcl")
        # canonical order: the explicit ACEs, then the grant ACE, then the inherited ACEs (AceFlags is byte 1)
        cut = next((i for i, a in enumerate(aces) if a[1] & INHERITED_ACE), len(aces))
        for i, raw in enumerate(aces):
            if i == cut and extra is not None:
                self._add_grant(acl, revision, extra)
            if not self.adv.AddAce(acl, revision, MAXDWORD, raw, len(raw)):
                self._fail("AddAce")
        if extra is not None and cut == len(aces):
            self._add_grant(acl, revision, extra)
        protect = (
            PROTECTED_DACL_SECURITY_INFORMATION
            if control & SE_DACL_PROTECTED
            else UNPROTECTED_DACL_SECURITY_INFORMATION
        )
        rc = self.adv.SetNamedSecurityInfoW(
            path, SE_FILE_OBJECT, DACL_SECURITY_INFORMATION | protect, None, None, acl, None
        )
        if rc:
            self._fail("SetNamedSecurityInfoW", rc)

    def _add_grant(self, acl: Any, revision: int, psid: Any) -> None:
        if not self.adv.AddAccessAllowedAceEx(
            acl, revision, GRANT_ACE_FLAGS, GRANT_ACCESS_MASK, psid
        ):
            self._fail("AddAccessAllowedAceEx")

    def grant(self, path: str, sid: str) -> None:
        """Add one explicit `(OI)(CI)(M)` ACE for `sid`; every other ACE stays as it is, in order."""
        self._held(
            path, sid, lambda d, c, p: self._write(path, d, [a[3] for a in self._aces(d)], c, p)
        )

    def remove(self, path: str, sid: str) -> bool:
        """Remove exactly one explicit ACE equal to the grant ACE for `sid` (never another ACE of that SID, such as
        agy's own `(S,X)`); False when there is none."""

        def use(dacl: int, control: int, psid: Any) -> bool:
            aces = self._aces(dacl)
            hits = [i for i, a in enumerate(aces) if self._ours(a, psid)]
            if not hits:
                return False
            keep = [a[3] for i, a in enumerate(aces) if i != hits[-1]]
            self._write(path, dacl, keep, control)
            return True

        return bool(self._held(path, sid, use))

    def reset(self, path: str, sddl: str) -> None:
        """Write the folder's DACL back verbatim from `sddl`, control flags included, without computing inheritance
        and without touching any child. `SetNamedSecurityInfoW` cannot do this for a DACL that is not
        auto-inherited: it re-inherits the parent's ACEs into it (T-AGYACLFIX), so the caller uses this only to
        undo exactly that (`reset_is_exact`)."""
        sd = self.c.c_void_p()
        if not self.adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, SDDL_REVISION_1, self.c.byref(sd), None
        ):
            self._fail("ConvertStringSecurityDescriptorToSecurityDescriptorW")
        try:
            if not self.adv.SetFileSecurityW(path, DACL_SECURITY_INFORMATION, sd):
                self._fail("SetFileSecurityW")
        finally:
            self.k32.LocalFree(sd)


def windows_host() -> bool:
    return os.name == "nt"


def dacl_api() -> Any:
    """The DACL runner the turn grant uses (tests swap in a labelled double)."""
    return WinDacl()


def _write_acl_record(state: Path, record: dict[str, Any]) -> None:
    (Path(state) / ACL_RECORD).write_text(json.dumps(record, indent=1), encoding="utf-8")


def grant_turn_acl(
    prepared: dict[str, Any], worker: dict[str, Any], root: Path, cfg: dict[str, Any]
) -> str | None:
    """Decision 593: give agy's terminal-sandbox capability SID modify rights on the turn's own PM-managed worktree,
    for this turn only (`restore_turn_acl` in `finish_turn` undoes it on every outcome). Applies only when
    `agy.command_acl_grant` is set and the role has command prefixes; elsewhere returns None. On a non-Windows host
    it is a no-op that says so (returned and written to the turn's `acl.json`). The before DACL is recorded before
    the write, so a failed or partial grant is still restored and compared."""
    grant = cfg["command_acl_grant"]
    ws = Path(worker["agy"]["workspace"])
    if grant is None or not prepared["policy"]["tools"]["run_command"]["prefixes"]:
        # review 2 P3: a leftover grant of an earlier command turn is recovered even when no grant is wanted now
        if (
            windows_host()
            and _worktree_child(root, ws)
            and os.path.lexists(acl_record_path(root, cfg, ws))
        ):
            recover_turn_acl(root, cfg, ws)
        return None
    sid = grant["capability_sid"]
    if not windows_host():
        note = f"agy.command_acl_grant: Windows only; nothing changed on {sys.platform}"
        _write_acl_record(
            prepared["state"], {"workspace": str(ws), "outcome": "not_applicable", "note": note}
        )
        return note
    # never the main root, never a folder outside `<main>/.tmp/worktrees` (decision 593; the shared validator)
    acl_scope(root, ws)
    # the inherited grant reaches every child, the builder's `.secrets` startup canary included (the Codex test
    # cycle requires it); the session's `read_file(<ws>/<protected name>)` deny rows stay the read barrier there
    # (measured lead: runs/matrix/basis/TP-probe-20261128T202829.json P1 with the grant; PM decision pending review)
    ident = _identity(ws)
    if ident is None or ident != tuple(prepared["folders"][str(ws)]):
        refuse(f"agy.command_acl_grant: {ws} changed since the turn was prepared")
    api = dacl_api()
    # review 1 P2: a grant a killed host left (our write-ahead record names it) is undone first and verified
    recover_turn_acl(root, cfg, ws, api)
    if api.count(str(ws), sid):
        refuse(
            f"agy.command_acl_grant: {ws} already holds an ACE equal to the grant for {sid} without a host record "
            "(set by hand or by an unrecorded grant): review and remove it; it is never accepted silently"
        )
    record_path = acl_record_path(root, cfg, ws)
    entry = {
        "workspace": str(ws),
        "identity": list(ident),
        "sid": sid,
        "ace": dict(ACE_FORM),
        "before": api.sddl(str(ws)),
        "record": str(record_path),
        "api": api,
    }
    # write-ahead (durable) before the DACL changes: a crash after this point is recoverable by the next turn
    # or `cli_worker acl-recover`; a crash before it changed nothing
    record_path.parent.mkdir(parents=True, exist_ok=True)
    write_durable(record_path, json.dumps(_plain_entry(entry), indent=1).encode("utf-8"))
    prepared["acl"] = entry
    _write_acl_record(prepared["state"], _plain_entry(entry) | {"outcome": "granting"})
    api.grant(str(ws), sid)
    entry["during"] = api.sddl(str(ws))
    _write_acl_record(prepared["state"], _plain_entry(entry) | {"outcome": "granted"})
    return None


def _plain_entry(entry: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in entry.items() if k != "api"}


def acl_record_path(root: Path, cfg: dict[str, Any], ws: Path) -> Path:
    """The write-ahead record of a grant on worktree `ws` (a direct child of `<main>/.tmp/worktrees`, so its name
    is unique), under the PM-owned `agy.acl_record_dir`."""
    return root.joinpath(*cfg["acl_record_dir"].split("/")) / f"{ws.name}.acl.json"


def dacl_equal(before: str, after: str) -> bool:
    """Equal DACLs: the same ACEs in the same order and the same protection (`P`). The auto-inherited control flag
    `AI` (SE_DACL_AUTO_INHERITED) is ignored: `SetNamedSecurityInfoW` sets it on every DACL write (experiment,
    T-AGYDENY round 3: a fresh folder's `D:(...)` reads `D:AI(...)` after grant and removal); it is bookkeeping,
    not an access right."""

    def norm(sddl: str) -> tuple[str, str]:
        head, sep, rest = sddl.partition("(")
        return head.replace("AI", ""), sep + rest

    return norm(before) == norm(after)


def _sddl_aces(sddl: str) -> tuple[str, list[str]]:
    """(header without the auto-inherited flag, ACE strings) of a DACL SDDL; an ACE that itself holds parentheses
    (a conditional ACE) splits wrongly, which only makes `reset_is_exact` False (the difference is refused)."""
    head, sep, rest = sddl.partition("(")
    return head.replace("AI", ""), [a.rstrip(")") for a in rest.split("(")] if sep else []


def _ace_inherited(ace: str) -> bool:
    """The ACE's flags field (SDDL two-letter tokens) holds `ID` (INHERITED_ACE)."""
    flags = ace.split(";")[1] if ace.count(";") >= 5 else ""
    return "ID" in (flags[i : i + 2] for i in range(0, len(flags), 2))


SDDL_ALLOW_TYPES = frozenset({"A", "OA", "XA", "ZA"})  # SDDL ACE types of a DACL that grant


def _ace_fields(ace: str) -> list[str] | None:
    """The six `;`-separated fields of a plain ACE (type;flags;rights;object;inherit object;trustee), else None:
    a conditional or resource-attribute ACE (extra fields, nested parentheses) is not parsed, so it is refused."""
    fields = ace.split(";")
    return fields if len(fields) == 6 and fields[0] and ")" not in ace else None


def _inherited_allow(ace: str) -> bool:
    fields = _ace_fields(ace)
    return fields is not None and fields[0] in SDDL_ALLOW_TYPES and _ace_inherited(ace)


SDDL_DENY_TYPES = frozenset(
    {"D", "OD"}
)  # plain deny ACE types (a conditional `XD` has more fields: refused)


_TwinKey = tuple[str, frozenset[str], str, str, str, str]


def _twin_key(ace: str) -> _TwinKey:
    """(type, flag tokens without `ID`, rights, object GUID, inherit-object GUID, trustee) of a plain ACE."""
    fields = _ace_fields(ace) or ["", "", "", "", "", ""]
    flags = frozenset(fields[1][i : i + 2] for i in range(0, len(fields[1]), 2)) - {"ID"}
    return (fields[0], flags, fields[2], fields[3], fields[4], fields[5])


def _redundant_inherited_deny(ace: str, twins: set[_TwinKey]) -> bool:
    """An inherited (`ID`) deny whose explicit twin (the same type, trustee, rights and flags apart from `ID`) is an
    earlier ACE of the DACL that is kept: dropping it changes no access, as the twin denies the same earlier."""
    fields = _ace_fields(ace)
    return (
        fields is not None
        and fields[0] in SDDL_DENY_TYPES
        and _ace_inherited(ace)
        and _twin_key(ace) in twins
    )


def reset_is_exact(before: str, after: str) -> bool:
    """T-AGYACLFIX2 (S31): the one rule that lets `settle_dacl` write `before` back verbatim. `before`'s ACE list
    must equal `after`'s ACE list with zero or more removable ACEs dropped, in the same order; the headers must be
    equal ignoring `AI` (the normalisation of `dacl_equal`). Removable: an inherited (`ID`) ALLOW ACE, or (round 2) an
    inherited DENY ACE whose explicit twin (`_redundant_inherited_deny`) precedes it in the kept list, so the reset
    changes no access it keeps. It cannot reorder an ACE, drop or add any other deny, drop an explicit ACE, or grant
    an ACE the folder lacks, whatever the record file said. An ACE that does not parse as a plain six-field ACE makes
    it False. The OS re-inheritance on a DACL that is not auto-inherited (N222 claim 4) adds the parent's ACEs
    after the explicit ones (a fresh folder holds the parent's deny as an explicit copy), so that restore passes.

    T-AGYACLFIX3: a fresh `git worktree add` folder holds explicit and inherited ACEs interleaved (not canonical);
    the removal's write re-inherits and the OS lists the explicit ACEs first, then the inherited ones. So the match
    runs against `before` in that canonical order (a stable partition: explicit ACEs, then inherited ones, each in
    `before`'s order). When that differs from `before`, the reset writes an order `after` does not hold, so `before`
    must also be deny-first (`_deny_first`): then no allow can win over a deny, `before` grants exactly its allows
    minus its denies, which is at most what its canonical order grants, which the subsequence rule bounds by
    `after`. Every other reorder (explicit ACEs, inherited ACEs among themselves) is still refused."""
    head_b, aces_b = _sddl_aces(before)
    head_a, aces_a = _sddl_aces(after)
    if head_b != head_a or any(_ace_fields(a) is None for a in aces_b + aces_a):
        return False
    wanted = [a for a in aces_b if not _ace_inherited(a)] + [a for a in aces_b if _ace_inherited(a)]
    if wanted != aces_b and not _deny_first(aces_b):
        return False
    # greedy is exact: a removable ACE equal to the next wanted one may always be the match (the twin set only grows)
    matched = 0
    twins: set[_TwinKey] = set()  # the explicit ACEs matched so far
    for ace in aces_a:
        if matched < len(wanted) and ace == wanted[matched]:
            matched += 1
            if not _ace_inherited(ace):
                twins.add(_twin_key(ace))
        elif not (_inherited_allow(ace) or _redundant_inherited_deny(ace, twins)):
            return False
    return matched == len(wanted)


def _deny_first(aces: list[str]) -> bool:
    """No allow ACE precedes a deny ACE, and every ACE is a plain allow or deny (any other type is refused, as its
    place in the order could matter)."""
    allow_seen = False
    for ace in aces:
        kind = (_ace_fields(ace) or [""])[0]
        if kind in SDDL_ALLOW_TYPES:
            allow_seen = True
        elif kind not in SDDL_DENY_TYPES or allow_seen:
            return False
    return True


class DaclRace(RuntimeError):
    """The folder changed identity between the ACE removal and the reset; nothing was written."""


def settle_dacl(
    api: Any, ws: str, before: str, identity: tuple[int, int] | list[int]
) -> tuple[str, bool]:
    """(the folder's DACL after the removal, whether it was reset): when the removal's write only re-inherited the
    parent's ACEs into a DACL that was not auto-inherited, the recorded before DACL is written back verbatim, unless
    that is not exactly the current DACL minus removable ACEs, up to the OS's canonical reorder of a deny-first
    `before` (`reset_is_exact`; the record file's `before` is not trusted) or the folder is no longer the recorded
    object (`DaclRace`). The caller still compares the result
    with `dacl_equal`, so a refused reset stays a failure with both SDDL strings."""
    after = str(api.sddl(ws))
    if dacl_equal(before, after) or not reset_is_exact(before, after):
        return after, False
    if _identity(Path(ws)) != tuple(identity):
        raise DaclRace(f"{ws} was replaced between the ACE removal and the reset; nothing written")
    api.reset(ws, before)
    return str(api.sddl(ws)), True


ACL_RECORD_KEYS = frozenset({"workspace", "identity", "sid", "ace", "before", "record"})


def _worktree_child(root: Path, ws: Path) -> bool:
    return os.path.isabs(ws) and os.path.normcase(str(ws.parent)) == os.path.normcase(
        str(main_checkout(root) / ".tmp" / "worktrees")
    )


def acl_scope(root: Path, ws: Path) -> bool:
    """The one validator of every path that reaches a DACL call (grant, recovery at turn start, `acl-recover`):
    a Windows host; `ws` absolute and never resolved (a link is refused, not followed); a direct child of
    `<main>/.tmp/worktrees` (never the main checkout); no link or junction component; and, when it exists, a
    PM-managed worktree. Returns whether `ws` exists (only recovery accepts a deleted worktree)."""
    if not windows_host():
        refuse(f"workspace ACL: Windows only; nothing changed on {sys.platform}")
    if not _worktree_child(root, ws) or same_path(str(ws), str(main_checkout(root))):
        refuse(
            f"workspace ACL: {ws} is not a direct child of {main_checkout(root) / '.tmp' / 'worktrees'}"
        )
    codex().refuse_link_components(ws)
    if not os.path.lexists(ws):
        return False
    managed_worktree(root, ws)
    return True


def read_acl_record(path: Path, ws: Path) -> dict[str, Any]:
    """A write-ahead record, checked before any field is used: no link component, a plain single-link file, the
    exact key set and field types, an AppContainer capability SID, the exact grant ACE and the workspace `ws`.
    Anything else refuses and keeps the record for the PM."""
    codex().refuse_link_components(path)
    _plain_file(path, "workspace ACL record")
    try:
        record = json.loads(_read_bytes(path))
    except (OSError, ValueError) as exc:
        refuse(f"workspace ACL record {path} unreadable ({type(exc).__name__}); kept for the PM")
    ident = record.get("identity") if isinstance(record, dict) else None
    well_formed = (
        isinstance(record, dict)
        and set(record) == ACL_RECORD_KEYS
        and all(isinstance(record[k], str) for k in ("workspace", "sid", "before", "record"))
        and isinstance(ident, list)
        and len(ident) == 2
        and all(type(i) is int for i in ident)
        and record["ace"] == ACE_FORM
        and bool(CAPABILITY_SID.fullmatch(record["sid"]))
        and record["before"].startswith("D:")
    )
    if not well_formed:
        refuse(
            f"workspace ACL record {path} is malformed or names a non-capability SID; kept for the PM"
        )
    if not same_path(record["workspace"], str(ws)) or not same_path(record["record"], str(path)):
        refuse(
            f"workspace ACL record {path} names {record['workspace']}, not {ws}; kept for the PM"
        )
    return dict(record)


def recover_turn_acl(root: Path, cfg: dict[str, Any], ws: Path, api: Any = None) -> str | None:
    """Undo a grant whose turn never restored it (host killed): with our write-ahead record, remove exactly one ACE
    equal to the recorded grant and require the DACL to equal the recorded before DACL, then drop the record.
    None when there is no record; refuses (record kept for the PM) on a replaced worktree, a malformed record or a
    DACL that differs. A record of a worktree that no longer exists is dropped (the grant went with it)."""
    exists = acl_scope(
        root, ws
    )  # review 2 P1: the grant's checks first (host, scope, links, managed worktree)
    path = acl_record_path(root, cfg, ws)
    if not os.path.lexists(path):
        return None
    record = read_acl_record(path, ws)
    if not exists:
        path.unlink()
        return f"workspace ACL record of {ws} dropped: the worktree no longer exists"
    if _identity(ws) != tuple(record["identity"]):
        refuse(
            f"workspace ACL record {path}: {ws} was replaced since the grant; nothing touched, record kept"
        )
    api = dacl_api() if api is None else api
    removed = api.remove(str(ws), record["sid"])
    try:
        after, _ = settle_dacl(api, str(ws), record["before"], record["identity"])
    except DaclRace as exc:
        refuse(f"workspace ACL record {path}: {exc}; record kept")
    if not dacl_equal(record["before"], after):
        refuse(
            f"workspace ACL of {ws} differs from the recorded before DACL after recovery (record kept): "
            f"before {record['before']} after {after}"
        )
    path.unlink()
    return f"workspace ACL of {ws} recovered ({'leftover grant removed' if removed else 'no leftover grant'})"


def restore_turn_acl(prepared: dict[str, Any]) -> list[str]:
    """Undo `grant_turn_acl`: remove exactly the ACE it added (never another ACE of the SID), then require the
    folder DACL (SDDL) to equal the before DACL; every difference or error is a problem (the turn fails loudly)
    and keeps the write-ahead record for the next turn or the PM. When the removal only re-inherited the parent's
    ACEs into a DACL that was not auto-inherited, the before DACL is written back first (`settle_dacl`, T-AGYACLFIX).
    Never raises (the turn's cleanup must finish)."""
    entry = prepared.pop("acl", None)  # restored at most once; a second finish_turn call is a no-op
    if entry is None:
        return []
    problems: list[str] = []
    ws = entry["workspace"]
    outcome = "error"
    try:
        if _identity(Path(ws)) != tuple(entry["identity"]):
            problems.append(
                f"workspace ACL grant left: {ws} was replaced or relinked during the turn (the original object "
                f"still holds the grant for {entry['sid']}; nothing was touched; record {entry['record']} kept)"
            )
            outcome = "left"
        else:
            api = entry["api"]
            found = api.remove(ws, entry["sid"])
            entry["after"], entry["reset"] = settle_dacl(
                api, ws, entry["before"], entry["identity"]
            )
            outcome = "restored"
            if not found:
                problems.append(
                    f"workspace ACL grant for {entry['sid']} was not found at the turn end"
                )
                outcome = "missing"
            if not dacl_equal(entry["before"], entry["after"]):
                problems.append(
                    f"workspace ACL differs after the turn: before {entry['before']} after {entry['after']}"
                )
                outcome = "differs"
            if outcome == "restored":
                Path(entry["record"]).unlink()
    except (
        Exception
    ) as exc:  # review 1 P3: any runner error is a problem, never an escape from the cleanup
        problems.append(f"workspace ACL not restored: {type(exc).__name__}: {exc}")
        outcome = "error"
    finally:
        try:
            _write_acl_record(prepared["state"], _plain_entry(entry) | {"outcome": outcome})
        except Exception as exc:
            problems.append(f"workspace ACL turn record not written: {exc}")
    return problems


def finish_turn(prepared: dict[str, Any]) -> list[str]:
    """Remove the turn's hook file and brief; a changed or linked hook file is a problem (the turn fails). The
    turn's workspace ACL grant is undone first, on every outcome (T-AGYDENY)."""
    problems: list[str] = restore_turn_acl(prepared)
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
    check = prepared.get("pins_check")
    if check is None:
        problems.append("the turn holds no pins check (D11)")
    else:
        try:
            pins, _ = load_pins(check["cfg"], check["root"], check["ws"])
            if pins != check["pins"]:
                problems.append("the pins changed during the turn; re-measure the pins")
        except SystemExit as exc:
            problems.append(f"pins recheck after the turn: {exc}")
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
    subagents: dict[int, dict[str, Any]] = {}
    names: dict[int, object] = {}  # step index -> the first tool name its updates carried
    renamed: list[int] = []
    results: list[dict[str, Any]] = []
    other: list[str] = []
    conversations: set[str] = set()
    models: list[Any] = []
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
        if kind == "init":
            if isinstance(event.get("conversation_id"), str):
                conversations.add(event["conversation_id"])
            # the model agy says it runs (live init record, probe 3); judge compares it with the configured one
            init = event.get("init")
            models.append(init.get("model") if isinstance(init, dict) else None)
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
                # review 6 F4: by key, also `subagent_info`
                if any(k in su for k in TOOL_DATA_KEYS):
                    kind_tag = str(su.get("step_type"))[:60]
                    untyped.append(f"{kind_tag}:{str(su.get('tool_name'))[:60]}")
                continue
            u = su.get("usage")
            if isinstance(u, dict):
                for key in usage:
                    if isinstance(u.get(key), int) and not isinstance(u.get(key), bool):
                        usage[key] += u[key]
                        seen_usage = True
            # review 6 (F2 class): one rule for every step type: a step index keeps the first tool name it was
            # seen with across all its updates; a different one (or none where it had one) is recorded
            if "tool_name" in su or su["step_index"] in names:
                first = names.setdefault(su["step_index"], su.get("tool_name"))
                if su.get("tool_name") != first and su["step_index"] not in renamed:
                    renamed.append(su["step_index"])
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
            elif su.get("step_type") == "subagent":
                # B2: its own kind, never a tool step; `verify` admits it only under a deny receipt
                agent = subagents.setdefault(
                    su["step_index"], {"tool": su["tool_name"], "states": [], "subagents": []}
                )
                agent["states"].append(su["state"])
                agent["subagents"] = su["subagent_info"]["subagents"]  # the last record's list
            elif any(k in su for k in TOOL_DATA_KEYS):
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
        "subagents": subagents,
        "renamed": renamed,
        "results": results,
        "other": other,
        "conversations": conversations,
        "models": models,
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
        or state not in STEP_STATES_OF.get(kind, STEP_STATES)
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
    if kind == "subagent":
        info = su["subagent_info"]
        if not isinstance(su["tool_name"], str) or not su["tool_name"]:
            return "subagent step without a tool name"
        if not isinstance(info, dict) or set(info) != SUBAGENT_INFO_KEYS:
            return "subagent step subagent_info keys"
        agents = info["subagents"]
        if not isinstance(agents, list) or not all(
            isinstance(a, dict) and set(a) <= SUBAGENT_KEYS for a in agents
        ):
            return "subagent step subagents outside the measured shape"
    return None


def binding_of(step: dict[str, Any]) -> object:
    params = step["params"]
    if step["tool"] in guard().PATHLESS:
        return step["tool"]  # no path or command: the guard binds the tool name (agy_guard.decide)
    # T-AGYTOOLS (A-P1-2): each web and search tool binds its measured key (query, URL, search root)
    keyed = {
        **guard().WEB_SEARCH_TOOLS,
        **guard().URL_TOOLS,
        **{t: s["root"] for t, s in guard().SEARCH_TOOLS.items()},
    }
    if step["tool"] in keyed:
        return params.get(keyed[step["tool"]])
    return params.get("CommandLine") if step["tool"] == "run_command" else params.get("Path")


def same_binding(a: object, b: object, tool: object) -> bool:
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    if tool == "run_command" or tool in guard().PATHLESS:
        return a.strip() == b.strip()
    # A-P1-2: a query or URL is text, never a path: `normpath` would merge `https://h/a/../b` with `https://h/b`
    if tool in guard().web_tools():
        return a == b
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def policy_denial(tool: object, receipt: dict[str, Any]) -> bool:
    """Whether a deny receipt counts as a policy denial of the turn; the fail-open checks run either way. Fix round
    1 finding 2: a command's slot wait is none. T-AGYTOOLS (Q3, D-5): nor is a search refused for its subtree (it
    ran nothing); only a search tool may carry that mark, so a narrow mark on any other tool still counts."""
    if tool == "run_command" and receipt.get("wait") == guard().SLOT_WAIT:
        return False
    return not (tool in guard().SEARCH_TOOLS and receipt.get("wait") == guard().NARROW_WAIT)


def end_problem(label: str, states: list[Any], denied: bool) -> str | None:
    """Review 7 M1: one end rule for `tool` and `subagent` steps. Measured on the live wave-1 streams (T2, T3
    `job/001.jsonl`, PM): every allowed step ends DONE, every denied one ERROR, none ACTIVE. A denied step must end
    in ERROR; no step may end ACTIVE (an unfinished call may still run after the turn). An allowed step that ends
    in ERROR is a tool error, not a policy breach."""
    last = states[-1] if states else None
    if denied and last != "ERROR":
        return f"{label} did not end in ERROR: fail open"
    if not denied and last == "ACTIVE":
        return f"{label} was still ACTIVE at the end of the turn: fail open"
    return None


def verify(
    parsed: dict[str, Any], receipts: list[dict[str, Any]], conversation: str | None
) -> tuple[list[str], list[str]]:
    """Bind every tool step of the stream to the guard's receipts one-to-one. Returns (problems, denials)."""
    problems: list[str] = []
    denials: list[str] = []
    pre: dict[int, dict[str, Any]] = {}
    post: dict[int, dict[str, Any]] = {}
    # code review 2 lead: a call the guard denies before it reads the step (arguments outside the measured contract)
    # leaves an unbound receipt; the step then has no bound receipt although the hook ran and denied it
    unbound_denials = sum(
        1
        for row in receipts
        if row.get("step", -1) < 0 and row.get("event") == "pre" and row.get("decision") == "deny"
    )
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
            why = (
                f"the hook denied {unbound_denials} call(s) before reading their step, or did not run"
                if unbound_denials
                else "the hook did not run"
            )
            problems.append(
                f"step {index} ({tool}) ran without a guard receipt bound to its step: {why}"
            )
            continue
        if receipt.get("tool") != tool:
            problems.append(f"step {index}: stream tool {tool} but guard saw {receipt.get('tool')}")
        if receipt.get("decision") == "deny":
            if policy_denial(tool, receipt):
                denials.append(f"{tool}: {receipt.get('reason')}")
            if "DONE" in step["states"]:
                problems.append(
                    f"step {index} ({tool}) completed although the guard denied it: fail open"
                )
            elif ended := end_problem(f"step {index} ({tool})", step["states"], denied=True):
                problems.append(ended)
            if index in post:  # a denied call never runs, so it has no PostToolUse (R2-8)
                problems.append(f"step {index} ({tool}): PostToolUse after a denied PreToolUse")
            continue
        if not same_binding(receipt.get("binding"), binding_of(step), tool):
            problems.append(
                f"step {index} ({tool}): the recorded arguments differ from the checked ones"
            )
        if ended := end_problem(f"step {index} ({tool})", step["states"], denied=False):
            problems.append(ended)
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
    # B2: a `subagent` step carries no allowed tool; only a bound denial of it that never completed passes
    agents = parsed.get("subagents", {})
    for index, agent in sorted(agents.items()):
        tool, receipt = agent["tool"], pre.get(index)
        if index in parsed["steps"]:
            problems.append(f"step {index} is both a tool step and a subagent step")
        if receipt is None or receipt.get("decision") != "deny" or receipt.get("tool") != tool:
            problems.append(f"subagent step {index} ({tool}) has no bound guard denial: fail open")
        else:
            denials.append(f"{tool}: {receipt.get('reason')}")
        if "DONE" in agent["states"]:
            problems.append(f"subagent step {index} ({tool}) completed: fail open")
        elif ended := end_problem(f"subagent step {index} ({tool})", agent["states"], denied=True):
            problems.append(ended)  # review 6 F2, review 7 M1: the same end rule as a tool step
        if agent["subagents"]:
            problems.append(f"subagent step {index} ({tool}) ended with a subagent: fail open")
        if index in post:
            problems.append(f"subagent step {index} ({tool}): PostToolUse after a denied call")
    for index in parsed.get("renamed", []):  # one rule for every step type (review 6, F2 class)
        problems.append(f"step {index} changed its tool name between updates")
    for item in parsed.get("untyped", []):
        problems.append(f"tool data on a step that is not a tool step ({item}): unbound")
    for index in sorted(set(pre) - set(parsed["steps"]) - set(agents)):
        problems.append(f"guard receipt for step {index} matches no recorded tool step")
    for index in sorted(set(post) - set(pre)):
        problems.append(f"PostToolUse for step {index} without a PreToolUse receipt: fail open")
    return problems, denials


def judge(
    rc: int, parsed: dict[str, Any], expected: str | None, model: str | None = None
) -> tuple[list[str], str | None, str]:
    """(problems, conversation id, reply) of the turn from the exit code and the result event. With `model`, the
    stream must hold exactly one init record naming exactly that model: a provider-side fallback or a model agy
    no longer lists fails the turn, never an empty or silent success (PM note 5)."""
    problems: list[str] = []
    if rc != 0:
        problems.append(f"exit code {rc}")
    if model is not None and parsed.get("models") != [model]:
        seen = [str(m)[:64] for m in parsed.get("models", [])]
        problems.append(f"the stream's init model {seen} is not the configured model {model!r}")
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
    exactly one write grant outside it, the runner's own TEMP leaf `test_tmp_path` (T-AGYTMP; the slot grant is
    dropped: the host holds the test slot, V2 item 1), and the worktree's write-protected names (`.git`, `.agents`,
    `.gemini`, `.claude`, `.codex`) denied on top of the Codex deny list."""
    cb, runner = codex(), cfg["test_runner"]
    config = None if runner["codex_config"] is None else test_runner_config(cfg, root)
    # the builder may edit its worktree: its policy file never lives there (F2)
    if config is not None:
        cb.refuse_link_components(config)
        outside_worktree(config, wt, "agy.test_runner.codex_config")
    loaded = cb.load_codex_config(config)
    if loaded["runtime"]["extra_write_paths"]:
        refuse(
            "agy.test_runner: the Codex runtime has extra_write_paths; a test run gets only its own test tmp grant"
        )
    cx, _, _ = cb.resolve_worker(loaded, runner["role"], root, wt, f"agy-test-{name}", config, env)
    # D10': the limiter inherits the runner's allowlist
    refuse_loader_names("agy.test_runner env_allow", cx["env_allow"])
    # One absolute executable outside the worktree for the probe and every payload: the limiter's `which` (cwd and
    # PATHEXT first on Windows) never sees a bare name, so a planted `<wt>/codex.cmd` cannot be picked (F2).
    first = cx["command"][0]
    found = first if os.path.isabs(first) else shutil.which(first)
    if not found:
        refuse(f"agy.test_runner: codex executable {first!r} not found")
    exe = Path(str(found)).resolve()
    outside_worktree(exe, wt, "agy.test_runner codex executable")
    cx["command"] = [str(exe), *cx["command"][1:]]
    # T-AGYTMP: the only write grant outside the worktree is this runner's own short TEMP leaf (the slot grant
    # stays dropped); it lies outside the worktree and the Codex scratch root
    tmp = test_tmp_path(cfg, root, name)
    outside_worktree(tmp.parent.parent, wt, "agy.test_tmp_dir")
    scratch_root = Path(os.path.abspath(cx["scratch_root"]))
    lexical = Path(os.path.abspath(tmp.parent.parent))
    if lexical.is_relative_to(scratch_root) or scratch_root.is_relative_to(lexical):
        refuse(f"agy.test_tmp_dir {lexical} overlaps the Codex scratch root {scratch_root}")
    cx["write"] = []
    cx["deny"] = list(
        dict.fromkeys(
            [
                *cx["deny"],
                *(str(wt / n) for n in runner_denied_names(cfg)),
                *(str(p) for p in worktree_secrets(root) if p.exists()),
            ]
        )
    )
    # a linked deny path, a grant through a link, outside the root or overlapping a deny is refused
    cx["write"] = cb.write_paths(root, cx["deny"], [str(tmp)], relative=False)
    cb.write_paths(root, read_only_paths(wt), [], relative=False)  # and a linked read-only one
    cb.refuse_venv_writes(cx["venv_dir"], cx["write"], root)
    if len(cx["write"]) != 1 or os.path.normcase(cx["write"][0]) != os.path.normcase(
        os.path.abspath(tmp)
    ):
        refuse("agy.test_runner: the write grants are not exactly the runner's test tmp")
    # one canonical table (R2-5): absolute approved read paths only, and a deny wins: no read entry for a denied
    # path or a path below one (a second key for the same path would also be a TOML duplicate)
    denied = [Path(os.path.normcase(os.path.abspath(d))) for d in cx["deny"]]
    cx["read"] = [
        p
        for p in read_only_paths(wt)
        if not any(Path(os.path.normcase(p)).is_relative_to(d) for d in denied)
    ]
    return dict(cx)


def runner_denied_names(cfg: dict[str, Any]) -> list[str]:
    """The workspace-top names the test runner's sandbox denies for writing: the write-protected names except the
    ones Codex already keeps read-only (`codex_backend.SANDBOX_READ_ONLY`)."""
    read_only = codex().SANDBOX_READ_ONLY
    return [n for n in cfg["write_protected_names"] if n.casefold() not in read_only]


def make_deny_placeholders(wt: Path, names: list[str]) -> None:
    """Fix round 4 (live wave 1, C1): the Codex sandbox creates every missing deny path as an empty folder at its
    start (experiment: T3 `.codex`, `.gemini`, `pytest.py`, `sitecustomize.py`, `usercustomize.py`, one mtime, the
    exact missing runner-denied set). The host creates them first, so the strict before/after manifest sees no
    change from the sandbox's own setup while any write into or over a placeholder still drifts. Tolerating "a new
    empty folder" in `manifest_drift` was rejected: it would hide a test that creates one. An existing entry of any
    kind (also a link) is left as it is (`lexists`); the manifest refuses a link."""
    for n in names:
        path = wt / n
        if not os.path.lexists(path):
            path.mkdir()  # never `parents` or `exist_ok`: a race or a missing workspace is an OSError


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


def limiter_env(env: dict[str, str], launch: dict[str, Any], wt: Path) -> dict[str, str]:
    """The environment exactly as the root limiter hands it to the payload (R2-5): `pinned_env` (no launcher
    variable, no empty, relative or in-worktree PATH item), then `test_slot._prepare`'s rule: the limiter's own
    folder (the interpreter pin's, D5) first on PATH unless it already leads, so the probe, the hash and the
    payload see the same bytes."""
    env = pinned_env(env, wt)
    own = os.path.dirname(launch["interpreter"]["path"])
    current = env.get("PATH", "")
    first = current.split(os.pathsep, 1)[0]
    # `normcase` only (R3-5): `normpath` would equate `<own>/missing/..`, which POSIX traversal rejects
    if os.path.normcase(first) != os.path.normcase(own):
        current = own + os.pathsep + current
    return {**env, "PATH": current}


def test_step_argv(root: Path, launch: dict[str, Any], test: list[str]) -> list[str]:
    """The ROOT's limiter (never the worktree copy, which the builder can edit) wrapping the sandboxed test, built
    from the admitted launch form only (R4-1): the interpreter pin started directly (D5: no venv redirector, no
    `pyvenv.cfg`), `-I` (no `PYTHON*`, user site, script folder or registry path) and `-S` (no `site` or `.pth`)."""
    return [
        launch["interpreter"]["path"],
        "-B",
        "-I",
        "-S",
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


def _win_job_pids(k32: Any, job: Any) -> list[int] | str:
    """Review 11 F1: the PIDs of the Job's members (JobObjectBasicProcessIdList, the layout and bound of
    `hooks/agy_guard.job_images`, note N219), or SURVIVORS_UNKNOWN when the query fails or the list is
    truncated: an unread list is never reported empty."""
    import ctypes
    from ctypes import wintypes

    try:
        hook = guard()
        limit, query_class = hook.MAX_JOB_PIDS, hook.JOB_OBJECT_BASIC_PROCESS_ID_LIST

        class IdList(ctypes.Structure):
            _fields_ = [
                ("assigned", wintypes.DWORD),
                ("listed", wintypes.DWORD),
                ("ids", ctypes.c_size_t * limit),
            ]

        k32.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        k32.QueryInformationJobObject.restype = wintypes.BOOL
        ids = IdList()
        if not k32.QueryInformationJobObject(
            job, query_class, ctypes.byref(ids), ctypes.sizeof(ids), None
        ):
            return SURVIVORS_UNKNOWN
        if ids.assigned != ids.listed:
            return SURVIVORS_UNKNOWN
        return [int(pid) for pid in ids.ids[: ids.listed]]
    except (OSError, SystemExit, AttributeError, TypeError, ValueError):
        return SURVIVORS_UNKNOWN


def _win_settled(k32: Any, job: Any) -> bool:
    """Matrix B fix: True once the Job reports zero members within CHILD_EXIT_GRACE_SECONDS of the direct child's
    normal exit (a console host may still be ending, measured up to 21.4 ms); False when a member is still there
    after the grace (the caller's `survivors_killed`). A failed query raises, as `_win_active` does."""
    deadline = time.monotonic() + CHILD_EXIT_GRACE_SECONDS
    while _win_active(k32, job):
        if time.monotonic() >= deadline:
            return False
        # 5 ms polls: the measured exits end within a few polls
        time.sleep(CHILD_EXIT_GRACE_SECONDS / 100)
    return True


def _win_drain(k32: Any, job: Any, entry: tuple[DrainLedger, int] | None = None) -> bool:
    """Terminate every member, wait until the Job reports zero (at most DRAIN_SECONDS), then close the handle.
    True only when the drain and the close are both verified (R2-3). An OSError is a failed drain; an interrupt
    propagates, and the handle is closed in every case (R3-3). Review 11 F1: a failed drain records the Job's
    members still listed (or SURVIVORS_UNKNOWN) into the launch's ledger `entry` before the handle closes, so
    `drain-clear` proves each gone, also when an interrupt ends the loop (review 12 F3); a failed record write
    propagates after the close."""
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
        # review 12 F3: also on an interrupt inside the loop, the survivors are recorded before the close
        try:
            if not drained:
                ledger_survived(entry, _win_job_pids(k32, job))
        finally:
            closed = bool(k32.CloseHandle(job))
    return drained and closed


def _win_teardown(
    k32: Any, job: Any, child: _WinChild | None, entry: tuple[DrainLedger, int] | None = None
) -> bool:
    """Drain the Job, then wait for the direct child at most DRAIN_SECONDS and close its handles, on every path
    (R3-3). True only when the drain, the close and the child's exit are all verified. `entry`: the launch's
    ledger entry, which a failed drain extends with its survivors (review 11 F1)."""
    drained = False
    try:
        drained = _win_drain(k32, job, entry)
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


def _win_host_console(k32: Any) -> None:
    """Make sure the host has a console before a Job child is created, so the child shares it (T-NOWIN fix round 1,
    decision 562). A host with a console keeps it (GetConsoleProcessList > 0). A console-less host (0: the call
    fails, since every console lists at least one process; learn.microsoft.com GetConsoleProcessList) would give a
    console child a new visible console whose conhost.exe joins the Job (probe: visible, `survivors_killed`). So it
    starts a stdlib-only helper with CREATE_NO_WINDOW, which owns a new hidden console outside every Job of ours,
    attaches to it (AttachConsole; the console lives while one process is attached) and lets the helper exit.
    Measured from a DETACHED_PROCESS host: 5/5 hidden and `job_empty` (CREATE_NO_WINDOW on the Job child: hidden,
    `survivors_killed` 5/5). The host's standard handles are restored. Any failure raises: never a visible console."""
    import ctypes
    from ctypes import wintypes

    k32.GetConsoleProcessList.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
    k32.GetConsoleProcessList.restype = wintypes.DWORD
    k32.AttachConsole.argtypes = [wintypes.DWORD]
    k32.AttachConsole.restype = wintypes.BOOL
    k32.GetStdHandle.argtypes = [wintypes.DWORD]
    k32.GetStdHandle.restype = wintypes.HANDLE
    k32.SetStdHandle.argtypes = [wintypes.DWORD, wintypes.HANDLE]
    k32.SetStdHandle.restype = wintypes.BOOL
    with _HOST_CONSOLE:
        ids = (wintypes.DWORD * 1)()
        if k32.GetConsoleProcessList(ids, 1) != 0:
            return
        saved = [k32.GetStdHandle(n) for n in STD_HANDLE_IDS]
        helper = subprocess.Popen(
            # the running interpreter's base image (a venv launcher would add a process); stdin keeps it alive
            [getattr(sys, "_base_executable", sys.executable), "-I", "-c", "import sys; sys.stdin.read()"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=no_window.creationflags(),
        )  # fmt: skip
        try:
            deadline = time.monotonic() + CONSOLE_SETUP_SECONDS
            while not k32.AttachConsole(helper.pid):
                err = ctypes.get_last_error()  # type: ignore[attr-defined,unused-ignore]
                # INVALID_HANDLE: the helper's console is not made yet; anything else, or no console in time, fails
                if err != ERROR_INVALID_HANDLE or time.monotonic() > deadline:
                    raise OSError(err, "AttachConsole: no hidden console for a console-less host")
                time.sleep(CONSOLE_POLL_SECONDS)
        finally:
            assert helper.stdin is not None
            helper.stdin.close()
            try:
                helper.wait(timeout=CONSOLE_SETUP_SECONDS)
            except subprocess.TimeoutExpired:
                helper.kill()
                helper.wait()
        for n, handle in zip(STD_HANDLE_IDS, saved, strict=True):
            k32.SetStdHandle(n, handle)


def _win_spawn(
    argv: list[str], env: dict[str, str], cwd: Path, std: tuple[Any, Any, Any], job: Any
) -> _WinChild:
    """Create the child suspended and already a member of `job` (CreateProcessW with
    PROC_THREAD_ATTRIBUTE_JOB_LIST, Windows 10 and later; note N215): no instant exists in which the process lives
    outside the Job (R2-3, PM decision (c)). PROC_THREAD_ATTRIBUTE_HANDLE_LIST limits inheritance to the three
    standard handles. The child shares the host's console, hidden or taken hidden first (`_win_host_console`). Any
    failure raises with no process left."""
    assert sys.platform == "win32"
    import ctypes
    import msvcrt
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    _win_host_console(k32)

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
    if len({k.upper() for k in env}) != len(env):  # D21: one casing per name, never merged
        raise ValueError("run_contained: two casings of one environment name")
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
        # No CREATE_NO_WINDOW here: the child shares the host's console, which is hidden (the host's own launch
        # used the helper, or `_win_host_console` above took a hidden one). The flag would give the child a new
        # hidden console whose conhost.exe is a Job member still alive at the post-exit count: every run reported
        # `survivors_killed` (probe 5/5, 0/5 without the flag), a false containment verdict
        flags = CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT | EXTENDED_STARTUPINFO_PRESENT
        # D12: the application name is the image itself, so no search and no implicit `.exe` choose it
        if not k32.CreateProcessW(
            argv[0],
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
    timeout: float | None,
    stdout: Any,
    stderr: Any,
    stdin: Any = subprocess.DEVNULL,
    on_start: Any = None,
) -> tuple[int, bool, str]:
    """(rc, timed_out, containment) of one contained process: the one killer of every agy-side process (test steps,
    the startup probe, the agy turn itself; G5). Windows: the child is created suspended inside a
    KILL_ON_JOB_CLOSE Job Object (PROC_THREAD_ATTRIBUTE_JOB_LIST), then resumed; closing the job on any outcome (also an interrupt) ends every member. POSIX: a new session whose group
    is killed in `finally`; a `setsid` escapee leaves it unseen, so POSIX containment is `unverified` (F4) until the
    live survivor probe (H12) measures it. `on_start(proc)` runs once the process is contained (PID recording).
    `timeout` None: no own bound (the command wrapper `agy_contain.py`, bounded by the turn that started it)."""
    timed_out, containment = False, "job_empty"
    if sys.platform == "win32":
        # R2-3, PM decision (c): the Job exists before the child, and CreateProcessW places the child in it at
        # creation (PROC_THREAD_ATTRIBUTE_JOB_LIST, note N215), suspended; it is resumed once created. Every exit
        # (a creation or resume failure, an interrupt, a timeout) terminates the Job, and the drain is verified.
        k32, job = _win_job()
        child: _WinChild | None = None
        entry: tuple[DrainLedger, int] | None = None
        try:
            # fix round 5: write-ahead, before the child exists; `verified` follows only a proven drain
            entry = ledger_start(argv)
            child = _win_spawn(argv, env, cwd, (stdin, stdout, stderr), job)
            if entry is not None:  # still suspended: it has run nothing yet
                ledger_spawned(entry, child.pid)
            _win_resume(child)
            if on_start is not None:
                on_start(child)
            try:
                child.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
            if not timed_out and not _win_settled(k32, job):
                containment = "survivors_killed"
        except BaseException as exc:
            # also ends a never-resumed child: it is a member from creation. The body's error is kept, and an
            # unverified drain travels with it as a diagnostic note (R3-3); the ledger entry stays `started`
            if _win_teardown(k32, job, child, entry):
                ledger_verify(entry)
            else:
                exc.add_note(DRAIN_NOTE)
            raise
        assert child is not None  # _win_spawn raised otherwise, and the exception left above
        drained = _win_teardown(k32, job, child, entry)
        if drained:
            ledger_verify(entry)
        else:
            containment = DRAIN_STATE
        # an exit code the host never read is no success (R3-3)
        return (-1 if child.returncode is None else int(child.returncode)), timed_out, containment
    else:
        # fix round 5: write-ahead; a failed start stays `started` (refuses; conservative)
        entry = ledger_start(argv)
        proc = subprocess.Popen(
            argv, cwd=str(cwd), env=env, stdout=stdout, stderr=stderr, stdin=stdin,
            start_new_session=True, creationflags=no_window.creationflags(),
        )  # fmt: skip
        containment = "unverified"
        try:
            # the group ID `drain-clear` checks; inside the killing `try`
            ledger_spawned(entry, proc.pid)
            if on_start is not None:
                on_start(proc)
            # R6-2': poll with WNOWAIT, so the exited child stays an unreaped zombie: its PID, which is also the
            # group's ID, cannot be reused before `killpg` below; the reap comes last
            deadline = None if timeout is None else time.monotonic() + timeout
            flags = os.WEXITED | os.WNOHANG | os.WNOWAIT
            while os.waitid(os.P_PID, proc.pid, flags) is None:
                if deadline is not None and time.monotonic() >= deadline:
                    timed_out = True
                    break
                time.sleep(POSIX_POLL_SECONDS)
        finally:  # also on an interrupt: the recorded group never outlives the process
            killed = True
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except PermissionError:
                killed = False
            proc.wait()
            # the POSIX equivalent of a proven drain: the group was killed (or gone) and its leader reaped. A
            # `setsid` escapee stays unseen, as the `unverified` containment already says (F4)
            if killed:
                ledger_verify(entry)
        return proc.returncode, timed_out, containment


def contained_error(text: str, state: str) -> OSError:
    """Review 7 M3 audit: a runner's refusal for an unverified drain carries DRAIN_NOTE like `run_contained`'s own
    raise, so the test cycle records DRAIN_STATE and `send` refuses (a survivor may still write)."""
    exc = OSError(text)
    if state == DRAIN_STATE:
        exc.add_note(DRAIN_NOTE)
    # Matrix B fix: the containment state travels as a field, so `codex_backend.startup_check` reports the measured
    # state instead of guessing a missing read grant
    exc.containment = state  # type: ignore[attr-defined]
    return exc


def contained_runner(base: Path, cwd: Path) -> Any:
    """A `subprocess.run`-shaped runner for `codex_backend.startup_check` that runs each probe through
    `run_contained`, stdout and stderr captured separately in files `<base>.N.out/.err` (G5). A timeout raises
    `subprocess.TimeoutExpired` like `subprocess.run`."""
    calls = [0]

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        calls[0] += 1
        paths = [Path(f"{base}.{calls[0]}.{s}") for s in ("out", "err")]
        # fix round 5: the drain gate is the turn's ledger (`run_contained` records it); `codex_backend.startup_check`
        # may drop this runner's note, which is diagnostics only
        with paths[0].open("wb") as out, paths[1].open("wb") as err:
            rc, timed_out, state = run_contained(
                list(argv), dict(kw["env"]), Path(kw.get("cwd") or cwd), kw["timeout"], out, err
            )
        if timed_out:
            raise subprocess.TimeoutExpired(argv, kw["timeout"])
        # the probe's containment is a decision input, never discarded (R2-3)
        if state != "job_empty":
            raise contained_error(f"startup probe containment {state}", state)
        text = [tail_text(p) for p in paths]
        return subprocess.CompletedProcess(argv, rc, text[0], text[1])

    run.contained = True  # type: ignore[attr-defined]
    return run


def query_runner(scratch: Path) -> Any:
    """A `subprocess.run`-shaped runner for the host's short queries (agy and Codex `--version`, the usage query;
    code review 1 F6): each runs through `run_contained`, so a timeout or an exit ends the whole tree (Windows Job,
    POSIX group), never only the direct child. The caller passes `timeout`, `cwd` and `env`. stdout and stderr go to
    anonymous files under `scratch` (project-local, removed on close), at most QUERY_BYTES each. A timeout raises
    `subprocess.TimeoutExpired` once the tree is gone; an unverified drain raises `OSError`. A helper the query
    leaves behind is killed with the Job, which is the intended outcome, so that state is no error."""

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        scratch.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=scratch) as out, tempfile.TemporaryFile(dir=scratch) as err:
            rc, timed_out, state = run_contained(
                list(argv), dict(kw["env"]), Path(kw["cwd"]), kw["timeout"], out, err
            )
            if timed_out:
                raise subprocess.TimeoutExpired(argv, kw["timeout"])
            if state == DRAIN_STATE:
                raise contained_error(f"query containment {state}", state)
            text = []
            for fh in (out, err):
                fh.seek(0)
                raw = fh.read(QUERY_BYTES).decode(kw.get("encoding") or "utf-8", errors="replace")
                text.append(raw.replace("\r\n", "\n"))  # the text mode of `subprocess.run`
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


# TEST SEAM: a labelled test replaces the contained launcher of the sandboxed scratch cleanup (None: run_contained)
SCRATCH_RUNNER: Any = None
# protocol-bound (fix round 4, C2): the payload that empties the scratch tmp as the sandbox user. pytest 9.2.0 makes
# its basetemp, `pytest-of-<user>` and every `mktemp` folder with `mkdir(mode=0o700)` (`_pytest/tmpdir.py:141, 162,
# 198, 208, 212`), so `--basetemp` cannot avoid it; on Windows CPython 3.12.10 that mode gives an owner-only protected
# DACL (CVE-2024-4030 fix; documented, note pending), which only the owning sandbox user can list and remove.
# Review 6 F1: link-ness comes from `os.lstat` only (`S_ISLNK`, or any Windows reparse point through
# `st_file_attributes`; `DirEntry.is_junction` is 3.12+ and misses other reparse kinds), so it holds on the 3.11
# floor. A link is removed as an entry and never entered; only a plain folder is recursed into; a read-only file is
# made writable only when it has one link (a hard link's other names keep their mode); the root itself must be a
# plain folder. The exit code is 1 when anything is left.
SCRATCH_CLEAN_CODE = """\
import os, stat, sys
left = 0
def linked(st):
    flags = getattr(st, "st_file_attributes", 0)
    return stat.S_ISLNK(st.st_mode) or bool(flags & stat.FILE_ATTRIBUTE_REPARSE_POINT)
def drop_link(path):
    try:
        os.unlink(path)
    except OSError:
        os.rmdir(path)
def clear(path):
    global left
    with os.scandir(path) as found:
        names = [e.path for e in found]
    for p in names:
        try:
            st = os.lstat(p)
            if linked(st):
                drop_link(p)
            elif stat.S_ISDIR(st.st_mode):
                clear(p)
                os.rmdir(p)
            else:
                try:
                    os.unlink(p)
                except PermissionError:
                    if st.st_nlink != 1:
                        raise
                    os.chmod(p, stat.S_IWRITE)
                    os.unlink(p)
        except OSError:
            left += 1
try:
    top = os.lstat(sys.argv[2])
    if linked(top) or not stat.S_ISDIR(top.st_mode):
        left += 1
    else:
        clear(sys.argv[2])
except OSError:
    left += 1
print(f"scratch tmp entries left: {left}")
sys.exit(1 if left else 0)
"""
# protocol-bound (C2): the `-c` loader of SCRATCH_CLEAN_CODE, passed as hex in argv[1]: no newline or quote has to
# survive the Windows command-line quoting of the host and of `codex sandbox`
SCRATCH_CLEAN_LOADER = "import sys;exec(bytes.fromhex(sys.argv[1]).decode())"
# artifact-bound (review 6 F5): the job-folder log of the cleanup launch, `NNN` + this suffix
SCRATCH_CLEAN_LOG = ".scratch-clean.log"
# safety-bound (review 6 F5): characters of the cleanup's untrusted output quoted in a problem line (a report
# bound, never a payload budget)
SCRATCH_CLEAN_SAID = 200


def clean_tmp_in_sandbox(
    cfg: dict[str, Any], root: Path, wt: Path, job_dir: Path, number: int, ctx: dict[str, Any]
) -> tuple[list[str], str | None]:
    """Fix round 4 (live wave 1, C2): empty the scratch tmp as the cycle's last sandboxed launch, so the sandbox
    user that created a `0o700` folder removes it (T3: the host's `clean_scratch` got WinError 5 on
    `pytest-of-ADMIN`). The admitted prefix and interpreter pin, rechecked first (X5); a relinked tmp is never
    cleaned (D15). The host's `clean_scratch` still runs afterwards, and a leftover still fails the turn. Returns
    (problems, containment of the launch or None when none ran); an error of the launch itself propagates.
    The bound is `test_timeout_seconds` (review 6, Sonnet P3): the configured bound of one sandboxed launch of this
    cycle, which pays the same sandbox start; a separate source constant would be a hidden deployment value."""
    env, launch = ctx["env"], ctx["launch"]
    tmp = Path(env["TEMP"])
    if ctx["tmp_identity"] is None or _identity(tmp) != ctx["tmp_identity"]:
        return [f"the scratch tmp {tmp} was relinked or replaced; not cleaned in the sandbox"], None
    recheck_launch(cfg, root, ctx["cx"], wt, launch)
    code = SCRATCH_CLEAN_CODE.encode("ascii").hex()
    payload = [launch["interpreter"]["path"], "-B", "-I", "-S", "-c", SCRATCH_CLEAN_LOADER]
    argv = [*launch["prefix"], "--", *payload, code, str(tmp)]
    out = job_dir / f"{number:03d}{SCRATCH_CLEAN_LOG}"
    with out.open("wb") as sink:
        # D13: started in the root; the sandbox `-C` is the worktree
        rc, timed_out, containment = (SCRATCH_RUNNER or run_contained)(
            argv, env, root, cfg["test_timeout_seconds"], sink, subprocess.STDOUT
        )
    problems: list[str] = []
    if rc != 0 or timed_out:
        said = CONTROL_CHARS.sub("", tail_text(out)[-SCRATCH_CLEAN_SAID:]).strip()
        problems.append(
            f"scratch cleanup in the sandbox failed (rc {rc}, timed out {timed_out}): {said}"
        )
    if containment not in ("job_empty", "proven"):
        problems.append(f"scratch cleanup containment {containment} (a defect)")
    return problems, containment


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
    # C2: filled once a sandboxed process may have written the scratch
    sandboxed_env: dict[str, Any] = {}
    try:
        # C1: the sandbox's own deny placeholders exist before the snapshot; the drift check stays strict
        make_deny_placeholders(wt, runner_denied_names(cfg))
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
        # DR4-F4: folded at ingress, so codex_backend's `PATH` never sits beside an input `Path`
        env = limiter_env(codex().child_env(sandboxed, fold_env(environ), root), launch, wt)
        # created by child_env just now: cleanup uses exactly this folder (R3-6)
        captured: dict[str, Any] = {"cx": cx, "identity": _identity(Path(cx["scratch"]))}
        if scratch is not None:
            scratch.append(captured)
        # T-AGYTMP: TEMP is the runner's short folder outside the worktree, the sandbox's one write grant (the
        # Codex scratch keeps the markers, hypothesis and mypy); cleanup removes exactly this folder
        test_tmp = prepare_test_tmp(cfg, root, wt, name)
        captured["test_tmp"] = str(test_tmp)
        captured["test_tmp_identity"] = _identity(test_tmp)
        if [os.path.normcase(os.path.abspath(test_tmp))] != [
            os.path.normcase(w) for w in cx["write"]
        ]:
            refuse(f"the test tmp {test_tmp} is not the sandbox's write grant {cx['write']}")
        for key in ("TEMP", "TMP", "TMPDIR"):
            env[key] = cx["write"][0]
        tmp_identity = _identity(Path(env["TEMP"]))
        prefix = launch["prefix"]
        record["prefix_sha256"] = hashlib.sha256(json.dumps(prefix).encode()).hexdigest()
        record["env_sha256"] = hashlib.sha256(json.dumps(sorted(env.items())).encode()).hexdigest()
        # D6: the pins and the sandbox bytes are rechecked before the first unsandboxed start, the version query
        recheck_launch(cfg, root, cx, wt, launch)
        # the exact executable and environment of the probe and the payload, at the tested version (F2); started in
        # the root, never the worktree (D13')
        # contained like every agy-side process (code review 1 F6); a labelled double replaces it in tests
        version_runner = CODEX_VERSION_RUNNER or query_runner(job_dir)
        codex().hook_module().check_version(cx, env, version_runner, cwd=root)
        # C2: from the probe on, a sandboxed process may leave files in the scratch tmp the host cannot remove
        sandboxed_env.update(env=env, launch=launch, cx=cx, tmp_identity=tmp_identity)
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
            # the outer Codex starts in the root; `-C <wt>` still sets the sandbox cwd (D13', L3)
            codex().startup_check(
                sandboxed, root, env, runner, check_dir=check, overrides=overrides, outer_cwd=root
            )
        finally:
            problems += remove_check_dir(check)
        record["startup_check"] = "passed"
        states = []
        for index, test in enumerate(worker["tests"], 1):
            # the limiter's interpreter runs unsandboxed and Codex is the sandbox: both re-checked just before
            # launch (R4-2, X5); the window between this check and process creation is the residual X14
            recheck_launch(cfg, root, cx, wt, launch)
            # D15: a sandboxed step can relink the scratch tmp before the next unsandboxed start
            if tmp_identity is None or _identity(Path(env["TEMP"])) != tmp_identity:
                refuse(f"the scratch tmp {env['TEMP']} was relinked or replaced; the cycle stopped")
            argv = test_step_argv(root, launch, list(test))
            out = job_dir / f"{number:03d}.tests-{index}.log"
            # D13: the limiter starts in the root; the sandbox `-C` is the worktree
            step = run_test_step(argv, env, root, cfg["test_timeout_seconds"], out)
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
    # C2: the last sandboxed launch of the cycle, after any outcome but an interrupt (an interrupt leaves; the
    # ledger, never this frame, carries a drain failure to `send`). Fix round 5: it runs only when the turn's drain
    # ledger is active and every launch it started (the agy turn, the queries, the probe, each step) is verified
    # drained. The payload is path-based between `lstat` and `scandir`/`rmdir`; that is sound because it runs only
    # when no writer is alive: every earlier launch of the turn ended with its Job verified empty by `run_contained`
    # (KILL_ON_JOB_CLOSE, zero members), which the ledger proves. Links left in `<wt>` are static at this point and
    # the payload's `lstat` sees them: agy's file tools cannot create links (`agy_guard.check_path` refuses a link or
    # reparse component), and the `run_command` pytest code an `agy-dev` turn may start (the
    # `@venv_python -B -I @contain -- @venv_python -m pytest` prefix) can create junctions or links under `<wt>`,
    # but it ran in the agy turn's Job, which `agy_contain.py` and the turn's `run_contained` drained before this
    # cycle (a verified ledger entry). The rejected alternative, handle-anchored traversal through `anchored_fs.py`,
    # would load an unpinned host module inside the `-I -S` sandbox payload.
    ledger = active_ledger()
    # review 10 (b): also no other worker's (or an earlier worker's) unverified launch on this worktree
    blocked = drain_problem(job_dir, str(wt)) if sandboxed_env else None
    if blocked is not None:
        problems.append(f"scratch cleanup in the sandbox skipped: {blocked}")
    elif sandboxed_env and (ledger is None or not ledger.balanced()):
        problems.append(
            "scratch cleanup in the sandbox skipped: a launch of this turn has no verified drain "
            "(a writer may be alive)"
        )
    elif sandboxed_env:
        try:
            problems += clean_tmp_in_sandbox(cfg, root, wt, job_dir, number, sandboxed_env)[0]
        except (SystemExit, OSError, ValueError) as exc:
            problems.append(f"scratch cleanup in the sandbox refused: {exc}")
    if before is not None:  # always, also after a refusal mid-cycle (F6)
        problems += manifest_drift(before, wt, cfg["write_protected_names"])
    # diagnostics only: the gate of `send` is the ledger itself
    if ledger is None or not ledger.balanced():
        record["containment"] = DRAIN_STATE
        problems.append(
            f"test cycle containment {DRAIN_STATE}: the turn's drain ledger is unbalanced"
        )
    passed = not problems and bool(record["steps"]) and all(s["rc"] == 0 for s in record["steps"])
    feedback = feedback_text(record, cfg["test_feedback_bytes"])
    record["problems"] = problems
    stored = {
        **record,
        "steps": [{k: v for k, v in s.items() if k != "output"} for s in record["steps"]],
    }
    write_durable(job_dir / f"{number:03d}.tests.json", json.dumps(stored, indent=1).encode())
    return problems, feedback, passed
