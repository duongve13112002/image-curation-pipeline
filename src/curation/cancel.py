"""Cooperative cancellation of a `curate` command (T-030 Part 1, decisions 415-419): Ctrl-C raises nothing.

While a run mode executes, SIGINT is recorded by a handler that appends to one list and does nothing else. Code
reads that record only at named safe points (`check`), where the coordinator of a stage raises `Cancelled`
synchronously and leaves through its ordinary teardown; no join, commit, abort or store close can be hit by an
asynchronous exception. The presses are handled deliveries (the interpreter keeps one pending flag per signal, so
fast presses can count once): 1 = cancel requested, 2 = the supervisor lists what still runs, 3 = the supervisor
forces the exit (`Children.close`, `Children.sweep`, then the caller's hard exit or a returned code).

One recorded state: the command body's result cutoff (`cutoff`), the safe points and the supervisor all read the
handler's own list, so no reader can miss a press another one saw.

Children: every child process a stage starts is announced before its start (`children.starting`) and adopted when
the start returns. The registry lock is held only for list updates, never across a start, a kill or a wait, so a
start that hangs cannot hide the children already registered. A worker entry calls `shield` (it ignores SIGINT:
the parent decides; and it ends itself when its parent disappears), and the hard process entry calls
`contain_children`, so a child whose handle was never published still ends with the command; an external executable
is started through `external_argv`, which refuses the launch where nothing would end it after a hard exit.

This module imports nothing of the project: every stage, `curation.teardown` and the CLI can import it."""

from __future__ import annotations

import contextlib
import errno
import multiprocessing
import os
import queue
import shutil
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from types import FrameType
from typing import Any

POLL_S = 0.2  # safety-bound: how often a waiting thread re-reads its predicate and the supervisor the presses
# safety-bound: the bound of each step of the forced exit (close admission and kill, report drain), one monotonic
# deadline per step whatever the number of children; an emergency bound after the user forced the exit, independent
# of hardware, worker counts and every storage or worker budget (decision of the delta design verdict)
FORCED_STEP_S = 5.0
SWEEP_POLL_S = 0.05  # safety-bound: how often the forced exit re-reads exit codes inside its one deadline
PARENT_POLL_S = 1.0  # safety-bound: how often a shielded worker checks that its parent is alive
PARENT_GONE_EXIT = 3  # protocol-bound: exit code of a worker that ended because its parent disappeared
CANCEL_AT, LIST_AT, FORCE_AT = 1, 2, 3  # protocol-bound: what the first, second and third handled press mean

# protocol-bound: the phases of the command body, named by the second-press list and the forced report
STARTUP, OPENING, STAGES, FACTS, CLOSING, REPORT = (
    "startup",
    "opening storage",
    "stages",
    "facts",
    "closing storage",
    "report",
)
# protocol-bound: the states of a registered child start
IN_FLIGHT = "start in flight, handle not published"
START_FAILED = "start failed, handle not published"
RUNNING = "running"


class Cancelled(KeyboardInterrupt):
    """A cooperative stop, raised synchronously at a safe point by the thread that read the token. It travels the
    path of an interrupt (`curation.teardown`), and a real terminal exception outranks it."""


@dataclass
class _State:
    hits: list[float] = field(default_factory=list)  # appended by the handler and by nothing else
    requests: list[str] = field(default_factory=list)  # `request`: a stop asked by the command itself
    steps: list[tuple[str, threading.Event]] = field(default_factory=list)  # (stage step, its body's `ended`)
    active: bool = False  # a command owns the token (between `install` and `end`)
    forced: bool = False  # set by the supervisor only
    acted: int = 0  # the presses the supervisor has acted on (tests acknowledge deliveries through it)
    cut: bool | None = None  # the result cutoff: whether a stop was recorded when the command read it
    # the completion boundary (`seal`): how many deliveries belong to the command; None while it is open
    sealed: int | None = None
    phase: str = STARTUP


_state = _State()


def _record(signum: int, frame: FrameType | None) -> None:
    """The SIGINT handler: one lock-free append. It never prints, locks, sets an Event or raises, before the seal
    and after it (at the hard entry it stays installed until the process ends)."""
    _state.hits.append(time.monotonic())


def install() -> Callable[[], None]:
    """Begin a command: clear the token and, on the main thread with a Python-level handler in place (the default
    one or a caller's), install the recorder. With SIGINT ignored, a non-Python handler or another thread nothing
    is installed and the token is driven by `request` alone. Returns `restore`, which puts the caller's handler
    back if the recorder is still the installed one (call it on the main thread)."""
    _clear()
    _state.active = True
    previous: Any = None
    installed = False
    if threading.current_thread() is threading.main_thread():
        current = signal.getsignal(signal.SIGINT)
        if callable(current):
            signal.signal(signal.SIGINT, _record)
            previous, installed = current, True

    def restore() -> None:
        if installed and signal.getsignal(signal.SIGINT) is _record:
            signal.signal(signal.SIGINT, previous)

    return restore


def end() -> None:
    """End a command whose body has ended: the token is clear for the next one."""
    _clear()


def _clear() -> None:
    del _state.hits[:]
    del _state.requests[:]
    del _state.steps[:]
    _state.active, _state.forced, _state.acted, _state.cut, _state.phase = False, False, 0, None, STARTUP
    _state.sealed = None
    children.reset()


@contextlib.contextmanager
def scope() -> Iterator[None]:
    """`install` and `end` around a block (a caller that runs stages without the CLI supervisor, and tests)."""
    restore = install()
    try:
        yield
    finally:
        restore()
        end()


def active() -> bool:
    return _state.active


def presses() -> int:
    """Handled SIGINT deliveries of this command: every delivery so far, or, once the command is sealed, the
    sealed count (a later delivery is `late_presses`)."""
    sealed = _state.sealed
    return len(_state.hits) if sealed is None else sealed


def seal() -> int:
    """The one completion boundary of a command (R7-1): take the final count of deliveries, once. The count is one
    read of the handler's list, so a delivery is either inside it or after it, whatever thread runs the handler;
    the first call decides and every later call returns the same number. The handler stays installed and keeps
    appending without raising: a delivery after the seal is evidence (`late_presses`) and changes neither
    `presses`, `requested` nor a result. Completion and the forced route read the sealed count only."""
    if _state.sealed is None:
        _state.sealed = len(_state.hits)
    return _state.sealed


def late_presses() -> int:
    """Deliveries recorded after the seal: reported, never acted on. 0 while the command is not sealed."""
    sealed = _state.sealed
    return 0 if sealed is None else len(_state.hits) - sealed


def requested() -> bool:
    """A stop was recorded: a press, or `request`."""
    return presses() > 0 or bool(_state.requests)


def request(why: str = "") -> None:
    """Ask the stages to stop at their next safe point (a stage ended with a terminal result; a test)."""
    _state.requests.append(why)


def check(where: str) -> None:
    """A safe point: raise `Cancelled` here when a stop was recorded."""
    if requested():
        raise Cancelled(f"{where}: stopped at a safe point")


def cutoff() -> bool:
    """The result cutoff of the command body: read once, immediately before the exit line. A stop recorded before
    it makes the result non-zero; a press after it does not change the result (the third still forces)."""
    if _state.cut is None:
        _state.cut = requested()
    return _state.cut


def cut() -> bool | None:
    return _state.cut


def force() -> None:
    _state.forced = True


def forced() -> bool:
    return _state.forced


def acknowledge(count: int) -> None:
    _state.acted = count


def acted() -> int:
    return _state.acted


def set_phase(name: str) -> None:
    _state.phase = name


def phase() -> str:
    return _state.phase


def track_step(name: str, ended: threading.Event) -> None:
    _state.steps.append((name, ended))


def outstanding() -> list[str]:
    """What still runs: the phase, the stage steps not ended, the children without an exit code."""
    lines = [f"phase: {_state.phase}"]
    lines += [f"step not ended: {name}" for name, ended in list(_state.steps) if not ended.is_set()]
    for child in children.snapshot():
        if child.handle is None:
            lines.append(f"{child.state}: {child.kind} {child.label}")
        elif child.exit_code() is None:
            lines.append(f"running: {child.text()}")
    return lines


# ---- child processes ------------------------------------------------------------------------------------------------
def exit_code(handle: Any) -> int | None:
    """The exit code the OS wait stored for a child, or None while it is not known to have exited. The handle is a
    `subprocess.Popen` (`poll`), a `multiprocessing.Process` (`exitcode`) or a double of one (`is_alive`). A handle
    that cannot be read is "not seen to exit", never a clean exit."""
    try:
        poll = getattr(handle, "poll", None)
        if poll is not None:
            code = poll()
        elif hasattr(handle, "exitcode"):
            code = handle.exitcode
        else:
            code = None if handle.is_alive() else 0
    except Exception:  # noqa: BLE001 - reported as not seen to exit
        return None
    return None if code is None else int(code)


@dataclass(eq=False)
class Child:
    kind: str
    label: str
    handle: Any = None
    state: str = IN_FLIGHT
    kill_error: str = ""

    @property
    def pid(self) -> int | None:
        pid: int | None = getattr(self.handle, "pid", None)
        return pid

    def exit_code(self) -> int | None:
        return None if self.handle is None else exit_code(self.handle)

    def text(self) -> str:
        return f"{self.kind} {self.label} pid {self.pid}"

    def kill(self) -> None:
        try:
            self.handle.kill()  # a no-op on a child that has exited
        except Exception as exc:  # noqa: BLE001 - reported with the child
            self.kill_error = f"kill failed: {type(exc).__name__}: {exc}"


class Slot:
    """What `children.starting` yields: call `adopt` with the handle as soon as the start returns."""

    def __init__(self, owner: Children | None, child: Child | None) -> None:
        self._owner, self._child = owner, child

    def adopt(self, handle: Any) -> None:
        if self._owner is not None and self._child is not None:
            self._owner.adopt(self._child, handle)


class Children:
    """The child processes of one command. `_lock` guards the list and the flag only: it is never held across a
    start, a kill or a wait."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._closed = False
        self._entries: list[Child] = []

    def reset(self) -> None:
        with self._lock:
            self._closed = False
            self._entries = []

    def _forget_finished(self) -> None:
        """Drop the children that can no longer run (an exit code, or a start that failed), so a long command with
        many short probes keeps a short list. The exit codes are read outside the lock."""
        with self._lock:
            entries = list(self._entries)
        done: set[int] = set()
        for child in entries:
            try:
                if child.state == START_FAILED or child.exit_code() is not None:
                    done.add(id(child))
            except Exception:  # noqa: BLE001, S112 - a handle that cannot be asked stays listed
                continue
        if done:
            with self._lock:
                self._entries = [c for c in self._entries if id(c) not in done]

    @contextlib.contextmanager
    def starting(self, kind: str, label: str) -> Iterator[Slot]:
        """Announce a child start. Refused with `Cancelled` once the forced exit closed admission; otherwise the
        start is listed (in flight) before the caller starts anything, so the forced exit can name it even when
        the start never returns. Outside a command nothing is tracked."""
        if not _state.active:
            yield Slot(None, None)
            return
        self._forget_finished()
        child = Child(kind, label)
        with self._lock:
            if self._closed:
                raise Cancelled(f"{kind} {label} was not started: the forced exit closed child admission")
            self._entries.append(child)
        try:
            yield Slot(self, child)
        finally:
            with self._lock:
                if child.handle is None:
                    child.state = START_FAILED

    def adopt(self, child: Child, handle: Any) -> None:
        with self._lock:
            child.handle, child.state = handle, RUNNING
            closed = self._closed
        if closed:
            # admission closed while this start was in flight: the starter is the cleanup owner of its child
            child.kill()
            deadline = time.monotonic() + FORCED_STEP_S
            while child.exit_code() is None and time.monotonic() < deadline:
                time.sleep(SWEEP_POLL_S)
            raise Cancelled(
                f"{child.text()} was started while the forced exit closed child admission; killed"
            )

    def close(self) -> None:
        with self._lock:
            self._closed = True

    def snapshot(self) -> list[Child]:
        with self._lock:
            return list(self._entries)

    def sweep(self, deadline: float) -> list[str]:
        """Forced exit, after `close`: kill by handle every registered child without an exit code and poll the exit
        codes, all inside one deadline. A start still in flight is waited for inside the same deadline (its
        `adopt` kills it) and reported by its label when its handle never appears. Returns the report lines."""
        killed: set[int] = set()
        while True:
            waiting = False
            for child in self.snapshot():
                if child.handle is None:
                    waiting = waiting or child.state == IN_FLIGHT
                elif child.exit_code() is None:
                    if id(child) not in killed:
                        killed.add(id(child))
                        child.kill()
                    waiting = True
            if not waiting or time.monotonic() >= deadline:
                break
            time.sleep(SWEEP_POLL_S)
        lines: list[str] = []
        for child in self.snapshot():
            if child.handle is None:
                lines.append(f"{child.state}: {child.kind} {child.label}")
            elif child.exit_code() is None:
                detail = f" ({child.kill_error})" if child.kill_error else ""
                lines.append(f"not seen to exit: {child.text()}{detail}")
            elif id(child) in killed:
                lines.append(f"killed and confirmed: {child.text()} (exit code {child.exit_code()})")
        return lines


children = Children()


def ignore_interrupts() -> None:
    """First statement of a worker entry: the parent decides when a worker stops, a console Ctrl-C reaches every
    process of the console or the foreground process group."""
    try:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    except ValueError:  # not a main thread: an in-process test double, which has no handler of its own
        pass


def shield() -> None:
    """First statement of a spawned worker entry: `ignore_interrupts`, and a watch that ends the worker when its
    parent disappears (a hard exit of the command leaves no worker behind, also one whose handle the command never
    published). In a process that is not a spawned child nothing is watched."""
    ignore_interrupts()
    parent = multiprocessing.parent_process()
    if parent is None:
        return

    def watch() -> None:
        while parent.is_alive():
            parent.join(PARENT_POLL_S)
        os._exit(PARENT_GONE_EXIT)

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


_KILL_ON_JOB_CLOSE = 0x2000  # protocol-bound (Win32): JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
_EXTENDED_LIMIT_INFORMATION = 9  # protocol-bound (Win32): JobObjectExtendedLimitInformation
# protocol-bound (Linux): the prctl option naming the signal a child gets when its parent thread ends
_PR_SET_PDEATHSIG = 1
# protocol-bound: exit code of the Linux guard when it could not arm, or its parent is gone
_GUARD_REFUSED_EXIT = 127
_job: Any = None  # the Job Object handle, kept for the life of the process: closing it ends the job

# protocol-bound: how an external child (an executable with no parent watch of its own) ends with this process
NO_HARD_EXIT, JOB, PDEATHSIG = "", "job object", "parent death signal"
# NO_HARD_EXIT: not the hard process entry, nothing can leave a child behind (in process the starter thread lives on
# and ends its own child). Otherwise JOB, PDEATHSIG, or the reason no containment is available (launch refused).
_containment = NO_HARD_EXIT

# Linux guard: a fresh single-threaded interpreter arms the parent death signal, checks that the parent it was given
# is still its parent (a parent that died before the arming) and replaces itself with the executable: same PID, so
# the caller's handle, kill and wait apply to the executable itself.
_PDEATHSIG_GUARD = (
    "import ctypes, os, signal, sys\n"
    f"armed = ctypes.CDLL(None, use_errno=True).prctl({_PR_SET_PDEATHSIG}, int(signal.SIGKILL), 0, 0, 0) == 0\n"
    f"if not armed or os.getppid() != int(sys.argv[1]):\n    sys.exit({_GUARD_REFUSED_EXIT})\n"
    "os.execv(sys.argv[2], sys.argv[2:])\n"
)


class Uncontained(OSError):
    """An external executable was not started: after a hard exit nothing would end it (R6-3)."""


def external_argv(argv: Sequence[str]) -> list[str]:
    """The argv to start an external executable with (the GPU sampler, the VRAM probe: no parent watch of their
    own), so that a hard exit cannot leave it behind in the interval before its handle is adopted. Not at the hard
    entry, or under the win32 Job Object: `argv` as given. Linux: the same executable behind a guard that arms the
    parent death signal first (the signal follows the starting thread: both callers end their child on the thread
    that started it). Anywhere else, or when the containment could not be installed: `Uncontained`, raised before
    any process exists. A name that is not an executable raises `FileNotFoundError`, as the direct start would."""
    mode = _containment
    if mode in (NO_HARD_EXIT, JOB):
        return list(argv)
    if mode != PDEATHSIG:
        raise Uncontained(
            f"{argv[0]} was not started: child containment is not active ({mode}), so a forced exit could leave "
            "it running"
        )
    exe = shutil.which(argv[0])
    if exe is None:
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), argv[0])
    return [sys.executable, "-I", "-S", "-c", _PDEATHSIG_GUARD, str(os.getpid()), exe, *argv[1:]]


def contain_children() -> str:
    """Only at the hard process entry: make every child process end with this process, also a child whose handle
    was never published. win32: this process joins a Job Object with kill-on-close, which every child inherits at
    creation; the last handle closes when this process exits. Linux: workers end by `shield` and external
    executables are started behind the parent-death guard (`external_argv`). Anywhere else, or when the install
    fails, external launches are refused (`Uncontained`) and workers still end by `shield`. Returns "" or why the
    containment is not active."""
    global _containment
    note, mode = _install_containment()
    _containment = mode if not note else note
    return note


def _install_containment() -> tuple[str, str]:
    """(why not, mode): exactly one is non-empty."""
    if sys.platform.startswith("linux"):
        import ctypes

        try:
            ctypes.CDLL(None).prctl  # noqa: B018 - the symbol must resolve here, in the parent, before any launch
        except (OSError, AttributeError) as exc:
            return f"prctl is not available ({type(exc).__name__}: {exc})", ""
        return "", PDEATHSIG
    if sys.platform != "win32":
        return f"no parent-death containment is implemented for {sys.platform}", ""
    why = _join_job()
    return (why, "") if why else ("", JOB)


def _join_job() -> str:
    """win32: join a kill-on-close Job Object. Returns "" or why it failed."""
    global _job
    if sys.platform != "win32":
        return "the Job Object is a win32 facility"
    import ctypes
    from ctypes import wintypes

    class _Basic(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _Extended(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _Basic),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return f"CreateJobObjectW failed (error {ctypes.get_last_error()})"
    info = _Extended()
    info.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
    size = ctypes.sizeof(info)
    if not kernel32.SetInformationJobObject(job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), size):
        return f"SetInformationJobObject failed (error {ctypes.get_last_error()})"
    if not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
        return f"AssignProcessToJobObject failed (error {ctypes.get_last_error()})"
    _job = job
    return ""


# ---- notices --------------------------------------------------------------------------------------------------------
class Notices:
    """Lines for stderr. The supervisor never writes to a stream: it queues text, and the daemon thread
    `curate-notice` (started with the first line) writes it, so a blocked stream delays text, never the polling.
    The writer has a completion record (`settled`, `wait`): a command is complete only when it has ended (R6-2).
    `_lock` guards the queue-and-writer pair only (a `put`, `finish` and the writer's decision to end), never a
    write."""

    def __init__(self) -> None:
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._lock = threading.Lock()
        # the completion record of the live writer, if one was started
        self._ended: threading.Event | None = None
        # `finish` was asked of the live writer: it ends as soon as its queue is empty. A state, not a queue item:
        # the queued `None` only wakes the writer, so a line queued behind it cannot strand the writer in `get`
        self._finishing = False

    def put(self, text: str) -> None:
        """Queue a line; start a writer when none is live (the first line, or a line after the writer ended). A
        line queued after `finish` while the writer is live is written by it, and the writer then ends."""
        with self._lock:
            if self._ended is None or self._ended.is_set():
                ended = threading.Event()
                threading.Thread(target=self._write, args=(ended,), name="curate-notice", daemon=True).start()
                self._ended = ended  # only after the start returned: a start that raised leaves no record
                self._finishing = False
            self._queue.put(text)

    def _write(self, ended: threading.Event) -> None:
        try:
            while True:
                text = self._queue.get()
                try:
                    if text is not None:
                        print(text, file=sys.stderr, flush=True)
                except Exception:  # noqa: BLE001, S110 - a closed or broken stream must not end the writer
                    pass
                finally:
                    self._queue.task_done()
                with self._lock:
                    # re-read after every item, a line or a wake-up: `put, finish, put` ends after both lines
                    if self._finishing and self._queue.empty():
                        ended.set()
                        return
        finally:
            ended.set()  # also after a terminal exception in a write

    @property
    def settled(self) -> bool:
        """No writer was started, or the one started has ended."""
        with self._lock:
            return self._ended is None or self._ended.is_set()

    def wait(self, timeout: float) -> bool:
        """Wait up to `timeout` for the writer's completion record; True when settled."""
        with self._lock:
            ended = self._ended
        return ended is None or ended.wait(timeout)

    def finish(self) -> None:
        """Ask the live writer to end after its queued lines, those queued later included. Never blocks; a `put`
        after the writer ended starts a new one."""
        with self._lock:
            if self._ended is not None and not self._ended.is_set():
                self._finishing = True
                self._queue.put(None)  # wakes a writer waiting in `get`

    def drain(self, deadline: float) -> bool:
        """Wait, up to `deadline`, until every queued line was written."""
        while self._queue.unfinished_tasks:
            if time.monotonic() >= deadline:
                return False
            time.sleep(SWEEP_POLL_S)
        return True

    def close(self, deadline: float) -> bool:
        """End the writer after its queued lines; False when it had not ended at `deadline` (a blocked stream):
        the caller then keeps this object as the record of the unfinished writer."""
        self.finish()
        while not self.wait(SWEEP_POLL_S):
            if time.monotonic() >= deadline:
                return False
        return True
