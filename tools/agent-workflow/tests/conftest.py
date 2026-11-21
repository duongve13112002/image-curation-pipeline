"""Shared test settings for tools/agent-workflow/tests.

Property-based tests (decision 130): the default `ci` profile is derandomized and keeps no example database, so CI
and local runs see the same examples; reviewers hunt with `--hypothesis-profile=explore`. Hypothesis storage stays
under the project-local `.tmp` (as tests/conftest.py).
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import hypothesis
import pytest
from hypothesis import settings

HOOKS = Path(__file__).resolve().parents[1] / "hooks"
# The guard hooks import their siblings by name (they run with `python -I`).
sys.path.insert(0, str(HOOKS))

hypothesis.configuration.set_hypothesis_home_dir(
    os.environ.get("HYPOTHESIS_STORAGE_DIRECTORY")
    or Path(__file__).resolve().parents[3] / ".tmp" / "hypothesis"
)
settings.register_profile("ci", derandomize=True, database=None, deadline=None)
settings.register_profile("explore", max_examples=2000, database=None, deadline=None)
settings.load_profile("ci")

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


def _load_protected_names() -> Any:
    """`tests/protected_names.py` by path: this tree has no `tests/` on `sys.path`."""
    path = Path(__file__).resolve().parents[3] / "tests" / "protected_names.py"
    spec = importlib.util.spec_from_file_location("protected_names", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session", autouse=True)
def _base_temp_holds_no_protected_name(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """The fake checkouts of these tests hold `.venv`, `.secrets`, `runs`, `pm-state`, `cli-jobs` on purpose; remove
    them from this session's own base temp at the end so the finished base temp can be purged (T-PURGEMODELS).
    Refuses, deleting nothing, when the base temp is not below the project's `.tmp/`."""
    base = tmp_path_factory.getbasetemp()
    yield
    _load_protected_names().sweep_protected(base)


@pytest.fixture(scope="session")
def guard_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A fixture Git repository laid out like the project: tracked `tasks/STATUS.md` and `src/fix.py`, a tracked
    file forced under `.tmp/`, a registered worktree `.tmp/worktrees/wt1`, a junction `.tmp/junction_to_root` to the
    root, and untracked `.tmp/scratch/` and `runs/`."""
    repo = Path(os.path.realpath(tmp_path_factory.mktemp("guard-repo")))
    git(repo, "init", "-q", "-b", "main")
    (repo / ".gitattributes").write_bytes(GITATTRIBUTES.encode())
    (repo / ".gitignore").write_bytes(b".tmp/\nruns/\n")
    for rel, data in {
        "tasks/STATUS.md": b"# status\n",
        "src/fix.py": b"x = 1\n",
        "docs/a.md": b"a\n",
        "assets/sample.png": b"\x89PNG\r\n\x1a\n\x00\x00\r\n",
        "frontend/app.js": b"let a = 1;\n",
        ".tmp/tracked.txt": b"tracked under .tmp\n",
    }.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    git(repo, "add", "-A")
    git(repo, "add", "-f", ".tmp/tracked.txt")
    git(repo, "commit", "-q", "-m", "fixture")
    (repo / ".tmp" / "worktrees").mkdir(parents=True)
    git(repo, "worktree", "add", "-q", str(repo / ".tmp" / "worktrees" / "wt1"), "-b", "wt1")
    (repo / ".tmp" / "scratch").mkdir()
    (repo / "runs").mkdir()
    make_link(repo / ".tmp" / "junction_to_root", repo)
    return repo


@pytest.fixture
def deny_os(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    """`deny_os(name, *paths)`: `os.<name>` (`scandir`, `stat` or `lstat`) raises a real-shaped `PermissionError`
    (errno, message, filename) for exactly these paths and runs the real call for everything else, so a library that
    swallows nothing sees the same error a denied ACL gives. Paths are compared as normalised strings and are never
    resolved: on POSIX `Path.resolve` itself calls `os.lstat`, so a double that resolves inside it recurses (CI-4)."""
    import errno

    def deny(name: str, *paths: object) -> None:
        real = getattr(os, name)
        keys = {os.path.normcase(os.fspath(p)) for p in paths}  # type: ignore[call-overload]

        def guarded(path: object = ".", *args: object, **kwargs: object) -> object:
            if isinstance(path, str | bytes | os.PathLike) and (
                os.path.normcase(os.fspath(path)) in keys
            ):
                raise PermissionError(errno.EACCES, "denied by test", os.fspath(path))
            return real(path, *args, **kwargs)

        monkeypatch.setattr(os, name, guarded)

    return deny
