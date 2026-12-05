"""Shared helpers of tools/ci/tests, imported by the unique name `ci_helpers`.

Tests never `import conftest`: this tree and tools/agent-workflow/tests each own a `conftest.py`, pytest's default
import mode names both `conftest`, and a bare `from conftest import ...` resolves to whichever tree loaded first in a
combined session (T-CONFTEST). Fixtures stay in conftest.py; constants, `base_config` and `Env` live here.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, cast

TESTS = Path(__file__).resolve().parent
CI_DIR = TESTS.parent
REPO_ROOT = CI_DIR.parents[1]
FAKE = TESTS / "fake_cli.py"
FAKE_GITLEAKS = TESTS / "fake_gitleaks.py"

HEAD = "a" * 40
OTHER = "b" * 40


def base_config() -> dict[str, Any]:
    """The shipped configuration with test-sized intervals and the fake commands."""
    data = json.loads((CI_DIR / "ci_config.json").read_text(encoding="utf-8"))
    data.update(
        gh_command=[sys.executable, str(FAKE), "gh"],
        git_command=[sys.executable, str(FAKE), "git"],
        command_timeout_seconds=30,
        poll_interval_seconds=0.01,
        run_view_retry_limit=3,
        run_appearance_timeout_seconds=5,
        run_wait_timeout_seconds=5,
        cancel_wait_timeout_seconds=5,
        visibility_poll_interval_seconds=0.01,
        visibility_poll_timeout_seconds=5,
        restore_retries=3,
        restore_backoff_seconds=0,
        session_check_timeout_seconds=5,
    )
    return cast(dict[str, Any], data)


class Env:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.config = root / "ci_config.json"
        self.scenario = root / "scenario.json"

    def transcript(self) -> list[dict[str, Any]]:
        path = self.root / "transcript.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def gh_calls(self) -> list[list[str]]:
        return [entry["argv"] for entry in self.transcript() if entry["tool"] == "gh"]

    def fake_state(self) -> dict[str, Any]:
        return cast(dict[str, Any], json.loads((self.root / "fake-state.json").read_text(encoding="utf-8")))

    def edits(self) -> list[str]:
        return [c[c.index("--visibility") + 1] for c in self.gh_calls() if c[:2] == ["repo", "edit"]]

    def state_file(self) -> Path:
        return self.root / ".tmp" / "pm-state" / "ci-visibility.json"

    def lock_file(self) -> Path:
        return self.root / ".tmp" / "pm-state" / "ci-visibility.lock"
