"""Review round 1 (tasks/active/T-CI-review-claude.md F1-F7): crash recovery, own-run cancel, remote binding,
history guard, accurate session line, Ctrl-C guard. Uses only the labelled fake `gh`/`git` (fake_cli.py)."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any, cast

import pytest
from ci_helpers import CI_DIR, Env
from hypothesis import given
from hypothesis import strategies as st

import ci_config
import gh_ci

Make = Callable[..., Env]
GH_CI = CI_DIR / "gh_ci.py"


def main(env: Env, command: str, *extra: str) -> int:
    return gh_ci.main([command, "--config", str(env.config), "--root", str(env.root), *extra])


def kill_tool_at_hang(env: Env) -> None:
    """Run `gh_ci.py run` as its own process, wait until the fake hangs at the chosen step, then kill both
    (by their recorded PIDs: the tool's Popen and the fake's hang.pid): what a closed terminal or power loss
    leaves behind, with no `finally` executed."""
    tool = subprocess.Popen(
        [sys.executable, "-B", str(GH_CI), "run", "--config", str(env.config), "--root", str(env.root)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    marker = env.root / "hang.pid"
    deadline = time.monotonic() + 60
    try:
        while not marker.exists():
            assert tool.poll() is None, "the tool ended before reaching the hang point"
            assert time.monotonic() < deadline, "the hang point was never reached"
            time.sleep(0.05)
    finally:
        tool.kill()
        tool.wait(timeout=30)
    os.kill(int(marker.read_text(encoding="utf-8")), signal.SIGTERM)
    time.sleep(0.3)  # let the killed fake release its files
    marker.unlink()


def runs(env: Env) -> dict[str, Any]:
    return cast(dict[str, Any], env.fake_state()["runs"])


@pytest.mark.parametrize(
    ("hang", "expect_cancel"),
    [
        ({"key": "auth"}, False),  # after the lock, before any change
        ({"key": "dispatch"}, False),  # after the public switch, before the run exists
        ({"key": "run_view", "call": 1}, True),  # right after dispatch
        ({"key": "run_view", "call": 3}, True),  # during the wait
        ({"key": "edit_private"}, True),  # during the restore (cancel already requested)
    ],
    ids=["after-lock", "after-public", "after-dispatch", "during-wait", "during-restore"],
)
def test_crash_leftovers_at_each_phase_end_private_with_ensure_private(
    make_env: Make, hang: dict[str, Any], expect_cancel: bool
) -> None:
    env = make_env({"hang": hang, "run_completes_after_views": 1000}, run_appearance_timeout_seconds=2)
    kill_tool_at_hang(env)
    assert env.lock_file().exists()  # the killed tool could not release it
    expected = gh_ci.EXIT_ERROR if hang["key"] == "dispatch" else gh_ci.EXIT_OK
    assert main(env, "ensure-private") == expected  # no age gate, no flag
    assert env.fake_state()["visibility"] == "private"
    assert not env.state_file().exists() and not env.lock_file().exists()
    if expect_cancel:
        assert runs(env)["1001"].get("cancel_requested") is True


def test_lock_of_a_dead_pid_with_a_damaged_time_is_cleared_at_once(make_env: Make) -> None:
    # Reviewer probe shape: a crash leaves a public repository and a lock whose PID no longer exists.
    env = make_env({"visibility": "public"})
    env.lock_file().parent.mkdir(parents=True)
    env.lock_file().write_text(json.dumps({"pid": 999_999_999, "created": "x"}), encoding="utf-8")
    assert main(env, "ensure-private") == gh_ci.EXIT_OK
    assert env.fake_state()["visibility"] == "private" and not env.lock_file().exists()


def test_unknown_run_view_after_dispatch_keeps_state(
    make_env: Make, capsys: pytest.CaptureFixture[str]
) -> None:
    # Reviewer probe test_probe_orphan_run_when_run_view_fails_right_after_dispatch, now a regression test.
    env = make_env({"delay_seconds": {"run view": 4}}, command_timeout_seconds=1)
    assert main(env, "run") == gh_ci.EXIT_ERROR
    assert not runs(env)["1001"].get("cancel_requested")
    assert env.fake_state()["visibility"] == "private" and env.state_file().exists()
    assert "not dispatched by this invocation" not in capsys.readouterr().err


def test_own_run_found_by_correlation_when_dispatch_errors_after_creating_it(make_env: Make) -> None:
    # gh reports an error, but the server created the run: no id is known, so restore looks it up by the
    # correlation value it stored before the call, and cancels exactly that run.
    env = make_env({"dispatch_fails_after_create": True, "run_never_completes": True})
    assert main(env, "run") == gh_ci.EXIT_ERROR
    assert runs(env)["1001"].get("cancel_requested") is True
    assert env.fake_state()["visibility"] == "private" and not env.state_file().exists()


def test_ensure_private_finds_dispatched_run_by_correlation(make_env: Make) -> None:
    env = make_env({"visibility": "public", "run_never_completes": True})
    env.state_file().parent.mkdir(parents=True)
    head = "a" * 40
    env.state_file().write_text(
        json.dumps(
            {
                "repository": "OWNER/REPO",
                "dispatched": True,
                "run_id": None,
                "correlation": "n0",
                "head_sha": head,
            }
        ),
        encoding="utf-8",
    )
    (env.root / "fake-state.json").write_text(
        json.dumps(
            {
                "visibility": "public",
                "stale_reads": 0,
                "stale_value": None,
                "counts": {},
                "list_calls": 0,
                "runs": {
                    "1001": {
                        "databaseId": 1001,
                        "displayTitle": "CI n0",
                        "headSha": head,
                        "status": "queued",
                        "views": 0,
                        "ours": True,
                    },
                    "7": {
                        "databaseId": 7,
                        "displayTitle": "CI other",
                        "headSha": head,
                        "status": "queued",
                        "views": 0,
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    assert main(env, "ensure-private") == gh_ci.EXIT_OK
    assert runs(env)["1001"].get("cancel_requested") is True
    assert runs(env)["7"].get("cancel_requested") is None  # not ours: never cancelled
    assert env.fake_state()["visibility"] == "private"


@pytest.mark.parametrize(
    "scenario",
    [
        {"remote_url": "https://github.com/OWNER/OTHER.git"},
        {"remote_url": "git@github.com:SOMEONE/REPO.git"},
        {"gh_url": "https://ghe.example/OWNER/REPO"},
        {"remote_url": "not-a-url"},
    ],
    ids=["other-repo", "other-owner", "other-host", "unparsable"],
)
def test_target_must_be_the_repository_of_git_remote(make_env: Make, scenario: dict[str, Any]) -> None:
    env = make_env(scenario)
    assert main(env, "run") == gh_ci.EXIT_REFUSED
    assert env.edits() == [] and not env.state_file().exists()


def test_remote_url_forms_bind_to_the_same_repository(make_env: Make) -> None:
    for url in (
        "git@github.com:owner/repo.git",
        "ssh://git@github.com:22/OWNER/REPO",
        "https://github.com/OWNER/REPO/",
    ):
        env = make_env({"remote_url": url, "visibility": "private"})
        assert main(env, "run", "--dry-run") == gh_ci.EXIT_OK, url


SEGMENT = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_", min_size=1, max_size=12
)


@given(
    owner=SEGMENT,
    repo=SEGMENT.filter(lambda s: s != ".git"),
    host=st.sampled_from(["github.com", "ghe.example"]),
)
def test_property_remote_slug_forms_agree(owner: str, repo: str, host: str) -> None:
    forms = [
        f"https://{host}/{owner}/{repo}.git",
        f"https://user@{host}/{owner}/{repo}",
        f"ssh://git@{host}:22/{owner}/{repo}.git",
        f"git@{host}:{owner}/{repo}.git",
    ]
    assert {gh_ci.remote_slug(f) for f in forms} == {(host.lower(), f"{owner}/{repo}".lower())}


@pytest.mark.parametrize(
    "url", ["", "github.com", "https://github.com/OWNER", "https://github.com/a/b/c", "git@:a/b"]
)
def test_remote_slug_refuses_non_repository_urls(url: str) -> None:
    assert gh_ci.remote_slug(url) is None


def test_forbidden_path_anywhere_in_history_is_refused(make_env: Make) -> None:
    env = make_env({"history_forbidden": ["c" * 40]})
    assert main(env, "run") == gh_ci.EXIT_REFUSED
    assert env.edits() == []
    log = [e["argv"] for e in env.transcript() if e["tool"] == "git" and e["argv"][:1] == ["log"]]
    paths = list(ci_config.load(env.config, env.root).forbidden_tracked_paths)
    assert ":(exclude).secrets/README.md" in paths  # exclusions reach git unchanged
    assert log == [["log", "--all", "--format=%H", "-1", "--", *paths]]


def test_session_line_is_accurate_when_the_repository_is_private(make_env: Make) -> None:
    # Reviewer probe test_probe_hook_warns_public_when_repo_is_already_private, now a regression test.
    env = make_env({"visibility": "private"})
    env.state_file().parent.mkdir(parents=True)
    env.state_file().write_text(json.dumps({"repository": "OWNER/REPO"}), encoding="utf-8")
    message = gh_ci.session_warning(ci_config.load(env.config, env.root), env.root) or ""
    assert "is private (live read)" in message and "PUBLIC" not in message and "ensure-private" in message
    assert "after it ends" in message


def test_second_ctrl_c_is_ignored_once_the_first_was_seen(make_env: Make) -> None:
    env = make_env()
    tool = gh_ci.Tool(ci_config.load(env.config, env.root), env.root)
    previous = tool.interrupt_guard()
    try:
        handler = cast(Callable[[int, Any], None], signal.getsignal(signal.SIGINT))
        with pytest.raises(KeyboardInterrupt):
            handler(signal.SIGINT, None)
        handler(signal.SIGINT, None)  # second press: no exception, the restore keeps going
    finally:
        signal.signal(signal.SIGINT, previous)


def test_concurrent_takeover_never_removes_a_fresh_lock(make_env: Make) -> None:
    env = make_env()
    tool = gh_ci.Tool(ci_config.load(env.config, env.root), env.root)
    env.lock_file().parent.mkdir(parents=True)
    env.lock_file().write_text('{"pid": 1, "token": "fresh"}', encoding="utf-8")
    tool._remove_leftover('{"pid": 1, "token": "old"}')  # judged content differs: someone replaced it
    assert env.lock_file().read_text(encoding="utf-8") == '{"pid": 1, "token": "fresh"}'
    assert not list(env.lock_file().parent.glob("*.stale"))


def test_release_keeps_another_invocations_lock(make_env: Make) -> None:
    env = make_env()
    tool = gh_ci.Tool(ci_config.load(env.config, env.root), env.root)
    tool.acquire_lock(False, "run")
    env.lock_file().write_text('{"token": "someone-else"}', encoding="utf-8")
    tool.release_lock()
    assert env.lock_file().exists()


def test_children_run_outside_the_console_ctrl_c_group() -> None:
    isolation = gh_ci.child_isolation()
    if sys.platform == "win32":
        assert isolation == {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        assert isolation == {"start_new_session": True}
