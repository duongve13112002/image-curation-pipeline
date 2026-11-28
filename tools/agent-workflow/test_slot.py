"""Run one test command inside a machine-wide test slot (user decision 197).

Usage: python -B test_slot.py -- <command> [args...]
At most N test commands run at once, N read from .tmp/pm-state/test-slots/max
(4 normally, 2 while a GPU job runs). The command waits for a free slot, runs,
and its exit code is returned. A slot is reclaimed only when its owner is provably gone: a process that cannot be
queried (access denied, another sandbox or account) counts as alive.

The slot directory is always the MAIN checkout's, also for a copy of this script inside a linked worktree (resolved
from the worktree's `.git` pointer and git's back-pointer in the main `.git`, which this needs to read); a checkout
whose main checkout cannot be resolved or verified exits 2 instead of taking a private lock (T-TOOLP3). `max` lives in
`test-slots/`; the lock files live in `test-slots/locks/`, the only directory Codex workers may write
(codex_backend.slot_grant), so a worker cannot change the limit. Locks of the older flat layout
(`test-slots/slot-N.lock`) still count while their owner is alive.

A bare command name (`python`, `pytest`, `ruff`) is looked up first in the directory of the interpreter that runs
this script (a virtual environment's `Scripts`/`bin`, never resolved through its link), then on PATH, and that
directory leads PATH for the child too: `<venv python> test_slot.py -- python -m pytest` runs the venv, not the
first `python` on PATH (T-TOOL-4 C3). A command that names a path is used as given.

On Windows the child inherits an error mode that turns off the crash (Windows Error Reporting), critical-error and
open-file dialogs, so a crashed test process ends with its exit code instead of waiting for a click (T-SEMODE,
docs/note/N186). Linux is unchanged.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any


def _load_no_window() -> Any:
    """hooks/no_window.py, the shared hidden-console `creationflags` (decision 562); loaded by path."""
    path = Path(__file__).resolve().parent / "hooks" / "no_window.py"
    spec = importlib.util.spec_from_file_location("no_window", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


no_window = _load_no_window()

ROOT = Path(__file__).resolve().parents[2]
# artifact-bound: the slot directory holding `max`; Codex workers may NOT write it (they could change the limit)
SLOTS_PARTS = (".tmp", "pm-state", "test-slots")
# artifact-bound: the lock files; the one directory Codex workers may write (codex_backend.LOCK_PARTS equals it)
LOCKS_PARTS = (*SLOTS_PARTS, "locks")
# artifact-bound: a tracked file of this project; the resolved main checkout must hold it
PROJECT_MARKER = (".agents", "project.json")
ERROR_INVALID_PARAMETER = (
    87  # protocol-bound: what Windows OpenProcess reports for a process id that does not exist
)
# Test seam only: None means "the main checkout's directory" (slots_dir). Never a deployment setting.
SLOTS: Path | None = None
POLL_SECONDS = 15.0
# protocol-bound (review 3 F1, F4): Windows opens a file a reader holds without FILE_SHARE_DELETE, so its unlink
# fails (PermissionError, WinError 32) while the read lasts; a read of a lock record lasts microseconds, so 20 tries
# 10 ms apart (0.2 s at most) outlast it, and a longer hold leaves the file for the caller's next round
UNLINK_TRIES = 20
UNLINK_PAUSE_SECONDS = 0.01
# artifact-bound (review 3 F3): the staged record of `_publish` (never matches the `slot-*.lock` globs)
STAGE_PREFIX = "stage-"
WINDOWS_PID_MAX = 2**32 - 1  # protocol-bound: a Windows process id is a DWORD
NATIVE_WINDOWS = hasattr(sys, "getwindowsversion")
# safety-bound: SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX. An unattended runner must never
# block on a dialog, so this is a fixed invariant, not a profile setting.
ERROR_MODE_FLAGS = 0x0001 | 0x0002 | 0x8000


class SlotWaitStopped(Exception):
    """`acquire(stop=...)`: the caller's stop event was set while it waited; no slot is held (T-AGYMATRIX)."""


class SlotRootError(Exception):
    """The main checkout cannot be resolved; the message is a fixed phrase (no path, no file text)."""


def main_checkout(checkout: Path) -> Path:
    """The main checkout of the repository that `checkout` belongs to (itself, or the owner of a linked worktree).

    A `.git` that is a link or a junction is refused (it would make a worktree look like a main checkout). A real
    directory means this is the main checkout. A `gitdir: <main>/.git/worktrees/<name>` file means a linked worktree
    (same location `git rev-parse --git-common-dir` reports) and is trusted only when git's back-pointer
    `<gitdir>/gitdir` names this checkout's `.git`. Anything else is refused, never guessed.
    """
    marker = checkout / ".git"
    try:
        info = marker.lstat()
    except FileNotFoundError:
        raise SlotRootError("the checkout has no .git entry") from None
    except (OSError, ValueError):
        raise SlotRootError("the .git entry cannot be inspected") from None
    if (
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise SlotRootError("the .git entry is a link")
    if stat.S_ISDIR(info.st_mode):
        return checkout.resolve()
    if not stat.S_ISREG(info.st_mode):
        raise SlotRootError("the .git entry is neither a directory nor a file")
    pointer = _first_line(marker)
    if not pointer.startswith("gitdir:"):
        raise SlotRootError("the .git file is not a gitdir pointer")
    gitdir = _resolve(pointer[len("gitdir:") :].strip(), checkout)
    common = gitdir.parent.parent
    if (
        gitdir.parent.name != "worktrees"
        or common.name != ".git"
        or not common.is_dir()
        or not gitdir.is_dir()
    ):
        raise SlotRootError("the checkout is not a linked worktree of a main checkout")
    back = _resolve(_first_line(gitdir / "gitdir"), gitdir)
    if os.path.normcase(str(back)) != os.path.normcase(str(marker.resolve())):
        raise SlotRootError("the main repository does not list this checkout as its worktree")
    return common.parent


def _first_line(path: Path) -> str:
    """First line of a small text file; `utf-8-sig` so a BOM written by a Windows tool does not hide the keyword."""
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        raise SlotRootError("a git pointer file is unreadable") from None
    return lines[0].strip() if lines else ""


def _resolve(text: str, base: Path) -> Path:
    try:
        path = Path(text)
        return (path if path.is_absolute() else base / path).resolve()
    except (OSError, RuntimeError, ValueError):  # ValueError: an embedded NUL
        raise SlotRootError("a git pointer cannot be resolved") from None


def slots_dir() -> Path:
    """The slot directory (`max`) of the main checkout, shared by the canonical script and every worktree copy."""
    if SLOTS is not None:
        return SLOTS
    main = main_checkout(ROOT)
    if not main.joinpath(*PROJECT_MARKER).is_file():
        raise SlotRootError("the main checkout is not this project")
    return main.joinpath(*SLOTS_PARTS)


def locks_dir() -> Path:
    """Where the lock files live: `locks/` below the slot directory (the only part a Codex worker may write)."""
    return slots_dir() / "locks"


def _limit() -> int:
    slots = slots_dir()
    try:
        value = int((slots / "max").read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 2  # Unknown state: assume the stricter GPU-time limit.
    return value if 1 <= value <= 8 else 2


def _windows_alive(kernel32: Any, last_error: Callable[[], int], pid: int) -> bool:
    """Windows liveness with the OS calls injected (a labelled double in tests). Only "no such process"
    (ERROR_INVALID_PARAMETER) or an exit code means dead; a process that cannot be opened (access denied: another
    account or sandbox) or inspected counts as alive, so its live lock is never deleted."""
    import ctypes

    # T-P3B: a lock text no process can own is never provably gone, and never reaches an OS call that would raise
    if not 0 < pid <= WINDOWS_PID_MAX:
        return True
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return last_error() != ERROR_INVALID_PARAMETER
    try:
        code = ctypes.c_ulong()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return bool(code.value == 259)  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _alive(pid: int) -> bool:
    if NATIVE_WINDOWS:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        # review 3 F3: DWORD dwDesiredAccess, BOOL bInheritHandle, DWORD dwProcessId (as agy_guard sets it)
        kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        return _windows_alive(kernel32, ctypes.get_last_error, pid)
    if pid <= 0:  # `kill(0 | -1, 0)` addresses a process group or every process: not a lock owner
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OverflowError:
        return True  # T-P3B: a PID beyond `pid_t`; a lock text alone never proves its owner gone
    except OSError:
        return True  # EPERM (another user or sandbox) or anything unknown: the owner may still run
    return True


def _suppress_error_dialogs() -> int | None:
    """OR the dialog-suppressing flags into this process's error mode; return the previous mode (None off Windows).

    The child inherits the mode because no CREATE_DEFAULT_ERROR_MODE is passed; the caller restores the returned value.
    """
    if not NATIVE_WINDOWS:
        return None
    import ctypes

    kernel32 = ctypes.windll.kernel32
    previous = int(kernel32.GetErrorMode())
    kernel32.SetErrorMode(previous | ERROR_MODE_FLAGS)
    return previous


def _restore_error_mode(previous: int | None) -> None:
    if previous is not None:
        import ctypes

        ctypes.windll.kernel32.SetErrorMode(previous)


def _legacy_live() -> int:
    """Live locks of the older flat layout (`test-slots/slot-N.lock`): they still occupy a slot until their owner ends.

    A dead one is removed when this process may (a sandboxed worker cannot write there: the error is ignored); an
    unreadable one counts as live."""
    live = 0
    for old in slots_dir().glob("slot-*.lock"):
        try:
            owner = int(old.read_text(encoding="ascii").split()[0])
        except (OSError, ValueError, IndexError):
            live += 1
            continue
        if _alive(owner):
            live += 1
        else:
            try:
                old.unlink(missing_ok=True)
            except OSError:
                pass
    return live


def _live_locks(slots: Path, *, skip: Path | None = None) -> int:
    """Lock files of `locks/` whose owner is not provably gone (an unreadable one counts as live); `skip` is the caller's own."""
    live = 0
    for lock in slots.glob("slot-*.lock"):
        if lock == skip:
            continue
        try:
            owner = int(lock.read_text(encoding="ascii").split()[0])
        except (OSError, ValueError, IndexError):
            live += 1
            continue
        if _alive(owner):
            live += 1
    return live


def _owner_text() -> str:
    """The owner record of a lock or mutex this process takes: PID first, a nonce last (readers take the PID), one
    ASCII line ending in a newline (a non-ASCII cwd is escaped: review 3 F3)."""
    cwd = os.getcwd().encode("ascii", "backslashreplace").decode("ascii")
    return f"{os.getpid()} {time.strftime('%Y-%m-%dT%H:%M:%S')} {cwd} {uuid.uuid4().hex}\n"


def unlink_bounded(path: Path) -> bool:
    """Remove `path`, retrying UNLINK_TRIES times UNLINK_PAUSE_SECONDS apart while another process holds it open
    (Windows PermissionError, no FILE_SHARE_DELETE); True when it is gone, False leaves it for the caller to retry
    (review 3 F1; the twin of `agy_guard.unlink_bounded`, each pinned file is loaded on its own). Never raises."""
    for attempt in range(UNLINK_TRIES):
        try:
            os.unlink(path)
            return True
        except FileNotFoundError:
            return True
        except PermissionError:
            if attempt + 1 < UNLINK_TRIES:
                time.sleep(UNLINK_PAUSE_SECONDS)
        except OSError:
            return False
    return False


def _publish(path: Path) -> bool:
    """Create `path` holding this process's whole owner record, or False when it exists (review 3 F3): the record is
    written to a staged file first and hard-linked into place, so no reader ever sees an empty or partial lock (a
    kill between create and write left a 0-byte lock that wedged the slot)."""
    stage = path.with_name(f"{STAGE_PREFIX}{uuid.uuid4().hex}")
    try:
        with open(stage, "x", encoding="ascii") as handle:
            handle.write(_owner_text())
        os.link(stage, path)
        return True
    except FileExistsError:
        return False
    finally:
        unlink_bounded(stage)


def _take_mutex(mutex: Path) -> bool:
    """Exclusive create of a reclaim mutex holding this process's owner record (bootstrap round, review 3 P3-1).

    A mutex whose owner is provably gone (a reclaimer killed in between, or one whose unlink failed) is moved aside
    under a unique name, which one process wins; the moved file must still hold the text first read (else a live
    reclaimer's fresh mutex was moved: it is linked back and this call gives up), then it is removed and the create
    is tried once more. An unreadable record or a live owner keeps it (fail closed)."""
    if _take_mutex_once(mutex):
        return True
    try:
        text = mutex.read_text(encoding="ascii")
        owner = int(text.split()[0])
    except (OSError, ValueError, IndexError):
        return False
    if _alive(owner):
        return False
    aside = mutex.with_name(f"{mutex.name}.dead-{uuid.uuid4().hex}")
    try:
        os.rename(mutex, aside)
    except OSError:
        return False
    try:
        moved = aside.read_text(encoding="ascii")
    except OSError:
        moved = None
    if moved != text:
        # fails when a newer mutex exists: then the moved one stays aside, inert
        try:
            os.link(aside, mutex)
        except OSError:
            return False
        unlink_bounded(aside)  # review 4 P3-3: the second name only, bounded like every unlink here
        return False
    if not unlink_bounded(aside):
        return False
    return _take_mutex_once(mutex)


def _sweep_stages(folder: Path) -> None:
    """Remove orphan staged records of `_publish` whose owner is provably gone (review 4 P3-3): a publisher killed
    between its write and its unlink. An empty or foreign one is kept: it never matches the `slot-*.lock` globs,
    so it occupies nothing, and an empty one may still be a live publisher's before its write."""
    for stage in folder.glob(f"{STAGE_PREFIX}*"):
        try:
            text = stage.read_text(encoding="ascii")
            owner = int(text.split()[0])
        except (OSError, ValueError, IndexError):
            continue
        # review 4 agy P3-4: only a complete owner record (its closing newline written); a partial one may be a
        # live publisher's mid-write whose PID prefix names another, dead process
        if not text.endswith("\n"):
            continue
        if not _alive(owner):
            unlink_bounded(stage)


def _take_mutex_once(mutex: Path) -> bool:
    try:
        return _publish(mutex)
    except OSError:
        return False


def _reclaim(slot: Path, text: str, owner: int | None) -> bool:
    """Remove a dead owner's lock (T-AGYMATRIX fix round 2): one reclaimer at a time (exclusive `<lock>.reclaim`,
    holding the reclaimer's owner record; a dead reclaimer's mutex is reclaimed by `_take_mutex`), and only while
    the lock still holds the text first read and its owner is still gone, so the fresh lock of a newcomer (a reused
    PID included: the text ends with a nonce) is never removed."""
    mutex = slot.with_name(slot.name + ".reclaim")
    if not _take_mutex(mutex):
        return False
    try:
        # `owner` None: an empty record (a writer of the older in-place form killed before its write), recheck
        # that it is still the same empty text inside the mutex
        if slot.read_text(encoding="ascii") != text or (owner is not None and _alive(owner)):
            return False
        return unlink_bounded(slot)
    except OSError:
        return False
    finally:
        # a mutex left behind holds this owner record: `_take_mutex` reclaims it once this process ends
        unlink_bounded(mutex)


def _acquire(stop: threading.Event | None = None) -> Path:
    slots = locks_dir()
    slots.mkdir(parents=True, exist_ok=True)
    announced = False
    # own rolled-back locks a reader kept open (review 3 F1): retried each round
    giveback: list[Path] = []
    while True:
        reclaimed = False
        giveback[:] = [s for s in giveback if not unlink_bounded(s)]
        _sweep_stages(slots)
        legacy = _legacy_live()
        for index in range(max(0, _limit() - legacy)):
            slot = slots / f"slot-{index}.lock"
            if slot in giveback:
                continue
            # T-AGYMATRIX fix round 2: a nonce ends the record, so a lock of a reused PID never reads as the dead
            # owner's (readers take the first field only); review 3 F3: published whole (staged, then linked)
            if not _publish(slot):
                try:
                    text = slot.read_text(encoding="ascii")
                except OSError:
                    continue
                try:
                    owner: int | None = int(text.split()[0])
                except (ValueError, IndexError):
                    owner = None
                if owner is None and text != "":
                    continue  # a foreign record: kept (fail closed)
                # Provably gone (see _alive), or empty: the only place a stale lock is removed.
                if (owner is None or not _alive(owner)) and _reclaim(slot, text, owner):
                    reclaimed = True
                continue
            # T-P3B: the index range only counts the older flat layout. A live lock of a higher index (left from before `max`
            # was lowered) or a racing newcomer can still fill the pool: count every live lock of both layouts and give this
            # one back when the pool is already full (it waits and tries again).
            if _live_locks(slots, skip=slot) + legacy >= _limit():
                if not unlink_bounded(slot):
                    giveback.append(slot)
                break
            return slot
        if reclaimed:  # a freed slot is taken now, not after the next poll
            continue
        if not announced:
            print(f"test_slot: waiting for one of {_limit()} test slots", flush=True)
            announced = True
        if stop is None:
            time.sleep(POLL_SECONDS)
        elif stop.wait(POLL_SECONDS):
            raise SlotWaitStopped("the caller stopped waiting for a test slot")


def acquire(root: Path | None = None, stop: threading.Event | None = None) -> Path:
    """Public lock API (T-AGYBUILD2 F3): wait for one slot of the main checkout's pool and hold it for this process
    until `release`. `root` (the caller's project root) must belong to this script's main checkout, else
    SlotRootError: a caller never takes a slot of another pool, and an unresolvable checkout takes none. A set
    `stop` event ends the wait at once with SlotWaitStopped (T-AGYMATRIX fix round 1: the host's holder thread
    never outlives its turn)."""
    slots_dir()
    if root is not None and SLOTS is None and main_checkout(root) != main_checkout(ROOT):
        raise SlotRootError("the caller's root is not this script's main checkout")
    # the call form without `stop` is unchanged (a seam tests replace `_acquire` through)
    return _acquire() if stop is None else _acquire(stop)


def release(slot: Path) -> bool:
    """Give back a slot of `acquire` (idempotent); False when a reader kept it open past the bounded retries (the
    caller keeps it and calls again; review 3 F1). Never raises."""
    return unlink_bounded(slot)


def _prepare(command: list[str]) -> tuple[list[str], dict[str, str]]:
    """The command with a bare first name resolved against this interpreter's directory, and the child's environment."""
    own = os.path.dirname(sys.executable)
    path = os.environ.get("PATH", "")
    # an environment already led by this folder is passed unchanged, so a caller that hashed it (the agy test
    # cycle, T-AGYBUILD R2-5) binds the payload's exact bytes
    first = path.split(os.pathsep, 1)[0]
    # `normcase` only (T-AGYBUILD R3-5): `normpath` would equate `<own>/missing/..`, which POSIX traversal rejects,
    # and a later PATH entry could then supply the bare program
    if os.path.normcase(first) != os.path.normcase(own):
        path = own + os.pathsep + path
    env = {**os.environ, "PATH": path}
    first = command[0]
    if os.sep in first or (os.altsep is not None and os.altsep in first):
        return command, env
    found = shutil.which(first, path=path)
    return ([found, *command[1:]] if found else command), env


def _inheritable(stream: Any) -> Any:
    """`stream` when it has an OS handle to pass to the child, else None (inherit): a replaced stream without
    one (pytest's stdin, pythonw's None) raises `io.UnsupportedOperation`, an `OSError`, from `fileno()`."""
    try:
        stream.fileno()
    except (AttributeError, OSError, ValueError):
        return None
    return stream


def main(argv: list[str]) -> int:
    if "--" not in argv or argv.index("--") == len(argv) - 1:
        print("usage: test_slot.py -- <command> [args...]", file=sys.stderr)
        return 2
    command, env = _prepare(argv[argv.index("--") + 1 :])
    try:
        slots_dir()
    except (
        SlotRootError
    ) as exc:  # a private per-checkout lock would silently break the project-wide limit
        print(
            f"test_slot: {exc}; refusing to run without the main checkout's slot directory",
            file=sys.stderr,
        )
        return 2
    slot = acquire()
    previous_mode = _suppress_error_dialogs()
    try:
        # Explicit streams: a hidden-console child with no redirection would write into its own console (lost).
        return subprocess.call(
            command,
            env=env,
            stdin=_inheritable(sys.stdin),
            stdout=_inheritable(sys.stdout),
            stderr=_inheritable(sys.stderr),
            creationflags=no_window.creationflags(),
        )
    except OSError as exc:  # no such program: say so and give the slot back (shell convention 127)
        print(f"test_slot: cannot run {command[0]!r}: {exc}", file=sys.stderr)
        return 127
    finally:
        _restore_error_mode(previous_mode)
        release(slot)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
