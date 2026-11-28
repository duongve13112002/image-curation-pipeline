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

import _thread
import contextlib
import errno
import itertools
import mmap
import multiprocessing
import multiprocessing.process
import os
import queue
import shutil
import signal
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from subprocess import Popen
from types import FrameType
from typing import Any

from . import exit_record

# safety-bound: heartbeat of an owner wait that has no nearer cutoff; `wait_due` never lets it pass a cutoff
POLL_S = 0.2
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
    requests: list[float] = field(default_factory=list)  # monotonic origins of explicit stop requests
    teardown_timeout_s: float | None = None
    steps: list[tuple[str, threading.Event]] = field(default_factory=list)  # (stage step, its body's `ended`)
    active: bool = False  # a command owns the token (between `install` and `end`)
    forced: bool = False  # set by the supervisor only
    acted: int = 0  # the presses the supervisor has acted on (tests acknowledge deliveries through it)
    cut: bool | None = None  # the result cutoff: whether a stop was recorded when the command read it
    # the completion boundary (`seal`): how many deliveries belong to the command; None while it is open
    sealed: int | None = None
    phase: str = STARTUP
    # T-GPUSTART fix round 1 (decision 531): the observation epoch, the latest end of a bounded settle (a GPU stage's
    # worker step and VRAM check, a wave that waited for one). Written under `publications`, one-way, reset per command
    epoch: float | None = None


_state = _State()
_press_wake: queue.SimpleQueue[bool] | None = None


def _relay_presses(events: queue.SimpleQueue[bool]) -> None:
    while events.get():
        with publications:
            publications.notify_all()


def _record(signum: int, frame: FrameType | None) -> None:
    """Record the authoritative press timestamp and wake observers through the reentrant CPython queue."""
    _state.hits.append(time.monotonic())
    events = _press_wake
    if events is not None:
        # CPython SimpleQueue.put is reentrant. Only the relay takes the observers' condition.
        events.put(True)


def install() -> Callable[[], None]:
    """Begin a command: clear the token and, on the main thread with a Python-level handler in place (the default
    one or a caller's), install the recorder. With SIGINT ignored, a non-Python handler or another thread nothing
    is installed and the token is driven by `request` alone. Returns `restore`, which puts the caller's handler
    back if the recorder is still the installed one (call it on the main thread)."""
    global _press_wake
    _clear()
    _state.active = True
    previous: Any = None
    installed = False
    if threading.current_thread() is threading.main_thread():
        current = signal.getsignal(signal.SIGINT)
        if callable(current):
            events: queue.SimpleQueue[bool] = queue.SimpleQueue()
            _thread.start_new_thread(_relay_presses, (events,))
            _press_wake = events
            signal.signal(signal.SIGINT, _record)
            previous, installed = current, True

    def restore() -> None:
        global _press_wake
        if installed and signal.getsignal(signal.SIGINT) is _record:
            signal.signal(signal.SIGINT, previous)
            if _press_wake is events:
                _press_wake = None
                events.put(False)

    return restore


def end() -> None:
    """End a command whose body has ended: the token is clear for the next one."""
    _clear()


def _clear() -> None:
    global _press_wake
    if _press_wake is not None:
        _press_wake.put(False)
        _press_wake = None
    del _state.hits[:]
    del _state.requests[:]
    del _state.steps[:]
    _state.active, _state.forced, _state.acted, _state.cut, _state.phase = False, False, 0, None, STARTUP
    _state.sealed = None
    _state.teardown_timeout_s = None
    _state.epoch = None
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


def request(why: str = "", *, at: float | None = None) -> None:
    """Ask the stages to stop at their next safe point (a stage ended with a terminal result; a test). `at` is the
    monotonic instant the stop belongs to (compose passes the terminal publication, so the stages' kill clocks and the
    wave cutoff share one anchor); default now."""
    with publications:
        _state.requests.append(time.monotonic() if at is None else at)
        publications.notify_all()


# Only project-owned state may be touched under this condition. Native work and callbacks run outside it.
publications = threading.Condition()


def first_stop() -> float | None:
    """Monotonic time of the first request in this command, including a recorded signal."""
    events = _state.hits[:1] + _state.requests[:1]
    return min(events) if events else None


def earliest(*cutoffs: float | None) -> float | None:
    """The earliest of the applicable absolute cutoffs (monotonic seconds); None when none applies."""
    known = [c for c in cutoffs if c is not None]
    return min(known) if known else None


def stop_cutoff(seconds: float | None, *, admitted: float | None = None) -> float | None:
    """The earliest teardown cutoff of an owner wait: first recorded stop + `seconds` and, for a reservation that
    is bounded from its admission (a pre-PID start, design 1021), `admitted` + `seconds`. Recompute it after every
    wake: a stop recorded during the wait moves it earlier, never later."""
    if seconds is None:
        return None
    stop = first_stop()
    return earliest(
        None if stop is None else stop + seconds, None if admitted is None else admitted + seconds
    )


def observe(at: float | None = None) -> None:
    """Record the end of a bounded settle (T-GPUSTART fix round 1): the observation clock (`observe_origin`) of every
    later evidence write and close restarts there. One-way (`max`), process-wide so any thread reads the same value;
    the kill clocks (`stop_cutoff`, `first_stop`) never read it. Call it only after the bounded step returned or
    raised, so every wait it lengthens is bounded by that step's own bound."""
    instant = time.monotonic() if at is None else at
    with publications:
        _state.epoch = instant if _state.epoch is None else max(_state.epoch, instant)
        publications.notify_all()


def observe_origin() -> float | None:
    """The anchor of an observation wait after a stop: the later of the first stop and the observation epoch; None
    while no stop was recorded."""
    stop = first_stop()
    if stop is None:
        return None
    epoch = _state.epoch
    return stop if epoch is None else max(stop, epoch)


def observe_cutoff(seconds: float) -> float | None:
    """The stop cap of an observation wait (storage pool, close, completion): `observe_origin` + `seconds`; None
    without a stop. A kill clock uses `stop_cutoff` instead."""
    origin = observe_origin()
    return None if origin is None else origin + seconds


def wait_due(
    condition: threading.Condition, deadline: float | None, *, heartbeat: float | None = None
) -> bool:
    """The one timed owner wait of the stop and teardown paths (fix round 3, class a). The caller holds `condition`,
    re-reads its state and recomputes `deadline` (absolute monotonic) after every return. Returns False without any
    wait once the deadline is due; otherwise waits at most the remaining time (and at most `heartbeat`, which never
    extends a cutoff) and returns True: a notification, the heartbeat or the deadline itself, re-read state."""
    now = time.monotonic()
    if deadline is not None and now >= deadline:
        return False
    span = None if deadline is None else deadline - now
    if heartbeat is not None:
        span = heartbeat if span is None else min(span, heartbeat)
    condition.wait(span)
    return True


def bind_teardown(seconds: float) -> None:
    """Publish the validated command clock before storage or child admission."""
    with publications:
        if _state.forced or presses() >= FORCE_AT:
            raise Cancelled("the forced exit closed profile admission")
        children.admit_validated(seconds)
        publications.notify_all()


def teardown_seconds() -> float | None:
    """The published command clock (`runtime.teardown_timeout_s`), None outside a command or before `bind_teardown`."""
    return _state.teardown_timeout_s


def forced_deadline() -> float:
    """Before clock publication press three has no wait budget."""
    start = first_stop()
    now = time.monotonic()
    seconds = _state.teardown_timeout_s
    return now if seconds is None else (start if start is not None else now) + seconds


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
        else:
            try:
                code = handle.exitcode
            except AttributeError:
                code = None if handle.is_alive() else 0
    except Exception:  # noqa: BLE001 - reported as not seen to exit
        return None
    return None if code is None else int(code)


@dataclass(eq=False)
class Child:
    """Custody of one start. The PID and process capability are captured on adoption."""

    kind: str
    label: str
    handle: Any = None
    state: str = IN_FLIGHT
    pid: int | None = None
    code: int | None = None
    issued: float | None = None
    entered: float | None = None
    kill_error: str = ""
    signal_failure: BaseException | None = None
    status_failures: list[BaseException] = field(default_factory=list)
    kill_returned: bool = False
    signal_finished: bool = False
    signal_thread_id: int = 0
    ticket: threading.Event = field(default_factory=threading.Event)
    observed: threading.Event = field(default_factory=threading.Event)
    _pidfd: int | None = None
    revoked: bool = False
    writer_fence: mmap.mmap | None = None
    fence_path: str | None = None
    backing: mmap.mmap | None = None
    owner: int = field(default_factory=threading.get_ident)
    resource_phase: int = exit_record.RESERVED
    exit_observed_at: float | None = None

    streams: dict[str, exit_record.Stream] = field(default_factory=dict)
    status_deadline: float | None = None
    recorded: bool = False  # listed while the command has an exit record: its rows are being reserved
    start_id: int = 0  # the exit-record start ID (0: no exit record); also the pending-table identity (RR4-3)

    def missing_backing(self) -> list[str]:
        """The exit-record rows of this start not mapped yet (RR3-3), read without waiting for the mapping."""
        if not self.recorded:
            return []
        missing = [] if self.backing is not None else ["start"]
        return missing + [f"stream {name}" for name, s in self.streams.items() if s.backing is None]

    def limit_status(self, deadline: float) -> None:
        with publications:
            if self.status_deadline is None or deadline < self.status_deadline:
                self.status_deadline = deadline

    def publish(self) -> None:
        with publications:
            self._publish()

    def _publish(self) -> None:
        row = self.backing
        if row is None or row[0]:
            return
        exit_record.START.pack_into(
            row,
            0,
            0,
            self.owner,
            self.pid or 0,
            self.code or 0,
            self.resource_phase,
            self.issued or 0.0,
            self.entered or 0.0,
            self.kill_returned and self.issued is not None,
            bool(self.kill_error),
            self.code is not None,
        )
        for stream in self.streams.values():
            stream.publish(self.pid)
        row[0] = 1

    def release_fence(self) -> None:
        with publications:
            gate, self.writer_fence = self.writer_fence, None
        if gate is not None:
            gate.close()
            if self.fence_path is not None:
                try:
                    os.unlink(self.fence_path)
                except (FileNotFoundError, PermissionError):
                    pass  # a late borrower may still own its mapping; the closed gate remains fenced

    def arm(self) -> None:
        self.signal_thread_id = _thread.start_new_thread(self._signal, ())

    def _signal(self) -> None:
        self.ticket.wait()
        try:
            if self.issued is None or self.pid is None or self.code is not None:
                return
            self.entered = time.monotonic()
            if self._pidfd is not None and sys.platform == "linux":
                signal.pidfd_send_signal(self._pidfd, signal.SIGKILL)
            else:
                self.handle.kill()
        except BaseException as exc:
            from .external import project_error

            def publish(value: BaseException) -> None:
                with publications:
                    self.signal_failure = value
                    publications.notify_all()

            with publications:
                self.kill_error = "kill failed: diagnostic pending"
                publications.notify_all()
            try:
                projected = project_error(exc, publish)
            except BaseException:
                projected = self.signal_failure or OSError("signal diagnostic unavailable")
            with publications:
                self.signal_failure = projected
                self.kill_error = f"kill failed: {projected}"
        finally:
            if self._pidfd is not None:
                os.close(self._pidfd)
            with publications:
                self.kill_returned = self.entered is not None
                self.signal_finished = True
                publications.notify_all()

    @property
    def signal_pending(self) -> bool:
        return self.issued is not None and not self.signal_finished

    def capture(self, handle: Any) -> None:
        pid = handle.pid
        if sys.platform == "linux" and pid is not None:
            # Only capture a capability for a direct OS child while its starter still owns the handle.
            native = getattr(handle, "proc", handle)
            if isinstance(native, (Popen, multiprocessing.process.BaseProcess)):
                self._pidfd = os.pidfd_open(pid)
        # The handle is published together with its exit observer, under the lock `kill` takes: a thread start that
        # fails takes the publication back (and the pidfd), so `starting` records the start as failed and no kill is
        # ever issued on a handle that was taken back. The starter then ends its own child.
        with publications:
            self.pid, self.handle, self.state = pid, handle, RUNNING
            try:
                _thread.start_new_thread(self._observe, ())
            except BaseException:
                self.pid, self.handle, self.state = None, None, IN_FLIGHT
                pidfd, self._pidfd = self._pidfd, None
                if pidfd is not None:
                    os.close(pidfd)
                raise
        if self.revoked:
            self.kill()

    def _observe(self) -> None:
        def record_error(exc: BaseException) -> None:
            position: int | None = None

            def publish(value: BaseException) -> None:
                nonlocal position
                with publications:
                    if position is None:
                        position = len(self.status_failures)
                        self.status_failures.append(value)
                    else:
                        self.status_failures[position] = value
                    publications.notify_all()

            from .external import project_error

            try:
                failure = project_error(exc, publish)
            except BaseException:
                if position is not None:
                    return
                failure = OSError("status diagnostic unavailable")
            publish(failure)

        code: int | None = None
        try:
            try:
                if hasattr(self.handle, "wait"):
                    result = self.handle.wait()
                    if type(result) is int:
                        code = result
                elif hasattr(self.handle, "join"):
                    self.handle.join()
            except BaseException as exc:
                record_error(exc)
            if code is None:
                # Only a live observation may claim a follow-up query. A late wait can return
                # its own code but never starts another operation on an abandoned handle.
                with publications:
                    query = self.status_deadline is None or time.monotonic() < self.status_deadline
                if query:
                    code = exit_code(self.handle)
            if code is not None:
                with publications:
                    self.code = code
                    self.exit_observed_at = time.monotonic()
                    self.ticket.set()
                    publications.notify_all()
        except BaseException as exc:
            record_error(exc)
        finally:
            if self.code is not None:
                self.release_fence()
            self.observed.set()

    def exit_code(self) -> int | None:
        return self.code

    def text(self) -> str:
        return f"{self.kind} {self.label} pid {self.pid}"

    def kill(self) -> None:
        with publications:
            self.revoked = True
            if self.writer_fence is not None:
                self.writer_fence[0] = 1
            if self.pid is not None and self.code is None and self.issued is None:
                self.issued = time.monotonic()
                self.ticket.set()


class Slot:
    """What `children.starting` yields: call `adopt` with the handle as soon as the start returns."""

    def __init__(self, owner: Children | None, child: Child | None) -> None:
        self._owner, self._child = owner, child

    @property
    def record(self) -> Child | None:
        return self._child

    def adopt(self, handle: Any) -> None:
        if self._owner is not None and self._child is not None:
            self._owner.adopt(self._child, handle)

    def check_open(self) -> None:
        """Refuse (`Cancelled`) a further start resource once the forced exit closed admission, the moment the
        published set is fixed (class c). A refused starter's `starting` releases what it already holds."""
        if self._owner is not None and self._child is not None:
            self._owner._admit(self._child)


class Children:
    """The child processes of one command. `_lock` guards the list and the flag only: it is never held across a
    start, a kill or a wait."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._closed = False
        self._entries: list[Child] = []
        self._ids = itertools.count(1)
        self.report: exit_record.ExitRecord | None = None
        self._bootstrap = False

    def begin_bootstrap(self) -> None:
        with self._lock:
            self._bootstrap = True

    def admit_validated(self, seconds: float) -> None:
        with self._lock:
            if self._closed or _state.forced or presses() >= FORCE_AT:
                raise Cancelled("the forced exit closed profile admission")
            _state.teardown_timeout_s = seconds
            self._bootstrap = False

    def reset(self) -> None:
        with self._lock:
            self._closed = False
            self._entries = []
            self.report = None
            self._bootstrap = False

    def _forget_finished(self) -> None:
        """Drop the children that can no longer run (an exit code, or a start that failed), so a long command with
        many short probes keeps a short list. The exit codes are read outside the lock."""
        with self._lock:
            entries = list(self._entries)
        done: set[int] = set()
        for child in entries:
            try:
                if child.state == START_FAILED or (
                    child.exit_code() is not None
                    and not child.signal_pending
                    and child.resource_phase in (exit_record.RESERVED, exit_record.RELEASED)
                ):
                    child.publish()
                    done.add(id(child))
            except Exception:  # noqa: BLE001, S112 - a handle that cannot be asked stays listed
                continue
        if done:
            with self._lock:
                self._entries = [c for c in self._entries if id(c) not in done]

    @contextlib.contextmanager
    def starting(
        self,
        kind: str,
        label: str,
        *,
        standalone: bool = False,
        streams: dict[str, exit_record.Stream] | None = None,
    ) -> Iterator[Slot]:
        """Announce a child start. Refused with `Cancelled` once the forced exit closed admission; otherwise the
        start is listed (in flight) before the caller starts anything, so the forced exit can name it even when
        the start never returns. Outside a command nothing is tracked."""
        if not _state.active and not standalone:
            yield Slot(None, None)
            return
        if sys.platform == "linux" and not (
            hasattr(os, "pidfd_open") and hasattr(signal, "pidfd_send_signal")
        ):
            raise OSError("child admission requires pidfd signalling on Linux")
        self._forget_finished()
        child = Child(kind, label, streams={} if streams is None else streams)
        # Custody first (RR3-3): the start is listed, with its starter as owner and no PID, before any faultable
        # mapping, so a forced seal during the mapping names it and reports the backing it is still missing.
        self._admit(child)
        try:
            report = self.report
            if report is not None:
                child.start_id = start_id = next(self._ids)
                try:
                    # RR4-3: identity, starter and phase go to the pre-mapped pending table (memory stores, no
                    # file operation) before the first file is created; after a seal every step is refused
                    slot = report.admit(start_id, child.owner, kind)
                    child.backing = report.reserve(start_id, kind, label, tuple(child.streams))
                    report.phase(slot, exit_record.PENDING_PHASES.index("stream files"))
                    report.reserve_streams(start_id, child.streams)
                    report.phase(slot, exit_record.PENDING_PHASES.index("mapped"))
                except exit_record.Sealed as sealed:
                    raise Cancelled(f"{kind} {label} was not started: {sealed}") from None
            self._admit(child)  # a forced exit during the mappings refuses the late starter
            child.arm()
            yield Slot(self, child)
        finally:
            with self._lock:
                if child.handle is None:
                    child.state = START_FAILED
                    child.ticket.set()
            if child.handle is None:
                child.release_fence()

    def _admit(self, child: Child) -> None:
        """Check admission and list `child` once (idempotent); refused with `Cancelled` once it closed."""
        with self._lock:
            if self._closed:
                raise Cancelled(
                    f"{child.kind} {child.label} was not started: the forced exit closed child admission"
                )
            if self._bootstrap:
                raise Cancelled(f"{child.kind} {child.label} was not started: profile validation is pending")
            if _state.active and child not in self._entries:
                child.recorded = self.report is not None
                self._entries.append(child)

    def adopt(self, child: Child, handle: Any) -> None:
        if child.handle is None:
            child.capture(handle)
        with self._lock:
            closed = self._closed
        if closed:
            # admission closed while this start was in flight: the starter is the cleanup owner of its child
            child.kill()
            raise Cancelled(
                f"{child.text()} was started while the forced exit closed child admission; kill requested"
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
        entries = self.snapshot()
        for child in entries:
            child.limit_status(deadline)
            child.kill()
        with publications:
            # Unknown starts have no capability to confirm. Their fenced starters own any late adoption.
            while any(
                c.signal_pending or (c.handle is not None and c.code is None and not c.kill_error)
                for c in entries
            ):
                if not wait_due(publications, deadline):
                    break
        lines: list[str] = []
        for child in self.snapshot():
            if child.handle is None:
                missing = child.missing_backing()
                gap = f"; record backing unavailable: {', '.join(missing)}" if missing else ""
                start = f"start {child.start_id}, " if child.start_id else ""
                lines.append(
                    f"{child.state}: {child.kind} {child.label} ({start}starter {child.owner}, no pid){gap}"
                )
            elif child.exit_code() is None:
                detail = f" ({child.kill_error})" if child.kill_error else ""
                lines.append(f"not seen to exit: {child.text()}{detail}")
            elif child.signal_pending:
                lines.append(f"signal call unsettled: {child.text()} (exit code {child.exit_code()})")
            elif child.kill_error:
                lines.append(f"{child.kill_error}: {child.text()} (exit code {child.exit_code()})")
            elif child.kill_returned:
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
    # R2-3: a console Ctrl-C reaches the whole foreground group; an ignored signal stays ignored across exec (POSIX
    # execve), so the executable never sees it and only the command decides when it ends
    "signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
    "os.execv(sys.argv[2], sys.argv[2:])\n"
)


def spawn_flags() -> int:
    """`creationflags` of every child a GPU stage starts (workers, the VRAM probe, the sampler), R2-3. win32: a new
    process group, whose processes get no console Ctrl-C (the Job Object still applies), so the command alone decides
    when its children stop; elsewhere 0 (the Linux guard and the worker ignore SIGINT before anything else)."""
    if sys.platform == "win32":
        import subprocess

        return subprocess.CREATE_NEW_PROCESS_GROUP
    return 0


def new_session() -> bool:
    """`start_new_session` of the same children (code fix round 1, R2-P3-1): off win32 each starts in a session and
    process group of its own (`setsid` in the child before exec, as `review/process.py`), so a console Ctrl-C to the
    foreground group never reaches it, also without the hard entry's guard; win32 uses `spawn_flags` instead. Kills
    go by PID or to the child's own group, so a session leader is ended as before."""
    return sys.platform != "win32"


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
@dataclass(frozen=True, slots=True)
class Completion:
    """Read-only observation of one operation's completion."""

    _event: threading.Event

    def is_set(self) -> bool:
        return self._event.is_set()

    @property
    def settled(self) -> bool:
        return self.is_set()

    def wait(self, timeout: float) -> bool:
        return self._event.wait(timeout)


class Notices:
    """Lines for stderr. The supervisor never writes to a stream: it queues text, and the daemon thread
    `curate-notice` (started with the first line) writes it, so a blocked stream delays text, never the polling.
    The writer has a completion record (`settled`, `wait`): a command is complete only when it has ended (R6-2).
    `_lock` guards the queue-and-writer pair only (a `put`, `finish` and the writer's decision to end), never a
    write."""

    def __init__(self) -> None:
        self._lines: deque[str] = deque()
        self._writing = False
        self._delivery_failed = False
        self._lock = threading.Condition()
        self.writer_id = 0
        self._ended: threading.Event | None = None
        self._finishing = False

    def put(self, text: str) -> None:
        with self._lock:
            if self._ended is None or self._ended.is_set():
                ended = threading.Event()
                self.writer_id = _thread.start_new_thread(self._write, (ended,))
                self._ended = ended
                self._finishing = False
            self._lines.append(text)
            self._lock.notify_all()

    def _write(self, ended: threading.Event) -> None:
        try:
            while True:
                with self._lock:
                    while not self._lines:
                        if self._finishing:
                            ended.set()
                            return
                        self._lock.wait()
                    text = self._lines.popleft()
                    self._writing = True
                try:
                    stream = sys.stderr
                    if stream.write(text) != len(text) or stream.write("\n") != 1:
                        raise OSError("incomplete notice write")
                    stream.flush()
                except BaseException:  # failure is evidence; the remaining notices still have a writer
                    with self._lock:
                        self._delivery_failed = True
                finally:
                    with self._lock:
                        self._writing = False
                        self._lock.notify_all()
        finally:
            with self._lock:
                ended.set()
                self._lock.notify_all()
            with publications:  # the supervisor waits on `publications` (`wait_due`), never on this event
                publications.notify_all()

    def completion(self) -> Completion | None:
        with self._lock:
            return Completion(self._ended) if self._ended is not None else None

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
                self._lock.notify_all()

    def drain(self, deadline: float) -> bool:
        """Wait, up to `deadline`, until every queued line was written."""
        with self._lock:
            while self._lines or self._writing:
                if not wait_due(self._lock, deadline):
                    return False
            return not self._delivery_failed

    def close(self, deadline: float) -> bool:
        """End the writer after its queued lines; False when it had not ended at `deadline` (a blocked stream):
        the caller then keeps this object as the record of the unfinished writer."""
        self.finish()
        with self._lock:
            while self._ended is not None and not self._ended.is_set():
                if not wait_due(self._lock, deadline):
                    return False
            return True
