"""Shared helpers of tools/agent-workflow/tests, imported by the unique name `aw_helpers`.

Tests never `import conftest`: two tool trees (this one and tools/ci/tests) each own a `conftest.py`, pytest's default
import mode names both `conftest`, and a bare `from conftest import ...` resolves to whichever tree loaded first in a
combined session (T-CONFTEST). Fixtures stay in conftest.py; plain functions and constants live here.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

GITATTRIBUTES = "* text=auto\n*.md text eol=lf\n*.py text eol=lf\n*.txt text eol=lf\n*.png binary\n"


def git(repo: Path, *args: str) -> str:
    """Run git in a test-owned fixture repository (never the project repository)."""
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=guard-test",
            "-c",
            "user.email=guard-test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.autocrlf=false",
            "-c",
            "core.hooksPath=",
            *args,
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"git {args}: {proc.stderr}"
    return proc.stdout


class _ScopedTime:
    """TEST DOUBLE (T-P3B item 7): the `time` name of ONE module with `sleep` replaced; every other attribute is the real
    `time` module's. `monkeypatch.setattr(mod.time, "sleep", ...)` would patch the process-wide module instead, and on POSIX
    `subprocess.Popen.wait` polls with `time.sleep`: a raising or no-op sleep then breaks or spins every later wait."""

    def __init__(self, sleep: Callable[[float], None]) -> None:
        self.sleep = sleep

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)


def patch_module_sleep(
    monkeypatch: pytest.MonkeyPatch, module: Any, sleep: Callable[[float], None]
) -> None:
    """Replace what `module` sleeps with, leaving the process-wide `time.sleep` alone."""
    monkeypatch.setattr(module, "time", _ScopedTime(sleep))


def make_link(link: Path, target: Path) -> bool:
    """A directory junction (Windows) or symlink (POSIX); False when the platform refuses."""
    try:
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target, target_is_directory=True)
    except OSError:
        return False
    return True


# test-only: how long a SIGKILLed process may take to leave the process table (kernel delivery, then init reaping).
PROCESS_EXIT_DEADLINE_SECONDS = 10.0
PROCESS_EXIT_POLL_SECONDS = 0.05


def is_zombie(pid: int) -> bool:
    """Linux: the process is dead and only waits for its parent (or init) to reap it (`/proc/<pid>/stat` state Z)."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    # The state letter follows the last ")" because the command name may itself hold spaces or parentheses.
    return stat.rpartition(")")[2].split()[:1] == ["Z"]


def wait_until_gone(
    pid: int,
    alive: Callable[[int], bool],
    deadline: float = PROCESS_EXIT_DEADLINE_SECONDS,
) -> bool:
    """Poll until `pid` is absent or a zombie (not running any more); False when it still runs at the deadline."""
    end = time.monotonic() + deadline
    while True:
        if not alive(pid) or is_zombie(pid):
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(PROCESS_EXIT_POLL_SECONDS)


def tracked_paths(root: Path) -> list[str]:
    """Repository-relative paths Git lists as tracked or untracked-but-not-ignored (never an ignored file).
    A missing or failing Git fails the test: there is no fallback that could copy ignored trees."""
    try:
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "ls-files",
                "--cached",
                "--others",
                "--exclude-standard",
                "-z",
            ],
            capture_output=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        pytest.fail(f"git is required to copy {root} (tracked files only): {exc}")
    if proc.returncode != 0:
        pytest.fail(f"git ls-files failed in {root}: {proc.stderr.decode(errors='replace')}")
    return sorted({p for p in proc.stdout.decode("utf-8").split("\0") if p})


def copy_tracked(root: Path, target: Path) -> list[str]:
    """Copy only the files Git lists (links stay links, paths deleted from the working tree are skipped) and
    return the copied relative paths. No Git-ignored tree (models, data, runs, caches, secrets) is ever read; the
    only `.secrets` entry is the tracked README that AGENTS.md links to."""
    copied: list[str] = []
    for rel in tracked_paths(root):
        src, dst = root / rel, target / rel
        if not (src.exists() or src.is_symlink()):
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink():
            dst.symlink_to(os.readlink(src))
        elif src.is_file():
            shutil.copy2(src, dst)
        else:  # a tracked submodule or gitlink directory: not file content, skipped
            continue
        copied.append(rel)
    return copied


def load_scratch_dirs() -> Any:
    """`tests/scratch_dirs.py` by path (this tree has no `tests/` on `sys.path`): scratch directories that inherit the
    ACL of their parent instead of `tempfile.mkdtemp`'s owner-only ones (T-N209)."""
    path = Path(__file__).resolve().parents[3] / "tests" / "scratch_dirs.py"
    spec = importlib.util.spec_from_file_location("scratch_dirs", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_protected_names() -> Any:
    """`tests/protected_names.py` by path: this tree has no `tests/` on `sys.path`."""
    path = Path(__file__).resolve().parents[3] / "tests" / "protected_names.py"
    spec = importlib.util.spec_from_file_location("protected_names", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
