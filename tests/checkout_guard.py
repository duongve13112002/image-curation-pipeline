"""Guard of the checkout (T-012e): a test must write only under its own temporary root, never into the repository it runs
in (AGENTS.md section 6: `models/` holds verified artifacts only, `.cache/` and `data/` are real working trees).

Two layers, both in `tests/conftest.py` or the helpers that write files under a caller-supplied `root`:

- `refuse_checkout_target(path)` is called by a helper before it writes; a path inside the repository outside `.tmp/`
  raises `CheckoutWriteError` at the line that would have written (the cause, not a symptom afterwards).
- `snapshot(repo)` / `changed_since(before, repo)` back a session-wide check that lists any new, removed or changed file
  of the guarded trees at the end of the run (the net for a writer that has no call to the first layer).

Platform note (Linux and Python 3.11): `pathlib` only; paths are resolved through links before the comparison."""

from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# Trees that hold real artifacts or data of the checkout; a test run must leave them as they were. (`.tmp/` is the one
# place of the repository where a test may write: pytest's `--basetemp` and the worktree scratch live there.)
GUARDED_TREES = ("models", ".cache", "data")
_ALLOWED = ".tmp"


class CheckoutWriteError(AssertionError):
    """A test tried to write into the repository checkout outside `.tmp/`."""


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def refuse_checkout_target(path: str | os.PathLike[str], *, repo: Path = REPO) -> Path:
    """Return the resolved `path`; raise `CheckoutWriteError` when it lies in `repo` but not under `repo/.tmp`."""
    resolved = Path(path).resolve()
    root = repo.resolve()
    if _inside(resolved, root) and not _inside(resolved, root / _ALLOWED):
        raise CheckoutWriteError(
            f"a test would write into the checkout: {resolved} is inside {root} but outside {root / _ALLOWED}; "
            "use pytest's tmp_path (a temporary project root) instead"
        )
    return resolved


def snapshot(repo: Path = REPO) -> dict[str, tuple[int, int]]:
    """(size, mtime_ns) of every file below the guarded trees of `repo`, keyed by its POSIX relative path. Links are
    not followed (a link is one entry)."""
    state: dict[str, tuple[int, int]] = {}
    for name in GUARDED_TREES:
        top = repo / name
        if not top.is_dir() or top.is_symlink():
            continue
        for current, dirs, files in os.walk(top, followlinks=False):
            dirs[:] = [d for d in dirs if not (Path(current) / d).is_symlink()]
            for file_name in files:
                path = Path(current) / file_name
                try:
                    info = path.lstat()
                except OSError:
                    continue  # removed while walking: the comparison at the end reports it if it matters
                state[path.relative_to(repo).as_posix()] = (info.st_size, info.st_mtime_ns)
    return state


def changed_since(before: dict[str, tuple[int, int]], repo: Path = REPO) -> list[str]:
    """Human-readable lines for every file added, removed or changed in the guarded trees since `before`."""
    after = snapshot(repo)
    lines = [f"added: {name}" for name in sorted(after.keys() - before.keys())]
    lines += [f"removed: {name}" for name in sorted(before.keys() - after.keys())]
    lines += [
        f"changed: {name}"
        for name in sorted(n for n in before.keys() & after.keys() if before[n] != after[n])
    ]
    return lines


def assert_unchanged(before: dict[str, tuple[int, int]], repo: Path = REPO) -> None:
    """Raise `CheckoutWriteError` listing (at most 20) the files of the guarded trees that differ from `before`."""
    changes = changed_since(before, repo)
    if changes:
        shown = "\n  ".join(changes[:20])
        raise CheckoutWriteError(
            f"the test run changed the checkout ({len(changes)} file(s) under {GUARDED_TREES}):\n  {shown}"
        )
