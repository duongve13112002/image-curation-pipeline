"""Ordered teardown of a pass (T-030 Part 1): every step runs, in a fixed order, whatever an earlier step did.

A pass ends with required steps (stop the workers, stop the sampler, the VRAM return check) and optional ones (evidence
writes). Written as statements of one `finally`, a step that raises decides whether the next one runs. `Teardown.run`
gives each step its own `try/finally` (by recursion, so the interpreter guarantees the next step); a step's
`Exception` is recorded and a terminal exception (a `BaseException` that is not an `Exception`: `KeyboardInterrupt`,
`SystemExit`, the cooperative `Cancelled`) is held. `Teardown.resolve` then names the one exception the pass raises;
every other failure is a text line the pass report keeps, written the moment it happens. The recursion halves the
step list, so the interpreter's `finally` guarantee holds at a small stack depth.

Completion is proved by records, never by a join (extra round 2): a `Body` wraps one thread body and sets `ended`
in its own `finally`; a waiter polls that record (`wait_ended`), re-reading the predicate every poll, so no wake-up
can be lost and nothing is decided from `is_alive()`, `done()` or a join that returned. Under cooperative
cancellation (`curation.cancel`) no thread of a run receives an asynchronous exception, so a body's `finally` is
its positive record. A process is proved ended by the exit code its OS wait stored."""

from __future__ import annotations

import _thread
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Protocol, TypeVar

from curation import cancel
from curation.cancel import POLL_S, Cancelled

Step = tuple[str, Callable[[], None]]

PRIMARY = "pass"  # protocol-bound: label of the pass's own error in a diagnostic line
COLLECTED = "stage"  # protocol-bound: label of an error the stage collected from its threads

safe_point = cancel.check  # a stage's safe point: raises `Cancelled` when a stop was recorded
child_start = cancel.children.starting  # announce a child start; `adopt` the handle when the start returns


def is_interrupt(exc: BaseException) -> bool:
    """`KeyboardInterrupt`, `SystemExit` and the like: never an ordinary failure, never converted into one."""
    return not isinstance(exc, Exception)


class RecordedInterrupt(BaseException):
    """A local ranking candidate. Its argument is the diagnostic finished by the reader."""


class RecordedCancellation(RecordedInterrupt, Cancelled):
    """A recorded interrupt with cooperative priority."""


def detached_exit(exc: SystemExit) -> tuple[int | None, str | None]:
    """Read the built-in member, bypassing subclass accessors and payload conversion hooks."""
    value = vars(SystemExit)["code"].__get__(exc)
    if value is None or type(value) is int:
        return value, None
    if type(value) is bool:
        return int(value), None
    return 1, value if type(value) is str else "non-integer SystemExit payload"


def describe(exc: BaseException) -> str:
    """`Type: message`, then the notes attached to it (`add_note`), on one line."""
    if type(exc) is RecordedInterrupt or type(exc) is RecordedCancellation:
        head = exc.args[0]
    else:
        head = f"{type(exc).__name__}: {exc}".rstrip(": ")
    return "; ".join([" ".join(head.split()), *getattr(exc, "__notes__", ())])


def attach(exc: BaseException, report: object) -> None:
    """Give the exception a pass leaves with its report (`.report`), whatever its type: `score` reads it."""
    try:
        exc.report = report  # type: ignore[attr-defined]
    except AttributeError:  # a class with `__slots__`: its message still propagates
        pass


def is_genuine(exc: BaseException) -> bool:
    """A real terminal exception (`SystemExit`, `KeyboardInterrupt`): never the vehicle of a cooperative stop."""
    return is_interrupt(exc) and not isinstance(exc, Cancelled)


def _oldest_terminal(exc: BaseException, skip: Sequence[BaseException | None]) -> BaseException | None:
    """Walk every `__context__` and `__cause__` link below `exc` and return the oldest genuine terminal exception;
    a cooperative marker (`Cancelled`) only when the whole walk met no genuine one (R7-3: a marker deeper in a chain
    never outranks a real interrupt above it).

    Never through an exception of `skip`, nor through the exception being handled when this is called
    (`sys.exception()`): an error raised inside a handler, or inside a `finally` an exception is passing through,
    takes that exception as its implicit context, and it is the caller's exception still in flight, never a
    terminal the error hides (R8-2).

    Oldest is causal (R8-5): a link points at an older exception, so the age of a node is its longest path from
    `exc`, and a terminal that a younger one links to is always the older of the two, also when a shorter path
    reaches it first. Cycles (only assigned links make one): the walk is depth-first, `__context__` before
    `__cause__`, and a link back to a node still on the current path is dropped. Equal age: the first one met."""
    barred = {id(s) for s in (*skip, sys.exception()) if s is not None}

    def links(node: BaseException) -> list[BaseException]:
        return [n for n in (node.__context__, node.__cause__) if n is not None and id(n) not in barred]

    # the links of each node met, without the link that closes a cycle
    kept: dict[int, list[BaseException]] = {id(exc): []}
    on_path = {id(exc)}
    met: list[BaseException] = [exc]  # in the order first met
    finished: list[BaseException] = []  # in the order the walk left them
    walk: list[tuple[BaseException, list[BaseException]]] = [(exc, links(exc))]
    while walk:
        node, todo = walk[-1]
        if not todo:
            walk.pop()
            on_path.discard(id(node))
            finished.append(node)
            continue
        link = todo.pop(0)
        if id(link) in on_path:
            continue
        kept[id(node)].append(link)
        if id(link) not in kept:
            kept[id(link)] = []
            on_path.add(id(link))
            met.append(link)
            walk.append((link, links(link)))
    age = {id(exc): 0}
    for node in reversed(finished):  # every node after all the nodes that link to it
        for link in kept[id(node)]:
            age[id(link)] = max(age.get(id(link), 0), age[id(node)] + 1)
    genuine: BaseException | None = None
    marker: BaseException | None = None
    for node in met[1:]:
        if is_genuine(node):
            if genuine is None or age[id(node)] > age[id(genuine)]:
                genuine = node
        elif is_interrupt(node) and (marker is None or age[id(node)] > age[id(marker)]):
            marker = node
    return genuine if genuine is not None else marker


def terminal_in(
    exc: BaseException, outer: BaseException | None = None, also: BaseException | None = None
) -> BaseException | None:
    """The terminal exception `exc` hides: the oldest genuine non-`Exception` reachable from it over `__context__`
    and `__cause__` (cycle-guarded), else the oldest cooperative marker; never through `outer`, the exception that
    was already in flight when the operation began, nor through `also` (the operation's own error, when `exc` is the
    error of the cleanup after it). None when there is none; `exc` itself is not looked at."""
    return _oldest_terminal(exc, (outer, also))


replaced_interrupt = terminal_in  # the name of extra round 1 (both chains since round 2)


def rank(
    errors: Sequence[BaseException],
    *,
    what: str = "the cleanup failed",
    outer: BaseException | None = None,
    describe_error: Callable[[BaseException], str] = describe,
) -> BaseException:
    """The one precedence rule of every cleanup, record and note site: the first genuine terminal exception wins
    and every other error is secondary evidence. `errors` (not empty) are the errors of one operation in the order
    they were raised: its own, then those of the cleanup steps after it; `outer` is the exception in flight before
    the operation. Candidates in time order, for each error: the terminal it hides (its whole chain is walked, never
    through `outer`, the exception being handled by the caller, or an earlier error of the list), then the error
    itself. Returned: the first genuine terminal
    (a real `SystemExit` or `KeyboardInterrupt` outranks the vehicle of a cooperative stop wherever either sits),
    else the first `Cancelled`, else the first error. Every error of the list that is not the returned one becomes
    its note. The caller raises the result."""
    hidden = [_oldest_terminal(exc, (outer, *errors[:i])) for i, exc in enumerate(errors)]
    ordered = [c for pair in zip(hidden, errors, strict=True) for c in pair if c is not None]
    chosen = next((c for c in ordered if is_genuine(c)), None)
    if chosen is None:
        chosen = next((c for c in ordered if is_interrupt(c)), errors[0])
    for i, exc in enumerate(errors):
        if chosen is exc:
            continue
        if chosen is hidden[i]:
            chosen.add_note(f"hidden by: {describe_error(exc)}")
        elif i == 0:
            chosen.add_note(f"raised while cleaning up after: {describe_error(exc)}")
        else:
            chosen.add_note(f"{what}: {describe_error(exc)}")
    return chosen


def first_terminal(
    primary: BaseException,
    later: BaseException | None = None,
    *,
    what: str = "the cleanup failed",
    outer: BaseException | None = None,
) -> BaseException:
    """`rank` for one operation and at most one cleanup: `primary` is the operation's error, `later` the error of
    the cleanup that ran after it (None: it succeeded, or there was none)."""
    return rank([primary] if later is None else [primary, later], what=what, outer=outer)


def raise_hidden(exc: BaseException, outer: BaseException | None = None) -> None:
    """First statement of an `except Exception` that turns the error into a note: when `exc` hides a terminal
    exception, raise that one, with `exc` as its note, instead of going on (`rank` with no cleanup)."""
    chosen = rank([exc], outer=outer)
    if chosen is not exc:
        raise chosen


T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class Abandoned:
    """Value-only record. Both timestamps use time.monotonic() seconds in this process."""

    stage: str
    operation: str
    thread_id: int
    deadline: float
    observed_at: float


class OperationCutoff(TimeoutError):
    """An operation did not publish a result within the caller's close budget."""


def observe_preflight(
    stage: str,
    operation: str,
    interval: float,
    action: Callable[[], T],
    *,
    discard: Callable[[T], None] | None = None,
    project_error: Callable[[BaseException], BaseException] | None = None,
    close_deadline: float | None = None,
    operation_deadline: float | None = None,
) -> T:
    """Run pre-admission work privately. A recorded stop bounds the caller even during a native read.

    A completion and the final observation serialize on a local condition. An abandoned operation
    retains its private inputs until it unwinds. Nothing it returns can publish into the pass report.
    """
    if close_deadline is None:
        cancel.check(stage)
    elif time.monotonic() >= close_deadline:
        raise OperationCutoff(f"{stage}: {operation} was not started before the teardown cutoff")
    results: list[T] = []
    failures: list[BaseException] = []
    finished_at: float | None = None
    sealed = False

    def work() -> None:
        nonlocal finished_at
        try:
            value = action()
        except BaseException as exc:
            # Drop the native stack before publication. Preflight exceptions are stage-local.
            error = exc if project_error is None else project_error(exc)
            error.__traceback__ = None
            with cancel.publications:
                if not sealed:
                    failures.append(error)
                finished_at = time.monotonic()
                cancel.publications.notify_all()
        else:
            with cancel.publications:
                abandoned = sealed
                if not abandoned:
                    results.append(value)
                finished_at = time.monotonic()
                cancel.publications.notify_all()
            if abandoned and discard is not None:
                discard(value)

    # The native start returns its ID without Thread.start's peer-dependent bootstrap handshake.
    thread_id = _thread.start_new_thread(work, ())
    with cancel.publications:
        while True:
            start = cancel.first_stop()
            now = time.monotonic()
            deadline = (
                (now if start is None else start) + interval if close_deadline is None else close_deadline
            )
            if operation_deadline is not None:
                deadline = min(deadline, operation_deadline)
            if finished_at is not None and finished_at <= deadline:
                break
            remaining = deadline - now
            if remaining <= 0:
                sealed = True
                if operation_deadline is not None and deadline == operation_deadline:
                    error_at_cutoff = OperationCutoff(
                        f"{stage}: unsettled {operation} at operation cutoff on thread {thread_id}"
                    )
                    attach(error_at_cutoff, Abandoned(stage, operation, thread_id, deadline, now))
                    raise error_at_cutoff
                if close_deadline is not None:
                    raise OperationCutoff(
                        f"{stage}: unsettled {operation} on thread {thread_id} at teardown cutoff"
                    )
                row = Abandoned(stage, operation, thread_id, deadline, now)
                error = Cancelled(f"{stage}: unsettled {operation} at teardown cutoff")
                attach(error, row)
                raise error
            cancel.publications.wait(remaining)
    if failures:
        raise failures.pop()
    if discard is None and close_deadline is None:
        cancel.check(stage)
    return results.pop()  # a completed acquisition transfers its cleanup obligation to the caller


def _spent() -> None:
    """What a `Body` holds in place of its target once the target has run."""


class Body:
    """The completion record of one thread body. `ended` is set in the body's own `finally`, after `result` or
    `error` was stored, whatever the target did. `settled`: the body ended, or it never ran (never started, or the
    thread start raised an `Exception`); any other body is unsettled until `ended`. There is no revoke. The record
    keeps the exception object, never its text, and names the terminal exception it is or hides (`terminal`)."""

    def __init__(self, name: str, target: Callable[[], Any]) -> None:
        self.name = name
        self._target = target
        self.ended = threading.Event()
        self.started = False
        self.result: Any = None
        self.error: BaseException | None = None
        # the terminal exception the body ended with: `error` itself or the one it hides (`rank`, applied once,
        # when the error is recorded); an owner reads it before `error` becomes text (R7-4)
        self.terminal: BaseException | None = None
        self.thread: threading.Thread | None = None

    _describe_error = staticmethod(describe)

    def _record_error(self, exc: BaseException) -> None:
        self.error = exc
        ranked = rank([exc], describe_error=self._describe_error)
        self.terminal = ranked if is_interrupt(ranked) else None

    def run(self) -> None:
        try:
            self.result = self._target()
        except BaseException as exc:  # noqa: BLE001 - recorded; the owner of the record decides what it means
            self._record_error(exc)
        finally:
            # the record keeps the outcome, never what the body referenced: a record that outlives its owner in a
            # process-scope list (a sampler's reader in `ProcessEnd.reader`) must not keep that owner alive
            self._target = _spent
            self.ended.set()

    def start(self) -> None:
        """Run the body on a daemon thread named after the record. A start that raises an `Exception` leaves the
        record settled (the thread never ran) and propagates."""
        self.thread = threading.Thread(target=self.run, name=self.name, daemon=True)
        self.started = True
        try:
            self.thread.start()
        except Exception:
            self.started = False
            raise

    def start_disposable(self) -> None:
        """The completion flag owns this start; there is no Thread.start bootstrap wait."""
        self.started = True
        try:
            _thread.start_new_thread(self.run, ())
        except BaseException:
            self.started = False
            raise

    @property
    def settled(self) -> bool:
        return self.ended.is_set() or not self.started


class Record(Protocol):
    """What a wait needs of a completion record: `Body`, or a stage's own record (S3 `ParentStep`)."""

    ended: threading.Event

    @property
    def settled(self) -> bool: ...


def wait_ended(bodies: Iterable[Record], *, poll_s: float = POLL_S, deadline: float | None = None) -> bool:
    """Poll until every body is settled; False when `deadline` (monotonic) passed first. The predicate is re-read
    every `poll_s`: nothing is taken from a join or from `is_alive()`."""
    records = list(bodies)
    while True:
        waiting = next((b for b in records if not b.settled), None)
        if waiting is None:
            return True
        if deadline is not None and time.monotonic() >= deadline:
            return False
        remaining = poll_s if deadline is None else min(poll_s, deadline - time.monotonic())
        if remaining > 0:
            waiting.ended.wait(remaining)


def _close_pipes(pipes: Sequence[Any]) -> list[BaseException]:
    """Close every pipe; the errors, in order (a terminal one included: the caller of `attempt` ranks it)."""
    errors: list[BaseException] = []
    for stream in pipes:
        try:
            stream.close()
        except BaseException as exc:  # noqa: BLE001 - returned through the settlement record
            errors.append(exc)
    return errors


class JoinedProcess:
    """A `multiprocessing.Process` (or a double of one: `kill`, `join(timeout)`, `exitcode`, `pid`) behind the
    surface `ProcessEnd` ends a child through. `wait` joins for the bound and returns the exit code the join
    stored, or raises `subprocess.TimeoutExpired` when there is none yet (not seen to exit)."""

    def __init__(self, proc: Any) -> None:
        self.proc = proc

    @property
    def pid(self) -> int | None:
        pid: int | None = getattr(self.proc, "pid", None)
        return pid

    def kill(self) -> None:
        self.proc.kill()

    def poll(self) -> int | None:
        code = self.proc.exitcode
        return None if code is None else int(code)

    def wait(self, timeout: float | None = None) -> int:
        self.proc.join(timeout)
        code = self.poll()
        if code is None:
            raise subprocess.TimeoutExpired(f"process pid {self.pid}", 0.0 if timeout is None else timeout)
        return code


@dataclass(eq=False)
class ProcessEnd:
    """The settlement record of one child process this code ends (the VRAM probe, the GPU sampler and its pipe):
    kill by handle, a bounded wait for the exit code, then the pipes. A pipe is closed only after the exit code is
    known, and on a thread of its own under the same bound: a close can wait behind a reader blocked in a read (the
    reader threads of CPython's `communicate` on win32), so neither a child that survived its kill nor a blocked
    reader stalls the caller (R7-2). `attempt` never raises and can be called again: while `settled` is False the
    caller still owns the process and its pipes.

    One owner at a time (R8-3): an attempt claims the record; a concurrent attempt returns at once with nothing
    (the record stays unsettled for it). The close record is published (`closing`) before its thread is started, so
    no start, interrupted or not, leaves a close running that the record does not name: a close whose start is not
    known to have failed is waited for, never started a second time."""

    proc: Any  # `kill()`, `wait(timeout)` and `poll()`: a `subprocess.Popen` or a double of one
    pipes: Sequence[Any] = ()  # the parent's pipe ends, closed once the exit is confirmed
    code: int | None = None  # the confirmed exit code; None: the child was not seen to exit
    # the completion record of a thread of this process that reads the pipes (the sampler's reader): one record
    # owns child, reader and pipes (review 1, R3). The pipes are closed only once it reads settled (a close under
    # a reader blocked in a read can block), and the record is not settled before
    reader: Record | None = None
    closing: Body | None = None  # the record of the last pipe close
    _read: Body | None = field(default=None, repr=False)  # the close whose errors `attempt` has returned
    _claim: Any = field(default_factory=threading.Lock, repr=False)  # held by the one attempt in progress

    def __post_init__(self) -> None:
        self.pipes = [p for p in self.pipes if p is not None]

    @property
    def pid(self) -> int | None:
        pid: int | None = getattr(self.proc, "pid", None)
        return pid

    @property
    def pipes_closed(self) -> bool:
        """No pipe, or the last close of all of them returned without an error."""
        if not self.pipes:
            return True
        last = self.closing
        return last is not None and last.ended.is_set() and last.error is None and not last.result

    @property
    def settled(self) -> bool:
        """The exit code is known, the reader of the pipes (if any) has ended, the pipes are closed, and no attempt
        holds the record: a settlement that completes inside an attempt is seen by everyone else only once that
        attempt has returned, so completion and removal stay with the claimer (R9-3)."""
        read = self.reader is None or self.reader.settled
        return self.code is not None and read and self.pipes_closed and not self._claim.locked()

    def signal(self) -> list[BaseException]:
        """The kill alone: no wait and no read of the exit code. For an owner that ends several children and sends
        every kill before the first status read (`DecodePool._reap_started`), so that neither a wait nor a read
        that raises decides whether the next child is killed. Never raises: the error of the kill is returned for
        `rank`. Nothing when the exit code is known or another attempt holds the record."""
        errors: list[BaseException] = []
        if self.code is not None or not self._claim.acquire(blocking=False):
            return errors
        try:
            self.proc.kill()  # a no-op on a child that has exited
        except BaseException as exc:  # noqa: BLE001 - returned, like every error of an attempt
            errors.append(exc)
        finally:
            self._claim.release()
        return errors

    def attempt(
        self, reap_s: float, close_s: float | None = None, *, kill: bool = True
    ) -> list[BaseException]:
        """One bounded attempt: `reap_s` for the exit code, then `close_s` (default: the same) for the reader of the
        pipes to end, when the record has one, and `close_s` again for the pipe close. `kill=False`: the wait
        alone, for an owner that already sent this pass's kill through `signal` (one kill per child and pass).
        Returns every error raised inside it, in the order raised, for `rank`: the kill, the reap, the last read of
        the exit code, the start of the close, the wait for it, the close itself (R8-1: none of them leaves by
        another way, so the caller always ranks and still holds the record). A kill that raised an ordinary error is
        no failure once the exit code is known (the child had exited), nor is a reap timeout the exit raced. Empty
        when another attempt holds the record."""
        errors: list[BaseException] = []
        if not self._claim.acquire(blocking=False):
            return errors
        try:
            self._attempt(errors, reap_s, reap_s if close_s is None else close_s, kill)
        except BaseException as exc:  # noqa: BLE001 - returned, like every error of the attempt
            errors.append(exc)
        finally:
            self._claim.release()
        return errors

    def _attempt(self, errors: list[BaseException], reap_s: float, close_s: float, kill: bool) -> None:
        outer = sys.exception()  # the failure this cleanup runs after: its chain is not the kill's
        if self.code is None:
            kill_error: BaseException | None = None
            try:
                if kill:
                    self.proc.kill()  # a no-op on a child that has exited
            except BaseException as exc:  # noqa: BLE001 - returned
                kill_error = exc
                errors.append(exc)
            try:
                code = self.proc.wait(reap_s)
                self.code = None if code is None else int(code)
            except BaseException as exc:  # noqa: BLE001 - returned (a timeout: not seen to exit)
                errors.append(exc)
                self.code = cancel.exit_code(self.proc)  # the wait was cut short: one more read of the code
                raced = self.code is not None and isinstance(exc, subprocess.TimeoutExpired)
                if raced and terminal_in(exc, outer) is None:  # a timeout that hides a terminal stays (R9-4)
                    errors.remove(exc)  # the exit raced the bound: the child was seen to exit after all
            if kill_error is not None and self.code is not None:
                if not is_interrupt(kill_error) and terminal_in(kill_error, outer) is None:
                    errors.remove(kill_error)
        if self.code is None or self.pipes_closed:
            return
        if self.reader is not None and not self.reader.settled:
            self.reader.ended.wait(close_s)  # its completion record: a child that exited ends the stream
            if not self.reader.settled:
                return  # still reading: the pipes stay open and the record stays unsettled, for a later attempt
        closing = self.closing
        # no close yet, the last one was read and had failed, or its thread is known never to have run
        if closing is None or closing is self._read or not closing.started:
            closing = self.closing = Body(f"pipe-close-{self.pid}", partial(_close_pipes, self.pipes))
            closing.start()  # published first: whatever the start raises, the record names this close
        # not ended at the bound: the close is still behind a blocked reader, and a later attempt reads its record
        if closing.ended.wait(close_s):
            self._read = closing
            errors.extend([closing.error] if closing.error is not None else closing.result)


class Unsettled:
    """A process-scope owner of settlement records (the VRAM probes, the sampler's pipe closes): what a pass could
    not settle stays here after the pass and its objects are gone, is attempted again by the next user of the same
    kind, and leaves only when its record reads settled (R8-1, R8-3, R9-1). The lock guards the list only: it is
    never held across a kill, a wait or a close."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.records: list[ProcessEnd] = []

    def snapshot(self) -> list[ProcessEnd]:
        """The records not settled. One that settled since the last look (its close ended after the bound of the
        attempt that started it) is dropped here: the answer comes from the completion record (R9-2)."""
        with self.lock:
            self.records[:] = [end for end in self.records if not end.settled]
            return list(self.records)

    def attempt(self, end: ProcessEnd, reap_s: float, close_s: float | None = None) -> list[BaseException]:
        """One `ProcessEnd.attempt` on a record that is listed from before the attempt until it reads settled:
        nothing that ends the attempt early leaves a live child or an open pipe that no list names."""
        with self.lock:
            if end not in self.records:
                self.records.append(end)
        try:
            return end.attempt(reap_s, close_s)
        finally:
            with self.lock:
                if end.settled and end in self.records:
                    self.records.remove(end)

    def retry(self, reap_s: float, close_s: float, what: str) -> None:
        """One more attempt on every record still listed. An ordinary error leaves the record listed and the
        caller goes on; a terminal one the attempt itself raised propagates (`rank`), the record still listed.
        The exception already in flight is the caller's, never an error of the retry (R8-2)."""
        outer = sys.exception()
        for end in self.snapshot():
            errors = self.attempt(end, reap_s, close_s)
            if errors:
                chosen = rank(errors, what=f"{what} pid {end.pid} failed", outer=outer)
                if is_interrupt(chosen):
                    raise chosen


@dataclass
class Teardown:
    """One teardown sequence. `primary`: what the pass body raised, if anything. `diagnostics`: the report's list of
    secondary errors; each step failure is appended as `step: Type: message` when it happens."""

    primary: BaseException | None = None
    diagnostics: list[str] = field(default_factory=list)
    failures: list[tuple[str, BaseException]] = field(default_factory=list)
    _lines: dict[int, str] = field(default_factory=dict)  # id(step failure) -> its line in `diagnostics`

    def run(self, steps: Sequence[Step]) -> None:
        """Run the steps in order. The list is halved, the first half in a `try` and the second in its `finally`:
        the same guarantee as one `try/finally` per step, at a stack depth of log2(steps)."""
        if not steps:
            return
        if len(steps) == 1:
            self._one(*steps[0])
            return
        mid = len(steps) // 2
        try:
            self.run(steps[:mid])
        finally:
            self.run(steps[mid:])

    def _one(self, name: str, action: Callable[[], None]) -> None:
        # in flight before the step: never mistaken for the step's own
        outer = sys.exception() or self.primary
        try:
            action()
        except BaseException as exc:  # noqa: BLE001 - recorded (a terminal one: held); `resolve` raises the right one
            # an ordinary error that hides a terminal one (a cleanup that raised over an interrupt, a wrapper raised
            # `from` it) is recorded as that terminal one: it must not become a note of an ordinary failure
            kept = exc if is_interrupt(exc) else terminal_in(exc, outer) or exc
            if kept is not exc:
                kept.add_note(f"hidden by: {describe(exc)}")
            self.failures.append((name, kept))
            self._lines[id(kept)] = f"{name}: {describe(kept)}"
            self.diagnostics.append(self._lines[id(kept)])

    def ok(self, name: str) -> bool:
        return all(step != name for step, _ in self.failures)

    def resolve(self, collected: Sequence[BaseException] = ()) -> BaseException | None:
        """The exception the pass raises, or None. Order: the pass's own error, the errors the stage collected from
        its threads (`collected`), the step failures in step order. The first terminal one that is not `Cancelled`
        wins (a real `SystemExit` or `KeyboardInterrupt` outranks the vehicle of a cooperative stop), else the
        first `Cancelled`, else the first of them all. Every other one stays in `diagnostics` and is added to the
        chosen one as a note."""
        candidates: list[tuple[str, BaseException]] = []
        if self.primary is not None:
            candidates.append((PRIMARY, self.primary))
        candidates.extend((COLLECTED, exc) for exc in collected)
        candidates.extend(self.failures)
        if not candidates:
            return None
        terminal = [exc for _, exc in candidates if is_interrupt(exc)]
        chosen = next((exc for exc in terminal if not isinstance(exc, Cancelled)), None)
        if chosen is None:
            chosen = terminal[0] if terminal else candidates[0][1]
        lines: list[str] = []
        for name, exc in candidates:
            line = self._lines.get(id(exc))
            if exc is chosen:
                if line is not None and line in self.diagnostics:
                    self.diagnostics.remove(line)  # it is the headline, not a secondary error
            elif line is not None:
                lines.append(line)
            else:
                lines.append(f"{name}: {describe(exc)}")
                self.diagnostics.append(lines[-1])
        for line in lines:
            chosen.add_note(line)
        return chosen
