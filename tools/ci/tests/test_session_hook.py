"""SessionStart hook tools/agent-workflow/hooks/ci_visibility.py, run as the harness runs it (a subprocess)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from ci_helpers import REPO_ROOT, Env

HOOK = REPO_ROOT / "tools" / "agent-workflow" / "hooks" / "ci_visibility.py"
Make = Callable[..., Env]


def hook(env: Env, extra_env: dict[str, str] | None = None) -> tuple[int, str]:
    child_env = {**os.environ, **(extra_env or {})}
    child_env.pop("CLAUDE_CODE_DISABLE_AUTO_MEMORY", None)
    child_env.update(extra_env or {})
    done = subprocess.run(
        [sys.executable, "-B", "-I", str(HOOK), "--config", str(env.config), "--root", str(env.root)],
        input=json.dumps({"session_id": "test-session", "source": "startup"}),
        capture_output=True,
        text=True,
        env=child_env,
        timeout=60,
        check=False,
    )
    return done.returncode, done.stdout


def message(stdout: str) -> str:
    if not stdout.strip():
        return ""
    data = json.loads(stdout)
    assert data["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    return data["systemMessage"]


def write_state(env: Env) -> None:
    env.state_file().parent.mkdir(parents=True, exist_ok=True)
    env.state_file().write_text("{}", encoding="utf-8")


def test_public_without_runs_warns(make_env: Make) -> None:
    code, out = hook(make_env({"visibility": "public"}))
    assert code == 0 and "ensure-private" in message(out)


def test_public_with_a_run_in_progress_is_silent(make_env: Make) -> None:
    env = make_env({"visibility": "public", "foreign_runs": [{"databaseId": 3, "status": "in_progress"}]})
    assert hook(env) == (0, "")


def test_private_is_silent(make_env: Make) -> None:
    assert hook(make_env()) == (0, "")


def test_state_file_warns_without_gh(make_env: Make) -> None:
    env = make_env(gh_command=["gh-command-that-does-not-exist-ci-test"])
    assert hook(env) == (0, "")  # no gh, no state: nothing to say
    write_state(env)
    code, out = hook(env)
    assert code == 0 and "may be PUBLIC" in message(out)


def test_state_file_warns_when_gh_is_unauthenticated_or_down(make_env: Make) -> None:
    env = make_env({"fail": {"repo_view": "always"}})
    write_state(env)
    code, out = hook(env)
    assert code == 0 and "may be PUBLIC" in message(out)


def test_slow_gh_is_bounded_and_the_state_warning_still_shows(make_env: Make) -> None:
    env = make_env(
        {"visibility": "public", "delay_seconds": {"repo view": 20}}, session_check_timeout_seconds=1
    )
    write_state(env)
    started = time.monotonic()
    code, out = hook(env)
    assert code == 0 and time.monotonic() - started < 15
    assert "may be PUBLIC" in message(out)


def test_broken_configuration_never_blocks(make_env: Make, tmp_path: Path) -> None:
    env = make_env()
    env.config.write_text("{", encoding="utf-8")
    code, out = hook(env)
    assert code == 0 and "check unavailable" in message(out)


def test_worker_sessions_are_skipped(make_env: Make) -> None:
    env = make_env({"visibility": "public"})
    assert hook(env, {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}) == (0, "")


def test_registered_in_the_settings_template() -> None:
    settings = json.loads(
        (REPO_ROOT / "tools" / "agent-workflow" / "settings.example.json").read_text(encoding="utf-8")
    )
    commands = [
        " ".join(h.get("args", [])) for group in settings["hooks"]["SessionStart"] for h in group["hooks"]
    ]
    assert any(c.endswith("tools/agent-workflow/hooks/ci_visibility.py") for c in commands)
