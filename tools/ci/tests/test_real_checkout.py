"""Read-only preflight checks against THIS checkout with the SHIPPED configuration (review round 2, R1-1).

The other tests use the labelled fake `git`; these run the real one, through the host tool's own `Tool.git`
(same argv as `preflight`), so a shipped setting that refuses this repository fails here, before the first
window. Only read-only Git commands run (`ls-files`, `log`, `remote get-url`, `check-ref-format`,
`status --porcelain`); nothing touches the network (`ls-remote` and `gh` stay untested here). Where the
checkout has no Git metadata (a source archive) or no `git` executable, every test is skipped with that reason.
Whether the tree is clean or HEAD is pushed depends on the moment, not on configuration, so those two checks
only assert that the command runs.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from ci_helpers import CI_DIR

import ci_config
import gh_ci

ROOT = CI_DIR.parents[1]


def _git_checkout_reason() -> str | None:
    if shutil.which("git") is None:
        return "no git executable on PATH"
    done = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if done.returncode != 0:
        return "the project root has no Git metadata (for example a source archive)"
    if Path(done.stdout.strip()).resolve() != ROOT.resolve():
        # A copy nested in another work tree (e.g. a mutation scratch copy under .tmp/) is not this checkout.
        return "the project root is not the top level of a Git work tree"
    return None


SKIP = _git_checkout_reason()
pytestmark = pytest.mark.skipif(SKIP is not None, reason=SKIP or "")


@pytest.fixture(scope="module")
def tool() -> gh_ci.Tool:
    return gh_ci.Tool(ci_config.load(gh_ci.DEFAULT_CONFIG, ROOT), ROOT)


def test_no_forbidden_path_is_tracked(tool: gh_ci.Tool) -> None:
    assert tool.git("ls-files", "--", *tool.cfg.forbidden_tracked_paths).strip() == ""


def test_no_forbidden_path_in_reachable_history(tool: gh_ci.Tool) -> None:
    paths = tool.cfg.forbidden_tracked_paths
    assert tool.git("log", "--all", "--format=%H", "-1", "--", *paths).strip() == ""


def test_exclusions_still_match_their_tracked_file(tool: gh_ci.Tool) -> None:
    # Guards the exclusions themselves: each must name a file that is tracked today, or it is stale config.
    for entry in tool.cfg.forbidden_tracked_paths:
        if entry.startswith(ci_config.EXCLUDE_MAGIC):
            path = entry[len(ci_config.EXCLUDE_MAGIC) :]
            assert tool.git("ls-files", "--", path).strip() == path, entry


def test_remote_of_the_shipped_configuration_names_one_repository(tool: gh_ci.Tool) -> None:
    url = tool.git("remote", "get-url", tool.cfg.git_remote).strip()
    assert gh_ci.remote_slug(url) is not None  # the URL itself is not printed: it names the repository


def test_shipped_ref_is_a_valid_branch_name(tool: gh_ci.Tool) -> None:
    ref = tool.cfg.ref or ci_config.integration_branch(ROOT)
    assert tool.git("check-ref-format", "--branch", ref).strip() == ref


def test_clean_tree_check_runs_on_this_checkout(tool: gh_ci.Tool) -> None:
    assert isinstance(tool.git("status", "--porcelain"), str)  # content depends on the moment
