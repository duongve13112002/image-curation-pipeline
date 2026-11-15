"""Shared fixtures for tools/ci tests: a scratch project root and the labelled fake `gh`/`git` (fake_cli.py)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import zipfile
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
FAKE_GITLEAKS = TESTS / "fake_gitleaks.py"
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
        ignore = root / "reviewed.ignore"
        ignore.write_text("# fake test finding\n" + HEAD + ":file:rule:1\n", encoding="utf-8")
        config["gitleaks_ignore_path"] = ignore.name
        config["gitleaks_ignore_sha256"] = hashlib.sha256(ignore.read_bytes()).hexdigest()
        script = FAKE_GITLEAKS.read_bytes()
        binary = root / ("fake-gitleaks.exe" if sys.platform == "win32" else "fake-gitleaks")
        if sys.platform == "win32":
            import pip._vendor.distlib as distlib

            launcher = (Path(distlib.__file__).parent / "t64.exe").read_bytes()
            archive = io.BytesIO()
            with zipfile.ZipFile(archive, "w") as zipped:
                zipped.writestr("__main__.py", script)
            binary.write_bytes(launcher + f'#!"{sys.executable}"\n'.encode() + archive.getvalue())
        else:
            binary.write_bytes(f"#!{sys.executable}\n".encode() + script)
            binary.chmod(0o755)
        pin = {
            "path": binary.name,
            "version": "fake-1",
            "sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        }
        config["gitleaks_pins"] = {"win32": pin, "linux": pin}
        config.update(overrides)
        env.config.write_text(json.dumps(config), encoding="utf-8")
        merged = {"head_sha": HEAD, "remote_sha": HEAD, "visibility": "private"}
        merged.update(scenario or {})
        env.scenario.write_text(json.dumps(merged), encoding="utf-8")
        monkeypatch.setenv("FAKE_CLI_SCENARIO", str(env.scenario))
        return env

    return build
