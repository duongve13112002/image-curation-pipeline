"""TEST DOUBLE (labelled): a fake `gh` and `git` for tools/ci tests. Never a production code path.

Invoked as `python fake_cli.py gh <args>` or `python fake_cli.py git <args>` through the host tool's real
subprocess path (the test configuration sets `gh_command` and `git_command` to this script). The scenario is the
JSON file named by FAKE_CLI_SCENARIO; mutable state (visibility, runs, counters) lives next to it in
`fake-state.json`, and every call is appended to `transcript.jsonl` so tests can assert the exact command order.
Only the subcommands the host tool uses are modelled; anything else exits 64 so an unexpected call is visible.
Output shapes follow gh 2.100.0 (`--json` objects, `visibility` in upper case as GraphQL returns it).
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

SCENARIO = Path(os.environ["FAKE_CLI_SCENARIO"])
STATE = SCENARIO.with_name("fake-state.json")
TRANSCRIPT = SCENARIO.with_name("transcript.jsonl")
REPO = "OWNER/REPO"  # placeholder name; never a real repository
FIRST_RUN_ID = 1001


def load() -> tuple[dict, dict]:
    scenario = json.loads(SCENARIO.read_text(encoding="utf-8"))
    if STATE.exists():
        state = json.loads(STATE.read_text(encoding="utf-8"))
    else:
        state = {
            "visibility": scenario.get("visibility", "private"),
            "stale_reads": 0,
            "stale_value": None,
            "counts": {},
            "runs": {str(r["databaseId"]): r for r in scenario.get("foreign_runs", [])},
            "list_calls": 0,
        }
    return scenario, state


def save(state: dict) -> None:
    STATE.write_text(json.dumps(state), encoding="utf-8")


def bump(state: dict, key: str) -> int:
    state["counts"][key] = state["counts"].get(key, 0) + 1
    return state["counts"][key]


def option(args: list[str], *names: str) -> str | None:
    for i, arg in enumerate(args):
        if arg in names and i + 1 < len(args):
            return args[i + 1]
    return None


def fields(args: list[str], record: dict) -> dict:
    wanted = (option(args, "--json") or "").split(",")
    return {k: record.get(k) for k in wanted if k}


def fail_now(scenario: dict, state: dict, key: str) -> bool:
    """`fail.<key>`: "always", or an int = number of first calls that fail."""
    rule = scenario.get("fail", {}).get(key)
    count = bump(state, key)
    return rule == "always" or (isinstance(rule, int) and count <= rule)


def hang_if_asked(scenario: dict, state: dict, key: str) -> None:
    """`hang: {"key": K, "call": n}`: the n-th call of K records this PID in hang.pid and sleeps, so a test can
    kill the host tool at that exact step (and then this process, by the recorded PID)."""
    rule = scenario.get("hang")
    if not rule or rule.get("key") != key:
        return
    if bump(state, f"hang_{key}") == rule.get("call", 1):
        save(state)
        SCENARIO.with_name("hang.pid").write_text(str(os.getpid()), encoding="utf-8")
        time.sleep(rule.get("seconds", 60))


def gh(args: list[str], scenario: dict, state: dict) -> int:
    delay = scenario.get("delay_seconds", {}).get(" ".join(args[:2]))
    if delay:
        time.sleep(delay)
    if args[:2] == ["repo", "edit"]:
        hang_if_asked(scenario, state, f"edit_{option(args, '--visibility')}")
    elif args[:2] == ["workflow", "run"]:
        hang_if_asked(scenario, state, "dispatch")
    elif args[:2] == ["run", "view"]:
        hang_if_asked(scenario, state, "run_view")
    elif args[:2] == ["auth", "status"]:
        hang_if_asked(scenario, state, "auth")
    if args[:2] == ["auth", "status"]:
        return 0 if scenario.get("auth_ok", True) else 1
    if args[:2] == ["repo", "view"]:
        if fail_now(scenario, state, "repo_view"):
            print("HTTP 502", file=sys.stderr)
            return 1
        visibility = state["visibility"]
        if state["stale_reads"] > 0:
            state["stale_reads"] -= 1
            visibility = state["stale_value"]
        record = {
            "nameWithOwner": REPO,
            "visibility": visibility.upper(),
            "url": scenario.get("gh_url", f"https://github.com/{REPO}"),
        }
        print(json.dumps(fields(args, record)))
        return 0
    if args[:2] == ["repo", "edit"]:
        target = option(args, "--visibility")
        if "--accept-visibility-change-consequences" not in args or target is None:
            return 64
        if fail_now(scenario, state, f"edit_{target}"):
            print("HTTP 500: edit failed", file=sys.stderr)
            return 1
        state["stale_value"] = state["visibility"]
        state["stale_reads"] = scenario.get("stale_reads", 0)
        state["visibility"] = target
        return 0
    if args[:2] == ["workflow", "run"]:
        if fail_now(scenario, state, "dispatch"):
            print("HTTP 422: workflow does not have workflow_dispatch trigger", file=sys.stderr)
            return 1
        raw = option(args, "-f")
        value = raw.split("=", 1)[1] if raw and "=" in raw else ""
        run_id = FIRST_RUN_ID + len([r for r in state["runs"].values() if r.get("ours")])
        state["runs"][str(run_id)] = {
            "databaseId": run_id,
            "displayTitle": f"CI {value}",
            "headSha": scenario.get("run_head_sha", scenario.get("remote_sha")),
            "event": "workflow_dispatch",
            "status": "queued",
            "conclusion": "",
            "views": 0,
            "ours": True,
            "argv": args,
        }
        if scenario.get("dispatch_fails_after_create"):
            print("HTTP 502 after the run was created", file=sys.stderr)
            return 1
        if scenario.get("dispatch_prints_url", True):
            print(f"https://github.com/{REPO}/actions/runs/{run_id}")
        return 0
    if args[:2] == ["run", "list"]:
        if fail_now(scenario, state, "run_list"):
            print("failed to list runs: HTTP 500: Internal Server Error", file=sys.stderr)
            return 1
        state["list_calls"] += 1
        commit = option(args, "--commit", "-c")
        runs = []
        for run in state["runs"].values():
            if run.get("ours"):
                appear = scenario.get("run_appears_after_lists", 0)
                if appear < 0 or state["list_calls"] <= appear:
                    continue
            if commit and run.get("headSha") != commit:
                continue
            runs.append(fields(args, run))
        print(json.dumps(runs))
        return 0
    if args[:2] == ["run", "view"]:
        view_call = bump(state, "run_view_calls")
        if view_call == scenario.get("net_error_at_view"):
            print("error connecting to api.github.com", file=sys.stderr)
            return 1
        if fail_now(scenario, state, "run_view_404"):
            print(
                f"failed to get run: HTTP 404: Not Found (https://api.github.com/repos/{REPO}/actions/runs/{args[2]}?exclude_pull_requests=true)",
                file=sys.stderr,
            )
            return 1
        if fail_now(scenario, state, "run_view_500"):
            print("failed to get run: HTTP 500: Internal Server Error", file=sys.stderr)
            return 1
        run = state["runs"].get(args[2])
        if run is None:
            return 1
        run["views"] += 1
        if run["status"] != "completed" and not scenario.get("run_never_completes", False):
            if run["views"] >= scenario.get("run_completes_after_views", 1):
                run["status"] = "completed"
                run["conclusion"] = scenario.get("run_conclusion", "success")
            else:
                run["status"] = "in_progress"
        record = dict(run)
        if scenario.get("title_missing_first_view") and run["views"] == 1:
            record["displayTitle"] = "CI"
        if scenario.get("title_always_missing"):
            record["displayTitle"] = "CI"
        print(json.dumps(fields(args, record)))
        return 0
    if args[:2] == ["run", "cancel"]:
        run = state["runs"].get(args[2])
        if run is None:
            return 1
        run["cancel_requested"] = True
        if scenario.get("cancel_completes", True):
            run["status"] = "completed"
            run["conclusion"] = "cancelled"
        return 0
    return 64


def git(args: list[str], scenario: dict) -> int:
    if args[:2] == ["status", "--porcelain"]:
        sys.stdout.write(scenario.get("porcelain", ""))
        return 0
    if args[:2] == ["rev-parse", "HEAD"]:
        print(scenario["head_sha"])
        return 0
    if args[:2] == ["rev-parse", "--is-shallow-repository"]:
        print(scenario.get("shallow", "false"))
        return 0
    if args[:3] == ["rev-parse", "--git-path", "info/grafts"]:
        print(scenario.get("grafts_path", ".git/info/grafts"))
        return 0
    if args[:1] == ["ls-remote"]:
        sha = scenario.get("remote_sha")
        if sha:
            ref = "refs/heads/main" if "--heads" in args else args[-1]
            print(f"{sha}\t{ref}")
        return 0
    if args[:2] == ["cat-file", "-e"]:
        return 1 if scenario.get("missing_remote_object") else 0
    if args[:2] == ["ls-files", "--"]:
        for path in scenario.get("tracked_forbidden", []):
            print(path)
        return 0
    if args[:3] == ["remote", "get-url", args[2] if len(args) > 2 else ""]:
        print(scenario.get("remote_url", f"https://github.com/{REPO}.git"))
        return 0
    if args[:2] == ["log", "--all"]:
        for sha in scenario.get("history_forbidden", []):
            print(sha)
        return 0
    return 64


def main() -> int:
    tool, args = sys.argv[1], sys.argv[2:]
    scenario, state = load()
    with TRANSCRIPT.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"tool": tool, "argv": args}) + "\n")
    code = gh(args, scenario, state) if tool == "gh" else git(args, scenario)
    save(state)
    return code


if __name__ == "__main__":
    sys.exit(main())
