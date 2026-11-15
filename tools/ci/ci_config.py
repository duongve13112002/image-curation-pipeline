"""Strict loader for tools/ci/ci_config.json (the host tool's only source of settings).

Every key is required; an unknown key, a wrong type, an out-of-range number or a path outside the project
root is refused with a message naming the key. Nothing here has a default: the JSON file is the profile.
Standard library only (the host tool runs on the dev machine with the project interpreter, Windows or Linux).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Wire constant of this file format (protocol-bound): a reader of another schema version must refuse it.
SCHEMA_VERSION = 1
# A free-text documentation key that carries no setting (protocol-bound).
COMMENT_KEY = "_comment"
# Git long-form pathspec magic for an exclusion (protocol-bound, gitglossary "pathspec", git 2.55); the only
# magic accepted in forbidden_tracked_paths, so every other entry is a literal root-relative path.
EXCLUDE_MAGIC = ":(exclude)"
# Characters git would read as pathspec wildcards (protocol-bound); refused so an entry means one literal path.
PATHSPEC_WILDCARDS = frozenset("*?[")


class ConfigError(ValueError):
    """The configuration is missing, malformed or refers outside the project root."""


@dataclass(frozen=True)
class CiConfig:
    gh_command: tuple[str, ...]
    git_command: tuple[str, ...]
    git_remote: str
    gitleaks_ignore_path: Path | None
    gitleaks_ignore_sha256: str | None
    gitleaks_pins: dict[str, tuple[Path, str, str] | None]
    workflow_file: str
    ref: str | None
    correlation_input: str
    forbidden_tracked_paths: tuple[str, ...]
    command_timeout_seconds: float
    poll_interval_seconds: float
    run_view_retry_limit: int
    diagnostic_limit: int
    run_appearance_timeout_seconds: float
    run_wait_timeout_seconds: float
    cancel_wait_timeout_seconds: float
    visibility_poll_interval_seconds: float
    visibility_poll_timeout_seconds: float
    restore_retries: int
    restore_backoff_seconds: float
    run_list_limit: int
    state_file: Path
    lock_file: Path
    session_check_timeout_seconds: float


def _command(raw: Any, key: str) -> tuple[str, ...]:
    if not isinstance(raw, list) or not raw or not all(isinstance(p, str) and p for p in raw):
        raise ConfigError(f"{key}: expected a non-empty list of non-empty strings")
    return tuple(raw)


def _name(raw: Any, key: str) -> str:
    if not isinstance(raw, str) or not raw.strip() or raw != raw.strip():
        raise ConfigError(f"{key}: expected a non-empty string without surrounding spaces")
    return raw


def _number(raw: Any, key: str, *, minimum: float, allow_zero: bool = False) -> float:
    # bool is an int subclass: refuse it explicitly so `true` never reads as 1.
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        raise ConfigError(f"{key}: expected a number")
    try:
        value = float(raw)
    except OverflowError:
        raise ConfigError(f"{key}: expected a finite number") from None
    if value != value or value in (float("inf"), float("-inf")):
        raise ConfigError(f"{key}: expected a finite number")
    if value < minimum or (value == 0 and not allow_zero):
        raise ConfigError(f"{key}: expected a number >= {minimum}{'' if allow_zero else ' and > 0'}")
    return value


def _integer(raw: Any, key: str, *, minimum: int) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ConfigError(f"{key}: expected an integer")
    if raw < minimum:
        raise ConfigError(f"{key}: expected an integer >= {minimum}")
    return raw


def contained_path(raw: Any, key: str, root: Path) -> Path:
    """Resolve a root-relative path (after links) and refuse anything outside the root."""
    if not isinstance(raw, str) or not raw:
        raise ConfigError(f"{key}: expected a non-empty relative path")
    if "\0" in raw:  # no file system path holds NUL; os.path functions raise ValueError on it
        raise ConfigError(f"{key}: contains a NUL character")
    candidate = Path(raw)
    if candidate.is_absolute() or candidate.drive or candidate.anchor:
        raise ConfigError(f"{key}: must be relative to the project root")
    resolved_root = root.resolve()
    resolved = (resolved_root / candidate).resolve()
    if resolved == resolved_root or resolved_root not in resolved.parents:
        raise ConfigError(f"{key}: resolves outside the project root")
    return resolved


def forbidden_paths(raw: Any, root: Path) -> tuple[str, ...]:
    """Pathspecs for `git ls-files`/`git log --all`: literal paths inside the root, plus `:(exclude)<path>`
    entries for files tracked on purpose. Each exclusion must lie under an included path: git applies an
    exclusion with no other pathspec to every file ("as if invoked without any pathspec"), which would refuse
    every repository, and an exclusion outside every included path would be dead configuration."""
    key = "forbidden_tracked_paths"
    if not isinstance(raw, list) or not raw or not all(isinstance(p, str) and p.strip() for p in raw):
        raise ConfigError(f"{key}: expected a non-empty list of non-empty strings")
    included: list[Path] = []
    excluded: list[tuple[str, Path]] = []
    for entry in raw:
        body = entry[len(EXCLUDE_MAGIC) :] if entry.startswith(EXCLUDE_MAGIC) else entry
        if body != body.strip() or body.startswith(":") or "\\" in body or PATHSPEC_WILDCARDS & set(body):
            raise ConfigError(
                f"{key}: {entry!r} must be a literal path with forward slashes, optionally prefixed by "
                f"{EXCLUDE_MAGIC} (no other pathspec magic, wildcard or surrounding space)"
            )
        resolved = contained_path(body, key, root)  # an exclusion is held to the same containment rule
        if entry.startswith(EXCLUDE_MAGIC):
            excluded.append((entry, resolved))
        else:
            included.append(resolved)
    if not included:
        raise ConfigError(f"{key}: needs at least one path that is not an exclusion")
    for entry, resolved in excluded:
        if not any(base in resolved.parents for base in included):
            raise ConfigError(f"{key}: {entry!r} is not inside any listed path")
    return tuple(raw)


FIELDS = (
    "schema_version",
    "gh_command",
    "git_command",
    "git_remote",
    "gitleaks_ignore_path",
    "gitleaks_ignore_sha256",
    "gitleaks_pins",
    "workflow_file",
    "ref",
    "correlation_input",
    "forbidden_tracked_paths",
    "command_timeout_seconds",
    "poll_interval_seconds",
    "run_view_retry_limit",
    "diagnostic_limit",
    "run_appearance_timeout_seconds",
    "run_wait_timeout_seconds",
    "cancel_wait_timeout_seconds",
    "visibility_poll_interval_seconds",
    "visibility_poll_timeout_seconds",
    "restore_retries",
    "restore_backoff_seconds",
    "run_list_limit",
    "state_file",
    "lock_file",
    "session_check_timeout_seconds",
)


def parse(data: Any, root: Path, *, validate_scan: bool = True) -> CiConfig:
    """Validate a decoded JSON object against the schema; raise ConfigError on the first problem."""
    if not isinstance(data, dict):
        raise ConfigError("configuration: expected a JSON object")
    unknown = sorted(set(data) - set(FIELDS) - {COMMENT_KEY})
    if unknown:
        raise ConfigError(f"unknown key(s): {', '.join(unknown)}")
    scan_keys = {"gitleaks_pins", "gitleaks_ignore_path", "gitleaks_ignore_sha256"}
    missing = [key for key in FIELDS if key not in data and (validate_scan or key not in scan_keys)]
    if missing:
        raise ConfigError(f"missing key(s): {', '.join(missing)}")
    version = data["schema_version"]
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        raise ConfigError(f"schema_version: expected {SCHEMA_VERSION}")
    ref = data["ref"]
    if ref is not None:
        ref = _name(ref, "ref")
    forbidden = forbidden_paths(data["forbidden_tracked_paths"], root)
    pins: dict[str, tuple[Path, str, str] | None] = {}
    ignore_path = None
    ignore_digest = None
    if validate_scan:
        ignore_path = contained_path(data["gitleaks_ignore_path"], "gitleaks_ignore_path", root)
        ignore_digest = data["gitleaks_ignore_sha256"]
        if (
            not isinstance(ignore_digest, str)
            or len(ignore_digest) != 64
            or any(c not in "0123456789abcdef" for c in ignore_digest)
        ):
            raise ConfigError("gitleaks_ignore_sha256: expected lowercase SHA-256")
        raw_pins = data["gitleaks_pins"]
        if not isinstance(raw_pins, dict) or set(raw_pins) != {"win32", "linux"}:
            raise ConfigError("gitleaks_pins: expected win32 and linux")
        for platform, pin in raw_pins.items():
            if pin == "pin_required":
                pins[platform] = None
                continue
            if not isinstance(pin, dict) or set(pin) != {"path", "version", "sha256"}:
                raise ConfigError(f"gitleaks_pins.{platform}: expected path, version and sha256")
            digest = pin["sha256"]
            if (
                not isinstance(digest, str)
                or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)
            ):
                raise ConfigError(f"gitleaks_pins.{platform}.sha256: expected lowercase SHA-256")
            pins[platform] = (
                contained_path(pin["path"], f"gitleaks_pins.{platform}.path", root),
                _name(pin["version"], f"gitleaks_pins.{platform}.version"),
                digest,
            )
    workflow_file = _name(data["workflow_file"], "workflow_file")
    if "/" in workflow_file or "\\" in workflow_file:
        raise ConfigError("workflow_file: expected a file name in .github/workflows, not a path")
    state_file = contained_path(data["state_file"], "state_file", root)
    lock_file = contained_path(data["lock_file"], "lock_file", root)
    if state_file == lock_file:
        raise ConfigError("state_file and lock_file must differ")
    poll = _number(data["poll_interval_seconds"], "poll_interval_seconds", minimum=0)
    wait = _number(data["run_wait_timeout_seconds"], "run_wait_timeout_seconds", minimum=0)
    if poll > wait:
        raise ConfigError("poll_interval_seconds must not exceed run_wait_timeout_seconds")
    vis_poll = _number(
        data["visibility_poll_interval_seconds"], "visibility_poll_interval_seconds", minimum=0
    )
    vis_limit = _number(data["visibility_poll_timeout_seconds"], "visibility_poll_timeout_seconds", minimum=0)
    if vis_poll > vis_limit:
        raise ConfigError("visibility_poll_interval_seconds must not exceed visibility_poll_timeout_seconds")
    return CiConfig(
        gh_command=_command(data["gh_command"], "gh_command"),
        git_command=_command(data["git_command"], "git_command"),
        git_remote=_name(data["git_remote"], "git_remote"),
        gitleaks_ignore_path=ignore_path,
        gitleaks_ignore_sha256=ignore_digest,
        gitleaks_pins=pins,
        workflow_file=workflow_file,
        ref=ref,
        correlation_input=_name(data["correlation_input"], "correlation_input"),
        forbidden_tracked_paths=forbidden,
        command_timeout_seconds=_number(
            data["command_timeout_seconds"], "command_timeout_seconds", minimum=0
        ),
        poll_interval_seconds=poll,
        run_view_retry_limit=_integer(data["run_view_retry_limit"], "run_view_retry_limit", minimum=1),
        diagnostic_limit=_integer(data["diagnostic_limit"], "diagnostic_limit", minimum=1),
        run_appearance_timeout_seconds=_number(
            data["run_appearance_timeout_seconds"], "run_appearance_timeout_seconds", minimum=0
        ),
        run_wait_timeout_seconds=wait,
        cancel_wait_timeout_seconds=_number(
            data["cancel_wait_timeout_seconds"], "cancel_wait_timeout_seconds", minimum=0
        ),
        visibility_poll_interval_seconds=vis_poll,
        visibility_poll_timeout_seconds=vis_limit,
        restore_retries=_integer(data["restore_retries"], "restore_retries", minimum=1),
        restore_backoff_seconds=_number(
            data["restore_backoff_seconds"], "restore_backoff_seconds", minimum=0, allow_zero=True
        ),
        run_list_limit=_integer(data["run_list_limit"], "run_list_limit", minimum=1),
        state_file=state_file,
        lock_file=lock_file,
        session_check_timeout_seconds=_number(
            data["session_check_timeout_seconds"], "session_check_timeout_seconds", minimum=0
        ),
    )


def load(path: Path, root: Path, *, validate_scan: bool = True) -> CiConfig:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise ConfigError(f"cannot read {path.name}: {exc.strerror or exc}") from exc
    except ValueError as exc:
        raise ConfigError(f"{path.name} is not valid JSON: {exc}") from exc
    return parse(data, root, validate_scan=validate_scan)


def integration_branch(root: Path) -> str:
    """`git.integration_branch` of .agents/project.json: the default ref when `ref` is null."""
    path = root / ".agents" / "project.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"ref is null but .agents/project.json is unreadable: {exc}") from exc
    branch = data.get("git", {}).get("integration_branch") if isinstance(data, dict) else None
    if not isinstance(branch, str) or not branch.strip():
        raise ConfigError("ref is null and .agents/project.json has no git.integration_branch")
    return branch
