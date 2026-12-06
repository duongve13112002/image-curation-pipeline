"""End-of-session sweep of the directory names that `tools/agent-workflow/purge_tmp.py` protects (T-PURGEMODELS, D5).

A test that exercises a credential, state or model-store rule needs the literal protected name (`.secrets`, `runs`,
`.venv`, `pm-state`, `cli-jobs`, `models`) inside its fake project root. `purge_tmp.py` refuses any tree holding such a
directory (AGENTS.md section 6), so a finished pytest base temp stayed on disk. The session fixture of `tests/conftest.py`
and of `tools/agent-workflow/tests/conftest.py` calls `sweep_protected` at the end of the session, on the session's own
`tmp_path_factory.getbasetemp()` only.

Safety, not convenience: the sweep refuses (raises `SweepRefused`, deletes nothing) unless the base temp is a plain path
below the `.tmp` of the project or worktree root (for a worktree under `<main>/.tmp/worktrees/`, also the main
checkout's `.tmp` outside `.tmp/worktrees`), is not itself inside a protected tree, and the guard module belongs to
the same checkout. Names come from the guard itself (`_protected_name`), so a name added there is covered. Directories
are removed through the guard's own `_remove` (held handles through `anchored_fs`, links removed as entries and never
entered, long Windows paths). File contents are never read, and no name below a `.secrets` entry is ever printed.

Platform note (Linux, Windows, Python 3.11 and 3.12): `os.scandir`, `os.path` and the guard only."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
from pathlib import Path
from types import ModuleType
from typing import Any

REPO = Path(__file__).resolve().parents[1]
GUARD_SCRIPT = REPO / "tools" / "agent-workflow" / "purge_tmp.py"
# test-only: the most entries one sweep lists before it fails instead of looping on a runaway tree
MAX_ENTRIES = 1_000_000
_SECRETS = ".secrets"

_guard: ModuleType | None = None


class SweepRefused(RuntimeError):
    """The sweep did not run, or could not finish; nothing outside the protected directories was touched."""


def guard() -> Any:
    """`purge_tmp.py` loaded by path under a private module name (it runs as a script, not as a package)."""
    global _guard
    if _guard is None:
        spec = importlib.util.spec_from_file_location("purge_tmp_sweep", GUARD_SCRIPT)
        if spec is None or spec.loader is None:
            raise SweepRefused(f"cannot load the purge guard {GUARD_SCRIPT}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _guard = module
    return _guard


def _real(path: str | os.PathLike[str]) -> Path:
    return Path(os.path.realpath(path))


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a)) == os.path.normcase(str(b))


def checked_base(base: Path, project_root: Path) -> Path:
    """The real path of `base`, or `SweepRefused` on any doubt about where it is."""
    g = guard()
    spelled = Path(os.path.abspath(base))
    real = _real(base)
    if not _same(spelled, real):
        raise SweepRefused(
            f"base temp {spelled} goes through a link or another spelling (it resolves to {real})"
        )
    project = _real(project_root)
    # A worktree at `<main>/.tmp/worktrees/<n>` may also run with its base temp below the main checkout's `.tmp`: the
    # agy test runner's TEMP is `<main>/<agy.test_tmp_dir>/<id8>/t` (T-AGYTMP, the Windows 259-character limit).
    owners = [project]
    if project.parent.name == "worktrees" and project.parent.parent.name == ".tmp":
        owners.append(project.parent.parent.parent)
    owner = next((root for root in owners if root / ".tmp" in real.parents), None)
    if owner is None:
        raise SweepRefused(
            f"base temp {real} is not below {project / '.tmp'}: nothing was swept; run pytest with `--basetemp` "
            "under the project's `.tmp/` (AGENTS.md section 6)"
        )
    if owner != project and project.parent in real.parents:
        raise SweepRefused(
            f"base temp {real} lies below {project.parent}, not in the main checkout's own `.tmp`"
        )
    if not _same(_real(g.PROJECT), project):
        raise SweepRefused(f"the purge guard {GUARD_SCRIPT} belongs to {g.PROJECT}, not to {project}")
    parent = owner
    for part in real.relative_to(owner).parts:
        if g._protected_name(str(parent), part):
            raise SweepRefused(f"base temp {real} lies inside the protected tree {parent / part}")
        parent = parent / part
    return real


def find_protected(base: Path) -> list[Path]:
    """Every directory or link below `base` (never `base` itself) whose name the guard protects. No link is entered;
    a protected directory is listed, not descended into."""
    g = guard()
    found: list[Path] = []
    seen = 0
    stack = [os.fspath(base)]
    while stack:
        directory = stack.pop()
        try:
            with os.scandir(directory) as scanned:
                entries = list(scanned)
        except OSError as error:
            raise SweepRefused(f"cannot list {directory}: {error.__class__.__name__}") from None
        for entry in entries:
            seen += 1
            if seen > MAX_ENTRIES:
                raise SweepRefused(f"more than {MAX_ENTRIES} entries below {base}: nothing was removed")
            if g._is_link(entry.path):
                if g._protected_name(directory, entry.name):
                    found.append(Path(entry.path))  # removed as an entry; what it points to is never touched
            elif entry.is_dir(follow_symlinks=False):
                if g._protected_name(directory, entry.name):
                    found.append(Path(entry.path))
                else:
                    stack.append(entry.path)
    return sorted(found)


def sweep_protected(base: Path, project_root: Path = REPO) -> int:
    """Remove every protected-name directory (and protected-name link) below `base`; returns how many. Raises
    `SweepRefused` when the base temp is not acceptable or something could not be removed."""
    g = guard()
    real = checked_base(base, project_root)
    if not real.is_dir():
        return 0
    removed = 0
    failures: list[str] = []
    for path in find_protected(real):
        try:
            identity = g._checked_identity(path)
        except OSError as error:
            failures.append(f"{path}: {error.__class__.__name__}")
            continue
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gone = g._remove(os.fspath(path), identity)
        if gone and not os.path.lexists(path):
            removed += 1
            continue
        # the guard prints one line per entry it could not remove: never show a name below a `.secrets` entry
        shown = [line.strip() for line in out.getvalue().splitlines() if _SECRETS not in line.casefold()]
        hidden = len(out.getvalue().splitlines()) - len(shown)
        detail = "; ".join(shown) + (f" ({hidden} detail line(s) under {_SECRETS} hidden)" if hidden else "")
        failures.append(f"{path}: not removed{': ' + detail if detail else ''}")
    if failures:
        raise SweepRefused("protected-name directories left in the base temp: " + " | ".join(failures))
    return removed
