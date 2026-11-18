"""The CI workflow file (structure, trigger, pins, shells) and the in-run visibility check assert_public.py."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
import yaml

from conftest import CI_DIR, REPO_ROOT

WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
# Research evidence rows of tasks/active/T-CI-github-actions.md (re-read before changing a pin or label).
PINNED = {
    "actions/checkout": "3d3c42e5aac5ba805825da76410c181273ba90b1",
    "actions/setup-python": "6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
}
LABELS = ["ubuntu-latest", "windows-latest"]


@pytest.fixture(scope="module")
def workflow() -> dict[Any, Any]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def steps(workflow: dict[Any, Any]) -> list[dict[str, Any]]:
    return workflow["jobs"]["checks"]["steps"]


def test_manual_dispatch_is_the_only_trigger(workflow: dict[Any, Any]) -> None:
    triggers = workflow.get("on", workflow.get(True))  # YAML 1.1 reads a bare `on` key as True
    assert list(triggers) == ["workflow_dispatch"]
    config = json.loads((CI_DIR / "ci_config.json").read_text(encoding="utf-8"))
    name = config["correlation_input"]
    assert triggers["workflow_dispatch"]["inputs"][name]["required"] is True
    assert f"inputs.{name}" in workflow["run-name"]
    assert config["workflow_file"] == WORKFLOW.name


def test_read_only_permissions_and_no_secrets(workflow: dict[Any, Any]) -> None:
    assert workflow["permissions"] == {"contents": "read"}
    assert "secrets." not in WORKFLOW.read_text(encoding="utf-8")


def test_matrix_covers_both_runners_and_python_versions(workflow: dict[Any, Any]) -> None:
    job = workflow["jobs"]["checks"]
    project = json.loads((REPO_ROOT / ".agents" / "project.json").read_text(encoding="utf-8"))
    assert job["strategy"]["fail-fast"] is False
    assert job["strategy"]["matrix"]["os"] == LABELS
    assert job["strategy"]["matrix"]["python"] == [project["python"]["min_version"], "3.12"]
    assert WORKFLOW.read_text(encoding="utf-8").count("timeout-minutes") == 1


def test_actions_are_pinned_to_researched_shas(workflow: dict[Any, Any]) -> None:
    uses = [s["uses"] for s in steps(workflow) if "uses" in s]
    assert uses and {u.split("@")[0]: u.split("@")[1] for u in uses} == PINNED
    assert all(re.fullmatch(r"[0-9a-f]{40}", u.split("@")[1]) for u in uses)


def test_visibility_check_runs_before_every_check(workflow: dict[Any, Any]) -> None:
    names = [s.get("id") for s in steps(workflow)]
    public = names.index("public")
    assert all("uses" in s for s in steps(workflow)[:public])  # only checkout and setup come first
    assert "assert_public.py" in steps(workflow)[public]["run"]
    for step in steps(workflow)[public + 1 :]:
        condition = step["if"]
        assert "!cancelled()" in condition and ("steps.public" in condition or "steps.install" in condition)


def test_every_run_step_names_its_shell(workflow: dict[Any, Any]) -> None:
    for step in steps(workflow):
        if "run" in step:
            assert step.get("shell") == "bash", step.get("name")


def test_tests_run_through_the_slot_limiter(workflow: dict[Any, Any]) -> None:
    runs = [s.get("run", "") for s in steps(workflow)]
    pytest_steps = [r for r in runs if "pytest" in r]
    assert all(r.startswith("python -B tools/agent-workflow/test_slot.py -- ") for r in pytest_steps)
    # The whole suite (decision 77): each test tree once, the last argument of its step.
    trees = sorted(r.split()[-1] for r in pytest_steps)
    # Every directory under tests/ that holds a test module has its step: a new tree cannot be left out of CI.
    found = sorted(
        {p.parent.relative_to(REPO_ROOT).as_posix() for p in (REPO_ROOT / "tests").glob("*/test_*.py")}
    )
    assert [t for t in trees if t.startswith("tests/")] == found
    assert trees == [
        "experiments/aesthetic",
        "tests/apply",
        "tests/cli",
        "tests/concepts",
        "tests/decision",
        "tests/dedup",
        "tests/embedding_eval",
        "tests/export",
        "tests/fit",
        "tests/flags",
        "tests/gpu_pass",
        "tests/ground_truth",
        "tests/profile",
        "tests/review",
        "tests/router",
        "tests/stages",
        "tests/storage",
        "tests/vlm",
        "tools/agent-workflow/tests",
        "tools/ci/tests",
    ]
    basetemps = [r.split("--basetemp ", 1)[1].split()[0] for r in pytest_steps]
    assert len(set(basetemps)) == len(basetemps) and all(b.startswith(".tmp/ci/") for b in basetemps)
    # pytest creates --basetemp but not its parents, and .tmp/ is not in a fresh checkout.
    assert runs.index("mkdir -p .tmp/ci") < runs.index(pytest_steps[0])


def test_pipeline_checks_use_the_root_settings(workflow: dict[Any, Any]) -> None:
    by_run = {s.get("run", ""): s for s in steps(workflow)}
    for command in ("ruff check src tests", "ruff format --check src tests", "python -m mypy"):
        assert command in by_run, command
    drift = by_run["python -B -m curation.profile.export --dir contracts/schemas --check"]
    assert drift["env"] == {"PYTHONPATH": "src"}  # the package is not installed
    assert any(r == "python -m pip install -r requirements-cpu.txt" for r in by_run)
    assert not any("requirements-tooling.txt" in r for r in by_run)  # one list, reached through -r


# ---- assert_public.py against a local HTTP server (no external network) ---------------------------------------
class Handler(BaseHTTPRequestHandler):
    reply: tuple[int, bytes] = (200, b"{}")
    seen: list[dict[str, str]] = []

    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        type(self).seen.append({"path": self.path, "auth": self.headers.get("Authorization", "")})
        status, body = type(self).reply
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        return


@pytest.fixture
def api() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    Handler.seen = []
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def check(api_url: str | None, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
    # Owned dummy token (never a real credential); the local server must not be reached through a proxy.
    env.update(
        GITHUB_REPOSITORY="OWNER/REPO", GITHUB_TOKEN="dummy-test-token", no_proxy="127.0.0.1,localhost"
    )
    if api_url:
        env["GITHUB_API_URL"] = api_url
    return subprocess.run(
        [sys.executable, "-B", "-I", str(CI_DIR / "assert_public.py"), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )


def test_public_passes(api: str) -> None:
    Handler.reply = (200, b'{"visibility": "public"}')
    done = check(api, "--timeout", "10")
    assert done.returncode == 0, done.stdout
    assert Handler.seen == [{"path": "/repos/OWNER/REPO", "auth": "Bearer dummy-test-token"}]


@pytest.mark.parametrize(
    "reply", [(200, b'{"visibility": "private"}'), (200, b"{}"), (404, b"{}"), (200, b"not json")]
)
def test_not_public_or_error_fails(api: str, reply: tuple[int, bytes]) -> None:
    Handler.reply = reply
    done = check(api, "--timeout", "10")
    assert done.returncode == 1 and done.stdout.startswith("::error::")


def test_missing_environment_or_bad_timeout_is_a_usage_error() -> None:
    assert check(None, "--timeout", "10").returncode == 2
    assert check("http://127.0.0.1:9", "--timeout", "0").returncode == 2
