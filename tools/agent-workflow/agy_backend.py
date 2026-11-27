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
import os
import re
import shutil
import stat
import subprocess
import sys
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
)  # protocol-bound: the hook command is one unquoted string
VERSION = re.compile(r"\d+\.\d+\.\d+")
ROLE_KEYS = {"model", "timeout_minutes", "tools"}
AGY_KEYS = {
    "tested_version",
    "hook_timeout_seconds",
    "hook_deadline_seconds",
    "max_concurrent_jobs",
    "prompt_template",
    "stop_markers",
    "protected_names",
    "write_protected_names",
    "allowed_models",
}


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
    if not isinstance(tools, dict) or set(tools) != {"read_file", "write_file", "run_command"}:
        refuse(f"{owner}.tools: exactly read_file, write_file, run_command")
    assert isinstance(tools, dict)
    for key in ("read_file", "write_file"):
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
        "run_command": {"prefixes": prefixes, "flags": flags, "test_roots": roots},
    }


def validate_role(owner: str, role: object, allowed: list[str]) -> dict[str, Any]:
    if not isinstance(role, dict) or set(role) != ROLE_KEYS:
        refuse(f"{owner}: exactly {sorted(ROLE_KEYS)}")
    assert isinstance(role, dict)
    if role["model"] not in allowed:
        refuse(f"{owner}.model {role['model']!r} is not in agy.allowed_models")
    return {
        "model": role["model"],
        "timeout_minutes": _int(f"{owner}.timeout_minutes", role["timeout_minutes"], 1, 600),
        "tools": validate_tools(owner, role["tools"]),
    }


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
    }
    if cfg["hook_deadline_seconds"] >= cfg["hook_timeout_seconds"]:
        # the guard must answer and exit before agy's timeout, which leaves a hook process running
        refuse("agy.hook_deadline_seconds must be below agy.hook_timeout_seconds")
    if ".secrets" not in [n.casefold() for n in cfg["protected_names"]]:
        refuse("agy.protected_names must include .secrets")
    if ".agents" not in [n.casefold() for n in cfg["write_protected_names"]]:
        refuse("agy.write_protected_names must include .agents (the hook file lives there)")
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


def check_version(exe: str, tested: str, runner: Any = subprocess.run) -> None:
    done = runner(
        [exe, "--version"],
        capture_output=True,
        text=True,
        timeout=60,
        encoding="utf-8",
        errors="replace",
        creationflags=no_window.creationflags(),
    )
    found = VERSION.search(done.stdout or "")
    if done.returncode != 0 or not found or found.group(0) != tested:
        raise SystemExit(
            f"agy version {found.group(0) if found else '?'} is not agy.tested_version {tested}: re-measure tool names "
            "and the hook contract (T-AGYPEER probe) before raising it"
        )


def preflight(worker: dict[str, Any], root: Path, jobs: Path) -> None:
    """Refusals before the turn: a workspace inside the root that holds neither the job state nor a foreign hook."""
    ws = Path(worker["agy"]["workspace"])
    if ws == root or not ws.is_relative_to(root):
        raise SystemExit(
            "agy workspace must be a folder below the project root, not the root itself"
        )
    if jobs.is_relative_to(ws):
        raise SystemExit("agy workspace must not contain the job state directory")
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


def read_deny_rows(root: Path, cwd: Path, cfg: dict[str, Any]) -> list[str]:
    """Deny rows every agy session (worker turn or live probe) carries: protected names under every protected root,
    URL reads and MCP. One source for `session_settings` and `agy_probe` (T-AGYVER)."""
    rows = [
        f"read_file({r / n})" for r in protected_roots(root, cwd) for n in cfg["protected_names"]
    ]
    return [*rows, "read_url(*)", "execute_url(*)", "mcp(*)"]


def session_settings(worker: dict[str, Any], root: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    """Second layer (agy permission grammar, docs/permissions): never relied on alone."""
    ag, ws = worker["agy"], worker["agy"]["workspace"]
    allow = [f"read_file({ws})"]
    deny = read_deny_rows(root, Path(ws), cfg)
    if ag["tools"]["write_file"]:
        allow.append(f"write_file({ws})")
    else:
        deny.append("write_file(*)")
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
) -> dict[str, Any]:
    """Write the state, policy, session rules, brief and hook file of one turn (exclusive creates)."""
    ag = worker["agy"]
    ws = Path(ag["workspace"])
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
    brief = brief_dir / f"brief-{number:03d}.md"
    brief.write_text(message, encoding="utf-8")
    fd = os.open(hooks_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.chmod(
        hooks_path, stat.S_IREAD
    )  # read-only to the job; the guard re-verifies its hash on every call
    rel = "/".join((*BRIEF_DIR, brief.name))
    return {
        "state": state,
        "policy": policy,
        "policy_file": policy_file,
        "settings": settings_file,
        "hooks_path": hooks_path,
        "hooks_sha256": hashlib.sha256(data).hexdigest(),
        "brief_dir": brief_dir,
        "created_agents": agents_dir if created_agents else None,
        "prompt": cfg["prompt_template"].replace("{brief}", rel),
    }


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
    ]
    if ag["conversation_id"]:
        cmd += ["--conversation", ag["conversation_id"]]
    return cmd


def child_env(environ: dict[str, str] | os._Environ[str]) -> dict[str, str]:
    return {k: v for k, v in environ.items() if k not in STRIPPED_ENV}


def finish_turn(prepared: dict[str, Any]) -> list[str]:
    """Remove the turn's hook file and brief; a changed or linked hook file is a problem (the turn fails)."""
    problems: list[str] = []
    path: Path = prepared["hooks_path"]
    try:
        if path.is_symlink() or not path.is_file():
            problems.append("hook file replaced by a link or removed during the turn")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != prepared["hooks_sha256"]:
            problems.append("hook file changed during the turn")
        if path.is_symlink():
            path.unlink()
        elif path.is_file():
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
            path.unlink()
    except OSError as exc:
        problems.append(f"hook file not removed: {exc}")
    try:
        os.chmod(
            prepared["policy_file"], stat.S_IREAD | stat.S_IWRITE
        )  # the job state stays removable
    except OSError as exc:
        problems.append(f"policy file not made writable again: {exc}")
    brief_dir: Path = prepared["brief_dir"]
    try:
        if brief_dir.is_symlink():
            brief_dir.unlink()
            problems.append("brief folder replaced by a link")
        elif brief_dir.is_dir():
            for child in brief_dir.iterdir():
                if child.is_dir() and not child.is_symlink():
                    problems.append(f"unexpected folder in the brief folder: {child.name} (left)")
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
    return problems


def parse_stream(text: str) -> dict[str, Any]:
    """The stream-json events agy 1.5.16 prints: `init`, `step_update`, `result` (shapes measured, probe log)."""
    steps: dict[int, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    other: list[str] = []
    conversations: set[str] = set()
    usage = {"input_tokens": 0, "cache_read_tokens": 0, "output_tokens": 0}
    seen_usage = False
    for line in text.splitlines():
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
            if isinstance(su.get("conversation_id"), str):
                conversations.add(su["conversation_id"])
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
    }


def binding_of(step: dict[str, Any]) -> object:
    params = step["params"]
    return params.get("CommandLine") if step["tool"] == "run_command" else params.get("Path")


def same_binding(a: object, b: object, tool: object) -> bool:
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    if tool == "run_command":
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
            continue
        if not same_binding(receipt.get("binding"), binding_of(step), tool):
            problems.append(
                f"step {index} ({tool}): the recorded arguments differ from the checked ones"
            )
        if "DONE" in step["states"]:
            after = post.get(index)
            if after is None:
                problems.append(f"step {index} ({tool}) has no PostToolUse receipt")
            elif after.get("decision") != "allow" or not same_binding(
                after.get("binding"), receipt.get("binding"), tool
            ):
                problems.append(
                    f"step {index} ({tool}) failed the re-check after use: {after.get('reason')}"
                )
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
