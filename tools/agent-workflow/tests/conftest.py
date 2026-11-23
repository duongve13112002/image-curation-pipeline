"""Shared test settings for tools/agent-workflow/tests.

Property-based tests (decision 130): the default `ci` profile is derandomized and keeps no example database, so CI
and local runs see the same examples; reviewers hunt with `--hypothesis-profile=explore`. Hypothesis storage stays
under the project-local `.tmp` (as tests/conftest.py).

Fixtures only: plain helpers live in `aw_helpers` (tests import that, never `conftest`; see its docstring).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import hypothesis
import pytest
from aw_helpers import GITATTRIBUTES, _load_protected_names, git, make_link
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
