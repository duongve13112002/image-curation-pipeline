"""Shared fixtures for tools/ci tests: a scratch project root and the labelled fake `gh`/`git` (fake_cli.py)."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import hypothesis
import pytest
from hypothesis import settings

TESTS = Path(__file__).resolve().parent
CI_DIR = TESTS.parent
REPO_ROOT = CI_DIR.parents[1]
FAKE = TESTS / "fake_cli.py"
sys.path.insert(0, str(CI_DIR))

hypothesis.configuration.set_hypothesis_home_dir(
    os.environ.get("HYPOTHESIS_STORAGE_DIRECTORY") or REPO_ROOT / ".tmp" / "hypothesis"
)
settings.register_profile("ci", derandomize=True, database=None, deadline=None)
settings.register_profile("explore", max_examples=2000, database=None, deadline=None)
settings.load_profile("ci")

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
        run_appearance_timeout_seconds=0.3,
        run_wait_timeout_seconds=0.5,
        cancel_wait_timeout_seconds=0.2,
        visibility_poll_interval_seconds=0.01,
        visibility_poll_timeout_seconds=0.2,
        restore_retries=3,
        restore_backoff_seconds=0,
        stale_lock_seconds=3600,
        session_check_timeout_seconds=5,
    )
    return data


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
        return json.loads((self.root / "fake-state.json").read_text(encoding="utf-8"))

    def edits(self) -> list[str]:
        return [c[c.index("--visibility") + 1] for c in self.gh_calls() if c[:2] == ["repo", "edit"]]

    def state_file(self) -> Path:
        return self.root / ".tmp" / "pm-state" / "ci-visibility.json"

    def lock_file(self) -> Path:
        return self.root / ".tmp" / "pm-state" / "ci-visibility.lock"


@pytest.fixture
def make_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Env]:
    def build(scenario: dict[str, Any] | None = None, **overrides: Any) -> Env:
        root = tmp_path / "project"
        (root / ".agents").mkdir(parents=True, exist_ok=True)
        (root / ".agents" / "project.json").write_text(
            json.dumps({"git": {"integration_branch": "main"}}), encoding="utf-8"
        )
        env = Env(root)
        for leftover in ("fake-state.json", "transcript.jsonl"):
            (root / leftover).unlink(missing_ok=True)
        config = base_config()
        config.update(overrides)
        env.config.write_text(json.dumps(config), encoding="utf-8")
        merged = {"head_sha": HEAD, "remote_sha": HEAD, "visibility": "private"}
        merged.update(scenario or {})
        env.scenario.write_text(json.dumps(merged), encoding="utf-8")
        monkeypatch.setenv("FAKE_CLI_SCENARIO", str(env.scenario))
        return env

    return build
