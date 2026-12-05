"""Host tool flows through the real subprocess path against the labelled fake `gh`/`git` (fake_cli.py)."""

from __future__ import annotations

import json
import os
import subprocess
import time
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from ci_helpers import HEAD, OTHER, Env

import ci_config
import gh_ci

Make = Callable[..., Env]


def run(env: Env, *extra: str, command: str = "run") -> int:
    return gh_ci.main([command, "--config", str(env.config), "--root", str(env.root), *extra])


def assert_private_and_clean(env: Env) -> None:
    assert env.fake_state()["visibility"] == "private"
    assert env.edits()[-1] == "private"
    assert not env.state_file().exists()
    assert not env.lock_file().exists()


def cancelled_ids(env: Env) -> list[str]:
    return [c[2] for c in env.gh_calls() if c[:2] == ["run", "cancel"]]


@pytest.mark.parametrize("key", ["gitleaks_pins", "gitleaks_ignore_path", "gitleaks_ignore_sha256"])
def test_private_recovery_ignores_invalid_scan_config(make_env: Make, key: str) -> None:
    env = make_env({"visibility": "public"}, **{key: None})
    assert run(env, command="ensure-private") == gh_ci.EXIT_OK
    assert env.edits() == ["private"]
    assert run(env) == gh_ci.EXIT_REFUSED


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ({}, gh_ci.EXIT_OK),
        (
            {"gitleaks_report": '[{"File":"file","Commit":"commit","RuleID":"rule","Secret":"hidden"}]'},
            gh_ci.EXIT_REFUSED,
        ),
        ({"gitleaks_exit": 2}, gh_ci.EXIT_REFUSED),
        ({"gitleaks_report": "not json"}, gh_ci.EXIT_REFUSED),
    ],
)
def test_gitleaks_subprocess_gate(
    make_env: Make, scenario: dict[str, Any], expected: int, capsys: pytest.CaptureFixture[str]
) -> None:
    env = make_env(scenario)
    assert run(env) == expected
    assert ("public" in env.edits()) == (expected == gh_ci.EXIT_OK)
    assert not list((env.root / ".tmp").glob("gitleaks-*"))
    assert "hidden" not in capsys.readouterr().err


@pytest.mark.parametrize("fault", ["run_view_404", "run_view_500"])
def test_transient_view_error_recovers(make_env: Make, fault: str) -> None:
    env = make_env({"fail": {fault: 1}})
    assert run(env) == gh_ci.EXIT_OK
    assert_private_and_clean(env)


def test_persistent_404_restores_private_and_retains_state(make_env: Make) -> None:
    env = make_env({"fail": {"run_view_404": "always"}}, run_view_retry_limit=2)
    assert run(env) != gh_ci.EXIT_OK
    assert env.fake_state()["visibility"] == "private"
    assert env.state_file().exists()
    assert not cancelled_ids(env)


def test_unconfirmed_cancel_restores_private_and_retains_state(make_env: Make) -> None:
    env = make_env(
        {"run_never_completes": True, "cancel_completes": False},
        run_wait_timeout_seconds=2,
        cancel_wait_timeout_seconds=2,
    )
    assert run(env) != gh_ci.EXIT_OK
    assert env.fake_state()["visibility"] == "private"
    assert env.state_file().exists()


def test_retry_limit_override_changes_effect(make_env: Make) -> None:
    env = make_env({"fail": {"run_view_404": 2}}, run_view_retry_limit=3)
    assert run(env) == gh_ci.EXIT_OK
    assert_private_and_clean(env)


def test_connection_error_during_poll_does_not_cancel(make_env: Make) -> None:
    # five fake `gh` polls take about 4 s on Windows, so the 5 s default wait flakes under load
    env = make_env({"net_error_at_view": 3, "run_completes_after_views": 5}, run_wait_timeout_seconds=30)
    assert run(env) == gh_ci.EXIT_OK
    assert not cancelled_ids(env)
    assert_private_and_clean(env)


@pytest.mark.parametrize(
    "scenario,warn", [({"title_missing_first_view": True}, False), ({"title_always_missing": True}, True)]
)
def test_title_checked_at_completion(
    make_env: Make, capsys: pytest.CaptureFixture[str], scenario: dict[str, Any], warn: bool
) -> None:
    env = make_env({**scenario, "run_completes_after_views": 2})
    assert run(env) == gh_ci.EXIT_OK
    assert ("does not show the correlation value" in capsys.readouterr().err) is warn


def test_retry_uses_overridden_poll_interval(make_env: Make, monkeypatch: pytest.MonkeyPatch) -> None:
    env = make_env(poll_interval_seconds=0.25)
    tool = gh_ci.Tool(ci_config.load(env.config, env.root), env.root)
    calls = iter([gh_ci.CommandError("HTTP 500"), {"status": "completed"}])
    sleeps: list[float] = []

    def reply(*args: object, **kwargs: object) -> object:
        result = next(calls)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(tool, "gh_json", reply)
    monkeypatch.setattr(time, "sleep", sleeps.append)
    assert tool.run_view("owner/repo", 1)["status"] == "completed"
    assert sleeps == [0.25]


@pytest.mark.parametrize("returncode,stdout", [(0, "not json"), (1, "")])
def test_json_error_preserves_bounded_stderr(
    make_env: Make, monkeypatch: pytest.MonkeyPatch, returncode: int, stdout: str
) -> None:
    env = make_env(diagnostic_limit=24)
    tool = gh_ci.Tool(ci_config.load(env.config, env.root), env.root)
    stderr = "diagnostic " + "x" * 30
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: types.SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr),
    )
    with pytest.raises(gh_ci.CommandError) as error:
        tool.gh_json("run", "view")
    assert stderr[:24] in str(error.value)
    assert stderr not in str(error.value)


def test_json_success_reports_bounded_stderr(
    make_env: Make, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env = make_env()
    tool = gh_ci.Tool(ci_config.load(env.config, env.root), env.root)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **k: types.SimpleNamespace(returncode=0, stdout='{"ok": true}', stderr="warning"),
    )
    assert tool.gh_json("run", "view") == {"ok": True}
    assert "warning" in capsys.readouterr().err


# ---- happy path and binding ---------------------------------------------------------------------------------
def test_green_run_ends_private_with_exit_zero(make_env: Make, capsys: pytest.CaptureFixture[str]) -> None:
    # Generous limit: the run completes on the third view, and a slow runner must not cancel it first.
    env = make_env({"run_completes_after_views": 3}, run_wait_timeout_seconds=30)
    assert run(env) == gh_ci.EXIT_OK
    assert_private_and_clean(env)
    assert env.edits() == ["public", "private"]
    dispatch = next(c for c in env.gh_calls() if c[:2] == ["workflow", "run"])
    assert dispatch[2:5] == ["ci.yml", "--ref", "main"]  # ref null -> git.integration_branch
    assert dispatch[-2] == "-f" and dispatch[-1].startswith("correlation_id=")
    order = [" ".join(c[:2]) for c in env.gh_calls()]
    assert order.index("auth status") < order.index("repo edit") < order.index("workflow run")
    assert "repository is private (verified by read-back)" in capsys.readouterr().err


def test_run_bound_by_correlation_when_dispatch_prints_no_url(make_env: Make) -> None:
    foreign_done = {
        "databaseId": 77,
        "displayTitle": "CI someone-else",
        "headSha": HEAD,
        "status": "completed",
        "conclusion": "success",
    }
    # The run appears on the third list call (the preflight made the first): the lookup limit must outlast
    # three subprocess calls on a slow runner.
    env = make_env(
        {"dispatch_prints_url": False, "run_appears_after_lists": 2, "foreign_runs": [foreign_done]},
        run_appearance_timeout_seconds=30,
    )
    assert run(env) == gh_ci.EXIT_OK
    views = [c for c in env.gh_calls() if c[:2] == ["run", "view"]]
    assert views and all(c[2] == "1001" for c in views)  # never the other run on the same commit
    lists = [c for c in env.gh_calls() if c[:2] == ["run", "list"] and "--commit" in c]
    assert lists and all(c[c.index("--commit") + 1] == HEAD for c in lists)
    assert_private_and_clean(env)


def test_run_that_never_appears_ends_private(make_env: Make) -> None:
    env = make_env(
        {"dispatch_prints_url": False, "run_appears_after_lists": -1}, run_appearance_timeout_seconds=2
    )
    assert run(env) == gh_ci.EXIT_ERROR
    assert_private_and_clean(env)


def test_head_mismatch_is_an_error_even_when_green(make_env: Make) -> None:
    env = make_env({"run_head_sha": OTHER})
    assert run(env) == gh_ci.EXIT_ERROR
    assert_private_and_clean(env)


# ---- preflight refusals: nothing changes ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "scenario",
    [
        {"porcelain": " M file.py\n"},
        {"remote_sha": OTHER},
        {"remote_sha": ""},
        {"tracked_forbidden": [".secrets/key.txt"]},
        {"auth_ok": False},
        {"foreign_runs": [{"databaseId": 5, "status": "queued", "headSha": OTHER}]},
        {"foreign_runs": [{"databaseId": 6, "status": "in_progress", "headSha": OTHER}]},
        {"fail": {"repo_view": "always"}},
    ],
    ids=[
        "dirty",
        "unpushed",
        "no-remote-branch",
        "tracked-secret",
        "auth",
        "queued",
        "in-progress",
        "gh-down",
    ],
)
def test_preflight_refuses_without_any_change(make_env: Make, scenario: dict[str, Any]) -> None:
    env = make_env(scenario)
    assert run(env) == gh_ci.EXIT_REFUSED
    assert env.edits() == []
    assert not any(c[:2] == ["workflow", "run"] for c in env.gh_calls())
    assert not env.state_file().exists() and not env.lock_file().exists()


# ---- failure paths after the switch ---------------------------------------------------------------------------
def test_public_switch_failure_still_ends_private(make_env: Make) -> None:
    env = make_env({"fail": {"edit_public": "always"}})
    assert run(env) == gh_ci.EXIT_ERROR
    assert env.edits() == ["public", "private"]
    assert_private_and_clean(env)
    assert not any(c[:2] == ["workflow", "run"] for c in env.gh_calls())


def test_stale_read_back_is_not_a_failure(make_env: Make) -> None:
    # Generous poll limit: the loop ends on the third read, and parallel workers slow each subprocess.
    env = make_env({"stale_reads": 2}, visibility_poll_timeout_seconds=30)
    assert run(env) == gh_ci.EXIT_OK
    assert env.edits() == ["public", "private"]  # one switch each, no retry for a stale read
    assert_private_and_clean(env)


def test_public_read_back_that_never_flips_is_an_error(make_env: Make) -> None:
    env = make_env({"stale_reads": 10_000})
    assert run(
        env,
    ) in (gh_ci.EXIT_ERROR, gh_ci.EXIT_RESTORE_FAILED)
    assert not any(c[:2] == ["workflow", "run"] for c in env.gh_calls())


def test_dispatch_failure_after_switch_ends_private(make_env: Make) -> None:
    env = make_env({"fail": {"dispatch": "always"}}, run_appearance_timeout_seconds=2)
    assert run(env) == gh_ci.EXIT_ERROR
    assert_private_and_clean(env)


def test_failed_run_exits_one_and_ends_private(make_env: Make) -> None:
    env = make_env({"run_conclusion": "failure", "run_completes_after_views": 2})
    assert run(env) == gh_ci.EXIT_RUN_FAILED
    assert_private_and_clean(env)


def test_wait_limit_cancels_exactly_our_run_then_private(make_env: Make) -> None:
    foreign = {"databaseId": 900, "status": "completed", "headSha": OTHER}
    env = make_env({"run_never_completes": True, "foreign_runs": [foreign]})
    assert run(env) == gh_ci.EXIT_TIMEOUT
    assert cancelled_ids(env) == ["1001"]
    assert env.fake_state()["runs"]["1001"]["conclusion"] == "cancelled"
    assert_private_and_clean(env)


def test_cancel_that_never_finishes_keeps_state(make_env: Make) -> None:
    env = make_env(
        {"run_never_completes": True, "cancel_completes": False},
        run_wait_timeout_seconds=2,
        cancel_wait_timeout_seconds=2,
    )
    assert run(env) == gh_ci.EXIT_TIMEOUT
    assert "1001" in cancelled_ids(env)
    assert env.fake_state()["visibility"] == "private" and env.state_file().exists()


def test_foreign_unfinished_run_is_reported_not_cancelled(
    make_env: Make, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env = make_env({"run_completes_after_views": 2})
    # The foreign run starts after the preflight: inject it when our dispatch happens.
    original = gh_ci.Tool.dispatch

    def dispatch_then_foreign(self: gh_ci.Tool, *args: Any) -> int:
        run_id = original(self, *args)
        state = env.fake_state()
        state["runs"]["555"] = {"databaseId": 555, "status": "in_progress", "headSha": OTHER, "views": 0}
        (env.root / "fake-state.json").write_text(json.dumps(state), encoding="utf-8")
        return run_id

    monkeypatch.setattr(gh_ci.Tool, "dispatch", dispatch_then_foreign)
    assert run(env) == gh_ci.EXIT_OK
    assert "555" not in cancelled_ids(env)
    assert "run 555" in capsys.readouterr().err
    assert_private_and_clean(env)


def test_interrupt_during_wait_cancels_our_run_and_ends_private(
    make_env: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The interrupt ends the wait; the generous limit only bounds a broken run, so a slow runner cannot time the
    # run out before the first completion-poll sleep.
    env = make_env({"run_never_completes": True}, run_wait_timeout_seconds=30)
    real_sleep = time.sleep
    fired: list[int] = []

    def run_is_bound_and_polled() -> bool:
        # State, not call order: the tool wrote phase "running" with the run id when the dispatch bound the run,
        # so the next sleep it makes is the completion poll. Earlier sleeps (visibility read-back, run lookup)
        # see no run id; the restore phase is "restoring".
        try:
            state = json.loads(env.state_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return cast(bool, state.get("phase") == "running" and state.get("run_id") == 1001)

    def interrupting_sleep(seconds: float) -> None:
        if not fired and run_is_bound_and_polled():
            fired.append(1)
            raise KeyboardInterrupt
        real_sleep(seconds)

    # `gh_ci.time` is the process-wide `time` module and POSIX `subprocess` sleeps through it while it waits for
    # a child, so patch only the name `gh_ci` uses: a namespace with its own `sleep`.
    patched_time = types.SimpleNamespace(monotonic=time.monotonic, sleep=interrupting_sleep)
    monkeypatch.setattr(gh_ci, "time", patched_time)
    assert run(env) == gh_ci.EXIT_INTERRUPTED
    assert fired == [1]
    assert cancelled_ids(env) == ["1001"]
    assert_private_and_clean(env)


def test_private_switch_fails_once_then_succeeds(make_env: Make) -> None:
    env = make_env({"fail": {"edit_private": 1}})
    assert run(env) == gh_ci.EXIT_OK
    assert env.edits() == ["public", "private", "private"]
    assert_private_and_clean(env)


def test_private_switch_fails_every_retry_is_loud_and_keeps_state(
    make_env: Make, capsys: pytest.CaptureFixture[str]
) -> None:
    env = make_env({"fail": {"edit_private": "always"}}, restore_retries=4)
    assert run(env) == gh_ci.EXIT_RESTORE_FAILED
    assert env.edits().count("private") == 4  # restore_retries
    state = json.loads(env.state_file().read_text(encoding="utf-8"))
    assert state["phase"] == "restore-failed" and state["run_id"] == 1001
    assert "RESTORE FAILED" in capsys.readouterr().err
    assert not env.lock_file().exists()


def test_slow_gh_call_is_bounded_by_command_timeout(make_env: Make) -> None:
    env = make_env({"delay_seconds": {"auth status": 20}}, command_timeout_seconds=1)
    started = time.monotonic()
    assert run(env) == gh_ci.EXIT_REFUSED
    assert time.monotonic() - started < 15  # the delay is 20 s: only the timeout can end it sooner


# ---- lock ----------------------------------------------------------------------------------------------------
def test_lock_of_a_live_holder_is_never_broken(make_env: Make, capsys: pytest.CaptureFixture[str]) -> None:
    env = make_env({"visibility": "public"})
    env.lock_file().parent.mkdir(parents=True)
    me = os.getpid()  # this test process is the live holder
    live = json.dumps({"pid": me, "created": gh_ci.identity().own_start(me), "command": "run"})
    env.lock_file().write_text(live, encoding="utf-8")
    assert run(env, command="ensure-private") == gh_ci.EXIT_REFUSED
    assert run(env, "--assume-lock-holder-gone", command="ensure-private") == gh_ci.EXIT_REFUSED
    assert run(env) == gh_ci.EXIT_REFUSED
    assert env.gh_calls() == [] and env.lock_file().read_text(encoding="utf-8") == live
    assert "never broken" in capsys.readouterr().err


def test_unidentifiable_lock_needs_the_explicit_flag(
    make_env: Make, capsys: pytest.CaptureFixture[str]
) -> None:
    env = make_env()
    env.lock_file().parent.mkdir(parents=True)
    env.lock_file().write_text("{}", encoding="utf-8")  # damaged: no PID
    assert run(env) == gh_ci.EXIT_REFUSED
    assert "gh_ci.py run --assume-lock-holder-gone" in capsys.readouterr().err
    assert env.gh_calls() == [] and env.lock_file().exists()
    assert run(env, "--assume-lock-holder-gone") == gh_ci.EXIT_OK
    assert_private_and_clean(env)


def test_lock_of_a_reused_pid_is_a_leftover(make_env: Make) -> None:
    env = make_env()
    env.lock_file().parent.mkdir(parents=True)
    # This PID is alive, but with another creation time it is not the process that wrote the lock.
    env.lock_file().write_text(json.dumps({"pid": os.getpid(), "created": 1000.0}), encoding="utf-8")
    assert run(env) == gh_ci.EXIT_OK
    assert_private_and_clean(env)


# ---- configuration overrides reach the commands ----------------------------------------------------------------
def test_overrides_reach_the_command_lines(make_env: Make) -> None:
    env = make_env(
        {"run_never_completes": False},
        git_remote="upstream",
        workflow_file="other.yml",
        ref="release",
        correlation_input="nonce",
        forbidden_tracked_paths=["private-dir"],
        run_list_limit=7,
        state_file="var/state.json",
        lock_file="var/lock",
    )
    assert run(env) == gh_ci.EXIT_OK
    git_calls = [e["argv"] for e in env.transcript() if e["tool"] == "git"]
    assert ["ls-remote", "upstream", "refs/heads/release"] in git_calls
    assert ["ls-files", "--", "private-dir"] in git_calls
    dispatch = next(c for c in env.gh_calls() if c[:2] == ["workflow", "run"])
    assert dispatch[2:5] == ["other.yml", "--ref", "release"] and dispatch[-1].startswith("nonce=")
    listing = next(c for c in env.gh_calls() if c[:2] == ["run", "list"])
    assert listing[listing.index("--limit") + 1] == "7"
    assert not (env.root / "var" / "state.json").exists() and not (env.root / "var" / "lock").exists()


def test_state_file_override_holds_the_failed_restore(make_env: Make) -> None:
    env = make_env({"fail": {"edit_private": "always"}}, state_file="var/state.json", restore_retries=1)
    assert run(env) == gh_ci.EXIT_RESTORE_FAILED
    assert (env.root / "var" / "state.json").exists() and not env.state_file().exists()


def test_wait_timeout_override_changes_when_the_run_is_cancelled(make_env: Make) -> None:
    env = make_env({"run_completes_after_views": 30}, run_wait_timeout_seconds=60, poll_interval_seconds=0.01)
    assert run(env) == gh_ci.EXIT_OK  # 30 polls fit in 60 s; the 0.5 s default would cancel
    assert cancelled_ids(env) == []


def test_refused_configuration_changes_nothing(make_env: Make) -> None:
    env = make_env(poll_interval_seconds=-1)
    assert run(env) == gh_ci.EXIT_REFUSED
    assert env.transcript() == []


# ---- dry run, ensure-private, status --------------------------------------------------------------------------
def test_dry_run_prints_the_plan_ending_private(make_env: Make, capsys: pytest.CaptureFixture[str]) -> None:
    env = make_env()
    assert run(env, "--dry-run") == gh_ci.EXIT_OK
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("DRY-RUN")]
    assert "--visibility public" in lines[1] and "--visibility private" in lines[-3]
    assert "PRIVATE" in lines[-2] and lines[-1].endswith("exit with the run's result")
    assert env.edits() == [] and not any(c[:2] == ["workflow", "run"] for c in env.gh_calls())
    assert not env.state_file().exists()


def test_ensure_private_restores_leftover_state_and_cancels_our_run(make_env: Make) -> None:
    env = make_env({"visibility": "public", "run_never_completes": True})
    env.state_file().parent.mkdir(parents=True)
    env.state_file().write_text(json.dumps({"repository": "OWNER/REPO", "run_id": 1001}), encoding="utf-8")
    state_path = env.root / "fake-state.json"
    state_path.write_text(
        json.dumps(
            {
                "visibility": "public",
                "stale_reads": 0,
                "stale_value": None,
                "counts": {},
                "list_calls": 0,
                "runs": {"1001": {"databaseId": 1001, "status": "in_progress", "views": 0, "ours": True}},
            }
        ),
        encoding="utf-8",
    )
    assert run(env, command="ensure-private") == gh_ci.EXIT_OK
    assert cancelled_ids(env) == ["1001"]
    assert_private_and_clean(env)


def test_ensure_private_without_state_never_cancels_foreign_runs(make_env: Make) -> None:
    env = make_env(
        {
            "visibility": "public",
            "foreign_runs": [{"databaseId": 42, "status": "in_progress", "headSha": OTHER}],
        }
    )
    assert run(env, command="ensure-private") == gh_ci.EXIT_OK
    assert cancelled_ids(env) == []
    assert_private_and_clean(env)


def test_ensure_private_when_state_corrupt_and_no_runs_clears_it(make_env: Make) -> None:
    env = make_env()
    env.state_file().parent.mkdir(parents=True)
    env.state_file().write_text("{not json", encoding="utf-8")
    assert run(env, command="ensure-private") == gh_ci.EXIT_OK
    assert env.edits() == [] and not env.state_file().exists()


def test_ensure_private_absent_run_reports_error_after_restoring(make_env: Make) -> None:
    env = make_env({"visibility": "public"}, run_appearance_timeout_seconds=2)
    env.state_file().parent.mkdir(parents=True)
    env.state_file().write_text(
        json.dumps({"dispatched": True, "correlation": "n", "head_sha": HEAD}), encoding="utf-8"
    )
    assert run(env, command="ensure-private") == gh_ci.EXIT_ERROR
    assert_private_and_clean(env)


@pytest.mark.parametrize("active", [False, True])
def test_corrupt_public_state_checks_unfinished_runs(make_env: Make, active: bool) -> None:
    runs = [{"databaseId": 42, "status": "in_progress"}] if active else []
    env = make_env({"visibility": "public", "foreign_runs": runs})
    env.state_file().parent.mkdir(parents=True)
    env.state_file().write_text("{bad", encoding="utf-8")
    assert run(env, command="ensure-private") == (gh_ci.EXIT_RESTORE_FAILED if active else gh_ci.EXIT_OK)
    assert env.fake_state()["visibility"] == ("public" if active else "private")
    assert env.state_file().exists() is active
    assert not cancelled_ids(env)


@pytest.mark.parametrize("status", ["completed", "in_progress", "unknown"])
def test_already_private_checks_owned_run_without_cancelling(
    make_env: Make, capsys: pytest.CaptureFixture[str], status: str
) -> None:
    scenario = {
        "visibility": "private",
        "run_never_completes": True,
        "foreign_runs": [{"databaseId": 1001, "status": status, "views": 0}],
    }
    if status == "unknown":
        scenario["fail"] = {"run_view_404": "always"}
    env = make_env(scenario)
    env.state_file().parent.mkdir(parents=True)
    env.state_file().write_text(json.dumps({"dispatched": True, "run_id": 1001}), encoding="utf-8")
    assert run(env, command="ensure-private") == (
        gh_ci.EXIT_OK if status == "completed" else gh_ci.EXIT_RESTORE_FAILED
    )
    assert not cancelled_ids(env) and env.state_file().exists() is (status != "completed")
    output = capsys.readouterr().err
    if status == "in_progress":
        assert "run 1001" in output and "after it ends" in output


def test_already_private_finds_completed_run_by_correlation(make_env: Make) -> None:
    env = make_env(
        {
            "foreign_runs": [
                {
                    "databaseId": 1001,
                    "status": "completed",
                    "views": 0,
                    "displayTitle": "CI nonce",
                    "headSha": HEAD,
                }
            ]
        }
    )
    env.state_file().parent.mkdir(parents=True)
    env.state_file().write_text(
        json.dumps({"dispatched": True, "correlation": "nonce", "head_sha": HEAD}), encoding="utf-8"
    )
    assert run(env, command="ensure-private") == gh_ci.EXIT_OK
    assert not env.state_file().exists() and not cancelled_ids(env)


PRIVATE_NO_RUN = {"visibility": "private", "dispatch_prints_url": False, "run_appears_after_lists": -1}


@pytest.mark.parametrize(
    "state",
    [
        {"dispatched": True, "no_run": True, "correlation": "n", "head_sha": HEAD},
        {"dispatched": True, "correlation": "n", "head_sha": HEAD},
    ],
    ids=["no-run-recorded", "zero-hit-lookup"],
)
def test_already_private_state_of_a_run_that_never_appeared_is_cleared(
    make_env: Make, state: dict[str, Any]
) -> None:
    """F8: the private path reads "no run" like the public path: state cleared, error exit, nothing cancelled."""
    env = make_env(PRIVATE_NO_RUN, run_appearance_timeout_seconds=2)
    env.state_file().parent.mkdir(parents=True)
    env.state_file().write_text(json.dumps(state), encoding="utf-8")
    assert run(env, command="ensure-private") == gh_ci.EXIT_ERROR
    assert not env.state_file().exists() and not cancelled_ids(env) and env.edits() == []


def test_already_private_lookup_error_keeps_the_state(make_env: Make) -> None:
    """A lookup that failed is not a zero-hit lookup: the state stays."""
    env = make_env({**PRIVATE_NO_RUN, "fail": {"run_list": "always"}}, run_appearance_timeout_seconds=2)
    env.state_file().parent.mkdir(parents=True)
    env.state_file().write_text(
        json.dumps({"dispatched": True, "correlation": "n", "head_sha": HEAD}), encoding="utf-8"
    )
    assert run(env, command="ensure-private") == gh_ci.EXIT_RESTORE_FAILED
    assert env.state_file().exists() and not cancelled_ids(env)


def test_already_private_unknown_run_identity_keeps_the_state(make_env: Make) -> None:
    """F9: dispatched but no run id and no correlation value: nothing can be looked up, so nothing is cleared."""
    env = make_env({"visibility": "private"})
    env.state_file().parent.mkdir(parents=True)
    env.state_file().write_text(json.dumps({"dispatched": True}), encoding="utf-8")
    assert run(env, command="ensure-private") == gh_ci.EXIT_RESTORE_FAILED
    assert env.state_file().exists() and not cancelled_ids(env) and env.edits() == []


def test_ensure_private_failure_is_loud(make_env: Make) -> None:
    env = make_env({"visibility": "public", "fail": {"edit_private": "always"}}, restore_retries=2)
    assert run(env, command="ensure-private") == gh_ci.EXIT_RESTORE_FAILED
    assert env.state_file().exists()


def test_ensure_private_dry_run_changes_nothing(make_env: Make, capsys: pytest.CaptureFixture[str]) -> None:
    env = make_env({"visibility": "public"})
    assert run(env, "--dry-run", command="ensure-private") == gh_ci.EXIT_OK
    assert "--visibility private" in capsys.readouterr().out and env.edits() == []


def test_status_is_read_only(make_env: Make, capsys: pytest.CaptureFixture[str]) -> None:
    env = make_env()
    assert run(env, command="status") == gh_ci.EXIT_OK
    assert json.loads(capsys.readouterr().out)["visibility"] == "private"
    assert env.edits() == [] and not env.lock_file().exists()


def test_session_warning_paths(make_env: Make, tmp_path: Path) -> None:
    import ci_config

    env = make_env({"visibility": "public"})
    cfg = ci_config.load(env.config, env.root)
    assert "PUBLIC and no CI run" in (gh_ci.session_warning(cfg, env.root) or "")
    env_private = make_env({"visibility": "private"})
    assert (
        gh_ci.session_warning(ci_config.load(env_private.config, env_private.root), env_private.root) is None
    )
