"""One agent CLI child process of the review runner (T-013c): start it inside an ownership scope that holds its whole process
tree, wait with a timeout, and end the whole tree when the call ends, however it ends.

This is the runtime counterpart of what `tools/agent-workflow/cli_worker.py` does for its workers (decision in the task file
T-013c, Step 0): `tools/` is workflow tooling outside the shipped package and bound to its registry, so the runner keeps its
own small copy of spawn, identity check and tree end. The platform mechanisms and what each does not cover are recorded in
[N170](../../../docs/note/N170-process-tree-ownership-job-objects-and-process-groups.md).

Ownership scope. Windows: one job object per call with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` and no breakaway flag; the child
is created INSIDE the job (the job is in the creation call's process attribute list, so no instant exists in which it runs or
exists outside the job); when the launcher dies at any moment, the OS closes the job handle and ends every process in it.
POSIX: the child starts its own session between `fork` and `exec` (its process group id is its PID); the runner sweeps the
group with SIGKILL before it reaps the child, so the group id cannot have been reused, and checks that no live member remains.
Inside a command the POSIX child is also listed with the hard supervisor before the identity write, and at the Linux hard
entry it arms the parent death signal before the agent runs (`_Group`, N211). What none of this covers (outside the hard
entry a POSIX launcher that dies abruptly; at it, the descendants of a root that died with an abruptly killed launcher; a
descendant that leaves the tree) is a residual the runner states:
after a call, `gone` is True only when the root is reaped AND the scope holds no live process; anything else is False and the
caller must not close the call as done.

A recorded child of an earlier run is stopped only while the process with its PID still has the creation time recorded for it;
anything else is not ours and is left alone. Windows and Linux share the logic; macOS is not a supported platform."""

from __future__ import annotations

import contextlib
import ctypes
import errno
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Protocol

from .. import cancel

WINDOWS_EPOCH_OFFSET_100NS = (
    116_444_736_000_000_000  # protocol-bound: 1601-01-01 to 1970-01-01 in FILETIME ticks
)
STILL_ACTIVE = 259  # protocol-bound: `GetExitCodeProcess` of a running process
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000  # protocol-bound: Win32 access right
EXIT, TIMEOUT, SPAWN_FAILED, CANCELLED, OUTPUT_LIMIT = (
    "exit",
    "timeout",
    "spawn_failed",
    "cancelled",
    "output_limit",
)  # `ChildResult.outcome`
CANCEL_POLL_S = (
    0.25  # safety-bound: how often a waiting job looks at the cancel request (it never delays a normal exit)
)
# safety-bound: how often an exit or a teardown check looks again (never longer than the deadline it serves)
POLL_S = 0.05
# the answers of `stop_recorded`
GONE, STOPPED, STILL_RUNNING, ORPHANS = "gone", "stopped", "still_running", "orphans"
PROC_ROOT = Path("/proc")  # protocol-bound: Linux procfs mount
Identity = float | str


class IdentityUnavailable(Exception):  # noqa: N818 (a condition, not an error)
    """The process exists but its creation time cannot be read (or this platform offers none)."""


class ContainmentError(Exception):
    """The ownership scope of a child could not be set up; the child is not run (fail closed)."""


# ---- the identity of a process --------------------------------------------------------------------------------------------


def _windows_start(pid: int) -> float | None:
    if sys.platform != "win32":
        raise AssertionError("Windows only")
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
        error = ctypes.get_last_error()
        if error == 87:  # protocol-bound: ERROR_INVALID_PARAMETER, PID is absent
            return None
        raise IdentityUnavailable(f"OpenProcess failed: {error}")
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


def _proc_stat_rest(pid: int) -> list[str] | None:
    """The fields of `/proc/<pid>/stat` after `comm` (index 0 is field 3 `state`); None when the process is gone."""
    try:
        text = (PROC_ROOT / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, ProcessLookupError, NotADirectoryError):
        return None
    except OSError as exc:
        raise IdentityUnavailable(str(exc)) from exc
    # `comm` (field 2) may hold spaces and parentheses: count the fields after the LAST `)`
    return text.rpartition(")")[2].split()


def _posix_start(pid: int) -> str | None:
    proc = PROC_ROOT
    if not (proc / "stat").is_file():  # no procfs (macOS): existence is knowable, identity is not
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return None
        except OSError:
            pass
        raise IdentityUnavailable("no /proc on this platform")
    rest = _proc_stat_rest(pid)
    if rest is None:
        return None
    # field 22 `starttime` is index 19 of the rest, whose first item is field 3 `state`
    if len(rest) < 20:
        raise IdentityUnavailable("unparsable /proc stat text")
    if rest[0] in ("Z", "X"):
        return None  # a zombie has exited
    try:
        boot = (proc / "sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        ticks = rest[19]
        if not boot or not ticks.isascii() or not ticks.isdigit() or ":" in boot:
            raise ValueError("invalid boot id or starttime")
        return f"linux:{boot}:{ticks}"
    except (OSError, UnicodeError, ValueError) as exc:
        raise IdentityUnavailable("unreadable boot id or starttime") from exc


def process_start(pid: int) -> Identity | None:
    """Creation time (epoch seconds) of the RUNNING process with this PID; None when none runs. Raises
    `IdentityUnavailable` when it runs but its creation time cannot be read."""
    return _windows_start(pid) if sys.platform == "win32" else _posix_start(pid)


def own_start(pid: int) -> Identity | None:
    """The creation time to record beside a PID this program just obtained; None when unreadable."""
    try:
        return process_start(pid)
    except IdentityUnavailable:
        return None


def is_same_process(pid: int, created: Identity | None) -> bool:
    """True only when the platform's creation-time reading equals the recorded value."""
    if created is None:
        return False
    try:
        now = process_start(pid)
    except IdentityUnavailable:
        return False
    return now == created


# ---- the ownership scope of one call ----------------------------------------------------------------------------------------


class Child(Protocol):
    """The part of `subprocess.Popen` the runner uses on the root process of a call."""

    pid: int
    returncode: int | None

    def poll(self) -> int | None: ...

    def wait(self, timeout: float | None = None) -> int: ...

    def kill(self) -> None: ...


class Container(Protocol):
    """The scope that holds every process of one call, from the instant the root exists (`spawn` creates the root inside
    the scope: no instant exists in which it runs unowned). `alive()` is True while any process of the scope runs (the root
    included); a root that has exited is never counted, even where the platform's own count lags its exit for a moment
    (Windows job, see `winjob.Job.alive`); it answers True when it cannot tell (fail closed)."""

    def spawn(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str] | None,
        stdin: IO[bytes],
        stdout: IO[bytes],
        stderr: IO[bytes],
    ) -> Child: ...

    def alive(self) -> bool: ...

    def kill(self) -> None: ...

    def close(self) -> None: ...


def _group_members(pgid: int) -> list[int]:
    """PIDs of the live (not zombie) processes whose process group is `pgid`. Without procfs the group is probed with a
    signal 0 and a present group answers with its id alone (a zombie counts there: fail closed)."""
    if sys.platform == "win32":
        return []
    if not (PROC_ROOT / "stat").is_file():
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return []
        except OSError:
            pass
        return [pgid]
    found = []
    for entry in PROC_ROOT.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            rest = _proc_stat_rest(int(entry.name))
        except IdentityUnavailable:
            raise
        if rest is None:
            continue
        if len(rest) < 3:
            raise IdentityUnavailable("unparsable process group")
        if rest[0] in ("Z", "X"):
            continue
        try:
            if int(rest[2]) == pgid:  # field 5 `pgrp`
                found.append(int(entry.name))
        except ValueError as exc:
            raise IdentityUnavailable("unparsable process group") from exc
    return found


def _group_may_have_members(pgid: int) -> bool:
    try:
        return bool(_group_members(pgid))
    except (IdentityUnavailable, OSError):
        return True


class _Custody:
    """The handle the hard supervisor (`cancel.children`) holds for a POSIX review child: the whole process group. Its
    exit is observed without reaping (`WNOWAIT`): the runner reaps only after its own group sweep, so the group id stays
    reserved. It counts as exited only when the root has exited AND no live process of its group remains, because the
    supervisor reads an exit as "nothing left to kill". Its kill ends the whole group, and only while the root is not
    reaped (afterwards the id may name another group, so the reaped code is the answer). N211."""

    def __init__(self, proc: subprocess.Popen[bytes]) -> None:
        self._proc = proc
        self.pid = proc.pid

    def _observe(self, block: bool) -> int | None:
        code = self._root_code(block)
        while code is not None and self._proc.returncode is None and _group_may_have_members(self.pid):
            if not block:
                return None
            time.sleep(POLL_S)
        return code

    def _root_code(self, block: bool) -> int | None:
        if self._proc.returncode is not None:
            return self._proc.returncode
        # test-only route (`_Group` is not the win32 scope): never blocks, fail closed
        if sys.platform == "win32":
            return self._proc.poll()
        try:
            info = os.waitid(os.P_PID, self.pid, os.WEXITED | os.WNOWAIT | (0 if block else os.WNOHANG))
        except ChildProcessError:
            # the runner reaped it: its code is on the Popen (None: not seen, fail closed)
            return self._proc.returncode
        if info is None:
            return None
        return info.si_status if info.si_code == os.CLD_EXITED else -info.si_status

    def poll(self) -> int | None:
        return self._observe(False)

    def wait(self) -> int | None:
        """Blocks until the root exits (POSIX); reached only from `cancel`'s exit observer thread."""
        return self._observe(True)

    def kill(self) -> None:
        if sys.platform == "win32":
            self._proc.kill()
            return
        if self._proc.returncode is None:
            with contextlib.suppress(OSError):
                os.killpg(self.pid, signal.SIGKILL)


def _resolve(argv: Sequence[str], cwd: Path, env: Mapping[str, str] | None) -> list[str]:
    """`argv` with the executable found as `Popen` would find it (the child's `PATH`, or a path relative to `cwd`), so
    the parent-death guard of `cancel.external_argv` starts the same file. A name that is not found stays as given."""
    name = argv[0]
    if _is_path(name):
        # absolute: the guard `execv`s it after `Popen` already changed into `cwd`
        found: str | None = name if os.path.isabs(name) else os.path.abspath(cwd / name)
    else:
        found = shutil.which(name, path=os.pathsep.join(os.get_exec_path(None if env is None else dict(env))))
    return [found or name, *argv[1:]]


def _is_path(name: str) -> bool:
    """Whether `Popen` takes this executable name as a path (it holds a separator), not as a name to search for."""
    return os.sep in name or (os.altsep is not None and os.altsep in name)


class _Group:
    """POSIX: the child's own session; its process group id is its PID. The session is created by the child itself between
    `fork` and `exec` (`start_new_session`), so the group exists from the child's first instruction and its id is known the
    moment `Popen` returns. Inside a command the start is listed with the hard supervisor before it happens and adopted
    the moment `Popen` returns (before `on_start`, the identity write), so a forced exit kills the group; at the Linux
    hard entry the child also arms the parent death signal before it runs the agent (`cancel.external_argv`), so a
    launcher that dies abruptly takes the root with it (N211). The root is kept (`root`) from the instant `Popen`
    returns, so `run_child` ends and reaps it when a later step of `spawn` (the adoption) raises."""

    def __init__(self) -> None:
        self._pgid: int | None = None
        self.root: subprocess.Popen[bytes] | None = None

    def spawn(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str] | None,
        stdin: IO[bytes],
        stdout: IO[bytes],
        stderr: IO[bytes],
    ) -> Child:
        if not argv:
            raise ValueError("the command is empty")  # `spawn_failed`, as the Windows scope reports it
        resolved = _resolve(argv, cwd, env)
        # `Uncontained` (an OSError) refuses the launch: `spawn_failed`
        launch = cancel.external_argv(resolved)
        if launch == resolved:  # no guard (not the hard entry): the argv exactly as given, as before
            launch = list(argv)
        elif resolved[0] == argv[0] and not _is_path(argv[0]):
            # not on the child's PATH: the guard would search this process's PATH instead; refused as `Popen` would
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), argv[0])
        with cancel.children.starting("review agent", Path(resolved[0]).name) as slot:
            proc = subprocess.Popen(
                launch,
                cwd=cwd,
                env=None if env is None else dict(env),
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                start_new_session=True,
            )
            self.root, self._pgid = proc, proc.pid
            # admission closed meanwhile: `adopt` requests the group kill and raises `Cancelled`; that, or a failed
            # adoption, leaves `spawn` with the root alive: `run_child` ends and reaps it (`root`)
            slot.adopt(_Custody(proc))
        return proc

    def alive(self) -> bool:
        return self._pgid is not None and _group_may_have_members(self._pgid)

    def kill(self) -> None:
        if sys.platform == "win32" or self._pgid is None:
            return
        with contextlib.suppress(OSError):
            os.killpg(self._pgid, signal.SIGKILL)

    def close(self) -> None:
        self._pgid = None


def open_container() -> Container:
    """A new ownership scope for one call (a seam of the tests: a stubborn scope stands in for a failed teardown)."""
    if sys.platform == "win32":
        from .winjob import (
            Job,  # imported here: the module is Windows only and imports `ContainmentError` from this one
        )

        return Job()
    return _Group()


# ---- ending a tree ---------------------------------------------------------------------------------------------------------


def _taskkill(pid: int, timeout_s: float) -> bool:
    """`taskkill /T /F /PID`, bounded by `timeout_s`; True only when the helper reports success."""
    try:
        done = subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False, timeout=timeout_s
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def kill_tree(pid: int, created: Identity | None, timeout_s: float) -> bool:
    """End the process tree of a child this runner recorded (by PID, never by name), but only while the process with that PID
    still has the recorded creation time. True only when the kill was issued AND the platform reported success; the caller
    still checks that the process is gone (the helper may report failure for a tree that ended by itself during the walk, so
    False is a reason to look, never proof that the tree runs). On Windows a query handle pins the PID across the
    identity check and the helper. POSIX checks identity immediately before signalling."""
    if sys.platform == "win32":
        import _winapi

        if created is None or not 0 < pid < 2**32:
            return False
        try:
            handle = _winapi.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        except OSError:
            return False
        try:
            return is_same_process(pid, created) and _taskkill(pid, timeout_s)
        finally:
            _winapi.CloseHandle(handle)
    if not is_same_process(pid, created):
        return False
    try:
        if os.getpgid(pid) == pid:  # a child the runner started leads its own group: end the group
            os.killpg(pid, signal.SIGKILL)
        else:
            os.kill(pid, signal.SIGKILL)
    except OSError:
        return False
    return True


def wait_gone(pid: int, created: Identity | None, wait_s: float) -> bool:
    """Whether the recorded process is gone within `wait_s` seconds (polled; a bounded wait of the stop path)."""
    deadline = time.monotonic() + wait_s
    while True:
        try:
            observed = process_start(pid)
        except IdentityUnavailable:
            return False
        if observed is None or (created is not None and observed != created):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(min(POLL_S, max(0.0, deadline - time.monotonic())))


def _group_empty(pgid: int, deadline: float) -> bool:
    while _group_may_have_members(pgid):
        if time.monotonic() >= deadline:
            return False
        time.sleep(min(POLL_S, max(0.0, deadline - time.monotonic())))
    return True


def stop_recorded(pid: int, created: Identity | None, wait_s: float) -> str:
    """Stop a child an earlier run recorded (resume after a crash): `gone` (nothing of that identity runs), `stopped`,
    `still_running` (the kill did not take effect within `wait_s`) or `orphans` (POSIX: the root is gone but processes of its
    group remain and cannot be shown to be the runner's). A PID whose creation time no longer matches is another process and
    is never touched."""
    try:
        observed = process_start(pid)
    except IdentityUnavailable:
        return STILL_RUNNING
    if observed is None:
        if sys.platform == "win32":
            return GONE
        return ORPHANS if _group_may_have_members(pid) else GONE
    if created is None:
        return STILL_RUNNING
    if sys.platform == "win32" and (not isinstance(created, (int, float)) or isinstance(created, bool)):
        return STILL_RUNNING
    if sys.platform != "win32":
        parts = created.split(":") if isinstance(created, str) else []
        if (
            len(parts) != 3
            or parts[0] != "linux"
            or not parts[1]
            or not parts[2].isascii()
            or not parts[2].isdigit()
        ):
            return STILL_RUNNING  # legacy or malformed identity cannot prove ownership
    if is_same_process(pid, created):
        kill_tree(pid, created, wait_s)  # its result is not trusted: the checks below decide
        deadline = time.monotonic() + wait_s
        if not wait_gone(pid, created, wait_s):
            return STILL_RUNNING
        if sys.platform != "win32" and not _group_empty(pid, deadline):
            return ORPHANS
        return STOPPED
    if sys.platform != "win32":
        try:
            members = _group_members(pid)
        except (IdentityUnavailable, OSError):
            return STILL_RUNNING
        if members:
            if pid not in members or created is None:
                return ORPHANS
            try:
                observed = process_start(pid)
            except IdentityUnavailable:
                return STILL_RUNNING
            if observed is None or observed == created:
                return ORPHANS
        else:
            try:
                observed = process_start(pid)
            except IdentityUnavailable:
                return STILL_RUNNING
            if observed is not None and (created is None or observed == created):
                return STILL_RUNNING
    else:
        try:
            observed = process_start(pid)
        except IdentityUnavailable:
            return STILL_RUNNING
        if observed is not None and (created is None or observed == created):
            return STILL_RUNNING
    return GONE


# ---- one call --------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ChildResult:
    outcome: str  # `exit`, `timeout`, `cancelled`, `output_limit` or `spawn_failed`
    returncode: int | None
    stdout: bytes  # the first `max_capture_bytes` of the child's standard output
    stderr: bytes
    pid: int | None
    created: Identity | None
    tree_stopped: bool  # processes were still running at the end of the call (the child itself on a timeout or a cancel,
    # a descendant it left behind after a normal exit) and a kill was issued to them
    gone: bool  # the root is reaped AND the whole scope holds no live process; False means the caller must not close the call
    error: str | None = None  # the spawn failure, for `spawn_failed`
    # the child wrote more than `max_capture_bytes` to that stream, so `stdout` / `stderr` hold only its first bytes: an
    # answer read from truncated output could hide a second, conflicting one and must never be used
    stdout_truncated: bool = False
    stderr_truncated: bool = False


def _head(path: Path, limit: int) -> tuple[bytes, bool]:
    """The first `limit` bytes of the file and whether it holds more. An unreadable file counts as truncated (fail closed)."""
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return b"", True
    return data[:limit], len(data) > limit


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _spawn_failed(error: str) -> ChildResult:
    return ChildResult(SPAWN_FAILED, None, b"", b"", None, None, False, True, error)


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
    on_start: Callable[[int, Identity | None], None] | None = None,
    cancel: threading.Event | None = None,
) -> ChildResult:
    """Run one child to its end or its timeout. Output goes to files (no pipe can fill and block the child) and is read back
    bounded: `max_capture_bytes` bounds what is kept AND, for the standard output (the answer channel, useless once it is
    over the bound), what the child may write: the call is ended as `output_limit` when the file passes it. Standard error is
    diagnostic only: it is kept up to the bound and flagged when longer, and only the timeout stops a child that floods it.
    `on_start(pid, created)` runs right after the child exists inside its scope so the caller can record the identity before
    the wait. However the call ends (exit, timeout, cancel, an exception in the caller's thread) its whole scope is ended and
    checked within `kill_wait_s`; the result says whether that held (`gone`)."""
    try:
        container = open_container()
    except ContainmentError as exc:
        return _spawn_failed(f"ContainmentError: {exc}")
    try:
        with contextlib.ExitStack() as stack:
            stdin = stack.enter_context(
                (stdin_file if stdin_file is not None else Path(os.devnull)).open("rb")
            )
            out = stack.enter_context(stdout_file.open("wb"))
            err = stack.enter_context(stderr_file.open("wb"))
            try:
                proc = container.spawn(argv, cwd=cwd, env=env, stdin=stdin, stdout=out, stderr=err)
            except BaseException as exc:
                # The POSIX scope can raise after its root exists (the adoption): the child is ended and reaped like
                # one whose `on_start` raised, and the exception is the caller's, never a spawn failure. The Windows
                # job raises nothing after the creation, and its close below ends whatever it holds.
                started = container.root if isinstance(container, _Group) else None
                if started is not None:
                    with contextlib.suppress(Exception):
                        _teardown(started, container, kill_wait_s)
                    raise
                if isinstance(exc, ContainmentError):
                    return _spawn_failed(f"ContainmentError: {exc}")
                if isinstance(exc, (OSError, ValueError)):
                    return _spawn_failed(f"{type(exc).__name__}: {exc}")
                raise
            outcome = EXIT
            try:
                created = own_start(proc.pid)
                if on_start is not None:
                    on_start(proc.pid, created)
                outcome = _wait(proc, timeout_s, cancel, (stdout_file, max_capture_bytes))
            except BaseException:
                with contextlib.suppress(Exception):
                    _teardown(
                        proc, container, kill_wait_s
                    )  # an interrupted launcher never leaves the child running
                raise
            gone, stopped = _teardown(proc, container, kill_wait_s)
        stdout, stdout_cut = _head(stdout_file, max_capture_bytes)
        stderr, stderr_cut = _head(stderr_file, max_capture_bytes)
        return ChildResult(
            outcome,
            proc.returncode,
            stdout,
            stderr,
            proc.pid,
            created,
            stopped,
            gone,
            None,
            stdout_cut,
            stderr_cut,
        )
    finally:
        container.close()


def _exited(proc: Child) -> bool:
    """POSIX: whether the child has exited, without reaping it (a zombie keeps its PID, so its group id stays reserved
    until the sweep has run)."""
    if sys.platform == "win32":
        return proc.poll() is not None
    try:
        return os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    except ChildProcessError:
        return True


def _wait(
    proc: Child, timeout_s: float, cancel: threading.Event | None, watch: tuple[Path, int] | None = None
) -> str:
    """`exit`, `timeout`, `cancelled` or `output_limit` (the watched file passed its limit): waits in slices so a cancel
    request or a flood is seen within one slice. A child that has exited is `exit` whatever it wrote."""
    deadline = time.monotonic() + timeout_s
    sliced = cancel is not None or watch is not None
    while True:
        if cancel is not None and cancel.is_set():
            return CANCELLED
        left = deadline - time.monotonic()
        if left <= 0:
            return TIMEOUT
        if sys.platform == "win32":
            try:
                proc.wait(timeout=min(left, CANCEL_POLL_S) if sliced else left)
                return EXIT
            except subprocess.TimeoutExpired:
                pass
        else:
            if _exited(proc):
                return EXIT
            time.sleep(min(POLL_S, left))
        if watch is not None and _size(watch[0]) > watch[1]:
            # The child may have written the excess and exited since the exit check of this slice (it did on CI: a short
            # burst, then exit, inside one sleep): asked after the size is read, an exit is `exit` whatever it wrote.
            return EXIT if _exited(proc) else OUTPUT_LIMIT


def _reap(proc: Child, wait_s: float) -> bool:
    try:
        proc.wait(timeout=wait_s)
    except subprocess.TimeoutExpired:
        return False
    return True


def _teardown(proc: Child, container: Container, wait_s: float) -> tuple[bool, bool]:
    """End whatever still runs in the scope and check it, all within `wait_s`. Returns (gone, killed): `killed` is True when
    something was still running and a kill was issued; `gone` only when the root is reaped and the scope holds no live
    process (a failed kill, a root that survives, or a scope that cannot be asked all give False)."""
    deadline = time.monotonic() + wait_s
    running = container.alive()
    if running:
        container.kill()  # before the root is reaped: its PID (the POSIX group id) is still reserved
    if not _reap(proc, max(0.0, deadline - time.monotonic())):
        return False, running
    while container.alive():
        if time.monotonic() >= deadline:
            return False, running
        time.sleep(min(POLL_S, max(0.0, deadline - time.monotonic())))
    return True, running
