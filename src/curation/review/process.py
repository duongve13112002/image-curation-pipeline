"""One agent CLI child process of the review runner (T-013c): start it with its output in files, wait with a timeout, and
stop its whole process tree by the PID and creation time the runner recorded, never by name or command line.

This is the runtime counterpart of what `tools/agent-workflow/cli_worker.py` does for its workers (decision in the task file
T-013c, Step 0): `tools/` is workflow tooling outside the shipped package and bound to its registry, so the runner keeps its
own small copy of spawn, identity check and tree kill. A child is stopped only while the process with its PID still has the
creation time recorded for it; anything else is not ours and is left alone. Windows and Linux share the logic; the platform
calls are `taskkill /T /F /PID` (Windows) and `killpg` on the session the child started (POSIX)."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

# safety-bound: a recorded creation time and a re-read one are the same process when they differ by less than this. The
# platforms round differently (Linux clock ticks and `btime`, Windows FILETIME), and a reused PID must also have been created
# within it of the original, so the original would have had to die that fast.
IDENTITY_TOLERANCE_S = 2.0
WINDOWS_EPOCH_OFFSET_100NS = (
    116_444_736_000_000_000  # protocol-bound: 1601-01-01 to 1970-01-01 in FILETIME ticks
)
STILL_ACTIVE = 259  # protocol-bound: `GetExitCodeProcess` of a running process
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000  # protocol-bound: Win32 access right
EXIT, TIMEOUT, SPAWN_FAILED, CANCELLED = (
    "exit",
    "timeout",
    "spawn_failed",
    "cancelled",
)  # `ChildResult.outcome`
CANCEL_POLL_S = (
    0.25  # safety-bound: how often a waiting job looks at the cancel request (it never delays a normal exit)
)


GONE_POLL_S = 0.05  # safety-bound: how often a killed child is checked for having exited (never longer than the deadline)


class IdentityUnavailable(Exception):  # noqa: N818 (a condition, not an error)
    """The process exists but its creation time cannot be read (or this platform offers none)."""


def _windows_start(pid: int) -> float | None:
    import ctypes
    from ctypes import wintypes

    if pid >= 2**32:
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None  # absent, or not ours to open: never ours
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            raise IdentityUnavailable("GetExitCodeProcess failed")
        if code.value != STILL_ACTIVE:
            return None
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(
            handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)
        ):
            raise IdentityUnavailable("GetProcessTimes failed")
    finally:
        kernel32.CloseHandle(handle)
    ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
    return (ticks - WINDOWS_EPOCH_OFFSET_100NS) / 1e7


def _posix_start(pid: int) -> float | None:
    proc = Path("/proc")
    if not (proc / "stat").is_file():  # no procfs (macOS): existence is knowable, identity is not
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return None
        except OSError:
            pass
        raise IdentityUnavailable("no /proc on this platform")
    try:
        text = (proc / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, ProcessLookupError, NotADirectoryError):
        return None
    except OSError as exc:
        raise IdentityUnavailable(str(exc)) from exc
    # `comm` (field 2) may hold spaces and parentheses: count the fields after the LAST `)`; field 22 `starttime` is
    # then index 19 of the rest, whose first item is field 3 `state`
    rest = text.rpartition(")")[2].split()
    ticks_per_second = int(os.sysconf("SC_CLK_TCK"))  # type: ignore[attr-defined, unused-ignore]  # POSIX only
    if len(rest) < 20 or ticks_per_second <= 0:
        raise IdentityUnavailable("unparsable /proc stat text")
    if rest[0] in ("Z", "X"):
        return None  # a zombie has exited
    btime = None
    for line in (proc / "stat").read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "btime" and parts[1].isdigit():
            btime = int(parts[1])
    if btime is None:
        raise IdentityUnavailable("no btime in /proc/stat")
    try:
        return btime + int(rest[19]) / ticks_per_second
    except ValueError:
        raise IdentityUnavailable("unparsable /proc starttime") from None


def process_start(pid: int) -> float | None:
    """Creation time (epoch seconds) of the RUNNING process with this PID; None when none runs. Raises
    `IdentityUnavailable` when it runs but its creation time cannot be read."""
    return _windows_start(pid) if sys.platform == "win32" else _posix_start(pid)


def own_start(pid: int) -> float | None:
    """The creation time to record beside a PID this program just obtained; None when unreadable."""
    try:
        return process_start(pid)
    except IdentityUnavailable:
        return None


def is_same_process(pid: int, created: float | None) -> bool:
    """True only for a running process whose creation time equals the recorded one (within the tolerance)."""
    if created is None:
        return False
    try:
        now = process_start(pid)
    except IdentityUnavailable:
        return False
    return now is not None and abs(now - created) <= IDENTITY_TOLERANCE_S


def kill_tree(pid: int, created: float | None) -> bool:
    """Kill the process tree of a child this runner recorded (by PID, never by name), but only while the process with that
    PID still has the recorded creation time. Returns whether a kill was issued. The check and the kill are not atomic;
    the window is microseconds."""
    if not is_same_process(pid, created):
        return False
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False)
    else:
        with contextlib.suppress(OSError):
            os.killpg(pid, signal.SIGKILL)
    return True


def wait_gone(pid: int, created: float | None, wait_s: float) -> bool:
    """Whether the recorded process is gone within `wait_s` seconds (polled; a bounded wait of the stop path)."""
    deadline = time.monotonic() + wait_s
    while True:
        if not is_same_process(pid, created):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(min(GONE_POLL_S, max(0.0, deadline - time.monotonic())))


@dataclass(frozen=True, slots=True)
class ChildResult:
    outcome: str  # `exit`, `timeout` or `spawn_failed`
    returncode: int | None
    stdout: bytes  # the first `max_capture_bytes` of the child's standard output
    stderr: bytes
    pid: int | None
    created: float | None
    tree_stopped: bool  # a kill was issued (timeout or interrupted launcher)
    gone: bool  # the child (and with it its tree) was confirmed gone after a kill; True for a normal exit
    error: str | None = None  # the spawn failure, for `spawn_failed`


def _head(path: Path, limit: int) -> bytes:
    try:
        with path.open("rb") as handle:
            return handle.read(limit)
    except OSError:
        return b""


def run_child(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str] | None,
    stdin_file: Path | None,
    stdout_file: Path,
    stderr_file: Path,
    timeout_s: float,
    kill_wait_s: float,
    max_capture_bytes: int,
    on_start: Callable[[int, float | None], None] | None = None,
    cancel: threading.Event | None = None,
) -> ChildResult:
    """Run one child to its end or its timeout. Output goes to files (no pipe can fill and block the child) and is read back
    bounded. `on_start(pid, created)` runs right after the spawn so the caller can record the identity before the wait. A
    timeout, or an exception in the caller's thread, stops the child's whole tree; nothing is left running."""
    with contextlib.ExitStack() as stack:
        stdin = stack.enter_context(stdin_file.open("rb")) if stdin_file is not None else subprocess.DEVNULL
        out = stack.enter_context(stdout_file.open("wb"))
        err = stack.enter_context(stderr_file.open("wb"))
        try:
            proc = subprocess.Popen(
                list(argv),
                cwd=cwd,
                env=None if env is None else dict(env),
                stdin=stdin,
                stdout=out,
                stderr=err,
                start_new_session=os.name != "nt",
            )
        except (OSError, ValueError) as exc:
            return ChildResult(
                SPAWN_FAILED, None, b"", b"", None, None, False, True, f"{type(exc).__name__}: {exc}"
            )
        created = own_start(proc.pid)
        outcome = EXIT
        stopped = False
        try:
            if on_start is not None:
                on_start(proc.pid, created)
            outcome = _wait(proc, timeout_s, cancel)
            if outcome != EXIT:
                stopped = _stop(proc, created)
        except BaseException:
            _stop(proc, created)  # an interrupted launcher never leaves the child running
            _reap(proc, kill_wait_s)
            raise
        gone = _reap(proc, kill_wait_s) if outcome != EXIT else True
    return ChildResult(
        outcome,
        proc.returncode,
        _head(stdout_file, max_capture_bytes),
        _head(stderr_file, max_capture_bytes),
        proc.pid,
        created,
        stopped,
        gone,
    )


def _wait(proc: subprocess.Popen[bytes], timeout_s: float, cancel: threading.Event | None) -> str:
    """`exit`, `timeout` or `cancelled`: waits in slices so a cancel request is seen within `CANCEL_POLL_S`."""
    deadline = time.monotonic() + timeout_s
    while True:
        if cancel is not None and cancel.is_set():
            return CANCELLED
        left = deadline - time.monotonic()
        if left <= 0:
            return TIMEOUT
        try:
            proc.wait(timeout=min(left, CANCEL_POLL_S) if cancel is not None else left)
        except subprocess.TimeoutExpired:
            continue
        return EXIT


def _stop(proc: subprocess.Popen[bytes], created: float | None) -> bool:
    """Stop the child's whole tree when its identity was recorded, else only the child itself through the Popen handle (which
    keeps the PID ours), never a bare PID."""
    if kill_tree(proc.pid, created):
        return True
    if proc.poll() is None:
        proc.kill()
        return True
    return False


def _reap(proc: subprocess.Popen[bytes], wait_s: float) -> bool:
    try:
        proc.wait(timeout=wait_s)
    except subprocess.TimeoutExpired:
        return False
    return True


def stop_recorded(pid: int, created: float | None, wait_s: float) -> str:
    """Stop a child an earlier run recorded (resume after a crash): `gone` (nothing of that identity runs), `stopped` or
    `still_running`. A PID whose creation time no longer matches is another process and is never touched."""
    if not is_same_process(pid, created):
        return "gone"
    kill_tree(pid, created)
    return "stopped" if wait_gone(pid, created, wait_s) else "still_running"
