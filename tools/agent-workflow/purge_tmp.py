"""PM disk cleanup: archive small reports, then delete bulky temporary trees.

Usage:
  python purge_tmp.py archive-remove <worktree_dir>...   archive reports, then delete whole worktree dir
  python purge_tmp.py purge-children <dir> <glob>...      delete matching child dirs of <dir>
  python purge_tmp.py purge-older <dir> <hours>            delete children of <dir> older than <hours>

Never deletes a protected tree: ledgers, evidence, credentials, models and environments (PROTECTED_NAMES at any depth
below a target, links excluded) and any path that is, contains or lies inside the `cwd` of a busy CLI worker; each
refusal is reported. An unreadable worker registry refuses every deletion. Never reads file contents of any path under
a `.secrets` directory: only the entry names of a nested `.secrets` are counted (never printed) to tell the checked-out
placeholder `README.md` from real credentials. Links (symlinks, junctions) are never followed; deleting one removes
only the link.

Protection must be complete or nothing is removed: a directory that may hold a candidate manifest cannot be listed, or
a manifest cannot be read or parsed -> `refusing: ...` naming the path, exit 1, before any removal. A target that
cannot be listed or inspected is kept and reported with its path while the others are handled, and the command exits
1; a refusal for a protected tree or a busy worker and a removal that left something behind are reported on their
line and keep exit 0 (`archive-remove` exits 1 on any refusal).
"""

from __future__ import annotations

import contextlib
import fnmatch
import json
import os
import shutil
import stat
import sys
import time
from collections.abc import Iterator
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ARCHIVE = PROJECT / ".tmp" / "pm-archive"
REPORT_SUFFIXES = {".md", ".json", ".log", ".txt", ".patch"}
MAX_REPORT_BYTES = 2 * 1024 * 1024
# Safety invariant (AGENTS.md section 6): ledgers, evidence, credentials, models and environments are never deleted.
PROTECTED_NAMES = frozenset(
    {"pm-state", "pm-archive", "models", ".venv", "runs", ".secrets", "cli-jobs"}
)
PROTECTED_PAIRS = (("agy-work", "_results"),)  # (parent name, name): Gemini job results
# Every checkout holds `.secrets/README.md` and `models/README.md` (tracked placeholders): such a nested directory
# contains nothing to protect. Only a nested directory qualifies, never a target named on the command line.
PLACEHOLDER_DIRS = frozenset({".secrets", "models"})
PLACEHOLDER_FILES = frozenset({"README.md"})


def _is_link(path: str | os.PathLike[str]) -> bool:
    """Symlink or Windows reparse point (junction); `os.walk` and `Path.is_symlink` miss junctions on Python 3.12."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _error_line(path: object, exc: BaseException) -> str:
    return f"{path}: {exc.__class__.__name__}: {exc}"


def _walk(
    top: str | os.PathLike[str], errors: list[str] | None = None
) -> Iterator[tuple[str, list[str], list[str]]]:
    """`os.walk` that never descends into a link (junction included). `os.walk` drops a directory it cannot list
    unless it has an `onerror`; the failure is appended to `errors` (when given) as `<path>: <Type>: <message>`."""

    def note(exc: OSError) -> None:
        # A plain file (or an entry that vanished) has no listing to lose: only a real failure is recorded.
        if errors is not None and not isinstance(exc, (NotADirectoryError, FileNotFoundError)):
            errors.append(_error_line(exc.filename or top, exc))

    for root, dirs, files in os.walk(top, onerror=note):
        dirs[:] = [d for d in dirs if not _is_link(os.path.join(root, d))]
        yield root, dirs, files


def _inside_project(path: Path, allow_tmp_root: bool = False) -> Path:
    resolved = path.resolve()
    if PROJECT not in resolved.parents or resolved == PROJECT:
        raise SystemExit(f"refusing path outside project tmp: {resolved}")
    if allow_tmp_root and resolved == PROJECT / ".tmp":
        return resolved
    if (PROJECT / ".tmp") not in resolved.parents:
        raise SystemExit(f"refusing path outside .tmp: {resolved}")
    return resolved


def _protected_paths(path: Path) -> set[Path]:
    """Return files listed in any candidate manifest of the enclosing worktree or project.

    Frozen candidate manifests may bind small evidence files under `.tmp/`; deleting
    them breaks the freeze, so purge commands skip any tree that contains one. The set must be complete or the purge
    does not start: a directory that cannot be listed, a manifest that cannot be read or parsed, or a binding that
    cannot be resolved raises `SystemExit("refusing: ...")` naming the path.
    """
    root = path
    try:
        while root != PROJECT and not (root / ".git").exists():
            root = root.parent
    except OSError as error:
        raise SystemExit(f"refusing: cannot inspect {_error_line(root, error)}") from None
    protected: set[Path] = set()
    for manifest in _manifest_files(root):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except OSError as error:  # an unreadable manifest binds files we cannot see: refuse
            raise SystemExit(f"refusing: cannot read {_error_line(manifest, error)}") from None
        except ValueError as error:  # so does one that is not JSON (`UnicodeDecodeError` included)
            raise SystemExit(f"refusing: cannot parse {_error_line(manifest, error)}") from None
        entries = data.get("files", []) if isinstance(data, dict) else []
        for entry in entries:
            if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                try:
                    protected.add((root / entry["path"]).resolve())
                except (
                    OSError,
                    RuntimeError,
                ) as error:  # a hidden binding would unprotect its file: refuse
                    raise SystemExit(
                        f"refusing: cannot resolve {_error_line(manifest, error)}"
                    ) from None
    return protected


def _manifest_files(root: Path) -> list[Path]:
    """`.tmp/<directory>/candidate-manifest*.json` (the former `Path.glob` patterns; `.tmp/review` is one of the
    directories). `Path.glob` drops a listing error silently. Here `.tmp` or any of its directories that cannot be
    listed refuses the whole purge before any removal (fail closed, like an unreadable worker registry)."""
    tmp = root / ".tmp"
    found: list[Path] = []
    try:
        with os.scandir(tmp) as entries:
            children = sorted(Path(entry.path) for entry in entries)
    except FileNotFoundError:
        return found
    except OSError as error:
        raise SystemExit(f"refusing: cannot list {_error_line(tmp, error)}") from None
    for child in children:
        try:
            if not child.is_dir():
                continue
            with os.scandir(child) as entries:
                found += [
                    Path(entry.path)
                    for entry in entries
                    if fnmatch.fnmatch(entry.name, "candidate-manifest*.json")
                ]
        except OSError as error:
            # A manifest in this directory binds files in OTHER trees; without it the protection set is incomplete
            # and a removal that follows would be fail-open: nothing is removed.
            raise SystemExit(f"refusing: cannot list {_error_line(child, error)}") from None
    return found


def _holds_protected(candidate: Path, protected: set[Path]) -> bool:
    resolved = candidate.resolve()
    return any(item == resolved or resolved in item.parents for item in protected)


def _on_error(func, path, _exc):  # type: ignore[no-untyped-def]
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError as error:
        print(f"  could not remove {path}: {error.__class__.__name__}")


def _size(path: Path) -> int:
    total = 0
    for root, dirs, files in _walk(path):
        dirs[:] = [d for d in dirs if d != ".secrets"]
        for name in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(root, name)).st_size
    return total


def _worker_registry() -> Path:
    """Same location as cli_worker.REGISTRY (`<root>/.tmp/pm-state`), derived from this checkout's root."""
    return PROJECT / ".tmp" / "pm-state" / "cli-workers.json"


def _busy_cwds() -> list[Path]:
    """Working directories of busy CLI workers. A missing registry means no worker was ever started; an unreadable or
    malformed one, or a busy worker without a usable `cwd`, refuses every deletion (fail closed)."""
    registry = _worker_registry()
    try:
        present = registry.exists()
    except OSError as error:
        raise SystemExit(
            f"refusing: cannot inspect worker registry {_error_line(registry, error)}"
        ) from None
    if not present:
        return []
    try:
        data = json.loads(registry.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise SystemExit(f"refusing: cannot read worker registry {registry}: {error!r}") from None
    if not isinstance(data, dict):
        raise SystemExit(f"refusing: worker registry {registry} is not a JSON object")
    workers = data.get("workers", data)
    if not isinstance(workers, dict):
        raise SystemExit(f"refusing: worker registry {registry} has no worker table")
    busy: list[Path] = []
    for name, entry in workers.items():
        if not isinstance(entry, dict) or entry.get("status") != "busy":
            continue
        cwd = entry.get("cwd")
        if not isinstance(cwd, str) or not cwd:
            raise SystemExit(f"refusing: busy worker {name!r} has no usable cwd in {registry}")
        try:
            busy.append(Path(cwd).resolve())
        except (OSError, RuntimeError) as error:
            raise SystemExit(
                f"refusing: cannot resolve cwd of busy worker {name!r}: {error!r}"
            ) from None
    return busy


def _busy_conflict(target: Path, busy: list[Path]) -> Path | None:
    """A busy worker cwd that is the target, lies inside it or contains it."""
    resolved = target.resolve()
    for cwd in busy:
        if cwd == resolved or resolved in cwd.parents or cwd in resolved.parents:
            return cwd
    return None


def _is_placeholder(path: str) -> bool:
    """Only the tracked placeholder files, as regular files: nothing to protect (names only, nothing is opened)."""
    try:
        with os.scandir(path) as entries:
            return all(
                e.name in PLACEHOLDER_FILES and e.is_file(follow_symlinks=False) for e in entries
            )
    except OSError:
        return False


def _protected_name(parent: str, name: str) -> bool:
    # Case-folded: NTFS is case-insensitive, so `PM-State` or `.Secrets` is the same directory (fail closed on POSIX).
    folded = name.casefold()
    return (
        folded in PROTECTED_NAMES
        or (os.path.basename(parent).casefold(), folded) in PROTECTED_PAIRS
    )


def _protected_ancestor(target: Path) -> Path | None:
    """The target itself or the first directory between it and the project root that is protected: anything inside a
    protected tree is protected too (purging `.tmp/pm-state` children would delete the ledgers)."""
    for path in (target, *target.parents):
        if path == PROJECT or PROJECT not in path.parents:
            return None
        if _protected_name(str(path.parent), path.name):
            return path
    return None


def _find_protected(target: Path, errors: list[str] | None = None) -> Path | None:
    """The first protected directory that deleting `target` would remove or touch: the target, an ancestor or a
    nested one. A directory that cannot be listed is appended to `errors`: what it holds is unknown."""
    ancestor = _protected_ancestor(target)
    if ancestor is not None:
        return ancestor
    for root, dirs, _files in _walk(target, errors):
        for name in dirs:
            if not _protected_name(root, name):
                continue
            nested = os.path.join(root, name)
            if name.casefold() in PLACEHOLDER_DIRS and _is_placeholder(nested):
                continue
            return Path(nested)
    return None


def _refusal(target: Path, busy: list[Path], problems: list[str] | None = None) -> str | None:
    """Why `target` must not be deleted, or None. A link outside protected trees is never refused: removing it touches
    nothing behind it. A check that cannot run (an inspection error, a symlink loop) is a refusal that names its
    path, so one bad target never stops the others; such a refusal is also appended to `problems` (the command line
    exits 1), unlike a refusal for a protected tree or a busy worker, which is a policy decision."""
    try:
        return _checked_refusal(target, busy, problems)
    except (OSError, RuntimeError) as error:
        line = _error_line(target, error)
        if problems is not None:
            problems.append(line)
        return f"cannot inspect {line}"


def _checked_refusal(
    target: Path, busy: list[Path], problems: list[str] | None = None
) -> str | None:
    ancestor = _protected_ancestor(target)
    if ancestor is not None:
        return f"protected tree {ancestor}"
    if _is_link(target):
        return None
    unlistable: list[str] = []
    protected = _find_protected(target, unlistable)
    if protected is not None:
        return f"protected tree {protected}"
    if unlistable:  # fail closed: a protected directory may sit behind it
        if problems is not None:
            problems.append(unlistable[0])
        return f"cannot list {unlistable[0]}"
    cwd = _busy_conflict(target, busy)
    if cwd is not None:
        return f"busy worker cwd {cwd}"
    return None


def _remove_link(path: str) -> bool:
    """Remove a link itself (never its target); True only when it is really gone (Windows junctions need rmdir)."""
    if os.name == "nt":
        with contextlib.suppress(OSError):
            os.rmdir(path)
    with contextlib.suppress(OSError):
        os.unlink(path)
    return not os.path.lexists(path)


def _remove(path: str) -> bool:
    """Delete a link, tree or file; True only when nothing is left."""
    if _is_link(path):
        return _remove_link(path)
    if os.path.isdir(path):
        shutil.rmtree(path, onerror=_on_error)
    else:
        with contextlib.suppress(OSError):
            os.remove(path)
    return not os.path.lexists(path)


def _archive_reports(worktree: Path, problems: list[str] | None = None) -> int:
    """Copy the small reports of `<worktree>/.tmp` into the archive; returns how many. A directory that cannot be
    listed, a report that cannot be inspected and a copy that fails are appended to `problems`: the caller must not
    delete a tree whose reports were not all archived."""
    problems = problems if problems is not None else []
    tmp = worktree / ".tmp"
    count = 0
    try:
        if not tmp.is_dir() or _is_link(tmp):
            return 0
    except OSError as error:
        problems.append(_error_line(tmp, error))
        return 0
    target_root = ARCHIVE / worktree.name
    for root, dirs, files in _walk(tmp, problems):
        # Skip credentials, mutant copies and basetemps; reports live at shallow levels.
        dirs[:] = [
            d
            for d in dirs
            if d != ".secrets"
            and "mutant" not in d
            and not d.startswith(("mypy", "pytest", "tests"))
        ]
        for name in files:
            source = Path(root) / name
            if source.suffix.lower() not in REPORT_SUFFIXES or _is_link(source):
                continue
            try:
                if source.stat().st_size > MAX_REPORT_BYTES:
                    continue
                destination = target_root / source.relative_to(tmp)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
            except OSError as error:
                problems.append(_error_line(source, error))
                continue
            count += 1
    return count


def _link_location(path: Path) -> Path | None:
    """For a link (junction included) named on the command line: its own location, contained in `.tmp`, so that it is
    removed as a link. `Path.resolve` would follow it and make the command act on the tree behind it."""
    absolute = Path(os.path.abspath(path))
    if not _is_link(absolute):
        return None
    return _inside_project(absolute.parent, allow_tmp_root=True) / absolute.name


def _refuse_protected_parent(parent: Path) -> None:
    ancestor = _protected_ancestor(parent)
    if ancestor is not None:
        raise SystemExit(f"refusing: {parent} is inside protected tree {ancestor}")


def archive_remove(paths: list[str]) -> int:
    """Archive reports, then delete each worktree; returns how many targets were refused."""
    busy = _busy_cwds()
    refused = 0
    for raw in paths:
        try:
            worktree = _link_location(Path(raw)) or _inside_project(Path(raw))
        except (
            OSError,
            RuntimeError,
        ) as error:  # one target that cannot be resolved never stops the others
            print(f"{raw}: refused, cannot inspect {_error_line(raw, error)}")
            refused += 1
            continue
        reason = _refusal(worktree, busy)
        if reason:
            print(f"{worktree.name}: refused, {reason}")
            refused += 1
            continue
        is_link = _is_link(worktree)
        before = 0 if is_link else _size(worktree)
        problems: list[str] = []
        archived = 0 if is_link else _archive_reports(worktree, problems)
        if problems:  # reports that were not archived would be lost with the tree: keep it
            print(f"{worktree.name}: refused, reports not archived: {'; '.join(problems)}")
            refused += 1
            continue
        # Same removal path as the purge commands: a junction is removed as a link, never followed.
        if _remove(str(worktree)):
            state = "removed (link only)" if is_link else "removed"
        else:
            state = "left partially"
            refused += 1
        print(f"{worktree.name}: archived {archived} reports, {state}, ~{before / 2**30:.2f} GB")
    return refused


def purge_children(directory: str, patterns: list[str], problems: list[str] | None = None) -> int:
    """Delete matching children of <directory>; returns how many matches were refused or kept. A directory or child
    that cannot be listed or inspected is appended to `problems` (the command line exits 1) and kept; the other
    children are still handled."""
    problems = problems if problems is not None else []
    parent = _inside_project(Path(directory), allow_tmp_root=True)
    _refuse_protected_parent(parent)
    busy = _busy_cwds()
    protected = _protected_paths(parent)
    freed = kept = 0
    try:
        with os.scandir(parent) as entries:
            children = sorted(Path(entry.path) for entry in entries)
    except OSError as error:
        problems.append(_error_line(parent, error))
        print(f"{parent}: cannot list: {problems[-1]}")
        return 1
    for child in children:
        try:
            if child.name == ".secrets" or not (child.is_dir() or _is_link(child)):
                continue
            if not any(fnmatch.fnmatch(child.name, pattern) for pattern in patterns):
                continue
            held = _holds_protected(child, protected)
        except (OSError, RuntimeError) as error:
            problems.append(_error_line(child, error))
            print(f"  kept {child.name}: cannot inspect {problems[-1]}")
            kept += 1
            continue
        if held:
            print(f"  kept {child.name} (holds a manifest-bound file)")
            kept += 1
            continue
        reason = _refusal(child, busy, problems)
        if reason:
            print(f"  refused {child.name}: {reason}")
            kept += 1
            continue
        is_link = _is_link(child)
        size = 0 if is_link else _size(child)
        if not _remove(str(child)):
            print(f"  kept {child.name} ({'link' if is_link else 'left partially'})")
            kept += 1
            continue
        freed += size
        print(f"  removed {child.name} ({size / 2**30:.2f} GB){' (link only)' if is_link else ''}")
    print(f"{parent}: freed ~{freed / 2**30:.2f} GB")
    return kept


def purge_older(directory: str, hours: float, problems: list[str] | None = None) -> int:
    """Delete every child of <directory> not modified within the last <hours>; returns how many old ones were kept.
    A directory that cannot be listed and a child whose age or manifest binding cannot be determined are appended to
    `problems` (the command line exits 1); such a child is kept, never deleted, and the others are still handled."""
    problems = problems if problems is not None else []
    parent = _inside_project(Path(directory))
    _refuse_protected_parent(parent)
    cutoff = time.time() - hours * 3600
    busy = _busy_cwds()
    protected = _protected_paths(parent)
    removed = kept = refused = 0
    try:
        with os.scandir(parent) as entries:
            children = sorted(Path(entry.path) for entry in entries)
    except OSError as error:
        problems.append(_error_line(parent, error))
        print(f"{parent}: cannot list: {problems[-1]}")
        return 1
    for child in children:
        try:
            if child.name == ".secrets" or _holds_protected(child, protected):
                continue
            if os.lstat(child).st_mtime >= cutoff:
                kept += 1
                continue
        except (OSError, RuntimeError) as error:
            problems.append(_error_line(child, error))
            print(f"  kept {child.name}: cannot inspect {problems[-1]}")
            refused += 1
            continue
        reason = _refusal(child, busy, problems)
        if reason:
            print(f"  refused {child.name}: {reason}")
            refused += 1
        elif _remove(str(child)):
            removed += 1
        else:
            print(f"  kept {child.name} (could not remove: link or left partially)")
            refused += 1
    print(
        f"{parent}: removed {removed} entries, kept {kept} recent entries, "
        f"kept {refused} old entries (refused or not removable)"
    )
    return refused


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    usage = __doc__ or ""
    if not args:
        raise SystemExit(usage)
    command, *rest = args
    if command == "archive-remove" and rest:
        return 1 if archive_remove(rest) else 0
    problems: list[
        str
    ] = []  # listing and inspection errors: reported where they happen, and the exit code is 1
    if command == "purge-children" and len(rest) >= 2:
        purge_children(rest[0], rest[1:], problems)
    elif command == "purge-older" and len(rest) == 2:
        try:
            hours = float(rest[1])
        except ValueError:
            raise SystemExit(f"hours must be a number: {rest[1]!r}") from None
        purge_older(rest[0], hours, problems)
    else:
        raise SystemExit(f"unknown command or missing arguments: {command}\n{usage}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
