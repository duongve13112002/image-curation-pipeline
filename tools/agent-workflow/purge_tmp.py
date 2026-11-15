"""PM disk cleanup: archive small reports, then delete bulky temporary trees.

Usage:
  python purge_tmp.py archive-remove <worktree_dir>...   archive reports, then delete whole worktree dir
  python purge_tmp.py purge-children <dir> <glob>...      delete matching child dirs of <dir>
  python purge_tmp.py purge-older <dir> <hours>            delete children of <dir> older than <hours>
  python purge_tmp.py base-temp create <dir> --creator "<command>"   make and mark a new base temp (pytest: <dir>/bt)
  python purge_tmp.py base-temp list <dir>                 bounded listing of an existing tree and its digest
  python purge_tmp.py base-temp adopt <dir> --listing-sha <sha> --by "<decision>"   PM only: mark one listed tree

Never deletes a protected tree: ledgers, evidence, credentials, models and environments (PROTECTED_NAMES at any depth
below a target, links excluded) and any path that is, contains or lies inside the `cwd` of a busy CLI worker; each
refusal is reported. A verified base temp (marker file at its root bound to its path, directory identity and a nonce,
and the marker file's own identity and change time, in `.tmp/pm-state/base-temps.jsonl` of this checkout only, never
a worktree's) is the exception for nested names only:
what it holds are test fixtures. Its own name, its ancestors, busy workers and the candidate manifests of the enclosing
checkout and of every checkout inside the target are checked as for every target. A path through a link is refused.
Each target's identity is taken before the checks and compared again under a held handle before removal; directories
are removed through `anchored_fs` (held handles, links removed as entries, long Windows paths). An unreadable worker registry refuses every deletion. Never reads file contents of any path under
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

import argparse
import contextlib
import datetime as dt
import fnmatch
import hashlib
import importlib.util
import json
import os
import secrets
import shutil
import stat
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any


def _load_sibling(name: str) -> Any:
    """A module next to this script (it runs as a plain script, without a package)."""
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).resolve().parent / f"{name}.py"
        )
        if spec is None or spec.loader is None:
            raise SystemExit(f"cannot load {name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


anchored = _load_sibling("anchored_fs")

PROJECT = Path(__file__).resolve().parents[2]
ARCHIVE = PROJECT / ".tmp" / "pm-archive"
REPORT_SUFFIXES = {".md", ".json", ".log", ".txt", ".patch"}
MAX_REPORT_BYTES = 2 * 1024 * 1024
# Safety invariant (AGENTS.md section 6): ledgers, evidence, credentials, models and environments are never deleted.
PROTECTED_NAMES = frozenset(
    {"pm-state", "pm-archive", "models", ".venv", "runs", ".secrets", "cli-jobs"}
)
# (parent name, name): Gemini job results; pinned tool binaries such as gitleaks (decision 229)
PROTECTED_PAIRS = (("agy-work", "_results"), (".tmp", "tools"))
# Every checkout holds `.secrets/README.md` and `models/README.md` (tracked placeholders): such a nested directory
# contains nothing to protect. Only a nested directory qualifies, never a target named on the command line.
PLACEHOLDER_DIRS = frozenset({".secrets", "models"})
PLACEHOLDER_FILES = frozenset({"README.md"})
# Base temps (T-TOOL-4 D4). Protocol-bound: the marker file name and schema, and the ledger location under the
# protected `pm-state` tree. Safety-bound: the nonce size and the largest marker read.
MARKER_NAME = ".base-temp-marker.json"
# `/2` (T-TOOL-4L): the ledger also binds the marker file's identity and change time; `/1` markers never verify.
MARKER_SCHEMA = "base-temp/2"
MARKER_EVENTS = frozenset({"create", "adopt"})
LISTING_SCHEMA = "base-temp-listing/2"
NONCE_BYTES = 16
MAX_MARKER_BYTES = 64 * 1024
# Protocol-bound: prefix of the probe files that read the file-system clock while a marker is bound. Safety-bound:
# how long a mark waits for that clock to pass the marker's change time, and how often it looks.
CLOCK_PROBE_NAME = ".base-temp-clock-probe"
CLOCK_WAIT_SECONDS = 5.0
CLOCK_POLL_SECONDS = 0.01
# Layout: lines printed per section of `base-temp list`; the digest covers every entry.
LISTED_PER_SECTION = 40
GLOB_CHARS = frozenset("*?[")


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
    # A link or junction in any component (or another alias spelling) would make the command act on a tree other
    # than the one named: only the real spelling is accepted (T-TOOL-4 round 1, finding 5). A target that is itself a
    # link is handled by `_link_location`, which checks its parent here.
    if os.path.normcase(os.path.abspath(path)) != os.path.normcase(str(resolved)):
        raise SystemExit(
            f"refusing: {path} goes through a link or another spelling (it resolves to {resolved}); "
            "name the real path"
        )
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
    return _checkout_bindings(root)


def _checkout_bindings(root: Path) -> set[Path]:
    """The resolved files bound by the candidate manifests of one checkout (`root/.tmp/*/candidate-manifest*.json`);
    any failure raises `SystemExit("refusing: ...")` naming the path."""
    protected: set[Path] = set()
    for manifest in _manifest_files(root):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except OSError as error:  # an unreadable manifest binds files we cannot see: refuse
            raise SystemExit(f"refusing: cannot read {_error_line(manifest, error)}") from None
        except ValueError as error:  # so does one that is not JSON (`UnicodeDecodeError` included)
            raise SystemExit(f"refusing: cannot parse {_error_line(manifest, error)}") from None
        for bound in _bound_paths(manifest, data):
            try:
                protected.add((root / bound).resolve())
            except (OSError, RuntimeError, ValueError) as error:
                # a hidden binding would unprotect its file: refuse (`ValueError`: a NUL in the path)
                line = _error_line(manifest, error)
                raise SystemExit(f"refusing: cannot resolve {line}") from None
    return protected


def _bound_paths(manifest: Path, data: object) -> list[str]:
    """The `path` of every `files` entry. Any other shape (not an object, `files` missing, `null`, a number or not a
    list, an entry that is not an object with a string `path`) binds files we cannot see: refuse, naming the file,
    never read it as "binds nothing" (T-TOOL-4 D5)."""
    if not isinstance(data, dict):
        problem = f"top level is {type(data).__name__}, not an object"
    elif "files" not in data:
        problem = "no `files` key"
    elif not isinstance(data["files"], list):
        problem = f"`files` is {type(data['files']).__name__}, not a list"
    else:
        bad = [
            index
            for index, entry in enumerate(data["files"])
            if not isinstance(entry, dict) or not isinstance(entry.get("path"), str)
        ]
        if not bad:
            return [entry["path"] for entry in data["files"]]
        problem = f"`files` entry {bad[0]} has no string `path`"
    raise SystemExit(f"refusing: malformed candidate manifest {manifest}: {problem}")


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


def _size(path: Path) -> int:
    total = 0
    for root, dirs, files in _walk(_long(str(path))):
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


def _find_protected(
    target: Path,
    errors: list[str] | None = None,
    verified: list[dict[str, Any]] | None = None,
    checkouts: list[Path] | None = None,
) -> Path | None:
    """The first protected directory that deleting `target` would remove or touch: the target, an ancestor or a
    nested one. A directory that cannot be listed is appended to `errors`: what it holds is unknown. The ledger
    records of verified base temps met on the way go to `verified`; every checkout (a directory holding `.git`)
    outside them goes to `checkouts`, so that its candidate manifests are honoured too."""
    ancestor = _protected_ancestor(target)
    if ancestor is not None:
        return ancestor
    ledger = _LedgerCache()
    record, _problem = _base_temp_check(target, ledger)
    if record is not None:
        # a verified base temp: what it holds are test fixtures (links are removed, never entered)
        if verified is not None:
            verified.append(record)
        return None
    for root, dirs, files in _walk(target, errors):
        if checkouts is not None and (".git" in dirs or ".git" in files):
            checkouts.append(Path(root))
        walked: list[str] = []
        for name in dirs:
            nested = os.path.join(root, name)
            if _protected_name(root, name):
                if name.casefold() in PLACEHOLDER_DIRS and _is_placeholder(nested):
                    walked.append(name)
                    continue
                return Path(nested)
            record, _problem = _base_temp_check(Path(nested), ledger)
            if record is not None:
                # a verified base temp below the target: not entered, its fixtures may go
                if verified is not None:
                    verified.append(record)
                continue
            walked.append(name)
        dirs[:] = walked
    return None


def _refusal(
    target: Path,
    busy: list[Path],
    problems: list[str] | None = None,
    verified: list[dict[str, Any]] | None = None,
) -> str | None:
    """Why `target` must not be deleted, or None. A link outside protected trees is never refused: removing it touches
    nothing behind it. A check that cannot run (an inspection error, a symlink loop, a malformed manifest of a
    checkout inside the target) is a refusal that names its path, so one bad target never stops the others; such a
    refusal is also appended to `problems` (the command line exits 1), unlike a refusal for a protected tree or a
    busy worker, which is a policy decision. `verified` receives the ledger records of the base temps the removal
    would consume."""
    try:
        return _checked_refusal(target, busy, problems, verified)
    except (OSError, RuntimeError) as error:
        line = _error_line(target, error)
        if problems is not None:
            problems.append(line)
        return f"cannot inspect {line}"


def _checked_refusal(
    target: Path,
    busy: list[Path],
    problems: list[str] | None = None,
    verified: list[dict[str, Any]] | None = None,
) -> str | None:
    ancestor = _protected_ancestor(target)
    if ancestor is not None:
        return f"protected tree {ancestor}"
    if _is_link(target):
        return None
    unlistable: list[str] = []
    found: list[dict[str, Any]] = []
    checkouts: list[Path] = []
    protected = _find_protected(target, unlistable, found, checkouts)
    if protected is not None:
        return f"protected tree {protected}"
    if unlistable:  # fail closed: a protected directory may sit behind it
        if problems is not None:
            problems.append(unlistable[0])
        return f"cannot list {unlistable[0]}"
    # A checkout inside the target (the target itself for a worktree) has its own candidate manifests: a file they
    # bind keeps the target, and one that cannot be read or is malformed refuses it (round 1, finding 4).
    for checkout in checkouts:
        try:
            bound = _checkout_bindings(checkout)
        except SystemExit as refused:
            line = str(refused.code).removeprefix("refusing: ")
            if problems is not None:
                problems.append(line)
            return line
        if _holds_protected(target, bound):
            return f"holds a file bound by a candidate manifest of {checkout}"
    cwd = _busy_conflict(target, busy)
    if cwd is not None:
        return f"busy worker cwd {cwd}"
    if verified is not None:
        verified.extend(found)
    return None


def _remove_link(path: str) -> bool:
    """Remove a link itself (never its target); True only when it is really gone (Windows junctions need rmdir)."""
    if os.name == "nt":
        with contextlib.suppress(OSError):
            os.rmdir(path)
    with contextlib.suppress(OSError):
        os.unlink(path)
    return not os.path.lexists(path)


def _checked_identity(path: str | Path) -> list[int]:
    """The identity of the entry itself (never followed), taken before the checks run: the removal acts only on the
    entry that still has it (round 1, finding 3)."""
    return _identity(os.lstat(_long(str(path))))


def _remove(path: str, expected: list[int] | None = None) -> bool:
    """Delete a link, tree or file; True only when nothing is left. With `expected` (the identity the checks saw),
    an entry that was replaced since is kept and reported."""
    if expected is not None:
        try:
            now = _checked_identity(path)
        except OSError as error:
            print(f"  could not remove {_error_line(path, error)}")
            return False
        if now != expected:
            print(f"  could not remove {path}: replaced after it was checked; not removed")
            return False
    if _is_link(path):
        return _remove_link(path)
    if os.path.isdir(path):
        return _remove_tree(Path(path), expected)
    with contextlib.suppress(OSError):
        os.remove(path)
    return not os.path.lexists(path)


def _long(path: str) -> str:
    """The extended-length form of an absolute path on Windows (`\\\\?\\`, `\\\\?\\UNC\\`), so that a tree deeper than
    259 characters can be walked and removed whatever the system's long-path setting; unchanged elsewhere. Only
    for paths already checked for containment: the prefix turns off normalisation."""
    if os.name != "nt":
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith("\\\\?\\"):
        return absolute
    if absolute.startswith("\\\\"):
        return "\\\\?\\UNC\\" + absolute[2:]
    return "\\\\?\\" + absolute


def _plain(path: str) -> str:
    """Undo `_long` for comparison and reports."""
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    if path.startswith("\\\\?\\"):
        return path[4:]
    return path


def _clear_readonly(top: str) -> None:
    """Windows refuses to delete a read-only file (pytest fixtures copy Git objects): clear the attribute on regular
    files only, never through a link (a link is neither entered nor changed)."""
    if os.name != "nt":
        return
    for root, _dirs, files in _walk(top):
        for name in files:
            path = os.path.join(root, name)
            with contextlib.suppress(OSError):
                info = os.lstat(path)
                attributes = getattr(info, "st_file_attributes", 0)
                if (
                    stat.S_ISREG(info.st_mode)
                    and not attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    and attributes & stat.FILE_ATTRIBUTE_READONLY
                ):
                    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)


def _remove_tree(target: Path, expected: list[int] | None = None) -> bool:
    """Remove a directory through `anchored_fs`: every directory from the project root down is held open and entered
    without following links, a link or junction inside is removed as an entry, and paths use the long form. The
    target is held first (on Windows the held handle also blocks its rename or replacement) and its identity is
    compared with `expected` before anything inside is removed. True only when nothing is left; what could not be
    removed is printed with its path.

    Residual (accepted, T-FUP-A): the checks read the target by path before it is held, so the held contents may
    differ from what they saw; and `_identity` is (device, inode), so on ext4 or tmpfs a target deleted and re-created
    between `_checked_identity` and `open_dir` may reuse the number and pass. The marker's change-time binding
    (`_marker_stamp`) covers base-temp verification only, not this window."""
    failed: list[str] = []
    try:
        parts = target.parent.relative_to(PROJECT).parts
        with contextlib.ExitStack() as stack:
            parent = anchored.open_chain(stack, _long(str(PROJECT)), parts)
            held = parent.open_dir(target.name)
            with held:
                # One identity source on every platform (T-TOOL-4L): the held directory's own status through
                # `_identity`, as `_checked_identity` took it.
                now = _identity(held.stat())
                if expected is not None and now != expected:
                    raise anchored.Unsafe(f"{target}: replaced after it was checked; not removed")
                _clear_readonly(held.path)
                clean = True
                for entry in held.names():
                    clean = held.remove_tree(entry, [], failed) and clean
            # the handle is closed: Windows cannot remove a directory held without delete sharing
            if clean:
                if held.ident is not None and _identity(parent.lstat(target.name)) != now:
                    raise anchored.Unsafe(f"{target}: changed after it was emptied; not removed")
                parent.rmdir(target.name)
    except (anchored.Unsafe, anchored.NotFound, OSError, ValueError) as error:
        unsafe = isinstance(error, anchored.Unsafe)
        failed.append(str(error) if unsafe else _error_line(target, error))
    for line in failed[:3]:
        print(f"  could not remove {_plain(line)}")
    if len(failed) > 3:
        print(f"  ... {len(failed) - 3} more")
    return not os.path.lexists(_long(str(target)))


# ---- base temps (T-TOOL-4 D4) ---------------------------------------------------------------------------------------


def _ledger_path(root: Path | None = None) -> Path:
    """`<checkout>/.tmp/pm-state/base-temps.jsonl` (this checkout by default): inside a protected tree, so no purge
    command can remove it."""
    return (PROJECT if root is None else root) / ".tmp" / "pm-state" / "base-temps.jsonl"


def _key(path: str | Path) -> str:
    return os.path.normcase(_plain(str(path)))


class _LedgerCache:
    """The records of this checkout's ledger only (the PM's, where the purge runs), read once per check. A worktree's
    ledger is written by its worker and never trusted for a deletion (round 1, finding 1): a worker's base temp goes
    only after the PM adopts it. An unreadable ledger verifies nothing (fail closed)."""

    def __init__(self, root: Path | None = None) -> None:
        # `root`: another checkout's ledger, read ONLY by `_archive_reports` to skip reports (never for a deletion)
        self._root = root
        self._records: list[dict[str, Any]] | None = None

    def records(self) -> list[dict[str, Any]]:
        if self._records is None:
            self._records = []
            with contextlib.suppress(OSError):
                for line in _ledger_path(self._root).read_text(encoding="utf-8").splitlines():
                    with contextlib.suppress(ValueError):
                        record = json.loads(line)
                        if isinstance(record, dict):
                            self._records.append(record)
        return self._records


def _identity(info: os.stat_result) -> list[int]:
    """(device, file number). Unique over time on NTFS (the file reference number carries a sequence number bumped
    on reuse), NOT on ext4 or tmpfs, which hand a freed inode number to the next new entry (CI window 24)."""
    return [int(info.st_dev), int(info.st_ino)]


def _ctime_ns(info: os.stat_result) -> int:
    """POSIX: the status-change time, set when the entry is created and on every write, chmod, chown, link, unlink
    and rename of it, never settable by its owner (inode(7)). Windows (Python 3.11 and 3.12): the creation time."""
    return int(info.st_ctime_ns)


def _marker_stamp(info: os.stat_result) -> list[int]:
    """What the ledger binds of the marker file: a re-created marker is a new file, whose change time is later than
    the bound one because `_mark` waited for the file-system clock to pass it (`_await_clock`)."""
    return [*_identity(info), _ctime_ns(info)]


def _holds_checkout_state(target: Path) -> str | None:
    """Why `target` can never be a base temp: it is a checkout, a checkout's `.tmp`, or it holds a ledger."""
    if os.path.lexists(os.path.join(_long(str(target)), ".git")):
        return "a checkout is never a base temp"
    if target.name.casefold() == ".tmp":
        return "a checkout's .tmp is never a base temp"
    for ledger in ((".tmp", "pm-state"), ("pm-state",)):
        if os.path.lexists(os.path.join(_long(str(target)), *ledger, _ledger_path().name)):
            return "it holds a base-temp ledger"
    return None


def _base_temp_check(target: Path, ledger: _LedgerCache) -> tuple[dict[str, Any] | None, str]:
    """(the PM ledger record, "") when `target` is a verified base temp: a regular marker file at its root whose path
    and directory identity equal the live directory, and a record in this checkout's ledger with the same nonce,
    path and identity whose nonce no removal has consumed and whose marker stamp (identity and change time of the
    marker file) equals the live marker's. Otherwise (None, why not; "" when there is no marker). Copying a marker,
    moving or re-creating the tree (a reused inode number included), writing a marker by hand or replaying the
    marker of a removed tree never verifies."""
    marker = os.path.join(_long(str(target)), MARKER_NAME)
    try:
        info = os.lstat(marker)
    except FileNotFoundError:
        return None, ""
    except OSError as error:
        return None, f"marker cannot be inspected: {error.__class__.__name__}"
    attributes = getattr(info, "st_file_attributes", 0)
    if not stat.S_ISREG(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return None, "marker is not a regular file"
    if info.st_size > MAX_MARKER_BYTES:
        return None, "marker is too large"
    try:
        tree = os.lstat(_long(str(target)))
        with open(marker, "rb") as stream:
            opened = os.fstat(stream.fileno())
            record = json.loads(stream.read(MAX_MARKER_BYTES + 1))
    except (OSError, ValueError) as error:
        return None, f"marker cannot be read: {error.__class__.__name__}"
    if _identity(opened) != _identity(info):
        return None, "marker was replaced while it was read"
    # From the open file, as `_mark` took it: on NTFS a by-name `lstat` can report another creation time for a fresh
    # file than its handle does (experiment, T-TOOL-4L: 21 of 400 files, about 11 ms apart).
    stamp = _marker_stamp(opened)
    if _is_link(_long(str(target))) or not stat.S_ISDIR(tree.st_mode):
        return None, "the marked path is not a plain directory"
    state = _holds_checkout_state(target)
    if state is not None:
        return None, state
    if not isinstance(record, dict) or record.get("schema") != MARKER_SCHEMA:
        return None, f"marker does not match {MARKER_SCHEMA}"
    nonce, path, identity = record.get("nonce"), record.get("path"), record.get("identity")
    if not isinstance(nonce, str) or len(nonce) != 2 * NONCE_BYTES or not isinstance(path, str):
        return None, "marker has no usable nonce or path"
    if _key(path) != _key(target):
        return None, "marker names another path (copied or moved)"
    if identity != _identity(tree):
        return None, "the directory was replaced after it was marked"
    records = ledger.records()
    if any(e.get("event") == "removed" and e.get("nonce") == nonce for e in records):
        return None, "marker belongs to a tree that was already removed"
    for entry in records:
        if (
            entry.get("event") in MARKER_EVENTS
            and entry.get("nonce") == nonce
            and isinstance(entry.get("path"), str)
            and _key(entry["path"]) == _key(target)
            and entry.get("identity") == identity
        ):
            # a new marker file in a tree whose directory identity was reused
            if entry.get("marker") != stamp:
                return None, "the marker file was replaced or changed after it was marked"
            return entry, ""
    return None, "marker is not in the base-temp ledger"


def _base_temp_problem(target: Path, ledger: _LedgerCache) -> str | None:
    """None when `target` is a verified base temp, else why not ("" when there is no marker)."""
    record, problem = _base_temp_check(target, ledger)
    return None if record is not None else problem


def _consume(records: list[dict[str, Any]]) -> list[str]:
    """After a removal: one `removed` line per base temp it took, so its nonce never verifies again. Returns one
    problem line per `removed` line that could not be written (T-FUP-A, re-review P3 e): the caller prints it, goes on
    with its other targets and exits 1. Such a nonce stays unretired, but the tree is gone and a re-created marker
    never matches the bound marker stamp, so it cannot verify again either."""
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    problems: list[str] = []
    for record in records:
        try:
            _append_ledger(
                {
                    "schema": MARKER_SCHEMA,
                    "event": "removed",
                    "nonce": record.get("nonce"),
                    "path": record.get("path"),
                    "time": now,
                }
            )
        except OSError as error:
            problems.append(
                f"removed {record.get('path')} but its `removed` line was not written to "
                f"{_ledger_path()}: {error.__class__.__name__}"
            )
    return problems


def _append_ledger(record: dict[str, Any]) -> None:
    ledger = _ledger_path()
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with open(ledger, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def _write_marker(target: Path, record: dict[str, Any]) -> os.stat_result:
    """Exclusive create: an existing marker, file or link of that name refuses. Returns the written file's status,
    taken after the last write (closing changes no timestamp)."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(os.path.join(_long(str(target)), MARKER_NAME), flags, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(record, stream, ensure_ascii=False, sort_keys=True, indent=1)
        stream.flush()
        return os.fstat(stream.fileno())


def _fs_clock_ns(target: Path) -> int:
    """The change time the file system gives a new file in `target` now: a probe with a fresh random name (so no
    name tunnelling can lend it an old timestamp) is created, read and removed."""
    probe = os.path.join(_long(str(target)), f"{CLOCK_PROBE_NAME}-{secrets.token_hex(8)}")
    fd = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        # the real clock, never the `_ctime_ns` a test may double
        return int(os.fstat(fd).st_ctime_ns)
    finally:
        os.close(fd)
        os.unlink(probe)


def _await_clock(target: Path, bound_ns: int) -> None:
    """Return once a new file in `target` gets a change time later than `bound_ns`, so that no marker written after
    the mark (a re-created one included) can share the bound change time, even within one coarse timestamp
    granule. Refuses after `CLOCK_WAIT_SECONDS`."""
    deadline = time.monotonic() + CLOCK_WAIT_SECONDS
    while _fs_clock_ns(target) <= bound_ns:
        if time.monotonic() >= deadline:
            raise SystemExit(
                f"refusing: the file-system clock of {target} did not pass the marker's change time within "
                f"{CLOCK_WAIT_SECONDS} s; the directory is left unmarked"
            )
        time.sleep(CLOCK_POLL_SECONDS)


def _mark(target: Path, event: str, extra: dict[str, Any]) -> dict[str, Any]:
    """Bind `target` (an existing plain directory): marker first, then (after the file-system clock passed the
    marker's change time) the ledger line, which also binds the marker file's stamp. A marker without its ledger
    line never verifies; on any failure the marker is removed again, so the tree stays unmarked (fail closed)."""
    info = os.lstat(_long(str(target)))
    record = {
        "schema": MARKER_SCHEMA,
        "event": event,
        "path": str(target),
        "identity": _identity(info),
        "nonce": secrets.token_hex(NONCE_BYTES),
        "time": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        **extra,
    }
    written = _write_marker(target, record)
    try:
        _await_clock(target, int(written.st_ctime_ns))
        bound = {**record, "marker": _marker_stamp(written)}
        _append_ledger(bound)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(os.path.join(_long(str(target)), MARKER_NAME))
        raise
    return bound


def _base_temp_target(raw: str) -> Path:
    """A single, contained, unprotected path below `.tmp` for `create`, `list` and `adopt`; never a link."""
    if any(char in GLOB_CHARS for char in raw):
        raise SystemExit(f"refusing: {raw!r} looks like a glob; name exactly one directory")
    if _link_location(Path(raw)) is not None:
        raise SystemExit(f"refusing: {raw} is a link or junction")
    target = _inside_project(Path(raw))
    ancestor = _protected_ancestor(target)
    if ancestor is not None:
        raise SystemExit(f"refusing: {target} is or lies inside protected tree {ancestor}")
    return target


def base_temp_create(raw: str, creator: str) -> int:
    """Create a new, empty base temp directory and mark it. pytest deletes and re-creates the directory given as
    `--basetemp`, so pass `<dir>/bt` to pytest, never `<dir>` itself."""
    if not creator.strip():
        raise SystemExit("refusing: --creator must name the creating command")
    target = _base_temp_target(raw)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.mkdir(_long(str(target)))
    except FileExistsError:
        raise SystemExit(
            f"refusing: {target} exists; only a new directory is created and marked"
        ) from None
    if _is_link(target) or target.resolve() != target:
        raise SystemExit(f"refusing: {target} is not the plain directory that was created")
    record = _mark(target, "create", {"creator": creator.strip()})
    nonce, pytest_dir = record["nonce"], target / "bt"
    print(f"created base temp {target} (nonce {nonce}); pytest: --basetemp {pytest_dir}")
    return 0


def _kind(info: os.stat_result) -> str:
    attributes = getattr(info, "st_file_attributes", 0)
    if stat.S_ISLNK(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return "link"
    if stat.S_ISDIR(info.st_mode):
        return "dir"
    return "file" if stat.S_ISREG(info.st_mode) else "other"


# kind, relative POSIX path ("" = the root), size, mtime_ns, dev, inode
Row = tuple[str, str, int, int, int, int]


def _row(kind: str, relative: str, info: os.stat_result) -> Row:
    size = info.st_size if kind == "file" else 0
    return (kind, relative, size, info.st_mtime_ns, int(info.st_dev), int(info.st_ino))


def _inventory(target: Path) -> list[Row]:
    """One row per entry, the root included, links not entered, sorted by path. Each row carries the entry's
    identity and modification time, so a listing names these very files, not a look-alike tree: a moved, re-created
    or rewritten entry (same size included) changes the digest. File contents are not read (a base temp may hold
    gigabytes and fixture credentials). A directory that cannot be listed or an entry that cannot be inspected
    refuses: an adoption must see the whole tree."""
    top = _long(str(target))
    try:
        rows: list[Row] = [_row("dir", "", os.lstat(top))]
    except OSError as error:
        raise SystemExit(f"refusing: cannot inspect {_plain(_error_line(top, error))}") from None
    pending = [""]
    while pending:
        relative = pending.pop()
        # the extended-length form takes no `/`: join native components
        directory = os.path.join(top, *relative.split("/")) if relative else top
        try:
            with os.scandir(directory) as entries:
                names = sorted(entry.name for entry in entries)
            for name in names:
                child = f"{relative}/{name}" if relative else name
                info = os.lstat(os.path.join(directory, name))
                kind = _kind(info)
                rows.append(_row(kind, child, info))
                if kind == "dir":
                    pending.append(child)
        except OSError as error:
            line = _plain(_error_line(directory, error))
            raise SystemExit(f"refusing: cannot list {line}") from None
    return sorted(rows, key=lambda row: row[1])


def _listing_digest(target: Path, rows: list[Row]) -> str:
    """Bound to the listed path and to every row: the digest of one tree never names another path or tree."""
    lines = [LISTING_SCHEMA, _key(target)]
    lines += ["\t".join(str(field) for field in row) for row in rows]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _latest_listing(target: Path) -> str | None:
    """The digest of the newest `listing` line for `target` in this checkout's ledger."""
    latest = None
    for entry in _LedgerCache().records():
        if (
            entry.get("event") == "listing"
            and isinstance(entry.get("path"), str)
            and _key(entry["path"]) == _key(target)
        ):
            latest = entry.get("listing_sha256")
    return latest if isinstance(latest, str) else None


def _under_secrets(relative: str) -> bool:
    """True below a `.secrets` directory: such names are never printed (only counted in the digest)."""
    parts = relative.split("/")[:-1]
    return any(part.casefold() == ".secrets" for part in parts)


def base_temp_list(raw: str) -> int:
    """Print what an adoption would mark (bounded) and the digest `adopt` must be given."""
    target = _base_temp_target(raw)
    if not target.is_dir():
        raise SystemExit(f"refusing: {target} is not a directory")
    rows = _inventory(target)
    kinds = ("dir", "file", "link", "other")
    counts = {kind: sum(1 for row in rows if row[0] == kind) for kind in kinds}
    print(
        f"base temp candidate {target}: {len(rows)} entries ({counts['dir']} dirs, {counts['file']} files, "
        f"{counts['link']} links, {counts['other']} other), {sum(r[2] for r in rows) / 2**30:.3f} GB"
    )
    state = _base_temp_problem(target, _LedgerCache())
    print(f"marker: {'verified' if state is None else state or 'none'}")
    if (target / ".git").exists():
        print("has .git: a checkout, never adopted")
    sections = {
        "top level": [r for r in rows if r[1] and "/" not in r[1]],
        "protected names (fixtures once adopted)": [
            r
            for r in rows
            if r[0] in ("dir", "link")
            and _protected_name(r[1].rpartition("/")[0], r[1].rpartition("/")[2])
            and not _under_secrets(r[1])
        ],
        "links (removed as links, never entered)": [
            r for r in rows if r[0] == "link" and not _under_secrets(r[1])
        ],
        # A `.git` below the root (T-FUP-A, re-review P3 c): once adopted, the checkout's protected trees and
        # manifests no longer protect anything, so the PM must see it before giving the digest to `adopt`.
        "nested checkouts (not protected once adopted)": [
            r
            for r in rows
            if "/" in r[1]
            and r[1].rpartition("/")[2].casefold() == ".git"
            and not _under_secrets(r[1])
        ],
    }
    for title, section in sections.items():
        print(f"{title}: {len(section)}")
        for kind, path, size, *_identity_fields in section[:LISTED_PER_SECTION]:
            placeholder = (
                " placeholder"
                if kind == "dir"
                and path.rpartition("/")[2].casefold() in PLACEHOLDER_DIRS
                and _is_placeholder(_long(str(target.joinpath(*path.split("/")))))
                else ""
            )
            print(f"  {kind}{placeholder} {path}{f' ({size} B)' if kind == 'file' else ''}")
        if len(section) > LISTED_PER_SECTION:
            print(f"  ... {len(section) - LISTED_PER_SECTION} more")
    digest = _listing_digest(target, rows)
    try:
        _append_ledger(
            {
                "schema": MARKER_SCHEMA,
                "event": "listing",
                "path": str(target),
                "identity": list(rows[0][4:6]),
                "listing_sha256": digest,
                "time": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            }
        )
    except OSError as error:  # `adopt` accepts only a logged digest: print none
        raise SystemExit(
            f"refusing: the listing line was not written to {_ledger_path()}: {error.__class__.__name__}; "
            "no digest printed"
        ) from None
    print(f"listing sha256 {digest}")
    return 0


def base_temp_adopt(raw: str, listing_sha: str, by: str) -> int:
    """Mark one existing tree as a base temp after the PM read its `base-temp list`: refused unless the tree is
    still exactly what was listed. PM only (by convention; every adoption is a ledger line)."""
    if not by.strip():
        raise SystemExit("refusing: --by must name the decision or the user's words")
    target = _base_temp_target(raw)
    if not target.is_dir():
        raise SystemExit(f"refusing: {target} is not a directory")
    if os.path.lexists(target / ".git"):
        raise SystemExit(
            f"refusing: {target} is a checkout (has .git); adopt its base temps, never the worktree"
        )
    state = _holds_checkout_state(target)
    if state is not None:
        raise SystemExit(f"refusing: {target}: {state}")
    if os.path.lexists(os.path.join(_long(str(target)), MARKER_NAME)):
        raise SystemExit(f"refusing: {target} already holds {MARKER_NAME}")
    given = listing_sha.strip().lower()
    if given != _latest_listing(target):
        raise SystemExit(
            f"refusing: {listing_sha.strip()!r} is not the latest `base-temp list` digest of {target}; "
            "run `base-temp list` again and read it"
        )
    digest = _listing_digest(target, _inventory(target))
    if given != digest:
        raise SystemExit(
            f"refusing: {target} is not the tree that was listed (or the digest is wrong); run `base-temp list` again"
        )
    record = _mark(target, "adopt", {"by": by.strip(), "listing_sha256": digest})
    print(f"adopted base temp {target} (nonce {record['nonce']}), logged in {_ledger_path()}")
    return 0


def base_temp_main(args: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="purge_tmp.py base-temp")
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("create", help="make and mark a new base temp directory")
    create.add_argument("dir")
    create.add_argument("--creator", required=True, help="the command that will use it")
    listing = sub.add_parser("list", help="show what `adopt` would mark and its digest")
    listing.add_argument("dir")
    adopt = sub.add_parser("adopt", help="mark one listed tree (PM only)")
    adopt.add_argument("dir")
    adopt.add_argument("--listing-sha", required=True)
    adopt.add_argument("--by", required=True, help="decision number or the user's words")
    parsed = parser.parse_args(args)
    if parsed.action == "create":
        return base_temp_create(parsed.dir, parsed.creator)
    if parsed.action == "list":
        return base_temp_list(parsed.dir)
    return base_temp_adopt(parsed.dir, parsed.listing_sha, parsed.by)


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
    ledger = _LedgerCache()
    # A base temp the worker marked in its own ledger is skipped too (T-FUP-A, re-review P3 d). Archive only: skipping
    # reports never removes anything, and deletion still trusts the PM ledger alone (`_refusal`).
    own = _LedgerCache(worktree)
    for root, dirs, files in _walk(tmp, problems):
        # Skip credentials, mutant copies and basetemps (named or marked); reports live at shallow levels.
        dirs[:] = [
            d
            for d in dirs
            if d != ".secrets"
            and "mutant" not in d
            and not d.startswith(("mypy", "pytest", "tests"))
            and _base_temp_problem(Path(root) / d, ledger) is not None
            and _base_temp_problem(Path(root) / d, own) is not None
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
            # before the checks: the removal acts only on this entry
            identity = _checked_identity(worktree)
            # Same manifest protection as the purge commands (T-TOOL-4 class sweep): a candidate manifest of the
            # enclosing checkout may bind a file inside this target. A malformed manifest refuses the whole command.
            held = _holds_protected(worktree, _protected_paths(worktree.parent))
        except (
            OSError,
            RuntimeError,
        ) as error:  # one target that cannot be resolved never stops the others
            print(f"{raw}: refused, cannot inspect {_error_line(raw, error)}")
            refused += 1
            continue
        if held:
            print(f"{worktree.name}: refused, holds a manifest-bound file")
            refused += 1
            continue
        verified: list[dict[str, Any]] = []
        reason = _refusal(worktree, busy, verified=verified)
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
        unrecorded: list[str] = []
        if _remove(str(worktree), identity):
            unrecorded = _consume(verified)
            state = "removed (link only)" if is_link else "removed"
        else:
            state = "left partially"
            refused += 1
        print(f"{worktree.name}: archived {archived} reports, {state}, ~{before / 2**30:.2f} GB")
        for line in unrecorded:
            print(f"  {line}")
        refused += 1 if unrecorded else 0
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
            identity = _checked_identity(child)  # before the checks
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
        verified: list[dict[str, Any]] = []
        reason = _refusal(child, busy, problems, verified)
        if reason:
            print(f"  refused {child.name}: {reason}")
            kept += 1
            continue
        is_link = _is_link(child)
        size = 0 if is_link else _size(child)
        if not _remove(str(child), identity):
            print(f"  kept {child.name} ({'link' if is_link else 'left partially'})")
            kept += 1
            continue
        unrecorded = _consume(verified)
        freed += size
        print(f"  removed {child.name} ({size / 2**30:.2f} GB){' (link only)' if is_link else ''}")
        for line in unrecorded:
            print(f"  {line}")
        problems.extend(unrecorded)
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
            identity = _checked_identity(child)  # before the checks
        except (OSError, RuntimeError) as error:
            problems.append(_error_line(child, error))
            print(f"  kept {child.name}: cannot inspect {problems[-1]}")
            refused += 1
            continue
        verified: list[dict[str, Any]] = []
        reason = _refusal(child, busy, problems, verified)
        if reason:
            print(f"  refused {child.name}: {reason}")
            refused += 1
        elif _remove(str(child), identity):
            unrecorded = _consume(verified)
            for line in unrecorded:
                print(f"  {line}")
            problems.extend(unrecorded)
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
    if command == "base-temp":
        return base_temp_main(rest)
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
