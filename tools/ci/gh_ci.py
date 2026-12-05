"""PM host tool: run the GitHub Actions CI inside a public-visibility window that always ends private.

Decisions 75-77 and 80: the repository is public only while a CI run is in progress and private again after it,
green or red; the PM runs this tool from the dev machine with the logged-in `gh` (no token secret is created).

Commands (run from any directory; the project root is this file's grandparent unless `--root` is given):
  run              preflight, state file, public, dispatch, bind the run, wait, then (always) private + read-back
  ensure-private   restore private after a leftover public state (crash, power loss, network outage)
  status           read-only report: visibility, state file, unfinished runs
`--dry-run` runs only the read-only preflight queries and prints the state-changing commands it would run.
`--assume-lock-holder-gone`: the operator states that no gh_ci process is running; needed only when the lock's
holder cannot be identified (damaged lock, or a platform that hides process creation times). A live holder's
lock is never broken.

Exit codes: 0 green; 1 run finished but not successful; 2 refused before any change (configuration, preflight,
lock); 3 RESTORE FAILED (the repository may still be public: run `ensure-private`); 4 the run hit the wait limit
and was cancelled; 5 other error (switch, dispatch, run not found, commit mismatch); 130 interrupted.
Settings: tools/ci/ci_config.json (tools/ci/ci_config.py). Standard library only; Windows and Linux.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.parse
import uuid
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Any, TextIO, cast

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ci_config  # noqa: E402  (sibling module; the script runs without an installed package)

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = Path(__file__).resolve().parent / "ci_config.json"
CLI_WORKER = Path(__file__).resolve().parents[1] / "agent-workflow" / "cli_worker.py"

# Artifact-bound: the documented exit-code contract of this tool (README, module docstring).
EXIT_OK = 0
EXIT_RUN_FAILED = 1
EXIT_REFUSED = 2
EXIT_RESTORE_FAILED = 3
EXIT_TIMEOUT = 4
EXIT_ERROR = 5
EXIT_INTERRUPTED = 130

# Protocol-bound: the run URL path GitHub returns for a dispatch (REST `html_url`, printed by `gh workflow run`).
RUN_URL = re.compile(r"/actions/runs/(\d+)")
# Protocol-bound: the only terminal value of a workflow run's `status` (`gh run list --help`).
COMPLETED = "completed"
SUCCESS = "success"
# Protocol-bound: the event name of a manual dispatch (`gh run list --event`).
DISPATCH_EVENT = "workflow_dispatch"
# Protocol-bound: environment switches documented in `gh help environment` (no prompts, no notices, no colour).
GH_ENV = {
    "GH_PROMPT_DISABLED": "1",
    "GH_NO_UPDATE_NOTIFIER": "1",
    "NO_COLOR": "1",
    "GH_SPINNER_DISABLED": "1",
}
# Safety-bound: attempts to create the lock when other invocations race for a leftover (each attempt either
# creates the lock, refuses, or removes one verified leftover), so the loop always ends.
LOCK_ATTEMPTS = 3
TOOL = "python tools/ci/gh_ci.py"
ENSURE_HINT = f"{TOOL} ensure-private"


class CommandError(RuntimeError):
    """A child command failed, timed out or could not start."""


class Refused(RuntimeError):
    """A precondition failed before any state change."""


class ToolError(RuntimeError):
    """A step after the public switch failed; the restore path still runs."""


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@cache
def identity() -> ModuleType:
    """Process identity (PID plus creation time) shared with tools/agent-workflow/cli_worker.py, not copied."""
    spec = importlib.util.spec_from_file_location("gh_ci_cli_worker", CLI_WORKER)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {CLI_WORKER}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def child_isolation() -> dict[str, Any]:
    """Keep a console Ctrl-C away from child commands: only this tool handles it, then restores private.

    Windows: CREATE_NEW_PROCESS_GROUP disables CTRL+C for the child's group (Process Creation Flags). POSIX: a new
    session is not in the terminal's foreground process group. Children stay bounded by their timeouts.
    """
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def remote_slug(url: str) -> tuple[str, str] | None:
    """(host, owner/repo), lower case, from a Git remote URL (`scheme://[user@]host[:port]/o/r[.git]` or the
    scp-like `user@host:o/r[.git]`); None when it does not name exactly one owner and repository."""
    text = url.strip()
    if "://" in text:
        parts = urllib.parse.urlsplit(text)
        host, path = parts.hostname or "", parts.path
    elif ":" in text:
        host_part, path = text.split(":", 1)
        host = host_part.rsplit("@", 1)[-1]
    else:
        return None
    path = path.strip("/")
    path = path[: -len(".git")] if path.endswith(".git") else path
    segments = path.split("/")
    if not host or len(segments) != 2 or not all(segments):
        return None
    return host.lower(), "/".join(segments).lower()


class Tool:
    def __init__(
        self,
        cfg: ci_config.CiConfig,
        root: Path,
        *,
        dry_run: bool = False,
        log: TextIO | None = None,
    ) -> None:
        self.cfg = cfg
        self.root = root
        self.dry_run = dry_run
        self.log_stream = log if log is not None else sys.stderr
        self.env = {**os.environ, **GH_ENV, "GIT_NO_REPLACE_OBJECTS": "1"}
        for key in tuple(self.env):
            if key in {
                "GIT_GRAFT_FILE",
                "GIT_SHALLOW_FILE",
                "GIT_REPLACE_REF_BASE",
                "GIT_DIR",
                "GIT_WORK_TREE",
                "GIT_COMMON_DIR",
                "GIT_OBJECT_DIRECTORY",
                "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                "GIT_NAMESPACE",
            }:
                self.env.pop(key, None)
        self.head_mismatch = False
        self.status_unknown = False
        self.interrupted = False
        self.lock_token: str | None = None

    # ---- output and child processes -------------------------------------------------------------------------
    def log(self, message: str) -> None:
        print(f"[gh_ci] {message}", file=self.log_stream, flush=True)

    def _exec(
        self, base: tuple[str, ...], args: list[str], timeout: float | None, *, json_output: bool = False
    ) -> str:
        argv = [*base, *args]
        try:
            done: subprocess.CompletedProcess[str] = subprocess.run(
                argv,
                cwd=self.root,
                env=self.env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout if timeout is not None else self.cfg.command_timeout_seconds,
                check=False,
                **child_isolation(),
            )
        except FileNotFoundError as exc:
            raise CommandError(f"cannot start {base[0]!r}: not found") from exc
        except subprocess.TimeoutExpired as exc:
            raise CommandError(f"{' '.join(args[:2])}: timed out") from exc
        if done.returncode != 0:
            detail = (done.stderr or done.stdout).strip()[: self.cfg.diagnostic_limit]
            raise CommandError(
                f"{' '.join(args[:2])}: exit {done.returncode}" + (f": {detail}" if detail else "")
            )
        if json_output:
            try:
                json.loads(done.stdout)
            except ValueError as exc:
                raise CommandError(
                    f"{' '.join(args[:2])}: output is not JSON: {done.stderr.strip()[: self.cfg.diagnostic_limit]}"
                ) from exc
            if done.stderr.strip():
                self.log(f"{' '.join(args[:2])}: {done.stderr.strip()[: self.cfg.diagnostic_limit]}")
            return done.stdout
        return done.stdout + done.stderr

    def gh(self, *args: str, timeout: float | None = None) -> str:
        return self._exec(self.cfg.gh_command, list(args), timeout)

    def git(self, *args: str) -> str:
        return self._exec(self.cfg.git_command, list(args), None)

    def gh_json(self, *args: str, timeout: float | None = None) -> Any:
        out = self._exec(self.cfg.gh_command, list(args), timeout, json_output=True)
        try:
            return json.loads(out)
        except ValueError as exc:
            raise CommandError(f"{' '.join(args[:2])}: output is not JSON") from exc

    # ---- GitHub queries -------------------------------------------------------------------------------------
    def repo_view(self, target: str | None = None, timeout: float | None = None) -> dict[str, str]:
        args = ["repo", "view", *([target] if target else []), "--json", "nameWithOwner,visibility,url"]
        data = self.gh_json(*args, timeout=timeout)
        if not isinstance(data, dict) or not all(
            isinstance(data.get(k), str) for k in ("nameWithOwner", "visibility", "url")
        ):
            raise CommandError("repo view: nameWithOwner, visibility or url missing")
        # GraphQL returns the enum in upper case (PRIVATE, PUBLIC); `gh repo edit` takes lower case.
        return {**data, "visibility": data["visibility"].lower()}

    def repo_info(self, target: str | None = None, timeout: float | None = None) -> tuple[str, str]:
        data = self.repo_view(target, timeout)
        return data["nameWithOwner"], data["visibility"]

    def bound_repo(self) -> tuple[str, str]:
        """The repository `gh` resolves, refused unless it is the one `git_remote` points to (name, visibility)."""
        remote_url = self.git("remote", "get-url", self.cfg.git_remote).strip()
        want = remote_slug(remote_url)
        if want is None:
            raise Refused(f"the URL of remote {self.cfg.git_remote!r} does not name one GitHub repository")
        data = self.repo_view()
        if remote_slug(data["url"]) != want:
            raise Refused(
                f"gh resolves {data['nameWithOwner']}, which is not the repository of remote "
                f"{self.cfg.git_remote!r}: run `gh repo set-default` in this checkout or fix git_remote"
            )
        return data["nameWithOwner"], data["visibility"]

    def unfinished_runs(self, repo: str, timeout: float | None = None) -> list[dict[str, Any]]:
        runs = self.gh_json(
            "run", "list", "-R", repo, "--limit", str(self.cfg.run_list_limit),
            "--json", "databaseId,status,workflowName,displayTitle,headSha",
            timeout=timeout,
        )  # fmt: skip
        if not isinstance(runs, list):
            raise CommandError("run list: expected a JSON list")
        return [r for r in runs if isinstance(r, dict) and r.get("status") != COMPLETED]

    def run_view(self, repo: str, run_id: int) -> dict[str, Any]:
        for attempt in range(self.cfg.run_view_retry_limit):
            try:
                data = self.gh_json(
                    "run", "view", str(run_id), "-R", repo,
                    "--json", "databaseId,status,conclusion,displayTitle,headSha,event",
                )  # fmt: skip
                break
            except CommandError as exc:
                if attempt + 1 == self.cfg.run_view_retry_limit:
                    self.status_unknown = True
                    raise
                self.log(f"run {run_id} transient status error: {exc}")
                time.sleep(self.cfg.poll_interval_seconds)
        if not isinstance(data, dict):
            raise CommandError("run view: expected a JSON object")
        if data.get("status") not in {
            "queued",
            "in_progress",
            "completed",
            "waiting",
            "pending",
            "requested",
        }:
            raise CommandError("run view: status missing or unrecognized")
        return data

    def runs_with_correlation(self, repo: str, nonce: str, head: str) -> list[dict[str, Any]]:
        runs = self.gh_json(
            "run", "list", "-R", repo, "--workflow", self.cfg.workflow_file,
            "--event", DISPATCH_EVENT, "--commit", head,
            "--limit", str(self.cfg.run_list_limit), "--json", "databaseId,displayTitle,headSha",
        )  # fmt: skip
        if not isinstance(runs, list):
            raise CommandError("run list: expected a JSON list")
        candidates = runs
        return [
            r
            for r in candidates
            if isinstance(r, dict) and nonce in str(r.get("displayTitle", "")) and r.get("headSha") == head
        ]

    # ---- visibility ------------------------------------------------------------------------------------------
    def set_visibility(self, repo: str, visibility: str) -> None:
        self.gh(
            "repo", "edit", repo, "--visibility", visibility,
            "--accept-visibility-change-consequences",
        )  # fmt: skip

    def wait_visibility(self, repo: str, visibility: str) -> bool:
        """Poll the read-back: the API may answer with the old value for a while, so one stale read is no failure."""
        deadline = time.monotonic() + self.cfg.visibility_poll_timeout_seconds
        while True:
            try:
                if self.repo_info(repo)[1] == visibility:
                    return True
            except CommandError as exc:
                self.log(f"visibility read-back failed: {exc}")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(self.cfg.visibility_poll_interval_seconds, remaining))

    def make_private(self, repo: str) -> bool:
        for attempt in range(1, self.cfg.restore_retries + 1):
            try:
                self.set_visibility(repo, "private")
            except CommandError as exc:
                # The change may have applied anyway; the read-back below decides.
                self.log(f"private switch attempt {attempt} failed: {exc}")
            if self.wait_visibility(repo, "private"):
                return True
            if attempt < self.cfg.restore_retries:
                time.sleep(self.cfg.restore_backoff_seconds)
        return False

    # ---- state file ------------------------------------------------------------------------------------------
    def write_state(self, state: dict[str, Any]) -> None:
        path = self.cfg.state_file
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".partial")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def read_state(self) -> dict[str, Any] | None:
        try:
            data = json.loads(self.cfg.state_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            return {"corrupt": True}
        return data if isinstance(data, dict) else {"corrupt": True}

    def clear_state(self) -> None:
        self.cfg.state_file.unlink(missing_ok=True)

    # ---- lock: the holder is identified by PID plus process creation time ------------------------------------
    def _read_lock(self) -> tuple[str | None, dict[str, Any] | None]:
        try:
            raw = self.cfg.lock_file.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None, None
        except OSError:
            return "", None
        try:
            data = json.loads(raw)
        except ValueError:
            return raw, None
        return raw, data if isinstance(data, dict) else None

    def holder_state(self, data: dict[str, Any] | None) -> str:
        """ALIVE, GONE or UNKNOWN (cli_worker.process_state): a reused PID with another creation time is GONE."""
        ident = identity()
        if data is None:
            return cast(str, ident.UNKNOWN)
        pid, created = ident.as_pid(data.get("pid")), ident.as_time(data.get("created"))
        if pid is None:
            return cast(str, ident.UNKNOWN)
        if created is None:
            # No usable creation time: only "no process has this PID" is certain.
            try:
                return cast(str, ident.GONE if ident.process_start(pid) is None else ident.UNKNOWN)
            except ident.IdentityUnavailable:
                return cast(str, ident.UNKNOWN)
        return cast(str, ident.process_state(pid, created))

    def _create_lock(self, text: str) -> bool:
        """Create the lock with its content in one step (hard link of a written file); False when it exists."""
        path = self.cfg.lock_file
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.new")
        tmp.write_text(text, encoding="utf-8")
        try:
            os.link(tmp, path)
            return True
        except FileExistsError:
            return False
        finally:
            tmp.unlink(missing_ok=True)

    def _remove_leftover(self, judged: str) -> None:
        """Move the lock aside under a unique name and delete it only if it is the leftover that was judged; a
        concurrent invocation may have replaced it in between, and its fresh lock is put back untouched."""
        path = self.cfg.lock_file
        aside = path.with_name(f"{path.name}.{uuid.uuid4().hex}.stale")
        try:
            os.rename(path, aside)
        except FileNotFoundError:
            return
        try:
            moved = aside.read_text(encoding="utf-8")
        except OSError:
            moved = None
        if moved == judged:
            aside.unlink(missing_ok=True)
            self.log("removed the lock left by a gh_ci process that is no longer running")
            return
        try:
            os.link(aside, path)  # never overwrites: fails if the lock was re-created meanwhile
            aside.unlink(missing_ok=True)
        except OSError:
            raise Refused(
                f"lock contention: another gh_ci invocation is taking {path.name} at the same time "
                f"(a moved copy is kept as {aside.name}); re-run when it has finished"
            ) from None

    def acquire_lock(self, assume_gone: bool, command: str) -> None:
        path = self.cfg.lock_file
        path.parent.mkdir(parents=True, exist_ok=True)
        ident = identity()
        token = uuid.uuid4().hex
        record = {
            "pid": os.getpid(),
            "created": ident.own_start(os.getpid()),
            "token": token,
            "command": command,
            "acquired_at": now_iso(),
        }
        text = json.dumps(record)
        for _ in range(LOCK_ATTEMPTS):
            if self._create_lock(text):
                self.lock_token = token
                return
            raw, data = self._read_lock()
            if raw is None:
                continue  # released meanwhile
            holder = self.holder_state(data)
            if holder == ident.ALIVE:
                raise Refused(
                    f"a running gh_ci `{(data or {}).get('command')}` (pid {(data or {}).get('pid')}) holds "
                    f"{path.name}; it restores private itself when it ends: wait for it, or press Ctrl-C in its "
                    "terminal (the lock of a live process is never broken)"
                )
            if holder != ident.GONE and not assume_gone:
                raise Refused(
                    f"cannot tell whether the holder of {path.name} is still running (damaged lock or no "
                    "process identity on this platform). If no gh_ci process is running, re-run: "
                    f"`{TOOL} {command} --assume-lock-holder-gone`"
                )
            self._remove_leftover(raw)
        raise Refused(f"could not acquire {path.name} after {LOCK_ATTEMPTS} attempts; re-run")

    def release_lock(self) -> None:
        """Remove the lock only if it is still ours (another invocation's lock is never removed)."""
        if self.lock_token is None:
            return
        _, data = self._read_lock()
        if data is not None and data.get("token") == self.lock_token:
            self.cfg.lock_file.unlink(missing_ok=True)
        self.lock_token = None

    # ---- run ---------------------------------------------------------------------------------------------------
    def scan_secrets(self) -> None:
        """Check the pinned scanner and every advertised remote head and tag before publication."""
        pin = self.cfg.gitleaks_pins.get(sys.platform)
        if pin is None:
            raise Refused("gitleaks pin_required for this platform")
        binary, version, digest = pin
        try:
            if hashlib.sha256(binary.read_bytes()).hexdigest() != digest:
                raise Refused("gitleaks binary SHA-256 differs")
        except OSError as exc:
            raise Refused("gitleaks binary missing or unreadable") from exc
        if (self.root / ".gitleaks.toml").exists():
            raise Refused("repository gitleaks configuration is not permitted")
        if os.path.lexists(self.root / ".gitleaksignore"):
            raise Refused("repository root .gitleaksignore is not permitted")
        if self.cfg.gitleaks_ignore_path is None or self.cfg.gitleaks_ignore_sha256 is None:
            raise Refused("gitleaks scan configuration is missing")
        try:
            ignore_bytes = self.cfg.gitleaks_ignore_path.read_bytes()
            if hashlib.sha256(ignore_bytes).hexdigest() != self.cfg.gitleaks_ignore_sha256:
                raise Refused("accepted-findings file changed; review it and update the pin")
            lines = ignore_bytes.decode("utf-8").splitlines()
        except (OSError, UnicodeError) as exc:
            raise Refused("accepted-findings file missing or unreadable") from exc
        previous = ""
        for line in lines:
            if line.strip() and not line.startswith("#"):
                if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64}):.+:[^:\s]+:[1-9][0-9]*", line):
                    raise Refused("accepted-findings file has an invalid fingerprint")
                if not previous.startswith("#") or not previous[1:].strip():
                    raise Refused("accepted-findings fingerprint needs a preceding reason")
            previous = line
        env = {k: v for k, v in self.env.items() if k not in {"GITLEAKS_CONFIG", "GITLEAKS_CONFIG_TOML"}}

        def invoke(args: list[str]) -> subprocess.CompletedProcess[str]:
            try:
                return subprocess.run(
                    [str(binary), *args],
                    cwd=self.root,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=self.cfg.command_timeout_seconds,
                    check=False,
                    **child_isolation(),
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise Refused("gitleaks could not run or timed out") from exc

        result = invoke(["version"])
        if result.returncode or result.stdout.strip() != version:
            raise Refused("gitleaks version differs or cannot be checked")
        try:
            if self.git("rev-parse", "--is-shallow-repository").strip() != "false":
                raise Refused("shallow or unknown repository history; fetch full history first")
            graft_name = self.git("rev-parse", "--git-path", "info/grafts").strip()
            if not graft_name or "\n" in graft_name or "\r" in graft_name:
                raise Refused("cannot determine git grafts path")
            graft_path = self.root / graft_name
            try:
                os.lstat(graft_path)
            except FileNotFoundError:
                pass
            else:
                raise Refused("git grafts file exists; complete history cannot be verified")
            lines = self.git("ls-remote", "--heads", "--tags", self.cfg.git_remote).splitlines()
            objects = set()
            for line in lines:
                oid, ref = line.split("\t", 1)
                if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", oid) or not ref.startswith(
                    ("refs/heads/", "refs/tags/")
                ):
                    raise ValueError("invalid ref")
                self.git("cat-file", "-e", f"{oid}^{{commit}}")
                objects.add(oid)
            if not objects:
                raise ValueError("no refs")
        except (CommandError, ValueError, OSError) as exc:
            raise Refused("cannot inspect remote refs; fetch the remote first") from exc
        try:
            tmp = ci_config.contained_path(".tmp", "gitleaks report directory", self.root)
            tmp.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="gitleaks-", dir=tmp) as scratch:
                report = Path(scratch) / "report.json"
                result = invoke(
                    [
                        "git",
                        "--log-opts",
                        " ".join(sorted(objects)),
                        "--redact",
                        "--no-banner",
                        "--report-format",
                        "json",
                        "--report-path",
                        str(report),
                        "--gitleaks-ignore-path",
                        str(self.cfg.gitleaks_ignore_path),
                        "--ignore-gitleaks-allow",
                        str(self.root),
                    ]
                )
                try:
                    findings = json.loads(report.read_text(encoding="utf-8"))
                    if not isinstance(findings, list):
                        raise ValueError("report is not an array")
                    if any(
                        not isinstance(item, dict)
                        or any(
                            not isinstance(item.get(key), str) or not item[key]
                            for key in ("File", "Commit", "RuleID")
                        )
                        for item in findings
                    ):
                        raise ValueError("invalid finding")
                except (OSError, ValueError) as exc:
                    raise Refused("gitleaks report missing or unparseable") from exc
                if findings:
                    for item in findings:
                        self.log(
                            f"gitleaks finding: file={item['File']!r} commit={item['Commit']!r} rule={item['RuleID']!r}"
                        )
                    raise Refused("gitleaks found secrets")
                if result.returncode:
                    raise Refused(f"gitleaks exited non-zero ({result.returncode})")
        except (OSError, ci_config.ConfigError) as exc:
            raise Refused("gitleaks report could not be safely created or removed") from exc

    def preflight(self, ref: str) -> tuple[str, str, str]:
        """Every check is read-only; any failure refuses before the public switch."""
        try:
            if self.git("status", "--porcelain").strip():
                raise Refused("the working tree is not clean: commit and push first")
            head = self.git("rev-parse", "HEAD").strip()
            remote = self.git("ls-remote", self.cfg.git_remote, f"refs/heads/{ref}").split()
            if not remote:
                raise Refused(f"branch {ref!r} does not exist on remote {self.cfg.git_remote!r}")
            if remote[0] != head:
                raise Refused(f"HEAD is not the pushed head of {ref!r}: push first (or check out {ref!r})")
            paths = self.cfg.forbidden_tracked_paths
            if paths:
                if self.git("ls-files", "--", *paths).strip():
                    raise Refused("tracked files under forbidden_tracked_paths would become public")
                # A public repository exposes every branch, tag and old commit, not only the current tree.
                if self.git("log", "--all", "--format=%H", "-1", "--", *paths).strip():
                    raise Refused(
                        "a commit reachable from a local branch, tag or remote ref touches "
                        "forbidden_tracked_paths; the history would become public"
                    )
            try:
                self.gh("auth", "status")
            except CommandError as exc:
                raise Refused(f"gh is not authenticated: {exc}") from exc
            repo, visibility = self.bound_repo()
            active = self.unfinished_runs(repo)
        except CommandError as exc:
            raise Refused(f"preflight query failed: {exc}") from exc
        if active:
            ids = ", ".join(str(r.get("databaseId")) for r in active)
            raise Refused(f"workflow run(s) already queued or in progress: {ids}")
        return repo, head, visibility

    def dispatch(self, repo: str, ref: str, nonce: str, head: str, state: dict[str, Any]) -> int:
        """Dispatch and bind the run; its id is written to the state file the moment it is known."""
        state["dispatched"] = True  # before the call: the server may create the run even if gh then fails
        self.write_state(state)
        out = self.gh(
            "workflow", "run", self.cfg.workflow_file, "--ref", ref, "-R", repo,
            "-f", f"{self.cfg.correlation_input}={nonce}",
        )  # fmt: skip
        match = RUN_URL.search(out)
        if match:
            run_id = int(match.group(1))
            self.log(f"dispatch returned run {run_id}")
        else:
            found_run = self.find_run(repo, nonce, head)
            if found_run is None:
                state["no_run"] = True
                self.write_state(state)
                raise ToolError("no matching run appeared within run_appearance_timeout_seconds")
            run_id = found_run
        state.update(phase="running", run_id=run_id)
        self.write_state(state)
        return run_id

    def verify_bound(self, repo: str, run_id: int, nonce: str, head: str) -> None:
        view = self.run_view(repo, run_id)
        if view.get("headSha") != head:
            self.head_mismatch = True
            self.log(f"run {run_id} is on commit {view.get('headSha')}, not the checked {head}")

    def find_run(self, repo: str, nonce: str, head: str) -> int | None:
        """No run id from the dispatch: match our correlation value on our commit, never "the latest run"."""
        deadline = time.monotonic() + self.cfg.run_appearance_timeout_seconds
        while True:
            hits = self.runs_with_correlation(repo, nonce, head)
            if len(hits) == 1:
                self.log(f"bound run {hits[0]['databaseId']} by correlation value")
                return int(hits[0]["databaseId"])
            if len(hits) > 1:
                raise ToolError("more than one run carries the correlation value")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.log("no matching run appeared within run_appearance_timeout_seconds")
                return None
            time.sleep(min(self.cfg.poll_interval_seconds, remaining))

    def own_run_from_state(self, repo: str, state: dict[str, Any]) -> int | None:
        """The run this tool dispatched: its stored id, else one lookup by the stored correlation value."""
        if isinstance(state.get("run_id"), int) and not isinstance(state.get("run_id"), bool):
            return int(state["run_id"])
        nonce, head = state.get("correlation"), state.get("head_sha")
        if not state.get("dispatched") or not isinstance(nonce, str) or not isinstance(head, str):
            return None
        return self.find_run(repo, nonce, head)

    def wait_completed(self, repo: str, run_id: int, limit: float) -> dict[str, Any] | None:
        deadline = time.monotonic() + limit
        while True:
            try:
                view = self.run_view(repo, run_id)
                if view.get("status") == COMPLETED:
                    return view
            except CommandError as exc:
                self.log(f"run {run_id} status read failed: {exc}")
                raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            time.sleep(min(self.cfg.poll_interval_seconds, remaining))

    def cancel_run(self, repo: str, run_id: int) -> bool:
        """Cancel exactly this run (by id) and wait for it within cancel_wait_timeout_seconds."""
        self.log(f"cancelling run {run_id}")
        try:
            self.gh("run", "cancel", str(run_id), "-R", repo)
        except CommandError as exc:
            self.log(f"cancel of run {run_id} failed: {exc}")
        done = self.wait_completed(repo, run_id, self.cfg.cancel_wait_timeout_seconds)
        if done is None:
            self.log(f"run {run_id} did not finish within cancel_wait_timeout_seconds")
        return done is not None

    def interrupt_guard(self) -> Any:
        """From before the public switch: the first Ctrl-C interrupts the wait, every later one is ignored, so
        no second press can abort the restore. Returns the previous handler (None off the main thread)."""

        def handler(signum: int, frame: object) -> None:
            if self.interrupted:
                self.log("Ctrl-C ignored: restoring private first")
                return
            self.interrupted = True
            raise KeyboardInterrupt

        try:
            return signal.signal(signal.SIGINT, handler)
        except ValueError:
            return None

    def restore(self, repo: str, own_run: int | None, state: dict[str, Any], finished: bool = False) -> bool:
        """Restore only after the owned run is confirmed complete; retain state if unknown."""
        try:
            previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
        except ValueError:  # not the main thread
            previous = None
        try:
            state["phase"] = "restoring"
            try:
                self.write_state(state)
            except OSError as exc:
                self.log(f"cannot update the state file: {exc}")
            if self.status_unknown:
                self.log("run status unknown after retry limit; retaining state")
                return False
            if (
                own_run is None
                and not finished
                and (state.get("dispatched") or state.get("run_id"))
                and not state.get("no_run")
            ):
                try:
                    own_run = self.own_run_from_state(repo, state)
                except (CommandError, ToolError) as exc:
                    self.log(f"run lookup failed: {exc}; retaining state")
                    return False
                if (
                    own_run is None
                    and isinstance(state.get("correlation"), str)
                    and isinstance(state.get("head_sha"), str)
                ):
                    state["no_run"] = True
                    self.write_state(state)
                    self.log("no matching dispatched run appeared")
            if own_run is None and not finished and state.get("dispatched") and not state.get("no_run"):
                self.log("run state unknown: cannot identify dispatched run; retaining state")
                return False
            if own_run is not None and not finished:
                try:
                    unfinished = self.run_view(repo, own_run).get("status") != COMPLETED
                except CommandError as exc:
                    self.log(f"run state unknown: {exc}; retaining state")
                    return False
                if unfinished:
                    try:
                        confirmed = self.cancel_run(repo, own_run)
                    except CommandError as exc:
                        self.log(f"run state unknown: {exc}")
                        confirmed = False
                    if not confirmed:
                        self.log("run completion unconfirmed; retaining state")
                        return False
            try:
                others = [r for r in self.unfinished_runs(repo) if r.get("databaseId") != own_run]
            except CommandError as exc:
                others = []
                self.log(f"cannot list unfinished runs: {exc}")
            for run in others:
                self.log(
                    f"run {run.get('databaseId')} ({run.get('workflowName')}) is unfinished and is not "
                    "identified as this tool's run (no matching run id or correlation value): not cancelled; "
                    "switching to private anyway"
                )
            if self.make_private(repo):
                self.clear_state()
                self.log("repository is private (verified by read-back)")
                return True
            state["phase"] = "restore-failed"
            state["failed_at"] = now_iso()
            try:
                self.write_state(state)
            except OSError as exc:
                self.log(f"cannot update the state file: {exc}")
            self.log(
                "!!! RESTORE FAILED: the repository may still be PUBLIC. "
                f"Run `{ENSURE_HINT}` or switch it to private by hand. !!!"
            )
            return False
        finally:
            if previous is not None:
                signal.signal(signal.SIGINT, previous)

    def plan(self, repo: str, ref: str, head: str, nonce: str) -> int:
        gh = " ".join(self.cfg.gh_command)
        steps = [
            f"write state file {self.cfg.state_file.relative_to(self.root.resolve()).as_posix()}",
            f"{gh} repo edit {repo} --visibility public --accept-visibility-change-consequences",
            f"{gh} repo view {repo} --json nameWithOwner,visibility,url  (poll until PUBLIC)",
            f"{gh} workflow run {self.cfg.workflow_file} --ref {ref} -R {repo} "
            f"-f {self.cfg.correlation_input}={nonce}",
            f"bind the run id from the dispatch output, else match {nonce} on commit {head}",
            f"{gh} run view <run-id> -R {repo} --json ...  (poll until completed)",
            f"on the wait limit: {gh} run cancel <run-id> -R {repo}",
            f"{gh} run list -R {repo} ...  (report unfinished runs of others; never cancel them)",
            f"{gh} repo edit {repo} --visibility private --accept-visibility-change-consequences",
            f"{gh} repo view {repo} --json nameWithOwner,visibility,url  (poll until PRIVATE)",
            "clear state file; exit with the run's result",
        ]
        for number, step in enumerate(steps, 1):
            print(f"DRY-RUN {number:2d}: {step}", flush=True)
        return EXIT_OK

    def run(self, ref: str) -> int:
        repo, head, before = self.preflight(ref)
        self.scan_secrets()
        nonce = uuid.uuid4().hex
        if self.dry_run:
            return self.plan(repo, ref, head, nonce)
        state: dict[str, Any] = {
            "phase": "switching-public",
            "repository": repo,
            "ref": ref,
            "head_sha": head,
            "correlation": nonce,
            "visibility_before": before,
            "dispatched": False,
            "run_id": None,
            "pid": os.getpid(),
            "started_at": now_iso(),
        }
        previous = self.interrupt_guard()
        try:
            self.write_state(state)
            result = EXIT_ERROR
            run_id: int | None = None
            finished = False
            try:
                self.set_visibility(repo, "public")
                if not self.wait_visibility(repo, "public"):
                    raise ToolError("the read-back never showed the repository public")
                state["phase"] = "public"
                self.write_state(state)
                run_id = self.dispatch(repo, ref, nonce, head, state)
                self.verify_bound(repo, run_id, nonce, head)
                view = self.wait_completed(repo, run_id, self.cfg.run_wait_timeout_seconds)
                if view is None:
                    self.log(f"run {run_id} hit run_wait_timeout_seconds")
                    finished = self.cancel_run(repo, run_id)
                    result = EXIT_TIMEOUT
                else:
                    finished = True
                    if nonce not in str(view.get("displayTitle", "")):
                        self.log(f"run {run_id} does not show the correlation value in its title")
                    conclusion = view.get("conclusion")
                    self.log(f"run {run_id} finished: {conclusion}")
                    result = EXIT_OK if conclusion == SUCCESS else EXIT_RUN_FAILED
                    if self.head_mismatch:
                        result = EXIT_ERROR
            except KeyboardInterrupt:
                self.log("interrupted: restoring private")
                result = EXIT_INTERRUPTED
            except Exception as exc:  # any failure after the switch still ends in the restore path below
                self.log(f"error: {type(exc).__name__}: {exc}")
                result = EXIT_ERROR
            finally:
                restored = False
                try:
                    restored = self.restore(repo, run_id, state, finished=finished)
                except Exception as exc:  # noqa: BLE001 - still attempt emergency privacy restoration
                    self.log(f"restore failed: {type(exc).__name__}: {exc}")
                finally:
                    if not restored and state.get("phase") != "restore-failed":
                        try:
                            emergency_previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
                        except ValueError:  # not the main thread
                            emergency_previous = None
                        try:
                            try:
                                restored = self.make_private(repo)
                                if restored:
                                    self.log("repository is private (verified by read-back); retaining state")
                                    if result == EXIT_OK:
                                        result = EXIT_ERROR
                                else:
                                    self.log(
                                        f"!!! RESTORE FAILED: repository may be PUBLIC; run `{ENSURE_HINT}`. !!!"
                                    )
                            except Exception as exc:  # noqa: BLE001 - report an unsuccessful emergency restore
                                self.log(f"emergency private restore failed: {exc}")
                        finally:
                            if emergency_previous is not None:
                                signal.signal(signal.SIGINT, emergency_previous)
            return result if restored else EXIT_RESTORE_FAILED
        finally:
            if previous is not None:
                signal.signal(signal.SIGINT, previous)

    def ensure_private(self) -> int:
        state = self.read_state()
        recorded = state.get("repository") if state else None
        try:
            if isinstance(recorded, str):
                target, visibility = self.repo_info(recorded)  # bound to git_remote when it was recorded
            else:
                target, visibility = self.bound_repo()
        except CommandError as exc:
            self.log(f"cannot read the repository: {exc}")
            return EXIT_ERROR
        if self.dry_run:
            print(f"DRY-RUN: visibility {visibility}; state file {'present' if state else 'absent'}")
            if visibility != "private":
                print(
                    "DRY-RUN: cancel the run gh_ci dispatched (stored id or correlation value) if unfinished"
                )
                print(f"DRY-RUN: {' '.join(self.cfg.gh_command)} repo edit {target} --visibility private "
                      "--accept-visibility-change-consequences, then read back")  # fmt: skip
            return EXIT_OK
        if visibility == "private":
            if state is not None:
                if state.get("corrupt"):
                    self.log("state file unreadable; checking unfinished runs without cancelling")
                    try:
                        if self.unfinished_runs(target):
                            return EXIT_RESTORE_FAILED
                    except CommandError as exc:
                        self.log(f"cannot check unfinished runs: {exc}")
                        return EXIT_RESTORE_FAILED
                    self.clear_state()
                    return EXIT_OK
                if state.get("dispatched") or state.get("run_id"):
                    if state.get("no_run"):
                        # Same reading as the public path: the window already ended without a matching run.
                        self.clear_state()
                        self.log("repository private; no dispatched run appeared; state cleared")
                        return EXIT_ERROR
                    try:
                        own_run = self.own_run_from_state(target, state)
                        if own_run is None:
                            if isinstance(state.get("correlation"), str) and isinstance(
                                state.get("head_sha"), str
                            ):
                                # A lookup that returned without error and found nothing (as `restore` reads it).
                                self.clear_state()
                                self.log(
                                    "repository private; no matching dispatched run appeared; state cleared"
                                )
                                return EXIT_ERROR
                            self.log("repository private; run identity unknown; retaining state")
                            return EXIT_RESTORE_FAILED
                        view = self.run_view(target, own_run)
                    except (CommandError, ToolError) as exc:
                        self.log(f"repository private; run state unknown: {exc}; retaining state")
                        return EXIT_RESTORE_FAILED
                    if view.get("status") != COMPLETED:
                        self.log(
                            f"repository private; run {own_run} is still running; rerun ensure-private after it ends"
                        )
                        return EXIT_RESTORE_FAILED
                    self.clear_state()
                    self.log(f"repository private; run {own_run} completed; state cleared")
                    return EXIT_OK
                self.clear_state()
                self.log("repository already private; leftover state file cleared")
            else:
                self.log("repository already private")
            return EXIT_OK
        self.log(f"repository is {visibility}: restoring private")
        if state and state.get("corrupt"):
            self.log("state file unreadable; checking unfinished runs without cancelling")
            try:
                if self.unfinished_runs(target):
                    self.log("unfinished runs exist; retaining visibility and state")
                    return EXIT_RESTORE_FAILED
            except CommandError as exc:
                self.log(f"cannot check unfinished runs: {exc}; retaining visibility and state")
                return EXIT_RESTORE_FAILED
            restored = self.make_private(target)
            if restored:
                self.clear_state()
            return EXIT_OK if restored else EXIT_RESTORE_FAILED
        restored = self.restore(target, None, state or {})
        if not restored:
            return EXIT_RESTORE_FAILED
        return EXIT_ERROR if state and state.get("no_run") else EXIT_OK

    def status(self) -> int:
        report: dict[str, Any] = {"state_file": self.read_state()}
        try:
            repo, report["visibility"] = self.repo_info()
            report["unfinished_runs"] = self.unfinished_runs(repo)
        except CommandError as exc:
            report["error"] = str(exc)
        print(json.dumps(report, indent=2))
        return EXIT_OK if "error" not in report else EXIT_ERROR


def session_warning(cfg: ci_config.CiConfig, root: Path) -> str | None:
    """SessionStart line: the state file alone suffices (no network); the live read refines it when it works."""
    state_present = cfg.state_file.exists()
    live: str | None = None
    unfinished: list[dict[str, Any]] | None = None
    if shutil.which(cfg.gh_command[0]) is not None:
        tool = Tool(cfg, root, log=io.StringIO())  # the hook prints only its warning line
        deadline = time.monotonic() + cfg.session_check_timeout_seconds
        try:
            recorded = (tool.read_state() or {}).get("repository") if state_present else None
            repo, live = tool.repo_info(
                recorded if isinstance(recorded, str) else None, timeout=cfg.session_check_timeout_seconds
            )
            remaining = deadline - time.monotonic()
            if live == "public" and remaining > 0:
                unfinished = tool.unfinished_runs(repo, timeout=remaining)
        except (CommandError, OSError):
            pass  # the live check is an addition; a failure must not block or delay the session
    if state_present and live == "private":
        return (
            f"[ci-visibility] {cfg.state_file.name} is left over from a CI visibility window, but the repository "
            f"is private (live read). Run `{ENSURE_HINT}` to check the run and clear state after it ends."
        )
    if state_present:
        return (
            f"[ci-visibility] {cfg.state_file.name} exists: a CI visibility window did not close cleanly and "
            f"the repository may be PUBLIC. Run `{ENSURE_HINT}`."
        )
    if live == "public" and unfinished == []:
        return f"[ci-visibility] the repository is PUBLIC and no CI run is in progress. Run `{ENSURE_HINT}`."
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("run", "ensure-private", "status"))
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--assume-lock-holder-gone",
        action="store_true",
        help="the operator states no gh_ci process is running; used only when the lock holder cannot be identified",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        cfg = ci_config.load(args.config, root, validate_scan=args.command == "run")
        ref = (cfg.ref or ci_config.integration_branch(root)) if args.command == "run" else ""
    except ci_config.ConfigError as exc:
        print(f"[gh_ci] configuration refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    tool = Tool(cfg, root, dry_run=args.dry_run)
    if args.command == "status":
        return tool.status()
    try:
        tool.acquire_lock(args.assume_lock_holder_gone, args.command)
    except Refused as exc:
        tool.log(f"refused: {exc}")
        return EXIT_REFUSED
    try:
        return tool.run(ref) if args.command == "run" else tool.ensure_private()
    except Refused as exc:
        tool.log(f"refused: {exc} (nothing was changed)")
        return EXIT_REFUSED
    finally:
        tool.release_lock()


if __name__ == "__main__":
    sys.exit(main())
