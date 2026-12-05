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
from ci_helpers import CI_DIR, REPO_ROOT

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
    """Steps of the `checks` job (lint, mypy, drift)."""
    return workflow["jobs"]["checks"]["steps"]


def all_steps(workflow: dict[Any, Any]) -> list[dict[str, Any]]:
    return [step for job in workflow["jobs"].values() for step in job["steps"]]


def shard_steps(workflow: dict[Any, Any]) -> list[dict[str, Any]]:
    """Steps of the `tests` job (the parallel shards)."""
    return workflow["jobs"]["tests"]["steps"]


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
    """Every shard of the suite runs on both runners and both Python versions; lint runs once per runner."""
    project = json.loads((REPO_ROOT / ".agents" / "project.json").read_text(encoding="utf-8"))
    assert set(workflow["jobs"]) == {"checks", "tests"}
    for job in workflow["jobs"].values():
        assert job["strategy"]["fail-fast"] is False  # one run reports everything
        assert job["strategy"]["matrix"]["os"] == LABELS
    assert set(workflow["jobs"]["checks"]["strategy"]["matrix"]) == {"os"}
    tests = workflow["jobs"]["tests"]["strategy"]["matrix"]
    assert tests["python"] == [project["python"]["min_version"], "3.12"]
    names = [shard["name"] for shard in tests["shard"]]
    assert len(names) == len(set(names)) > 1 and all(shard["trees"].split() for shard in tests["shard"])


def test_every_hang_is_bounded_without_pytest_faulthandler_timeout(workflow: dict[Any, Any]) -> None:
    """Job limit and a shorter step limit keep the log of a hung step; `-X faulthandler` only (footer rule 6)."""
    config = json.loads((CI_DIR / "ci_config.json").read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    limits = [job["timeout-minutes"] for job in jobs.values()]
    assert all(type(limit) is int and limit > 0 for limit in limits)
    assert config["run_wait_timeout_seconds"] > 60 * max(limits)  # the host tool outwaits every job
    step = next(s for s in shard_steps(workflow) if "pytest" in s.get("run", ""))
    assert 0 < step["timeout-minutes"] < jobs["tests"]["timeout-minutes"]
    assert [s["name"] for s in all_steps(workflow) if "timeout-minutes" in s] == [step["name"]]
    # Footer rule 6: the timer-based dump of pytest is refused anywhere in the workflow, comments and env included.
    text = WORKFLOW.read_text(encoding="utf-8").lower()
    assert "faulthandler_timeout" not in text and "dump_traceback_later" not in text
    # Only the plain faulthandler of the interpreter: a crash dumps its stacks, no timer runs.
    assert "-- python -X faulthandler -m pytest " in step["run"]
    assert "-o faulthandler" not in step["run"]


def test_actions_are_pinned_to_researched_shas(workflow: dict[Any, Any]) -> None:
    uses = [s["uses"] for s in all_steps(workflow) if "uses" in s]
    assert uses and {u.split("@")[0]: u.split("@")[1] for u in uses} == PINNED
    assert all(re.fullmatch(r"[0-9a-f]{40}", u.split("@")[1]) for u in uses)


def test_visibility_check_runs_before_every_check(workflow: dict[Any, Any]) -> None:
    for job in workflow["jobs"].values():
        job_steps = job["steps"]
        names = [s.get("id") for s in job_steps]
        public = names.index("public")
        assert all("uses" in s for s in job_steps[:public])  # only checkout and setup come first
        assert "assert_public.py" in job_steps[public]["run"]
        for step in job_steps[public + 1 :]:
            condition = step["if"]
            assert "!cancelled()" in condition and (
                "steps.public" in condition or "steps.install" in condition
            )


def test_every_run_step_names_its_shell(workflow: dict[Any, Any]) -> None:
    for step in all_steps(workflow):
        if "run" in step:
            assert step.get("shell") == "bash", step.get("name")


def test_the_shards_cover_the_whole_suite_once_through_the_slot_limiter(workflow: dict[Any, Any]) -> None:
    job = workflow["jobs"]["tests"]
    runs = [s.get("run", "") for s in job["steps"]]
    pytest_steps = [r for r in runs if "pytest" in r]
    assert len(pytest_steps) == 1 and "pytest" not in "".join(s.get("run", "") for s in steps(workflow))
    command = pytest_steps[0]
    # Pin the complete executable script: a partial substring check permits extra selection arguments or mutations.
    assert [
        line.strip() for line in command.splitlines() if line.strip() and not line.lstrip().startswith("#")
    ] == [
        "status=0",
        "for tree in $SHARD_TREES; do",
        'echo "=== pytest $tree ==="',
        'base="${tree#tests/}"',
        "skip=()",
        "for split in $SPLIT_FILES; do",
        'if [ "${split%/*}" = "$tree" ]; then skip+=(--deselect "$split"); fi',
        "done",
        "python -B tools/agent-workflow/test_slot.py -- python -X faulthandler -m pytest -q "
        '-p no:cacheprovider -n 2 --basetemp ".tmp/ci/${base//\\//-}" "${skip[@]}" "$tree" || status=1',
        "done",
        "exit $status",
    ]
    # One session per tree through the limiter, `-n 2`, a basetemp per tree, and every tree still run after a failure.
    assert (
        "for tree in $SHARD_TREES; do" in command and "|| status=1" in command and "exit $status" in command
    )
    assert (
        "python -B tools/agent-workflow/test_slot.py -- python -X faulthandler -m pytest -q "
        "-p no:cacheprovider -n 2 --basetemp" in command
    )
    assert 'base="${tree#tests/}"' in command
    assert r'--basetemp ".tmp/ci/${base//\//-}" "${skip[@]}" "$tree"' in command
    # T-CIFIX-1205B: a split file is deselected only by the session of the directory that holds it
    assert 'if [ "${split%/*}" = "$tree" ]; then skip+=(--deselect "$split"); fi' in command
    step = next(s for s in job["steps"] if "pytest" in s.get("run", ""))
    shards = job["strategy"]["matrix"]["shard"]
    assert step["env"]["SHARD_TREES"] == "${{ matrix.shard.trees }}"
    # The whole suite (decision 77): each test tree in exactly one shard.
    trees = sorted(tree for shard in shards for tree in shard["trees"].split())
    assert trees == sorted(set(trees)), "a tree is run by two shards"
    # A test file under a directory tree runs in its own shard only when SPLIT_FILES lists it (the directory's
    # session deselects exactly those), so no test runs twice and none is dropped.
    split = sorted(step["env"]["SPLIT_FILES"].split())
    nested = sorted(t for t in trees if any(t.startswith(d + "/") for d in trees))
    assert nested == split and all((REPO_ROOT / f).is_file() and f.rsplit("/", 1)[0] in trees for f in split)
    # Every directory under tests/ that holds a test module is in a shard: a new tree cannot be left out of CI.
    # T-CIFIX-1129: the test modules directly under tests/ are trees of their own (no shard ran them before)
    found = sorted(
        {p.parent.relative_to(REPO_ROOT).as_posix() for p in (REPO_ROOT / "tests").glob("*/test_*.py")}
        | {p.relative_to(REPO_ROOT).as_posix() for p in (REPO_ROOT / "tests").glob("test_*.py")}
    )
    assert [t for t in trees if t.startswith("tests/") and t not in split] == found
    assert [t for t in trees if not t.startswith("tests/")] == [
        "experiments/aesthetic",
        "experiments/e2elarge",
        "tools/agent-workflow/tests",
        "tools/ci/tests",
    ]
    assert all((REPO_ROOT / tree).is_dir() or (REPO_ROOT / tree).is_file() for tree in trees)
    # pytest creates --basetemp but not its parents, and .tmp/ is not in a fresh checkout.
    assert runs.index("mkdir -p .tmp/ci") < runs.index(command)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("skip=()", "skip=(--deselect tests/profile/test_config_key_effect.py)"),
        ('"${skip[@]}" "$tree"', '"${skip[@]}" "$tree" -k selected'),
        ('"${skip[@]}" "$tree"', '"${skip[@]}" "$tree" --ignore tests/profile'),
    ],
)
def test_shard_checker_rejects_extra_selection(old: str, new: str) -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert old in text
    altered = yaml.safe_load(text.replace(old, new))
    with pytest.raises(AssertionError):
        test_the_shards_cover_the_whole_suite_once_through_the_slot_limiter(altered)


def test_pipeline_checks_use_the_root_settings(workflow: dict[Any, Any]) -> None:
    by_run = {s.get("run", ""): s for s in steps(workflow)}
    for job in workflow["jobs"].values():  # both jobs install the same single list before any check
        assert any(s.get("run") == "python -m pip install -r requirements-cpu.txt" for s in job["steps"])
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


def _stop_server(server: HTTPServer, thread: threading.Thread, timeout: float) -> None:
    """Stop the double; `shutdown` blocks forever unless `serve_forever` runs, so it runs in a daemon (T-CISHARD).

    Local to tools/ci/tests, which must not import from experiments/."""
    stopper = threading.Thread(target=server.shutdown, daemon=True)
    stopper.start()
    stopper.join(timeout)
    stuck = stopper.is_alive()
    server.server_close()
    if not stuck:
        thread.join(timeout)
    if stuck or thread.is_alive():
        raise TimeoutError(f"the loopback server did not stop within {timeout:g} s")


@pytest.fixture
def api() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    Handler.seen = []
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        _stop_server(server, thread, timeout=10)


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
