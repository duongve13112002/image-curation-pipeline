"""PM host tool: run the GitHub Actions CI inside a public-visibility window that always ends private.

Decisions 75-77 and 80: the repository is public only while a CI run is in progress and private again after it,
green or red; the PM runs this tool from the dev machine with the logged-in `gh` (no token secret is created).

Commands (run from any directory; the project root is this file's grandparent unless `--root` is given):
  run              preflight, state file, public, dispatch, bind the run, wait, then (always) private + read-back
  ensure-private   restore private after a leftover public state (crash, power loss, network outage)
  status           read-only report: visibility, state file, unfinished runs
`--dry-run` runs only the read-only preflight queries and prints the state-changing commands it would run.

Exit codes: 0 green; 1 run finished but not successful; 2 refused before any change (configuration, preflight,
lock); 3 RESTORE FAILED (the repository may still be public: run `ensure-private`); 4 the run hit the wait limit
and was cancelled; 5 other error (switch, dispatch, run not found, commit mismatch); 130 interrupted.
Settings: tools/ci/ci_config.json (tools/ci/ci_config.py). Standard library only; Windows and Linux.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ci_config  # noqa: E402  (sibling module; the script runs without an installed package)

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = Path(__file__).resolve().parent / "ci_config.json"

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
# Protocol-bound: environment switches documented in `gh help environment` (no prompts, no notices, no colour).
GH_ENV = {
    "GH_PROMPT_DISABLED": "1",
    "GH_NO_UPDATE_NOTIFIER": "1",
    "NO_COLOR": "1",
    "GH_SPINNER_DISABLED": "1",
}
ENSURE_HINT = "python tools/ci/gh_ci.py ensure-private"


class CommandError(RuntimeError):
    """A child command failed, timed out or could not start."""


class Refused(RuntimeError):
    """A precondition failed before any state change."""


class ToolError(RuntimeError):
    """A step after the public switch failed; the restore path still runs."""


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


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
        self.env = {**os.environ, **GH_ENV}
        self.head_mismatch = False

    # ---- output and child processes -------------------------------------------------------------------------
    def log(self, message: str) -> None:
        print(f"[gh_ci] {message}", file=self.log_stream, flush=True)

    def _exec(self, base: tuple[str, ...], args: list[str], timeout: float | None) -> str:
        argv = [*base, *args]
        try:
            done = subprocess.run(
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
            )
        except FileNotFoundError as exc:
            raise CommandError(f"cannot start {base[0]!r}: not found") from exc
        except subprocess.TimeoutExpired as exc:
            raise CommandError(f"{' '.join(args[:2])}: timed out") from exc
        if done.returncode != 0:
            detail = (done.stderr or done.stdout).strip().splitlines()
            raise CommandError(
                f"{' '.join(args[:2])}: exit {done.returncode}" + (f": {detail[-1]}" if detail else "")
            )
        return done.stdout + done.stderr

    def gh(self, *args: str, timeout: float | None = None) -> str:
        return self._exec(self.cfg.gh_command, list(args), timeout)

    def git(self, *args: str) -> str:
        return self._exec(self.cfg.git_command, list(args), None)

    def gh_json(self, *args: str, timeout: float | None = None) -> Any:
        out = self._exec(self.cfg.gh_command, list(args), timeout)
        try:
            return json.loads(out)
        except ValueError as exc:
            raise CommandError(f"{' '.join(args[:2])}: output is not JSON") from exc

    # ---- GitHub queries -------------------------------------------------------------------------------------
    def repo_info(self, target: str | None = None, timeout: float | None = None) -> tuple[str, str]:
        args = ["repo", "view", *([target] if target else []), "--json", "nameWithOwner,visibility"]
        data = self.gh_json(*args, timeout=timeout)
        name, visibility = data.get("nameWithOwner"), data.get("visibility")
        if not isinstance(name, str) or not isinstance(visibility, str):
            raise CommandError("repo view: nameWithOwner or visibility missing")
        # GraphQL returns the enum in upper case (PRIVATE, PUBLIC); `gh repo edit` takes lower case.
        return name, visibility.lower()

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
        data = self.gh_json(
            "run", "view", str(run_id), "-R", repo,
            "--json", "databaseId,status,conclusion,displayTitle,headSha,event",
        )  # fmt: skip
        if not isinstance(data, dict):
            raise CommandError("run view: expected a JSON object")
        return data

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

    # ---- state file and lock -------------------------------------------------------------------------------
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

    def acquire_lock(self, break_stale: bool) -> None:
        path = self.cfg.lock_file
        path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    age = time.time() - path.stat().st_mtime
                except FileNotFoundError:
                    continue
                # A PID probe is not portable (os.kill on Windows terminates), so staleness is judged by age only.
                if break_stale and age > self.cfg.stale_lock_seconds:
                    self.log(f"breaking stale lock ({age:.0f} s old)")
                    path.unlink(missing_ok=True)
                    continue
                raise Refused(
                    f"another gh_ci invocation holds {path.name} ({age:.0f} s old); "
                    "use --break-stale-lock only when no gh_ci process is running and the lock is older "
                    "than stale_lock_seconds"
                ) from None
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"pid": os.getpid(), "created": now_iso()}, handle)
            return
        raise Refused(f"cannot acquire {path.name}")

    def release_lock(self) -> None:
        self.cfg.lock_file.unlink(missing_ok=True)

    # ---- run ---------------------------------------------------------------------------------------------------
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
            if self.cfg.forbidden_tracked_paths:
                tracked = self.git("ls-files", "--", *self.cfg.forbidden_tracked_paths).strip()
                if tracked:
                    raise Refused("tracked files under forbidden_tracked_paths would become public")
            try:
                self.gh("auth", "status")
            except CommandError as exc:
                raise Refused(f"gh is not authenticated: {exc}") from exc
            repo, visibility = self.repo_info()
            active = self.unfinished_runs(repo)
        except CommandError as exc:
            raise Refused(f"preflight query failed: {exc}") from exc
        if active:
            ids = ", ".join(str(r.get("databaseId")) for r in active)
            raise Refused(f"workflow run(s) already queued or in progress: {ids}")
        return repo, head, visibility

    def dispatch(self, repo: str, ref: str, nonce: str, head: str) -> int:
        out = self.gh(
            "workflow", "run", self.cfg.workflow_file, "--ref", ref, "-R", repo,
            "-f", f"{self.cfg.correlation_input}={nonce}",
        )  # fmt: skip
        match = RUN_URL.search(out)
        if match:
            run_id = int(match.group(1))
            self.log(f"dispatch returned run {run_id}")
        else:
            run_id = self.find_run(repo, nonce, head)
        view = self.run_view(repo, run_id)
        if view.get("headSha") != head:
            self.head_mismatch = True
            self.log(f"run {run_id} is on commit {view.get('headSha')}, not the checked {head}")
        if nonce not in str(view.get("displayTitle", "")):
            self.log(f"run {run_id} does not show the correlation value in its title")
        return run_id

    def find_run(self, repo: str, nonce: str, head: str) -> int:
        """No run id from the dispatch: match our correlation value on our commit, never "the latest run"."""
        deadline = time.monotonic() + self.cfg.run_appearance_timeout_seconds
        while True:
            runs = self.gh_json(
                "run", "list", "-R", repo, "--workflow", self.cfg.workflow_file,
                "--event", "workflow_dispatch", "--commit", head,
                "--limit", str(self.cfg.run_list_limit), "--json", "databaseId,displayTitle,headSha",
            )  # fmt: skip
            candidates = runs if isinstance(runs, list) else []
            hits = [
                r
                for r in candidates
                if isinstance(r, dict)
                and nonce in str(r.get("displayTitle", ""))
                and r.get("headSha") == head
            ]
            if len(hits) == 1:
                self.log(f"bound run {hits[0]['databaseId']} by correlation value")
                return int(hits[0]["databaseId"])
            if len(hits) > 1:
                raise ToolError("more than one run carries the correlation value")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ToolError("the dispatched run never appeared within run_appearance_timeout_seconds")
            time.sleep(min(self.cfg.poll_interval_seconds, remaining))

    def wait_completed(self, repo: str, run_id: int, limit: float) -> dict[str, Any] | None:
        deadline = time.monotonic() + limit
        while True:
            try:
                view = self.run_view(repo, run_id)
                if view.get("status") == COMPLETED:
                    return view
            except CommandError as exc:
                self.log(f"run {run_id} status read failed: {exc}")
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

    def restore(self, repo: str, own_run: int | None, state: dict[str, Any]) -> bool:
        """Always ends with private + read-back; the state file is cleared only after a verified private."""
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
            if own_run is not None:
                try:
                    unfinished = self.run_view(repo, own_run).get("status") != COMPLETED
                except CommandError:
                    unfinished = True
                if unfinished:
                    self.cancel_run(repo, own_run)
            try:
                others = [r for r in self.unfinished_runs(repo) if r.get("databaseId") != own_run]
            except CommandError as exc:
                others = []
                self.log(f"cannot list unfinished runs: {exc}")
            for run in others:
                self.log(
                    f"run {run.get('databaseId')} ({run.get('workflowName')}) is unfinished and was not "
                    "dispatched by this invocation: not cancelled; switching to private anyway"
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
            f"{gh} repo view {repo} --json nameWithOwner,visibility  (poll until PUBLIC)",
            f"{gh} workflow run {self.cfg.workflow_file} --ref {ref} -R {repo} "
            f"-f {self.cfg.correlation_input}={nonce}",
            f"bind the run id from the dispatch output, else match {nonce} on commit {head}",
            f"{gh} run view <run-id> -R {repo} --json ...  (poll until completed)",
            f"on the wait limit: {gh} run cancel <run-id> -R {repo}",
            f"{gh} run list -R {repo} ...  (report unfinished runs of others; never cancel them)",
            f"{gh} repo edit {repo} --visibility private --accept-visibility-change-consequences",
            f"{gh} repo view {repo} --json nameWithOwner,visibility  (poll until PRIVATE)",
            "clear state file; exit with the run's result",
        ]
        for number, step in enumerate(steps, 1):
            print(f"DRY-RUN {number:2d}: {step}", flush=True)
        return EXIT_OK

    def run(self, ref: str) -> int:
        repo, head, before = self.preflight(ref)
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
            "run_id": None,
            "pid": os.getpid(),
            "started_at": now_iso(),
        }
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
            run_id = self.dispatch(repo, ref, nonce, head)
            state.update(phase="running", run_id=run_id)
            self.write_state(state)
            view = self.wait_completed(repo, run_id, self.cfg.run_wait_timeout_seconds)
            if view is None:
                self.log(f"run {run_id} hit run_wait_timeout_seconds")
                finished = self.cancel_run(repo, run_id)
                result = EXIT_TIMEOUT
            else:
                finished = True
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
            restored = self.restore(repo, None if finished else run_id, state)
        return result if restored else EXIT_RESTORE_FAILED

    def ensure_private(self) -> int:
        state = self.read_state()
        try:
            live_repo, _ = self.repo_info()
        except CommandError as exc:
            self.log(f"cannot read the repository: {exc}")
            return EXIT_ERROR
        target = state.get("repository") if state and isinstance(state.get("repository"), str) else live_repo
        try:
            _, visibility = self.repo_info(target)
        except CommandError as exc:
            self.log(f"cannot read the visibility of {target}: {exc}")
            return EXIT_ERROR
        own = state.get("run_id") if state and isinstance(state.get("run_id"), int) else None
        if self.dry_run:
            print(f"DRY-RUN: visibility {visibility}; state file {'present' if state else 'absent'}")
            if visibility != "private":
                if own is not None:
                    print(f"DRY-RUN: cancel run {own} (dispatched by gh_ci) if unfinished")
                print(f"DRY-RUN: {' '.join(self.cfg.gh_command)} repo edit {target} --visibility private "
                      "--accept-visibility-change-consequences, then read back")  # fmt: skip
            return EXIT_OK
        if visibility == "private":
            if state is not None:
                self.clear_state()
                self.log("repository already private; stale state file cleared")
            else:
                self.log("repository already private")
            return EXIT_OK
        self.log(f"repository is {visibility}: restoring private")
        return EXIT_OK if self.restore(target, own, state or {"repository": target}) else EXIT_RESTORE_FAILED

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
    """SessionStart line: the state file alone suffices (no network); the live check only adds to it."""
    lines: list[str] = []
    if cfg.state_file.exists():
        lines.append(
            f"[ci-visibility] {cfg.state_file.name} exists: a CI visibility window did not close cleanly and "
            f"the repository may be PUBLIC. Run `{ENSURE_HINT}`."
        )
    if shutil.which(cfg.gh_command[0]) is None:
        return "\n".join(lines) or None
    tool = Tool(cfg, root, log=io.StringIO())  # the hook prints only its warning line
    deadline = time.monotonic() + cfg.session_check_timeout_seconds
    try:
        repo, visibility = tool.repo_info(timeout=cfg.session_check_timeout_seconds)
        remaining = deadline - time.monotonic()
        if visibility == "public" and remaining > 0:
            if not tool.unfinished_runs(repo, timeout=remaining):
                lines.append(
                    "[ci-visibility] the repository is PUBLIC and no CI run is in progress. "
                    f"Run `{ENSURE_HINT}`."
                )
    except (CommandError, OSError):
        pass  # the live check is an addition; a failure must not block or delay the session
    return "\n".join(lines) or None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("run", "ensure-private", "status"))
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--break-stale-lock", action="store_true")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        cfg = ci_config.load(args.config, root)
        ref = cfg.ref or ci_config.integration_branch(root)
    except ci_config.ConfigError as exc:
        print(f"[gh_ci] configuration refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    tool = Tool(cfg, root, dry_run=args.dry_run)
    if args.command == "status":
        return tool.status()
    try:
        tool.acquire_lock(args.break_stale_lock)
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
