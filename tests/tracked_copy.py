"""Copy parts of the repository into a temporary project root, Git-listed files only (T-DISK class sweep).

A fixture that copied a whole directory (`shutil.copytree`) would also copy what Git ignores (local profiles, caches,
secrets, model files) into a test and make the result depend on the developer's machine. `copy_tracked` asks Git
(`ls-files --cached --others --exclude-standard`: tracked files plus untracked ones that are not ignored, so a file
that is new in a worktree and not yet committed is still seen) and copies exactly those. Git failing fails the test: there
is no fallback that could copy an ignored tree. The same idea as `tools/agent-workflow/tests/conftest.py::copy_tracked`,
kept as its own module because the test trees do not import from each other (every tree imports the shared helpers of
`tests/` by bare name, like `checkout_guard`).

Platform note (Linux and Python 3.11): Git prints `/` separators on both systems; links stay links."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

GIT_TIMEOUT_S = 120  # safety-bound: a stuck `git ls-files` fails the test instead of hanging it


def listed_paths(repo: Path, prefixes: Sequence[str]) -> list[str]:
    """Repository-relative paths under `prefixes` that Git lists (tracked, or untracked and not ignored)."""
    try:
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "ls-files",
                "--cached",
                "--others",
                "--exclude-standard",
                "-z",
                "--",
                *prefixes,
            ],
            capture_output=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        pytest.fail(f"git is required to copy {repo} (listed files only): {exc}")
    if proc.returncode != 0:
        pytest.fail(f"git ls-files failed in {repo}: {proc.stderr.decode(errors='replace')}")
    return sorted({p for p in proc.stdout.decode("utf-8").split("\0") if p})


def copy_tracked(repo: Path, target: Path, prefixes: Sequence[str]) -> list[str]:
    """Copy the Git-listed files under `prefixes` of `repo` to the same relative places under `target`; return the
    copied relative paths. A path deleted from the working tree is skipped; a tracked link stays a link."""
    copied: list[str] = []
    for rel in listed_paths(repo, prefixes):
        src, dst = repo / rel, target / rel
        if not (src.exists() or src.is_symlink()):
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink():
            dst.symlink_to(os.readlink(src))
        elif src.is_file():
            shutil.copy2(src, dst)
        else:  # a submodule or gitlink directory: not file content
            continue
        copied.append(rel)
    return copied
