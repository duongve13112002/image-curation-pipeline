"""Fail-closed PreToolUse/PostToolUse guard for Antigravity (`agy`) jobs started by `cli_worker.py --backend agy`.

agy 1.5.16 runs headless tool calls that have no allow rule (measured, T-AGYPEER probe log), so this hook is the only
enforcement layer (decision 482: no restricted OS account). agy runs it from `<workspace>/.agents/hooks.json`:

    <python> -B -I agy_guard.py pre  --policy <state_dir>/policy.json   (PreToolUse: prints allow or deny)
    <python> -B -I agy_guard.py post --policy <state_dir>/policy.json   (PostToolUse: re-checks, records only)

Rules (policy written by `agy_backend.write_policy`, never by the job):
- only `read_file{Path[,StartLine[,EndLine]]}`, `write_file{Path,Content[,Overwrite]}` and `run_command{CommandLine[,WaitMsBeforeAsync,
  toolSummary]}` are known; a tool the role does not allow, an unknown tool name, an unknown argument key, input outside
  the measured stdin contract, a policy error or any exception prints `deny` (an empty reply would let the call run);
- a path passes only when it is absolute, not UNC or device-namespace syntax (a string test before any file call),
  lexically inside the workspace, has no `..`, `.`, `~` (short name), trailing
  dot or space, no `:` after the drive (NTFS alternate data streams), no protected name (`.secrets`), and every existing
  component below the workspace is a plain directory or file that is not a link or reparse point; a file must have one
  link (no hard links) and its real path must equal the checked path; writes never touch write-protected names;
- a command passes only as one configured prefix followed by plain arguments (`check_command`);
- T-AGYTOOLS: the search and web tools pass only when the role's `search` / `web` grant (a validated profile value,
  `validate_grants`) names them and their keys are measured (`TOOL_ARGS`, `WEB_SEARCH_TOOLS`, `URL_TOOLS`,
  `SEARCH_TOOLS`; unmeasured names stay unknown and denied). `search_web{query}` is bounded text with no drive, UNC
  or local path of this machine (`egress_paths`, raw or percent-decoded); a URL is https on port 443, a grammar-valid
  DNS name (never an IP literal), not special-use, on the role's host allowlist (or public names in `public` mode),
  with no userinfo or fragment and a query only when granted; a web call takes the decision lock and counts against
  `web.max_calls_per_turn`. A search root follows the `read_file` rules (the workspace root admitted) and its subtree
  is walked without following links within the profile's entry and byte bounds: a subtree refusal is a `narrow`
  receipt (nothing ran), and the post-check re-walks it;
- each decision writes a receipt (conversation id, step index, tool-call id, argument digest) into the state directory
  outside the workspace; the backend binds them one-to-one to the steps agy records. The PostToolUse hook re-checks
  the same path after the call ran: a different answer is a violation receipt and fails the turn.
Residual risk (documented in README "Antigravity workers"): the hook cannot hold the file agy later opens, so a process
outside the job that swaps a path between the check and the use is not stopped; the post-check reports it afterwards.
"""

from __future__ import annotations

# ruff: noqa: E402  (the import-time fail-closed answer below must be installed before the other imports run)
import sys


def _import_failed(kind: type[BaseException], value: BaseException, tb: Any) -> None:
    """T-AGYACCEPT (decision 732): the fail-closed answer for an exception raised while this module loads (an import
    or module-level error, before `main`'s handling): the same reply as `failed` (pre: deny; post: `{}`), exit 0.
    Installed only when run as the hook and removed at the start of `main`. If stdout cannot be written, the default
    report runs and the process exits non-zero (an empty exit-0 reply would let the call run). Not covered: a syntax
    error (compile time), interpreter start failure, a crash, a slow start."""
    mode = sys.argv[1] if len(sys.argv) > 1 else "pre"
    reply = (
        "{}"
        if mode == "post"
        else '{"decision": "deny", "reason": "agy_guard: import error ' + kind.__name__ + '"}'
    )
    try:
        sys.stdout.write(reply)
        sys.stdout.flush()
    except BaseException:
        sys.__excepthook__(kind, value, tb)
        return
    import os

    os._exit(0)


if __name__ == "__main__":
    sys.excepthook = _import_failed

import argparse
import contextlib
import hashlib
import json
import os
import re
import stat
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

POLICY_SCHEMA = 1  # artifact-bound: the policy file version written by agy_backend
# protocol-bound (T-AGYBUILD2 D19, DR4-F1): suffixes the Windows loader or the CreateProcess search pick from agy's
# start folder; the same floor as `agy_backend.LOADER_SUFFIX_FLOOR`
LOADER_SUFFIX_FLOOR = (".dll", ".exe", ".com", ".bat", ".cmd", ".local", ".manifest")
MAX_INPUT_BYTES = (
    4 * 1024 * 1024
)  # bound: a hook input larger than this is denied unread (write_file carries content)
MAX_PATH_CHARS = 4096  # bound: longer paths are denied
MAX_COMMAND_CHARS = 4096  # bound: longer command lines are denied
# protocol-bound (parser limit; review 6 F5): a longer call id is denied, and the tool name a receipt binds is cut
# to it (a longer name then differs from the stream's and fails the turn, never passes)
MAX_CALL_FIELD = 200
MAX_LINE_NUMBER = (
    2**31 - 1
)  # bound: a larger read_file StartLine/EndLine is denied (parser limit, no config exists)
# protocol-bound: tool names and argument keys measured on agy 1.5.16 (required, optional). Anything else is denied.
# read_file `StartLine` and `{StartLine, EndLine}`: paged reads of files over 800 lines (peer AGY-1 live jobs
# agy1-carbon-1/2, Gemini 4 Carbon); a page selects lines of a file the path check already allowed.
# Fix round 1 (G1, note N215): `agy.exe` 1.5.16 struct tags add `Target` (required), `Replacement`, `Append`, and
# the model-reported `ByteOffset`; `BypassSandbox`, `IsDaemon` and `NotificationTimeoutSeconds` are hidden from the
# model (`jsonschema:"-"`) and stay denied as unknown keys. Every receipt records the key names (`arg_keys`).
TOOL_ARGS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "read_file": (frozenset({"Path"}), frozenset({"StartLine", "EndLine", "ByteOffset"})),
    "write_file": (frozenset({"Path", "Content"}), frozenset({"Overwrite", "Append"})),
    "run_command": (frozenset({"CommandLine"}), frozenset({"WaitMsBeforeAsync", "toolSummary"})),
    "edit_file": (frozenset({"Path"}), frozenset({"Target", "Replacement"})),
    "update_steps": (frozenset({"steps"}), frozenset()),
    # T-AGYTOOLS (N224 row 1): measured on agy 1.5.19 and 1.5.20 live PreToolUse receipts; allowed only for a role
    # whose `web.search_web` grant is on
    "search_web": (frozenset({"query"}), frozenset()),
}
# T-AGYTOOLS (decisions 577, 578, 641, 643, 644). artifact-bound: the profile names of a role's grants; the ranges
# are safety-bound parser bounds that keep the hook's work and each receipt finite (never a deployment choice).
SEARCH_KEYS = ("list_dir", "grep_search", "find_by_name")
SEARCH_BOUNDS = {
    "max_walk_entries": (1, 1_000_000),
    "max_walk_bytes": (1, 2**40),
    "max_pattern_chars": (1, 4096),
}
WEB_KEYS = ("search_web", "read_url")
MAX_EGRESS_CHARS = 8192  # safety-bound: the longest query or URL a receipt carries verbatim
WEB_BOUNDS = {
    "max_url_path_chars": (1, MAX_EGRESS_CHARS),
    "max_calls_per_turn": (0, 1000),
    "max_query_chars": (1, MAX_EGRESS_CHARS),
    "max_url_chars": (1, MAX_EGRESS_CHARS),
}
# artifact-bound: `web.url_hosts.mode` (decision 643: allowlist by default)
URL_MODES = ("allowlist", "public")
MAX_HOSTS = 256  # safety-bound: allowlist length
MAX_SUFFIXES = 64  # safety-bound: `web.url_deny_suffixes` length
# protocol-bound floor of `web.url_deny_suffixes` (a profile adds more): special-use top-level names, RFC 6761
# (localhost, invalid, test, example), RFC 6762 (local), RFC 7686 (onion), RFC 3172 (arpa, home.arpa of RFC 8375)
SPECIAL_USE_FLOOR = ("localhost", "local", "invalid", "test", "example", "onion", "arpa")
# protocol-bound: tool -> argument that carries the egress text. Only measured tools enter (gates G-S1, G-W1):
# `search_web{query}` is measured (N224 row 1); the URL reader and the search tools wait for the M0 capture (N225),
# so until then they are unknown names and denied by `check_input`.
WEB_SEARCH_TOOLS: dict[str, str] = {"search_web": "query"}
URL_TOOLS: dict[str, str] = {}
# tool -> {"root": key, "recursive": bool, "globs": keys, "texts": keys, "ints": keys, "bools": keys}, from N225 only
SEARCH_TOOLS: dict[str, dict[str, Any]] = {}
# artifact-bound receipt mark: a search refused for its subtree; nothing ran (Q3)
NARROW_WAIT = "narrow"
# safety-bound: glob syntax beyond `*` and `?`, separators and stream marks
GLOB_DENIED = frozenset("{}[]\\:~")
# protocol-bound: an LDH label (RFC 1123), lower case; the top label alphabetic or IDNA
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
LAST_LABEL = re.compile(r"[a-z]{2,63}|xn--[a-z0-9-]{1,59}")
# safety-bound: a Windows drive path in egress text
DRIVE_FORM = re.compile(r"[a-z]:[\\/]", re.IGNORECASE)
# safety-bound: every grant off (a worker entry or a probe policy without grants; absence never grants a tool)
OFF_GRANTS: dict[str, dict[str, Any]] = {
    "search": {
        **{k: False for k in SEARCH_KEYS},
        **{k: lo for k, (lo, _) in SEARCH_BOUNDS.items()},
    },
    "web": {
        **{k: False for k in WEB_KEYS},
        "url_hosts": {"mode": "allowlist", "hosts": []},
        "url_deny_suffixes": [],
        "url_allow_query": False,
        **{k: lo for k, (lo, _) in WEB_BOUNDS.items()},
    },
}
# protocol-bound: `update_steps.steps` `jsonschema:"required,maxItems=12"` (agy.exe 1.5.16)
MAX_STEPS = 12
# protocol-bound: Win32 constants (winnt.h JOBOBJECTINFOCLASS, process access right); bound: Job members listed
JOB_OBJECT_BASIC_PROCESS_ID_LIST = 3
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MAX_JOB_PIDS = 4096
# safety-bound: the path separators of this host. POSIX treats `\` as a name character, so a raw `/ws\x` names a
# sibling of `/ws`; splitting it as a separator would check `/ws/x` instead (F3). On POSIX a `\` is denied.
PATH_SEPARATORS = "\\/" if os.name == "nt" else "/"
PATHLESS = frozenset(
    {"update_steps"}
)  # protocol-bound: a plan display, no path or command; binds its own name
POLICY_TOOLS = (
    "read_file",
    "write_file",
    "edit_file",
    "run_command",
)  # artifact-bound: policy `tools` keys
# protocol-bound: the measured PreToolUse stdin keys (agy 1.5.16), common to every version in `HOOK_INPUT_EXTRA`.
INPUT_REQUIRED = frozenset(
    {"conversationId", "hookEventName", "stepIdx", "toolCall", "cwd", "workspacePaths"}
)
INPUT_OPTIONAL = frozenset(
    {"artifactDirectoryPath", "lastUserInput", "modelName", "transcriptPath"}
)
# protocol-bound (T-AGYGUARD522, decisions 672, 673): the further keys each agy version adds per event, chosen by the
# policy's `agy_version` (= `agy.tested_version`). A version without a row has no measured contract: its policy is
# refused, so every call denies. Each row is a measurement, never a wildcard; a key outside it denies.
# - 1.5.20: PostToolUse adds `error` (a string, empty on success): T-AGYVER (1.5.17), T-AGYVER2 (1.5.18), T-AGYVER3
#   (1.5.19) and T-AGYVER4 (1.5.20) job A `post_extra_keys: [error]`; PreToolUse adds nothing.
# - 1.5.22: both events add `rootConversationId` (a string equal to `conversationId`), PostToolUse also `result` (a
#   string, the tool output, never read): tasks/active/T-AGYVER5.md job A and the T-AGYGUARD522 job A0 raw log
#   (11 records); changelog claim and classes in docs/note/N227. Both stay optional: absence is the 1.5.20 shape.
# - 1.5.23 (T-AGYVER6 round 7): the captured key set equals the 1.5.22 row exactly (job A, `capture` under no row:
#   pre extra `rootConversationId`, post extra `error`, `result`, `rootConversationId`; no other key); a separate row,
#   never an alias, so a later version still needs its own measurement.
# - 1.5.24 (T-AGYFIX): the automatic adoption of 2026-12-04T06:29Z (decision 687, `.tmp/agy-adopt/clipr3-1796365620/`)
#   measured `capture` against the 1.5.23 row with `diffs: []`, `unmeasured: []`, no denied tool run, and `hookfail`
#   exit and timeout passing; the adoption entry's keys equal the 1.5.23 row exactly. A separate row, never an alias.
#   PM decision pending user review; evidence copies with sha256: `runs/agy-adopt-1.5.24/` (fix round 1 F5).
# - 1.5.25 (T-AGYMATRIX-1206): the adoption of 2026-12-06 (decision 732; the residuals `hookfail-exit` and
#   `hookfail-timeout`, exit 3, are accepted by that decision, so this row says nothing about those two cells) measured
#   `capture` equal to the 1.5.24 row (`.tmp/agy-adopt/pm-agyaccept-20261206/`), and the preflight `capture` of
#   2026-12-06 13:27 under no row (`.tmp/T-AGYMATRIX-run/host/envelope-1.5.25-20261206T132725/`) measured the same key
#   sets: pre extra `rootConversationId`; post extra `error`, `result`, `rootConversationId`; every denied tool ERROR and
#   none ran. A separate row, never an alias. PM decision (736); evidence copies with sha256: `runs/agy-adopt-1.5.25/`.
HOOK_INPUT_EXTRA: dict[str, dict[str, frozenset[str]]] = {
    "1.5.20": {"pre": frozenset(), "post": frozenset({"error"})},
    "1.5.22": {
        "pre": frozenset({"rootConversationId"}),
        "post": frozenset({"error", "result", "rootConversationId"}),
    },
    "1.5.23": {
        "pre": frozenset({"rootConversationId"}),
        "post": frozenset({"error", "result", "rootConversationId"}),
    },
    "1.5.24": {
        "pre": frozenset({"rootConversationId"}),
        "post": frozenset({"error", "result", "rootConversationId"}),
    },
    "1.5.25": {
        "pre": frozenset({"rootConversationId"}),
        "post": frozenset({"error", "result", "rootConversationId"}),
    },
}
# protocol-bound: bounds of a carried (adopted) row, a measured key set: at most this many keys of at most this length
HOOK_EXTRA_MAX_KEYS = 16
HOOK_EXTRA_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")


def validate_hook_extra(value: Any) -> dict[str, frozenset[str]]:
    """A row carried in the policy: exactly `pre` and `post`, each a list of distinct plain key names that are not
    already required or optional keys. Returns the row in the `HOOK_INPUT_EXTRA` shape."""
    if not isinstance(value, dict) or set(value) != {"pre", "post"}:
        raise Denied("policy hook_input_extra is not exactly pre and post")
    row: dict[str, frozenset[str]] = {}
    for mode in ("pre", "post"):
        names = value[mode]
        if (
            not isinstance(names, list)
            or len(names) > HOOK_EXTRA_MAX_KEYS
            or not all(isinstance(n, str) and HOOK_EXTRA_KEY.fullmatch(n) for n in names)
            or len(set(names)) != len(names)
            or set(names) & (INPUT_REQUIRED | INPUT_OPTIONAL)
        ):
            raise Denied(f"policy hook_input_extra.{mode} is not a list of new plain key names")
        row[mode] = frozenset(names)
    return row


# protocol-bound: the extra keys that must be strings when present (their size is bounded by MAX_INPUT_BYTES, checked
# before parsing); none of them is used for a decision or written to a receipt
STRING_EXTRA = ("error", "result")
EVENTS = {"pre": "PreToolUse", "post": "PostToolUse"}  # protocol-bound: hook event names
SAFE_ARG = re.compile(
    r"[A-Za-z0-9_.=,+-][A-Za-z0-9_./=,+-]*"
)  # safety-bound: a plain command argument
PLAIN_PART = re.compile(r"[A-Za-z0-9_.-]+")  # safety-bound: one component of a positional test path
# protocol-bound: Windows reserved device stems (any extension, any case, also with superscript digits); denied on every
# OS so a profile behaves the same on Linux and Windows.
DEVICE_STEMS = frozenset(
    {"con", "prn", "aux", "nul", "conin$", "conout$", "clock$"}
    | {f"{d}{n}" for d in ("com", "lpt") for n in (*"0123456789", "¹", "²", "³")}
)
# safety-bound: pytest flags that write nothing, name no path and load no code. A role's `flags` must be a subset;
# every other option (`-p`, `-c`, `-o`, `--basetemp`, `--junitxml`, `--log-file`, `--rootdir`, ...) is denied.
READ_ONLY_FLAGS = frozenset(
    {
        "-q",
        "-qq",
        "-v",
        "-vv",
        "-x",
        "-l",
        "-ra",
        "-rA",
        "--tb=short",
        "--tb=line",
        "--tb=no",
        "--no-header",
    }
)
RECEIPTS = "receipts"  # artifact-bound: receipt folder below the state directory
PIN = "conversation.txt"  # artifact-bound: the conversation this job is bound to
# T-AGYMATRIX P3-1: one decision at a time for the tools that exclude each other (a file tool and a command of one
# turn); the lock spans the check and the receipt, so two hooks of one model step never both pass. artifact-bound.
DECIDE_LOCK = "decide.lock"
EXCLUSIVE_TOOLS = ("write_file", "edit_file", "run_command")
FILE_TOOLS = frozenset({"write_file", "edit_file"})
# bound (poll granularity of the lock wait; the wait itself is a quarter of the policy deadline)
LOCK_POLL_SECONDS = 0.05
# T-AGYMATRIX P3-5 (`agy.command_slot`): protocol-bound values; with `command` the host holds a test slot only while a
# command is wanted or pending. Marker files in the state directory (artifact-bound): the host holds a slot (written
# by the host), a command asked for one (written here).
SLOT_SCOPES = ("turn", "command")
SLOT_HELD = "slot-held"
SLOT_WANTED = "slot-wanted"
# T-AGYMATRIX fix round 1 (artifact-bound): the reclaim mutex of a dead owner's decision lock, the prefix of a
# staged file (written whole, then linked into place), and the receipt mark of a slot-wait answer (not a policy
# denial: `agy_backend.verify` leaves it out of `fail_on_denial`)
RECLAIM_LOCK = "decide.lock.reclaim"
STAGE_PREFIX = "stage-"
SLOT_WAIT = "slot"
WINDOWS_PID_MAX = 2**32 - 1  # protocol-bound: a Windows process id is a DWORD
ERROR_INVALID_PARAMETER = 87  # protocol-bound: OpenProcess of a process id no process has
STILL_ACTIVE = 259  # protocol-bound: GetExitCodeProcess of a running process
# bound (fix round 2): an unlink of a lock another process may hold open for reading (Windows opens files without
# FILE_SHARE_DELETE: PermissionError while the read lasts) is retried this many times, this far apart
UNLINK_TRIES = 20
UNLINK_PAUSE_SECONDS = 0.01
# safety-bound TEST SEAM (P3-2): the platforms whose hook queries its Job; elsewhere a command role cannot edit files
# (`agy_backend.CONTAINED_PLATFORMS`). A labelled test widens it to run the check on any host.
JOB_QUERY_PLATFORMS: tuple[str, ...] = ("win32",)


class Denied(Exception):
    """The call is refused; the message is the reason agy shows the model."""


class SlotWait(Denied):
    """`command_slot` `command`: an allowed command found no test slot within its bounded wait. Not a policy denial:
    its receipt carries `wait: slot`, so `fail_on_denial` counts policy denials only (fix round 1, finding 2)."""


class NarrowDenied(Denied):
    """A search refused because of its subtree (a protected name, a link, a hard link, too many entries or bytes):
    nothing ran, so its receipt carries `wait: narrow` and a review turn does not fail on it (T-AGYTOOLS Q3). A
    path that escapes, and every PostToolUse difference, stay plain denials."""


class DeadlinePassed(Exception):
    """The Deadline already answered this call: no receipt may follow."""


def strict_json(raw: bytes) -> Any:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        seen: dict[str, Any] = {}
        for key, value in items:
            if key in seen:
                raise Denied(f"duplicate JSON key {key!r}")
            seen[key] = value
        return seen

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
    except (UnicodeDecodeError, ValueError) as exc:
        raise Denied(f"unparsable input: {exc.__class__.__name__}") from exc


def norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def is_reparse(st: os.stat_result) -> bool:
    attrs = getattr(st, "st_file_attributes", 0) or 0  # absent on POSIX, None on a synthetic stat
    return stat.S_ISLNK(st.st_mode) or bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def split_parts(text: str) -> list[str]:
    """The components of `text` on this host's separators; on POSIX a backslash is refused, never split (F3)."""
    if "\\" not in PATH_SEPARATORS and "\\" in text:
        raise Denied("backslash in a path on a host where it is not a separator")
    return [p for p in re.split("[" + re.escape(PATH_SEPARATORS) + "]", text) if p]


def components(path: str) -> tuple[str, list[str]]:
    drive, rest = os.path.splitdrive(path)
    return drive, split_parts(rest)


def check_workspace(workspace: str) -> None:
    """The workspace root itself: a plain directory whose real path is the configured one."""
    try:
        st = os.lstat(workspace)
    except OSError as exc:
        raise Denied("the workspace is missing") from exc
    if is_reparse(st) or not stat.S_ISDIR(st.st_mode):
        raise Denied("the workspace is a link or not a directory")
    if norm(os.path.realpath(workspace)) != norm(workspace):
        raise Denied("the workspace resolves elsewhere")


def is_device(part: str) -> bool:
    """A Windows reserved device name: the stem before the first dot, trailing spaces stripped (`NUL .txt`, `CON.`)."""
    return part.split(".", 1)[0].rstrip(" ").casefold() in DEVICE_STEMS


def is_unc_or_device(text: str) -> bool:
    """`\\\\host\\share`, `//host`, mixed `/\\host`, `\\\\?\\`, `\\\\.\\` and the NT `\\??\\` prefix: a pure string test,
    run before any file system call so the unsandboxed hook never opens an SMB connection or a device namespace."""
    return (len(text) >= 2 and text[0] in "\\/" and text[1] in "\\/") or text.startswith(
        ("\\??\\", "/??/")
    )


def check_path(
    raw: object,
    policy: dict[str, Any],
    write: bool,
    allow_dir: bool = False,
    create: bool | None = None,
    allow_root: bool = False,
) -> str:
    """The checked absolute path, or Denied. Pure function of the path, the policy and the file system state.
    `allow_dir` (positional test paths only) accepts an existing plain directory as the last component. `create`
    (default: `write`) admits missing trailing components: write_file creates parent folders (G1); every missing
    name was already checked lexically and the deepest existing ancestor must be plain and resolve to itself."""
    create = write if create is None else create
    if not isinstance(raw, str) or not raw or len(raw) > MAX_PATH_CHARS:
        raise Denied("path missing or too long")
    if any(ord(ch) < 32 for ch in raw):
        raise Denied("control character in path")
    if is_unc_or_device(raw):
        raise Denied("UNC or device path")
    if not os.path.isabs(raw):
        raise Denied("path is not absolute")
    drive, parts = components(raw)
    if ":" in raw[len(drive) :]:
        raise Denied("alternate data stream or colon in path")
    for part in parts:
        if part in (".", "..") or part.endswith((".", " ")) or "~" in part:
            raise Denied("dot, trailing dot or space, or short name in path")
        if is_device(part):
            raise Denied("reserved device name in path")
        if part.casefold() in policy["protected_names"]:
            raise Denied(f"{part} is never read or written")
    workspace = policy["workspace"]
    ws_drive, ws_parts = components(workspace)
    if os.path.normcase(drive) != os.path.normcase(ws_drive) or [
        os.path.normcase(p) for p in parts[: len(ws_parts)]
    ] != [os.path.normcase(p) for p in ws_parts]:
        raise Denied("path outside the workspace")
    below = parts[len(ws_parts) :]
    # a search tool may name the workspace root itself (T-AGYTOOLS); its subtree is then walked (`check_tree`)
    if not below and not allow_root:
        raise Denied("path is the workspace itself")
    if write and any(p.casefold() in policy["write_protected_names"] for p in below):
        raise Denied("write to a protected folder")
    # T-AGYBUILD2 D19: agy starts in the workspace, so the loader and the CreateProcess search read its top level;
    # no write creates a loader-named entry there (the typed floor always applies, the policy adds PATHEXT)
    suffixes = (*LOADER_SUFFIX_FLOOR, *policy.get("loader_suffixes", ()))
    if write and below[0].casefold().endswith(tuple(suffixes)):
        raise Denied("a loader-named entry at the workspace top")
    check_workspace(workspace)
    current = existing = workspace
    for index, part in enumerate(below):
        current = os.path.join(current, part)
        last = index == len(below) - 1
        try:
            st = os.lstat(current)
        except FileNotFoundError:
            if create:
                break  # new names from here on (already checked lexically above)
            raise Denied("path does not exist") from None
        except OSError as exc:
            raise Denied(f"cannot inspect path: {exc.__class__.__name__}") from exc
        if is_reparse(st):
            raise Denied("link or reparse point in path")
        existing = current
        if not last and not stat.S_ISDIR(st.st_mode):
            raise Denied("a path component is not a directory")
        if last and allow_dir and stat.S_ISDIR(st.st_mode):
            break
        if last and (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1):
            raise Denied("not a plain single-link file")
    if norm(os.path.realpath(existing)) != norm(existing):
        raise Denied("path resolves elsewhere")
    return str(os.path.join(workspace, *below))


def check_test_arg(arg: str, policy: dict[str, Any]) -> None:
    """A positional test path: relative, plain components, below a configured test root, existing inside the workspace
    with no link, never a protected or write-protected name."""
    if is_unc_or_device(arg):
        raise Denied("UNC or device path in command")
    if arg.startswith("-"):
        raise Denied(f"option {arg[:40]!r} is not a configured read-only flag")
    parts = split_parts(arg)
    if not parts or arg.startswith(("/", "\\")):
        raise Denied("test path is empty or absolute")
    for part in parts:
        if not PLAIN_PART.fullmatch(part) or part in (".", "..") or part.endswith("."):
            raise Denied("test path component is not plain")
        if (
            part.casefold() in policy["protected_names"]
            or part.casefold() in policy["write_protected_names"]
        ):
            raise Denied(f"test path names {part}")
    roots = policy["tools"]["run_command"]["test_roots"]
    folded = [p.casefold() for p in parts]
    if not any(folded[: len(r)] == r for r in roots):
        raise Denied("test path is not below a configured test root")
    check_path(os.path.join(policy["workspace"], *parts), policy, write=False, allow_dir=True)


def check_command(raw: object, policy: dict[str, Any]) -> str:
    """A command passes only as one configured prefix, alone or followed by tokens that are each a configured
    read-only flag (exact match, a subset of READ_ONLY_FLAGS) or a positional test path (`check_test_arg`). No shell
    syntax can pass (every allowed character is outside it) and no option can name a path or a plugin. This fixes
    the command line only: the command still runs workspace code (pytest loads `conftest.py`, `pytest.ini`,
    `pyproject.toml`, `tox.ini` or `setup.cfg` options, and `python -m pytest` puts the cwd first on `sys.path`, so a
    `pytest/` folder or a stdlib-named module there is imported). The boundary for that code is agy's terminal
    sandbox, never this check (code review 1, F4)."""
    commands = policy["tools"]["run_command"]
    if not isinstance(raw, str) or not raw.strip() or len(raw) > MAX_COMMAND_CHARS:
        raise Denied("command missing or too long")
    if any(ord(ch) < 32 for ch in raw):
        raise Denied("control character in command")
    text = raw.strip()
    for prefix in commands["prefixes"]:
        if text == prefix:
            return text
        if text.startswith(prefix + " "):
            for arg in text[len(prefix) :].split(" "):
                # a string test, before SAFE_ARG and any file system call
                if arg and is_unc_or_device(arg):
                    raise Denied("UNC or device path in command")
                if not arg or arg in commands["flags"]:
                    continue
                if not SAFE_ARG.fullmatch(arg) or ".." in arg:
                    raise Denied("command arguments are not plain")
                check_test_arg(arg, policy)
            return text
    raise Denied("command is not on the role allowlist")


def _flag(owner: str, value: object) -> None:
    if not isinstance(value, bool):
        raise Denied(f"{owner}: expected true or false")


def _bounded(owner: str, value: object, lo: int, hi: int) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
        raise Denied(f"{owner}: an integer {lo}-{hi}")


def valid_host(text: object) -> bool:
    """A lower-case DNS name of two or more LDH labels with an alphabetic (or IDNA) top label. Every IP literal fails
    (dotted, integer, hex, bracketed IPv6, zone ids), and so do upper case, `%`, a port and a trailing dot: the
    guard never decides by `ipaddress.is_global`, which calls multicast and NAT64 forms global (N224 row 10)."""
    if not isinstance(text, str) or not 1 <= len(text) <= 253:
        return False
    labels = text.split(".")
    return (
        len(labels) >= 2
        and all(LABEL.fullmatch(label) for label in labels)
        and bool(LAST_LABEL.fullmatch(labels[-1]))
    )


def validate_grants(search: object, web: object) -> tuple[dict[str, Any], dict[str, Any]]:
    """A role's `search` and `web` grants (profile and policy share this check): exact key sets, booleans, the
    bounded integers, the host mode and list, the extra special-use suffixes. Any other shape is a Denied."""
    if not isinstance(search, dict) or set(search) != {*SEARCH_KEYS, *SEARCH_BOUNDS}:
        raise Denied(f"search: exactly {sorted({*SEARCH_KEYS, *SEARCH_BOUNDS})}")
    for key in SEARCH_KEYS:
        _flag(f"search.{key}", search[key])
    for key, (lo, hi) in SEARCH_BOUNDS.items():
        _bounded(f"search.{key}", search[key], lo, hi)
    keys = {*WEB_KEYS, *WEB_BOUNDS, "url_hosts", "url_deny_suffixes", "url_allow_query"}
    if not isinstance(web, dict) or set(web) != keys:
        raise Denied(f"web: exactly {sorted(keys)}")
    for key in (*WEB_KEYS, "url_allow_query"):
        _flag(f"web.{key}", web[key])
    for key, (lo, hi) in WEB_BOUNDS.items():
        _bounded(f"web.{key}", web[key], lo, hi)
    if (web["search_web"] or web["read_url"]) and web["max_calls_per_turn"] == 0:
        raise Denied("web.max_calls_per_turn: 0 while a web tool is granted")
    suffixes = web["url_deny_suffixes"]
    if (
        not isinstance(suffixes, list)
        or len(suffixes) > MAX_SUFFIXES
        or not all(isinstance(s, str) and LABEL.fullmatch(s) for s in suffixes)
        or len(set(suffixes)) != len(suffixes)
    ):
        raise Denied(f"web.url_deny_suffixes: at most {MAX_SUFFIXES} distinct lower-case labels")
    hosts = web["url_hosts"]
    if not isinstance(hosts, dict) or hosts.get("mode") not in URL_MODES:
        raise Denied(f"web.url_hosts.mode: one of {list(URL_MODES)}")
    if hosts["mode"] == "public":
        if set(hosts) != {"mode"}:
            raise Denied("web.url_hosts: public mode takes no host list")
    else:
        names = hosts.get("hosts")
        if set(hosts) != {"mode", "hosts"} or not isinstance(names, list) or len(names) > MAX_HOSTS:
            raise Denied(f"web.url_hosts: allowlist mode needs a list of at most {MAX_HOSTS} hosts")
        for name in names:
            if not valid_host(name):
                raise Denied(f"web.url_hosts: {str(name)[:60]!r} is not a host name")
            if name.rsplit(".", 1)[-1] in (*SPECIAL_USE_FLOOR, *suffixes):
                raise Denied(f"web.url_hosts: {name!r} is a special-use name")
        if len(set(names)) != len(names):
            raise Denied("web.url_hosts: a host is listed twice")
        if web["read_url"] and not names:
            raise Denied("web.url_hosts: an empty allowlist with read_url granted")
    return dict(search), {**web, "url_hosts": json.loads(json.dumps(hosts))}


def check_egress_text(text: str, policy: dict[str, Any], owner: str) -> None:
    """Text that leaves the machine (a query, a URL path) never names a local path: no drive or UNC form and none of
    the host-written egress paths (workspace, main checkout, user profile), raw or percent-decoded, either
    separator. Encoded content remains a residual bounded by length and the call budget (decision 578)."""
    from urllib.parse import unquote

    for form in {text.casefold(), unquote(text).casefold()}:
        if DRIVE_FORM.search(form) or "\\\\" in form:
            raise Denied(f"{owner} holds a drive or UNC path")
        for path in policy["egress_paths"]:
            folded = path.casefold()
            forms = {folded, folded.replace("\\", "/"), folded.replace("/", "\\")}
            if any(v in form for v in forms):
                raise Denied(f"{owner} names a local path of this machine")


def check_query(raw: object, policy: dict[str, Any]) -> str:
    """`search_web` query: 1..`web.max_query_chars` characters, no control character, no local path."""
    limit = policy["web"]["max_query_chars"]
    if not isinstance(raw, str) or not raw.strip() or len(raw) > limit:
        raise Denied(f"search_web query missing or over {limit} characters")
    if any(ord(ch) < 32 for ch in raw):
        raise Denied("control character in a search_web query")
    check_egress_text(raw, policy, "search_web query")
    return raw


def check_url_tail(tail: str, policy: dict[str, Any]) -> None:
    """Everything after the host (path and query): `#` never, `?` only with `web.url_allow_query`, at most
    `web.max_url_path_chars` characters, and no local path anywhere in it (D-4)."""
    web = policy["web"]
    if "#" in tail:
        raise Denied("a URL fragment (#) is never sent")
    if "?" in tail and not web["url_allow_query"]:
        raise Denied("a URL query (?) is not allowed for this role")
    if len(tail) > web["max_url_path_chars"]:
        raise Denied(f"URL path over {web['max_url_path_chars']} characters")
    check_egress_text(tail, policy, "URL path")


def check_url(raw: object, policy: dict[str, Any]) -> tuple[str, str]:
    """(URL, host) of an allowed URL read, else Denied. A strict grammar runs before any parser: printable ASCII,
    `https://`, no userinfo, port or IP literal, a lower-case DNS host outside the special-use names, on the role's
    allowlist (or any such host in `public` mode); then the tail rules; then `urlsplit` must give back the same
    URL and host (no parser differential)."""
    from urllib.parse import urlsplit

    web = policy["web"]
    limit = web["max_url_chars"]
    if not isinstance(raw, str) or not raw or len(raw) > limit:
        raise Denied(f"URL missing or over {limit} characters")
    if any(not 33 <= ord(ch) <= 126 for ch in raw):
        raise Denied("a URL holds only printable ASCII without spaces")
    if not raw.startswith("https://"):
        raise Denied("only https:// URLs are read")
    rest = raw[len("https://") :]
    cut = min((i for i in (rest.find(c) for c in "/?#") if i >= 0), default=len(rest))
    host, tail = rest[:cut], rest[cut:]
    if "@" in host:
        raise Denied("userinfo in a URL")
    if ":" in host and not host.startswith("["):
        raise Denied("an explicit port in a URL")
    if host.rsplit(".", 1)[-1] in (*SPECIAL_USE_FLOOR, *web["url_deny_suffixes"]):
        raise Denied(f"URL host {host[:60]!r} is a special-use name")
    if not valid_host(host):
        raise Denied(
            f"URL host {host[:60]!r} is not a lower-case DNS name (IP literals, %, upper case and a trailing "
            "dot are refused)"
        )
    if web["url_hosts"]["mode"] == "allowlist" and host not in web["url_hosts"]["hosts"]:
        raise Denied(f"URL host {host!r} is not on this role's allowlist")
    check_url_tail(tail, policy)
    parts = urlsplit(raw)
    if parts.geturl() != raw or parts.hostname != host:
        raise Denied("the URL does not re-serialise to itself")
    return raw, host


def check_text(raw: object, policy: dict[str, Any], owner: str) -> str:
    limit = policy["search"]["max_pattern_chars"]
    if not isinstance(raw, str) or not raw or len(raw) > limit:
        raise Denied(f"{owner}: a string of 1-{limit} characters")
    if any(ord(ch) < 32 for ch in raw):
        raise Denied(f"control character in {owner}")
    return raw


def check_glob(raw: object, policy: dict[str, Any]) -> str:
    """A search glob: only `*` and `?` as glob syntax, no `..`, no leading separator, drive, stream, short name or
    UNC form, no protected or device name in any component (S-F6). The tree walk stays the primary control."""
    text = check_text(raw, policy, "search glob")
    if set(text) & GLOB_DENIED or ".." in text or text.startswith("/") or is_unc_or_device(text):
        raise Denied(
            "search glob holds a parent step, an absolute, drive or stream form or glob syntax beyond * and ?"
        )
    for part in text.split("/"):
        if (
            part.endswith((".", " "))
            or (part and is_device(part))
            or part.casefold() in policy["protected_names"]
        ):
            raise Denied("search glob names a protected, device or trailing-dot component")
    return text


def check_entry_name(name: str, policy: dict[str, Any]) -> None:
    """A name the walk found: never protected, never one Windows would normalise to another name (S-F6)."""
    if name.casefold() in policy["protected_names"]:
        raise NarrowDenied(f"{name} lies below the search root: search a folder without it")
    if name.endswith((".", " ")) or ":" in name or is_device(name):
        raise NarrowDenied("an entry below the search root has a reserved or trailing-dot name")


def check_tree(root: str, policy: dict[str, Any], recursive: bool) -> dict[str, Any]:
    """Walk what a search tool reads below its checked root (iterative `scandir`, one `os.lstat` per entry: Windows
    `DirEntry.stat` reports nlink 0, N224 row 12). No link is followed or entered and no protected name is entered.
    NarrowDenied at the first protected or reserved name, link or reparse point, multi-link file or other non-plain
    entry, or past `search.max_walk_entries` / `search.max_walk_bytes`. `walk_sha256` hashes the security
    predicate only (relative name and kind), so a legal content write does not change it (S-F3)."""
    limit = policy["search"]["max_walk_entries"]
    budget = policy["search"]["max_walk_bytes"]
    st = os.lstat(root)
    rows: list[str] = []
    entries = total = 0
    if stat.S_ISREG(st.st_mode):
        # build review 1 F5: a file root counts against the same byte budget as a walked file
        entries, total, rows = 1, st.st_size, ["\tf"]
        if total > budget:
            raise NarrowDenied(f"the file exceeds {budget} bytes: search a smaller file")
    stack = [""] if stat.S_ISDIR(st.st_mode) else []
    while stack:
        rel = stack.pop()
        folder = os.path.join(root, *rel.split("/")) if rel else root
        try:
            with os.scandir(folder) as found:
                names = sorted(e.name for e in found)
        except OSError as exc:
            why = exc.__class__.__name__
            raise Denied(f"cannot list a folder below the search root: {why}") from exc
        for name in names:
            entries += 1
            if entries > limit:
                raise NarrowDenied(f"the subtree has more than {limit} entries: search a subfolder")
            check_entry_name(name, policy)
            child = f"{rel}/{name}" if rel else name
            try:
                est = os.lstat(os.path.join(folder, name))
            except OSError as exc:
                why = exc.__class__.__name__
                raise Denied(f"cannot inspect an entry below the search root: {why}") from exc
            if is_reparse(est):
                raise NarrowDenied("a link or reparse point lies below the search root")
            if stat.S_ISDIR(est.st_mode):
                rows.append(f"{child}\td")
                if recursive:
                    stack.append(child)
            elif stat.S_ISREG(est.st_mode):
                if est.st_nlink != 1:
                    raise NarrowDenied("a hard-linked file lies below the search root")
                total += est.st_size
                if total > budget:
                    raise NarrowDenied(f"the subtree exceeds {budget} bytes: search a subfolder")
                rows.append(f"{child}\tf")
            else:
                raise NarrowDenied("an entry below the search root is not a plain file or folder")
    digest = hashlib.sha256("\n".join(sorted(rows)).encode("utf-8")).hexdigest()
    return {"entries": entries, "bytes": total, "walk_sha256": digest}


def check_search(
    name: str, args: dict[str, Any], policy: dict[str, Any], extra: dict[str, Any]
) -> str:
    """A measured search tool (`SEARCH_TOOLS`): typed arguments, the root path under the `read_file` rules (the
    workspace root admitted), then the subtree walk. The binding is the checked root."""
    spec = SEARCH_TOOLS[name]
    for key in spec["texts"]:
        if key in args:
            check_text(args[key], policy, f"{name} {key}")
    for key in spec["globs"]:
        if key in args:
            check_glob(args[key], policy)
    for key in spec["ints"]:
        _bounded(f"{name} {key}", args.get(key, 0), 0, MAX_LINE_NUMBER)
    for key in spec["bools"]:
        _flag(f"{name} {key}", args.get(key, False))
    root = check_path(args.get(spec["root"]), policy, write=False, allow_dir=True, allow_root=True)
    if not spec["recursive"] and not stat.S_ISDIR(os.lstat(root).st_mode):
        raise Denied(f"{name} needs a folder")
    walk = check_tree(root, policy, recursive=spec["recursive"])
    extra.update(walk_entries=walk["entries"], walk_bytes=walk["bytes"])
    extra["walk_sha256"] = walk["walk_sha256"]
    return root


def web_tools() -> frozenset[str]:
    return frozenset({*WEB_SEARCH_TOOLS, *URL_TOOLS})


def blocking(name: str, policy: dict[str, Any]) -> frozenset[str] | None:
    """The tool classes a pending call of which blocks `name`, or None when `name` takes no decision lock. A web call
    always takes the lock (its budget is counted under it, A-P1-1), whatever `run_command.prefixes` holds; a
    granted search tool and a file tool exclude each other on a role that writes (A-P2-8); a command and a file or
    search tool exclude each other on a role with prefixes (T-AGYMATRIX P3-1)."""
    tools = policy["tools"]
    commands = bool(tools["run_command"]["prefixes"])
    writes = bool(tools["write_file"] or tools["edit_file"])
    searching = frozenset(t for t in SEARCH_TOOLS if policy["search"].get(t))
    command = frozenset({"run_command"}) if commands else frozenset()
    if name in web_tools():
        return frozenset()
    if name == "run_command" and commands:
        return FILE_TOOLS | searching
    if name in FILE_TOOLS and (commands or searching):
        return command | searching
    if name in searching and (writes or commands):
        return FILE_TOOLS | command
    return None


def check_agent_file(policy: dict[str, Any]) -> None:
    """The rendered custom agent (when the turn has one): a plain single-link file with the recorded hash, checked
    before every decision like the hook file."""
    agent = policy["agent"]
    if agent is None:
        return
    try:
        st = os.lstat(agent["file"])
        if is_reparse(st) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise Denied("the custom agent file is a link or not a plain file")
        data = Path(agent["file"]).read_bytes()
    except OSError as exc:
        raise Denied("the custom agent file is missing") from exc
    if hashlib.sha256(data).hexdigest() != agent["sha256"]:
        raise Denied("the custom agent file changed during the turn")


def check_hook_file(policy: dict[str, Any]) -> None:
    """Re-verify the installed hook file before every decision: a plain single-link file with the recorded hash."""
    path = policy["hooks_file"]
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise Denied("hook file missing") from exc
    if is_reparse(st) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise Denied("hook file is a link or not a plain file")  # tested before any open (F5)
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise Denied("hook file missing") from exc
    if hashlib.sha256(data).hexdigest() != policy["hooks_sha256"]:
        raise Denied("hook file changed during the turn")


def load_policy(path: Path) -> dict[str, Any]:
    data = strict_json(path.read_bytes())
    keys = {
        "schema",
        "workspace",
        "state_dir",
        "conversation_id",
        "protected_names",
        "write_protected_names",
        "tools",
        "hooks_file",
        "hooks_sha256",
        "deadline_seconds",
        "command_min_wait_ms",
        "loader_suffixes",
        "agy_image",
        "command_slot",
        # T-AGYTOOLS: the role's grants, the host-written egress paths and the custom agent file (or null)
        "search",
        "web",
        "egress_paths",
        "agent",
        # T-AGYGUARD522: the agy version whose measured hook input contract applies (`HOOK_INPUT_EXTRA`)
        "agy_version",
    }
    # T-AGYVER6 round 8 (decision 687): `hook_input_extra` is the one optional key, the measured row of an adopted
    # version that has no source row (`agy_backend.adopted_config`); absent, only a source row can apply
    if (
        not isinstance(data, dict)
        or set(data) - {"hook_input_extra"} != keys
        or data["schema"] != POLICY_SCHEMA
    ):
        raise Denied("policy file has an unexpected shape")
    if not isinstance(data["agy_version"], str):
        raise Denied("policy agy_version has no measured hook contract")
    carried = validate_hook_extra(data["hook_input_extra"]) if "hook_input_extra" in data else None
    if carried is None and data["agy_version"] not in HOOK_INPUT_EXTRA:
        raise Denied("policy agy_version has no measured hook contract")
    if carried is not None and HOOK_INPUT_EXTRA.get(data["agy_version"], carried) != carried:
        raise Denied("policy hook_input_extra differs from the measured source row")
    if carried is not None:
        data["hook_input_extra"] = carried
    data["search"], data["web"] = validate_grants(data["search"], data["web"])
    egress = data["egress_paths"]
    if not isinstance(egress, list) or not all(
        isinstance(p, str) and os.path.isabs(p) and components(p)[1] for p in egress
    ):
        raise Denied("policy egress_paths is not a list of absolute paths below a drive or root")
    if norm(data["workspace"]) not in {norm(p) for p in egress}:
        raise Denied("policy egress_paths does not hold the workspace")
    agent = data["agent"]
    if agent is not None and (
        not isinstance(agent, dict)
        or set(agent) != {"file", "sha256"}
        or not isinstance(agent["file"], str)
        or not os.path.isabs(agent["file"])
        or not isinstance(agent["sha256"], str)
        or not re.fullmatch(r"[0-9a-f]{64}", agent["sha256"])
    ):
        raise Denied("policy agent is not null or {file, sha256}")
    if data["command_slot"] not in SLOT_SCOPES:
        raise Denied(f"policy command_slot is not one of {list(SLOT_SCOPES)}")
    loaders = data["loader_suffixes"]
    if not isinstance(loaders, list) or not all(
        isinstance(s, str) and s.startswith(".") and len(s) > 1 for s in loaders
    ):
        raise Denied("policy loader_suffixes is not a list of suffixes")
    data["loader_suffixes"] = [s.casefold() for s in loaders]
    wait = data["command_min_wait_ms"]  # effective turn timeout in ms (prepare_turn)
    if not isinstance(wait, int) or isinstance(wait, bool) or not 0 <= wait <= MAX_LINE_NUMBER:
        raise Denied("policy command_min_wait_ms is not an integer")
    deadline = data["deadline_seconds"]  # agy.hook_deadline_seconds, validated again by the backend
    if not isinstance(deadline, int) or isinstance(deadline, bool) or not 1 <= deadline <= 299:
        raise Denied("policy deadline_seconds is not an integer 1-299")
    tools = data["tools"]
    if not isinstance(tools, dict) or set(tools) != set(POLICY_TOOLS):
        raise Denied("policy tools have an unexpected shape")
    if not all(isinstance(tools[k], bool) for k in ("read_file", "write_file", "edit_file")):
        raise Denied("policy tool flags are not booleans")
    cmd = tools["run_command"]
    if not isinstance(cmd, dict) or set(cmd) != {"prefixes", "flags", "test_roots"}:
        raise Denied("policy run_command has an unexpected shape")
    for key in ("prefixes", "flags", "test_roots"):
        if not isinstance(cmd[key], list) or not all(isinstance(c, str) and c for c in cmd[key]):
            raise Denied(f"policy run_command.{key} is not a list of strings")
    if not set(cmd["flags"]) <= READ_ONLY_FLAGS:
        raise Denied("policy run_command.flags are not all read-only flags")
    cmd["test_roots"] = [
        [p.casefold() for p in re.split(r"[\\/]", r) if p] for r in cmd["test_roots"]
    ]
    if not isinstance(data["hooks_sha256"], str) or not re.fullmatch(
        r"[0-9a-f]{64}", data["hooks_sha256"]
    ):
        raise Denied("policy hooks_sha256 is not a sha256")
    for key in ("workspace", "state_dir", "hooks_file", "agy_image"):
        if not isinstance(data[key], str) or not os.path.isabs(data[key]):
            raise Denied(f"policy {key} is not absolute")
    for key in ("protected_names", "write_protected_names"):
        if not isinstance(data[key], list) or not all(isinstance(n, str) and n for n in data[key]):
            raise Denied(f"policy {key} is not a list of names")
        data[key] = [n.casefold() for n in data[key]]
    if data["conversation_id"] is not None and not canonical(data["conversation_id"]):
        raise Denied("policy conversation id is not canonical")
    return data


def canonical(text: object) -> bool:
    try:
        return isinstance(text, str) and str(uuid.UUID(text)) == text
    except ValueError:
        return False


def check_input(
    data: Any, mode: str, policy: dict[str, Any], row: dict[str, Any] | None = None
) -> tuple[str, int, str, str, dict[str, Any]]:
    """The measured stdin contract: returns (conversation, step, call id, tool name, args).
    Fix round 4 (live wave 1, B1): once the envelope and the identity (conversation, step, call id) are checked,
    `row` (the receipt) is bound to them and to the tool name BEFORE the call shape, tool name and argument checks.
    One bind-first path for allow and deny: a disallowed tool's deny receipt is bound to its step like an allow
    receipt, so the backend accounts it as a denial. An input whose envelope or identity fails stays unbound."""
    conversation, step, call = check_envelope(
        data, mode, policy["agy_version"], policy.get("hook_input_extra")
    )
    if policy["conversation_id"] is not None and conversation != policy["conversation_id"]:
        raise Denied("another conversation than the recorded one")
    ws = norm(policy["workspace"])
    paths = data["workspacePaths"]
    if not isinstance(data["cwd"], str) or norm(data["cwd"]) != ws:
        raise Denied("hook cwd is not the job workspace")
    if not isinstance(paths, list) or [norm(p) if isinstance(p, str) else None for p in paths] != [
        ws
    ]:
        raise Denied("workspace paths are not exactly the job workspace")
    call_id, name = call_identity(call)
    if row is not None:  # bind first (B1): every refusal below is a bound deny of this step
        row.update(
            step=step,
            call_id=call_id,
            conversation_id=conversation,
            tool=name[:MAX_CALL_FIELD] if isinstance(name, str) else None,
        )
    args = call_shape(call, name)
    return conversation, step, call_id, name, args


# Fix round 1 F1 (decision 672): the policy-independent parts of the input contract are separate functions so that the
# capture probe (`agy_probe.measure_capture`) applies these exact checks, never a copy that can drift.
def parse_input(raw: bytes) -> Any:
    """The byte cap (checked before parsing) and the strict parser every hook input passes first."""
    if len(raw) > MAX_INPUT_BYTES:
        raise Denied("hook input too large")
    return strict_json(raw)


def check_envelope(
    data: Any, mode: str, version: str, row: dict[str, frozenset[str]] | None = None
) -> tuple[str, int, Any]:
    """The envelope of agy `version`'s hook input (a key of `HOOK_INPUT_EXTRA`, or the validated `row` of an adopted
    version): closed key set, event name, canonical conversation, root conversation, string extras and step index.
    Returns (conversation, step, raw tool call)."""
    if not isinstance(data, dict):
        raise Denied("hook input is not an object")
    keys = set(data)
    # T-AGYGUARD522: both events are closed sets; the version row adds only its measured keys
    allowed = INPUT_REQUIRED | INPUT_OPTIONAL | (row or HOOK_INPUT_EXTRA[version])[mode]
    if not INPUT_REQUIRED <= keys or keys - allowed:
        raise Denied("hook input outside the measured contract")
    if data["hookEventName"] != EVENTS[mode]:
        raise Denied("unexpected hook event")
    conversation, step, call = data["conversationId"], data["stepIdx"], data["toolCall"]
    if not canonical(conversation):
        raise Denied("conversation id is not canonical")
    # measured equal on 1.5.22 (job A0); another value is a nested (subagent) conversation, which never runs here
    if "rootConversationId" in data and data["rootConversationId"] != conversation:
        raise Denied("root conversation id is not this conversation")
    for key in STRING_EXTRA:
        if key in data and not isinstance(data[key], str):
            raise Denied(f"hook input {key} is not a string")
    if not isinstance(step, int) or isinstance(step, bool) or step < 0:
        raise Denied("step index is not a non-negative integer")
    return conversation, step, call


def call_identity(call: Any) -> tuple[str, Any]:
    """The tool call's id (a bounded non-empty string) and its raw name, checked before the receipt is bound."""
    if not isinstance(call, dict):
        raise Denied("tool call has an unexpected shape")
    call_id = call.get("id")
    if not isinstance(call_id, str) or not call_id or len(call_id) > MAX_CALL_FIELD:
        raise Denied("tool call id missing")
    return call_id, call.get("name")


def call_shape(call: dict[str, Any], name: Any) -> dict[str, Any]:
    """The measured call shape: exactly id, name and args; a `TOOL_ARGS` tool; its required and optional args."""
    if set(call) != {"id", "name", "args"}:
        raise Denied("tool call has an unexpected shape")
    args = call["args"]
    if not isinstance(name, str) or name not in TOOL_ARGS:
        raise Denied(f"tool {str(name)[:60]!r} is not allowed for this run")
    if not isinstance(args, dict):
        raise Denied("tool arguments are not an object")
    required, optional = TOOL_ARGS[name]
    if not required <= set(args) or set(args) - required - optional:
        raise Denied(f"{name} arguments outside the measured contract")
    return args


def check_pages(args: dict[str, Any]) -> None:
    """Paged reads: `StartLine`, `EndLine` and `ByteOffset` each an int (never a bool) in 0..MAX_LINE_NUMBER (the
    parser bound), EndLine >= StartLine when both are given. A page selects part of a file the path check allowed."""
    for key in ("StartLine", "EndLine", "ByteOffset"):
        value = args.get(key, 0)
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or not 0 <= value <= MAX_LINE_NUMBER
        ):
            raise Denied(f"read_file {key} is not an integer 0-{MAX_LINE_NUMBER}")
    if "EndLine" in args and args["EndLine"] < args.get("StartLine", 0):
        raise Denied("read_file EndLine below StartLine")


def _step_value(value: object) -> bool:
    """An `update_steps` item value: a string of at most MAX_COMMAND_CHARS, an int or a bool (G1)."""
    if isinstance(value, str):
        return len(value) <= MAX_COMMAND_CHARS
    return isinstance(value, int)  # bool is an int subclass: both admitted


def job_images() -> list[str]:
    """Image paths of every process in the Job of this hook process (Windows: QueryInformationJobObject with a NULL
    handle = the caller's immediate Job, JobObjectBasicProcessIdList; QueryFullProcessImageNameW per PID). Any
    failure (no Job, a truncated list, a process that cannot be queried) is a Denied: the caller cannot prove no
    command runs. Other platforms return [] unqueried: a file-editing role with a command grant is refused there
    before any turn (`agy_backend.turn_gate`, CONTAINED_PLATFORMS), so this check is unreachable."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    k32.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]

    class IdList(ctypes.Structure):
        _fields_ = [
            ("assigned", wintypes.DWORD),
            ("listed", wintypes.DWORD),
            ("ids", ctypes.c_size_t * MAX_JOB_PIDS),
        ]

    ids = IdList()
    if not k32.QueryInformationJobObject(
        None, JOB_OBJECT_BASIC_PROCESS_ID_LIST, ctypes.byref(ids), ctypes.sizeof(ids), None
    ):
        raise Denied(
            f"job query failed (error {ctypes.get_last_error()}): a command may be running"
        )  # type: ignore[attr-defined,unused-ignore]
    if ids.assigned != ids.listed:
        raise Denied("job process list truncated: a command may be running")
    images = []
    for pid in ids.ids[: ids.listed]:
        if pid == os.getpid():
            continue
        handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            raise Denied(f"job member {pid} cannot be queried: a command may be running")
        try:
            size = wintypes.DWORD(32768)
            buf = ctypes.create_unicode_buffer(size.value)
            if not k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                raise Denied(f"job member {pid} has no readable image: a command may be running")
            images.append(buf.value)
        finally:
            k32.CloseHandle(handle)
    return images


def no_live_command(policy: dict[str, Any]) -> None:
    """Code review 2 (F2 part (2)): a file tool waits while a command of this turn runs. A role with a prefix runs
    every command as the rendered interpreter (the first word of each prefix, host-written); any live Job member
    with that image denies `write_file` / `edit_file`, so no command and no child of it (which ends with the
    command's own Job, `agy_contain.py`) can swap a checked path before the write."""
    prefixes = policy["tools"]["run_command"]["prefixes"]
    if not prefixes or sys.platform not in JOB_QUERY_PLATFORMS:
        return
    images = {os.path.normcase(os.path.normpath(i)) for i in job_images()}
    # T-AGYMATRIX P3-2: a hook whose immediate Job lacks the agy pin (a launcher's or a per-hook Job) sees none of
    # the turn's commands; an empty list then proves nothing, so the blind check denies (fail closed)
    if os.path.normcase(os.path.normpath(policy["agy_image"])) not in images:
        raise Denied("agy is not in this hook's Job: the hook cannot see the turn's commands")
    wanted = {os.path.normcase(os.path.normpath(p.split(" ")[0])) for p in prefixes}
    if images & wanted:
        raise Denied("a command of this turn is still running: file tools wait until it returns")


def pending_steps(rows: list[dict[str, Any]], tools: frozenset[str] | set[str]) -> list[int]:
    """Steps of an allowed PreToolUse of one of `tools` whose PostToolUse receipt is not written yet: the call is
    pending or running (agy runs PostToolUse after the tool returns; measured by the live matrix, M-async)."""
    done = {r.get("step") for r in rows if r.get("event") == "post"}
    return sorted(
        r["step"]
        for r in rows
        if r.get("event") == "pre"
        and r.get("decision") == "allow"
        and r.get("tool") in tools
        and isinstance(r.get("step"), int)
        and r["step"] not in done
    )


def pid_alive(pid: int) -> bool:
    """Liveness as `test_slot._alive`: only a provably gone process is dead; a process id no process can own, one
    that cannot be opened or inspected, or any unknown error counts as alive (its lock is kept: fail closed)."""
    if pid <= 0:
        return True
    if sys.platform == "win32":
        if pid > WINDOWS_PID_MAX:
            return True
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
        k32.OpenProcess.restype = ctypes.c_void_p
        # fix round 2 (P3): explicit, as `job_images` does
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return bool(ctypes.get_last_error() != ERROR_INVALID_PARAMETER)  # type: ignore[attr-defined,unused-ignore]
        try:
            code = ctypes.c_ulong()
            if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return bool(code.value == STILL_ACTIVE)
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # EPERM (another user or sandbox), a PID beyond pid_t, anything unknown
    except (OverflowError, OSError):
        return True
    return True


def publish(state: Path, path: Path, text: str) -> None:
    """Create `path` holding `text`, whole and exclusively (fix round 1, finding 3): the text is written to a staged
    file of the state directory and hard-linked into place, so a lockless reader sees no file or the whole file;
    an existing `path` raises FileExistsError, as `O_EXCL` does. The staged name is unique and always removed."""
    stage = state / f"{STAGE_PREFIX}{uuid.uuid4().hex}"
    fd = os.open(stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as fh:
            fh.write(text)
        os.link(stage, path)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(stage)


def unlink_bounded(path: Path) -> bool:
    """Remove `path`, retrying a bounded number of times while another process holds it open (Windows
    PermissionError); True when it is gone. False leaves it: the caller keeps it and retries later (fix round 2)."""
    for attempt in range(UNLINK_TRIES):
        try:
            os.unlink(path)
            return True
        except FileNotFoundError:
            return True
        except PermissionError:
            if attempt + 1 < UNLINK_TRIES:
                time.sleep(UNLINK_PAUSE_SECONDS)
        except OSError:
            return False
    return False


def owner_record() -> str:
    """The text of a lock this process takes: its PID and a fresh nonce, so a lock of a reused PID never reads as
    the dead owner's lock (fix round 2, P1)."""
    return f"{os.getpid()} {uuid.uuid4().hex}"


def lock_owner(text: str) -> int | None:
    """The PID of an `owner_record` text, None for any other text (never reclaimed: fail closed)."""
    parts = text.split(" ")
    if len(parts) != 2 or not parts[0].isdigit() or len(parts[1]) != 32:
        return None
    return int(parts[0])


def reclaim_dead_lock(state: Path, path: Path) -> bool:
    """Remove a decision lock whose owner is provably gone (a hook ended by its deadline or killed); True when
    removed. One hook reclaims at a time (exclusive `RECLAIM_LOCK`); inside it the record is read again and must be
    the same owner record (PID and nonce) and its PID must still be dead, so a fresh lock, of a live hook or of one
    with a reused PID, is never removed (fix round 2, P1). An unreadable or foreign record, a live owner, a held
    reclaim mutex or one left by a hook that died while reclaiming keep the lock (deny: fail closed)."""
    try:
        text = path.read_text(encoding="ascii")
    except OSError:
        return False
    owner = lock_owner(text)
    # this process counts as alive too: another thread of it (the host's holder) may own the lock
    if owner is None or pid_alive(owner):
        return False
    mutex = state / RECLAIM_LOCK
    if not take_mutex(state, mutex):
        return False
    try:
        if path.read_text(encoding="ascii") != text or pid_alive(owner):
            return False
        return unlink_bounded(path)
    except OSError:
        return False
    finally:
        # review 3 P3-4: never ignored; a mutex left behind holds this owner record, reclaimed once it ends
        if not unlink_bounded(mutex):
            raise Denied("the reclaim mutex could not be removed: retry the tool call")


def take_mutex(state: Path, mutex: Path) -> bool:
    """Publish `mutex` with this process's owner record; True when taken (bootstrap round, review 3 P3-1). A mutex
    whose owner is provably gone (a hook killed while reclaiming, or whose unlink failed) is moved aside under a
    unique name, which one hook wins; the moved file must still hold the record first read (else a live hook's
    fresh mutex was moved: it is linked back and this call gives up), then it is removed and the publish is tried
    once more. A foreign record or a live owner keeps it (fail closed)."""
    try:
        publish(state, mutex, owner_record())
        return True
    except FileExistsError:
        pass
    try:
        text = mutex.read_text(encoding="ascii")
    except OSError:
        return False
    owner = lock_owner(text)
    if owner is None or pid_alive(owner):
        return False
    aside = state / f"{mutex.name}.dead-{uuid.uuid4().hex}"
    try:
        os.rename(mutex, aside)
    except OSError:
        return False
    try:
        moved: str | None = aside.read_text(encoding="ascii")
    except OSError:
        moved = None
    if moved != text:
        # fails when a newer mutex exists: the moved one stays aside, inert
        try:
            os.link(aside, mutex)
        except OSError:
            return False
        unlink_bounded(aside)  # the second name only; the mutex is back in place
        return False
    if not unlink_bounded(aside):
        return False
    try:
        publish(state, mutex, owner_record())
        return True
    except FileExistsError:
        return False


def take_lock(state: Path, wait_seconds: float) -> Path:
    """The turn's decision lock (exclusive create, the owner's PID published with it), waited for at most
    `wait_seconds`; a dead owner's lock is reclaimed (fix round 1, finding 5); held by a live one: Denied."""
    path = state / DECIDE_LOCK
    end = time.monotonic() + wait_seconds
    while True:
        try:
            publish(state, path, owner_record())
            return path
        except FileExistsError:
            pass
        if reclaim_dead_lock(state, path):
            continue
        if time.monotonic() >= end:
            raise Denied("another tool call of this turn is being decided: retry it")
        time.sleep(LOCK_POLL_SECONDS)


def _receipts(policy: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        return load_receipts(Path(policy["state_dir"]))
    except (OSError, ValueError) as exc:
        raise Denied(f"receipts unreadable: {exc}") from None


def web_budget(policy: dict[str, Any]) -> int:
    """Under the decision lock: the number this web call takes of `web.max_calls_per_turn`, counted over both web
    tools from the allowed pre receipts; Denied when the budget is spent."""
    used = sum(
        1
        for r in _receipts(policy)
        if r.get("event") == "pre" and r.get("decision") == "allow" and r.get("tool") in web_tools()
    )
    limit = policy["web"]["max_calls_per_turn"]
    if used >= limit:
        raise Denied(f"the web call budget of {limit} per turn is spent")
    return used + 1


def post_search_check(row: dict[str, Any], policy: dict[str, Any]) -> None:
    """PostToolUse of a search tool: its allowed pre receipt must exist and the re-walked security predicate must
    equal the one checked before the call; any difference is a violation (S-F3)."""
    pre = [
        r
        for r in _receipts(policy)
        if r.get("event") == "pre"
        and r.get("step") == row["step"]
        and r.get("call_id") == row["call_id"]
        and r.get("decision") == "allow"
    ]
    if not pre:
        raise Denied("no allowed pre receipt for this search call")
    if pre[0].get("walk_sha256") != row.get("walk_sha256"):
        raise Denied("the searched subtree changed between the check and the call")


def exclusive_checks(
    name: str, policy: dict[str, Any], blocks: frozenset[str] | None = None
) -> None:
    """T-AGYMATRIX P3-1 (under the decision lock): a file tool waits while a command of this turn is pending or
    running and a command waits while a file tool is pending, whatever order agy runs the hooks of one model step
    in; any pending call of the other class denies, one with the same `stepIdx` included (fix round 1, finding 4).
    T-AGYTOOLS: `blocks` (from `blocking`) adds granted search tools to both sides on a role that writes."""
    rows = _receipts(policy)
    if blocks is not None:
        other = blocks
    else:
        other = frozenset({"run_command"}) if name in FILE_TOOLS else FILE_TOOLS
    busy = pending_steps(rows, other)
    if busy:
        raise Denied(
            f"step {busy[0]} of this turn has not returned: {name} waits until it does (one at a time)"
        )


def wait_for_slot(state: Path, policy: dict[str, Any], lock_box: list[Path]) -> bool:
    """`command_slot` `command` (T-AGYMATRIX P3-5, fix round 1 findings 1-2), for a command `decide` allowed, under
    the decision lock: True when the host already holds a test slot. Else it asks for one (`SLOT_WANTED`), gives the
    lock back so the host can publish `SLOT_HELD`, waits at most a quarter of the policy deadline (lock wait, slot
    wait and lock wait again end before the deadline), takes the lock again and returns False (the caller re-checks
    everything) or raises SlotWait. The wait is in the hook: a denied call is not retried by the model reliably."""
    held = state / SLOT_HELD
    if held.is_file():
        return True
    os.close(os.open(state / SLOT_WANTED, os.O_WRONLY | os.O_CREAT, 0o600))
    # still open by a reader: the host cannot publish; kept, released after the receipt
    if not unlink_bounded(lock_box[-1]):
        raise SlotWait("the decision lock could not be given back: run the command again later")
    lock_box.pop()
    quarter = policy["deadline_seconds"] / 4
    end = time.monotonic() + quarter
    while not held.is_file() and time.monotonic() < end:
        time.sleep(LOCK_POLL_SECONDS)
    lock_box.append(take_lock(state, quarter))
    if not held.is_file():
        raise SlotWait(
            "every machine test slot is busy: the host keeps asking for one; run the same command again later"
        )
    return False


def decide(
    name: str, args: dict[str, Any], policy: dict[str, Any], extra: dict[str, Any] | None = None
) -> str:
    """The binding value (checked path, command, query or URL) of an allowed call, or Denied. `extra` collects the
    receipt fields of a web or search call (egress text and hash, walk counts and hash)."""
    extra = {} if extra is None else extra
    tools = policy["tools"]
    if name in WEB_SEARCH_TOOLS:
        if not policy["web"]["search_web"]:
            raise Denied(f"tool {name!r} is not allowed for this run")
        text = check_query(args[WEB_SEARCH_TOOLS[name]], policy)
        extra.update(web_kind="search", egress=text, egress_sha256=_text_sha(text))
        return text
    if name in URL_TOOLS:
        if not policy["web"]["read_url"]:
            raise Denied(f"tool {name!r} is not allowed for this run")
        url, host = check_url(args[URL_TOOLS[name]], policy)
        extra.update(web_kind="fetch", egress=url, egress_sha256=_text_sha(url), url_host=host)
        return url
    if name in SEARCH_TOOLS:
        if not policy["search"].get(name):
            raise Denied(f"tool {name!r} is not allowed for this run")
        return check_search(name, args, policy, extra)
    if name in ("write_file", "edit_file") and tools[name]:
        no_live_command(policy)
    if name == "read_file":
        if not tools["read_file"]:
            raise Denied("tool 'read_file' is not allowed for this run")
        check_pages(args)
        return check_path(args["Path"], policy, write=False)
    if name == "write_file":
        if not tools["write_file"]:
            raise Denied("tool 'write_file' is not allowed for this run")
        if not isinstance(args["Content"], str) or not all(
            isinstance(args.get(k, False), bool) for k in ("Overwrite", "Append")
        ):
            raise Denied("write_file arguments have unexpected types")
        # contradictory: never guess which one agy applies (G1)
        if args.get("Overwrite") and args.get("Append"):
            raise Denied("write_file Overwrite and Append together")
        return check_path(args["Path"], policy, write=True)
    if name == "edit_file":  # changes an existing file: the write rules, the file must exist
        if not tools["edit_file"]:
            raise Denied("tool 'edit_file' is not allowed for this run")
        if not all(isinstance(args.get(k, ""), str) for k in ("Target", "Replacement")):
            raise Denied("edit_file arguments have unexpected types")
        return check_path(args["Path"], policy, write=True, create=False)
    if name in PATHLESS:
        steps = args["steps"]
        if (
            not isinstance(steps, list)
            or len(steps) > MAX_STEPS
            or not all(isinstance(s, dict) and all(isinstance(k, str) for k in s) for s in steps)
            # nested values are scalars only (G1): a plan line carries text, a number or a flag, no structure
            or not all(_step_value(v) for s in steps for v in s.values())
        ):
            raise Denied("update_steps arguments have unexpected types")
        return name
    if name != "run_command" or not tools["run_command"]["prefixes"]:
        raise Denied("tool 'run_command' is not allowed for this run")
    wait = args.get("WaitMsBeforeAsync", 0)
    if (
        not isinstance(wait, int)
        or isinstance(wait, bool)
        or not isinstance(args.get("toolSummary", ""), str)
    ):
        raise Denied("run_command arguments have unexpected types")
    # A command that goes async before the turn ends would outlive the turn and its checks (G1): it must wait at
    # least the role's whole turn timeout (policy `command_min_wait_ms`); a missing minimum denies.
    minimum = policy.get("command_min_wait_ms")
    if not isinstance(minimum, int) or wait < minimum:
        raise Denied(f"run_command WaitMsBeforeAsync below the turn timeout ({minimum} ms)")
    return check_command(args["CommandLine"], policy)


def arg_keys(data: Any) -> list[str]:
    """`name:key:type` of the call's arguments, never a value (schema measurement, T-AGYBUILD); bounded."""
    call = data.get("toolCall") if isinstance(data, dict) else None
    if not isinstance(call, dict) or not isinstance(call.get("args"), dict):
        return []
    name = str(call.get("name"))[:60]
    return sorted(f"{name}:{str(k)[:60]}:{type(v).__name__}" for k, v in call["args"].items())[:40]


def _text_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def digest(args: Any) -> str:
    return hashlib.sha256(
        json.dumps(args, sort_keys=True, ensure_ascii=True).encode("ascii")
    ).hexdigest()


def pin_conversation(state: Path, conversation: str) -> None:
    """Bind the job to the first conversation id its hook sees; later events of another id are denied."""
    pin = state / PIN
    try:  # published whole: a parallel hook never reads an empty pin (fix round 1, finding 3 class)
        publish(state, pin, conversation)
    except FileExistsError:
        if pin.read_text(encoding="ascii").strip() != conversation:
            raise Denied("another conversation than the pinned one") from None


def write_receipt(state: Path, row: dict[str, Any]) -> None:
    """One receipt file, published whole and exclusively (`publish`): lockless readers never see a partial one."""
    folder = state / RECEIPTS
    folder.mkdir(exist_ok=True)
    name = f"{row['event']}-{row['step']:06d}-{hashlib.sha256(row['call_id'].encode()).hexdigest()[:16]}"
    publish(state, folder / f"{name}.json", json.dumps(row, sort_keys=True, ensure_ascii=True))


def load_receipts(state: Path) -> list[dict[str, Any]]:
    folder = state / RECEIPTS
    if not folder.is_dir():
        return []
    rows = []
    for path in sorted(folder.iterdir()):
        if path.is_symlink() or not path.is_file() or path.suffix != ".json":
            raise ValueError(f"unexpected entry in receipts: {path.name}")
        row = strict_json(path.read_bytes())
        if not isinstance(row, dict):
            raise ValueError(f"receipt is not an object: {path.name}")
        rows.append(row)
    return rows


def run(
    mode: str, policy_path: Path, raw: bytes, claim: Callable[[], bool] = lambda: True
) -> dict[str, Any]:
    """One hook call: the reply agy reads. Every failure is a deny (pre) or a violation receipt (post).
    `claim` (the Deadline of `main`) is asked before the receipt is written: when the deadline already answered,
    no receipt is written, so the backend sees a step without a matching receipt and fails the turn."""
    policy = load_policy(policy_path)
    state = Path(policy["state_dir"])
    row: dict[str, Any] = {"event": mode, "step": -1, "call_id": "", "conversation_id": None}
    lock_box: list[Path] = []
    try:
        return _decide_and_receipt(mode, policy, state, raw, row, claim, lock_box)
    finally:
        for lock in lock_box:  # after the receipt: the next decision sees it
            # bounded (fix round 2); one left behind names this PID, which ends now: the next hook reclaims it
            unlink_bounded(lock)


def _decide_and_receipt(
    mode: str,
    policy: dict[str, Any],
    state: Path,
    raw: bytes,
    row: dict[str, Any],
    claim: Callable[[], bool],
    lock_box: list[Path],
) -> dict[str, Any]:
    try:
        data = parse_input(raw)
        row["arg_keys"] = arg_keys(data)
        # binds step, call id, conversation and tool into `row` before its tool checks (B1)
        conversation, _, _, name, args = check_input(data, mode, policy, row)
        row["args_digest"] = digest(args)
        pin_conversation(state, conversation)
        check_hook_file(policy)  # before every decision: a tampered guard never decides
        check_agent_file(policy)  # T-AGYTOOLS: the rendered custom agent, when the turn has one
        # T-AGYTOOLS (A-P1-1): which calls take the decision lock no longer depends on command prefixes alone
        blocks = blocking(name, policy) if mode == "pre" else None
        exclusive = blocks is not None
        if exclusive:
            lock_box.append(take_lock(state, policy["deadline_seconds"] / 4))
            exclusive_checks(name, policy, blocks)
        extra: dict[str, Any] = {}
        row["binding"] = decide(name, args, policy, extra)
        # fix round 1 finding 2: only a command `decide` allowed asks for a slot; after a wait (lock given back)
        # every check runs again on the state of now
        if exclusive and name == "run_command" and policy["command_slot"] == "command":
            if not wait_for_slot(state, policy, lock_box):
                exclusive_checks(name, policy, blocks)
                row["binding"] = decide(name, args, policy, extra)
        row.update(extra)
        if mode == "pre" and name in web_tools():
            row["web_calls_used"] = web_budget(policy)  # under the lock taken above
        if mode == "post" and name in SEARCH_TOOLS:
            post_search_check(row, policy)
        row["decision"] = "allow"
    except Denied as exc:
        row.update(decision="deny", reason=str(exc))
        if isinstance(exc, SlotWait):
            row["wait"] = SLOT_WAIT
        # a pre-call subtree refusal ran nothing (Q3); after the call, any difference stays a violation
        if isinstance(exc, NarrowDenied) and mode == "pre" and row.get("tool") in SEARCH_TOOLS:
            row["wait"] = NARROW_WAIT
    if row["step"] < 0:
        row["call_id"] = uuid.uuid4().hex  # unbound input: a unique violation receipt
    if not claim():
        raise DeadlinePassed("the hook deadline answered first")
    write_receipt(state, row)
    if mode == "post":
        return {}
    if row["decision"] == "allow":
        return {"decision": "allow"}
    return {"decision": "deny", "reason": f"agy_guard: {row['reason']}"}


def emit(reply: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(reply))
    sys.stdout.flush()


def failed(mode: str, why: str) -> dict[str, Any]:
    return {} if mode == "post" else {"decision": "deny", "reason": f"agy_guard: {why}"}


class Deadline:
    """One answer per hook call (T-AGYPEER fix round 1 part 2, lead 8). Every syscall of the call (stdin, policy, hook
    file, `lstat`s, receipt) is unbounded in time and agy 1.5.16 leaves a timed-out hook running (probe: 33 s). When
    `seconds` (policy `deadline_seconds` = `agy.hook_deadline_seconds`, below agy's own hook timeout) pass before
    the decision claimed the answer, a watchdog thread prints the fail-closed answer (deny; post: `{}`) without a
    receipt, so the backend fails the turn, and ends the process."""

    def __init__(self, seconds: int, mode: str) -> None:
        self._lock = threading.Lock()
        self._owner: str | None = None
        self._done = threading.Event()
        self._mode = mode
        self.thread = threading.Thread(target=self._expire, args=(seconds,), daemon=True)
        self.thread.start()

    def claim(self, owner: str = "decision") -> bool:
        with self._lock:
            if self._owner is None:
                self._owner = owner
            return self._owner == owner

    def finish(self) -> None:
        self._done.set()

    def _expire(self, seconds: int) -> None:
        if self._done.wait(seconds) or not self.claim("deadline"):
            return
        emit(failed(self._mode, "hook deadline passed"))
        # the main thread may sit in a blocked syscall; nothing of this call is left running
        os._exit(0)


def main(argv: list[str] | None = None) -> int:
    reply: dict[str, Any]
    mode = "pre"
    deadline: Deadline | None = None
    if sys.excepthook is _import_failed:  # T-AGYACCEPT: from here on the handling below answers
        sys.excepthook = sys.__excepthook__
    try:
        ap = argparse.ArgumentParser(allow_abbrev=False)
        ap.add_argument("mode", choices=sorted(EVENTS))
        ap.add_argument("--policy", required=True)
        a = ap.parse_args(argv)
        mode = a.mode
        deadline = Deadline(load_policy(Path(a.policy))["deadline_seconds"], mode)
        raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
        reply = run(mode, Path(a.policy), raw, deadline.claim)
    except BaseException as exc:  # fail closed: any error, including a bad policy or argv, denies
        reply = failed(mode, f"error {exc.__class__.__name__}")
    if deadline is not None:
        if not deadline.claim():
            deadline.thread.join()  # the deadline answered and ends the process
            return 0
        deadline.finish()
    emit(reply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
