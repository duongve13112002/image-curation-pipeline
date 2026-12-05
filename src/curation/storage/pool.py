"""Bounded concurrency and bounded retries with backoff, both sized by profile values and counted."""

from __future__ import annotations

import _thread
import math
import mmap
import threading
import time
import weakref
from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from functools import partial
from typing import Any, TypeVar

from .. import cancel
from ..teardown import (
    _GROUP_DEPTH,
    RecordedInterrupt,
    _cause,
    _context,
    _kind,
    _type_name,
    add_note,
    copy_diagnostic,
    detached_describe,
    detached_exit,
    is_genuine,
    snapshot,
    terminal_in,
    trusted_failure,
)
from .errors import ReadOnlyError, StorageError

T = TypeVar("T")
R = TypeVar("R")
S = TypeVar("S")


class Counters:
    """Thread-safe named counters; the snapshot goes into the run record (AGENTS.md section 8)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: defaultdict[str, int] = defaultdict(int)

    def inc(self, name: str, n: int = 1) -> None:
        with self._lock:
            self._data[name] += n

    def maximum(self, name: str, value: int) -> None:
        """Keep the largest value seen under `name` (a high-water mark, not a sum)."""
        with self._lock:
            self._data[name] = max(self._data[name], value)

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(sorted(self._data.items()))


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """`max_retries` retries after the first attempt; the wait before retry n is `backoff_s * 2**n`
    (exponential backoff, base 2: protocol-bound). `sleep` is injectable for tests."""

    max_retries: int
    backoff_s: float
    sleep: Callable[[float], None] = field(default=time.sleep, compare=False)


def call_with_retries(
    fn: Callable[[], T],
    policy: RetryPolicy,
    counters: Counters,
    name: str,
    retryable: Callable[[BaseException], bool],
) -> T:
    """Run `fn`; on a retryable `Exception` wait and try again up to `policy.max_retries` times."""
    attempt = 0
    while True:
        try:
            return fn()
        except Exception as exc:
            if not retryable(exc):
                raise
            if attempt >= policy.max_retries:
                counters.inc(f"{name}.retries_exhausted")
                raise
            counters.inc(f"{name}.retries")
            policy.sleep(policy.backoff_s * (2**attempt))
            attempt += 1


class Unsettled(StorageError):
    """A registered operation had not completed when its owner observed the cutoff."""


@dataclass(eq=False)
class Borrow:
    name: str
    deadline: float
    parent: Borrow | None
    revoked: bool = False

    def check(self) -> None:
        if self.revoked or time.monotonic() >= self.deadline:
            raise Unsettled(f"unsettled {self.name} at cutoff {self.deadline}")
        if self.parent is not None:
            self.parent.check()


borrow: ContextVar[Borrow | None] = ContextVar("storage_borrow", default=None)


def check_publication() -> None:
    current = borrow.get()
    if current is not None:
        current.check()


def _record_text(exc: BaseException) -> str:
    """The text of `exc` rendered by built-in code from its primitive arguments (`snapshot`), total."""
    try:
        return snapshot(exc)._builtin_text()
    except Exception:  # noqa: BLE001 - an unreadable record keeps a fixed text
        return "storage operation failed (diagnostic unavailable)"


def _rendered_text(exc: BaseException) -> str:
    """`str(exc)` when it is an exact `str` (F25: a `str` subclass may hold the exception), else the record's text."""
    try:
        rendered: object = str(exc)
    except BaseException:  # noqa: BLE001 - a failed rendering keeps the record's text
        rendered = None
    return rendered if type(rendered) is str else _record_text(exc)


def detached_failure(exc: BaseException, preserve: tuple[type[Exception], ...] = ()) -> BaseException:
    """The rank comes from the real type and its MRO (`_kind(type(exc))`, the rank `reserved_failure` records), never
    from `isinstance`, which consults an overridable `__class__` (review 9 F24): a rendering can only bring text, and
    only an exact `str` (F25: a `str` subclass may hold the exception), else the built-in rendering of the record."""
    hidden = terminal_in(exc)
    if hidden is not None and (is_genuine(hidden) or not is_genuine(exc)):
        exc = hidden
    cls = type(exc)
    rank = _kind(cls)
    if rank == "exit":
        code, note = detached_exit(exc)  # type: ignore[arg-type]
        result = SystemExit(code)
        if note is not None:
            result.add_note(note)
        return result
    if rank == "cancelled":
        return cancel.Cancelled("storage operation cancelled")
    if rank == "interrupt":
        return KeyboardInterrupt()
    # the exact project class: its accessors are project code; exact-`str` fields only
    if cls is ReadOnlyError:
        fields = (exc.operation, exc.key, exc.backend)  # type: ignore[attr-defined]
        if all(type(value) is str for value in fields):
            return ReadOnlyError(*fields)
    text = _rendered_text(exc)
    if rank == "base":
        return RecordedInterrupt(f"{_type_name(cls)}: {text}")
    for kind in (
        *preserve,
        ValueError,
        RuntimeError,
        OSError,
        PermissionError,
        FileNotFoundError,
        TypeError,
        Unsettled,
    ):
        if cls is kind:
            return kind(text)
    return StorageError(text)


def reserved_failure(exc: BaseException, preserve: tuple[type[Exception], ...] = ()) -> BaseException:
    """`detached_failure`'s rank and exact types without running code of a received class (T-CIFIX6 RV3): the
    record a thread reserves before it signals a stop, while its rendering (`str`, `isinstance`, which reads an
    overridable `__class__`) may still block. Only the trusted T-030PP primitives read `exc`: `terminal_in` (links
    through the `BaseException` descriptors, rank by `type()` and the MRO) and `snapshot` (MRO, the `args`
    descriptor, primitive values only, exact-`str` notes). The result is built from built-in or project types: the
    winning terminal of the chain by the same rule as `detached_failure`, else the exact ordinary type when it is one
    `detached_failure` keeps (message from primitive arguments: a non-primitive one is `<Type>`), else a
    `StorageError` naming the type. Every other exception of the chain (bounded walk) is a note of its type and text."""
    hidden = terminal_in(exc)
    chosen = hidden if hidden is not None and (is_genuine(hidden) or not is_genuine(exc)) else exc
    try:
        record = snapshot(chosen)
        message = record._builtin_text()  # built-in rendering of the primitive arguments only
    except Exception:  # noqa: BLE001 - a record that cannot be built keeps its rank only
        return trusted_failure([chosen], "diagnostic unavailable")
    result: BaseException
    fields = {key: value for key, value in record.attrs if type(value) is str}  # exact-`str` primitive fields
    if record.kind == "exit":
        result = SystemExit(record.exit_code)
        note = detached_exit(chosen)[1]  # type: ignore[arg-type]
        if note is not None:
            add_note(result, note)
    elif record.kind == "cancelled":
        result = cancel.Cancelled("storage operation cancelled")
    elif record.kind == "interrupt":
        result = KeyboardInterrupt()
    elif record.kind == "base":
        result = RecordedInterrupt(record.text())
    elif record.cls is ReadOnlyError and {"operation", "key", "backend"} <= fields.keys():
        # RV5: `detached_failure`'s structured case, from the primitive fields the snapshot kept
        result = ReadOnlyError(str(fields["operation"]), str(fields["key"]), str(fields["backend"]))
        for text in record.notes:
            add_note(result, text)
    else:
        kinds = (
            *preserve,
            ValueError,
            RuntimeError,
            OSError,
            PermissionError,
            FileNotFoundError,
            TypeError,
            Unsettled,
        )
        exact = next((kind for kind in kinds if record.cls is kind), None)
        result = exact(message) if exact is not None else StorageError(record.text())
        if exact is not None:
            for text in record.notes:
                add_note(result, text)
    seen, queue, walked = {id(chosen)}, [exc], 0
    while queue and walked < _GROUP_DEPTH:
        node = queue.pop(0)
        if id(node) not in seen:
            seen.add(id(node))
            walked += 1
            label = "hidden by" if node is exc else "linked"
            add_note(result, f"{label}: {detached_describe(node)}")  # total: a failed record names its type
        queue += [
            link for link in (_cause(node), _context(node)) if link is not None and id(link) not in seen
        ]
    return result


def converted_failure(exc: BaseException, preserve: tuple[type[Exception], ...] = ()) -> BaseException:
    """A caught failure as a detached project or built-in error, total (reviews F19, F22): the one conversion every
    caught-exception handler uses, in storage and outside it (decision 523). `detached_failure` ranks by the real type
    but runs received code to render (`str` runs `__str__`) and may raise, which would skip the handler's publication
    and bookkeeping and lose the failure. Its trusted record (`reserved_failure`) comes next, then a fixed project
    error; the received object is never returned."""
    try:
        return detached_failure(exc, preserve)
    except BaseException:  # noqa: BLE001, S110 - received code failed to convert: the trusted record decides
        pass
    try:
        return reserved_failure(exc, preserve)
    except BaseException:  # noqa: BLE001 - even the trusted record failed: a fixed failure still settles the unit
        return StorageError("storage operation failed (diagnostic unavailable)")


def converted_text(exc: BaseException) -> str:
    """`Type: message` of a caught failure, total and an exact `str` (T-FAILCONV part 2), for a log line or the text of
    a project error: the real type's name and, for an ordinary failure, `detached_failure`'s rendering of `exc` itself
    (an exact-`str` `str(exc)`, else the built-in record); an interrupt's text comes from its trusted record only, so
    no code of its class runs. It ranks nothing: a caller decides from the real type (`_kind`, `is_interrupt`)."""
    if _kind(type(exc)) not in ("ordinary", "os"):
        return detached_describe(exc)
    return f"{_type_name(type(exc))}: {_rendered_text(exc)}"


def same_record(projected: BaseException, reserved: BaseException) -> bool:
    """A projection agrees with its reservation (T-CIFIX6 RV4): the same exact type and, for an exit, the same exit
    code. Both are built by this module from built-in or project types, so `type()` and the built-in `SystemExit`
    descriptor read them without running received code. The reservation decides; an agreeing projection only
    brings its text."""
    if type(projected) is not type(reserved):
        return False
    if type(reserved) is SystemExit:
        return detached_exit(projected)[0] == detached_exit(reserved)[0]  # type: ignore[arg-type]
    return True


@dataclass(slots=True, eq=False)
class Ticket:
    """One timed unit of a pool (decision 498): its deadline is a field of the unit, never derived from pool history.
    Written only under the pool condition (`cancel.publications`). `admitted` is stamped when the job enters the
    queue, in the same section; `expired` is latched by the first worker event at or after the queued deadline and is
    final; `started` is the take, and the running deadline `started + window` is fixed."""

    name: str
    admitted: float = math.nan
    expired: float | None = None
    started: float | None = None

    def due(self, progress: float, window: float) -> float:
        """The unit's current deadline (the caller holds the condition): latched, running, else queued, renewed by
        the pool's last worker start or end only while live. The forward sum is the only arithmetic (review F10)."""
        if self.expired is not None:
            return self.expired
        if self.started is not None:
            return self.started + window
        return max(self.admitted, progress) + window


class _Workers:
    """No executor exit hook. A dropped pool wakes its idle daemons through the weakref finalizer."""

    def __init__(self, size: int, name: str, window: float) -> None:
        self.size, self.name, self.window = size, name, window
        self.local = threading.local()
        self.condition = cancel.publications
        self.jobs: deque[tuple[Future[Any], Callable[[], Any], Ticket | None]] = deque()
        self.running = 0
        self.count = 0
        self.serial = 0
        self.closers = 0
        self.stopped = False
        self.borrows: set[Borrow] = set()
        self.close_deadline: float | None = None
        # Last time a worker started or ended a job (never a submission, review F1): a queued unit's window starts at
        # its own admission and only this extends it (a worker held by an abandoned item never ends, so nothing behind
        # it starts).
        self.progress = time.monotonic()
        # The queued, unexpired tickets in admission order: a subset of `jobs`, so bounded by the queue (review F13).
        # Admissions are stamped under the condition with a monotonic clock, so their deadlines never decrease along
        # it and the expired ones are always a prefix.
        self.live: deque[Ticket] = deque()

    def renew(self) -> float:
        """A genuine worker start or end (the caller holds the condition): latch every live ticket whose queued
        deadline is due (`<=`: the start rule's equality), before `progress` moves, then renew. Each ticket is
        latched at most once: amortized O(1) per ticket, no history kept."""
        now = time.monotonic()
        while self.live and (due := self.live[0].due(self.progress, self.window)) <= now:
            self.live.popleft().expired = due
        self.progress = now
        return now

    def queue_due(self, ticket: Ticket) -> float:
        """`ticket`'s current deadline (the caller holds the condition)."""
        return ticket.due(self.progress, self.window)

    def stop(self) -> None:
        with self.condition:
            self.stopped = True
            self.condition.notify_all()

    def finalize(self) -> None:
        """The dropped pool's `weakref.finalize` hook: `stop` without ever blocking the thread the collector runs on.
        Since Python 3.12 the cyclic collector runs at the eval breaker of whichever thread reaches it first, so this
        can run inside a thread that is still starting while another thread holds `cancel.publications` and waits in
        `Thread.start` for it: a blocking acquire there deadlocked both (T-STGHANG, CI runs 47507710733 and
        47511092633). When the condition is taken elsewhere, a fresh thread waits for it instead; `_thread` because
        `Thread.start` itself waits for the new thread to run."""
        self.stopped = True  # durable even if the deferred thread cannot start (CPython GIL)
        if self.condition.acquire(blocking=False):
            try:
                self.condition.notify_all()
            finally:
                self.condition.release()
            return
        try:
            _thread.start_new_thread(self.stop, ())
        except RuntimeError:  # idle workers observe the durable stop at their next bounded wait
            pass

    def serve(self) -> None:
        self.local.worker = True
        try:
            while True:
                with self.condition:
                    while not self.stopped and not self.jobs:
                        self.condition.wait(self.window)
                    if not self.jobs:
                        return
                    future, action, ticket = self.jobs.popleft()
                    stopped = self.stopped
                    self.running += 1
                    expired = None
                    failed: BaseException | None = None
                    try:  # the take is a start: it latches first, so it never revives an expiry
                        now = self.renew()
                        if ticket is not None:
                            expired = ticket.expired
                            if expired is None:  # live, so the front of `live`: the queue is FIFO
                                if not self.live or self.live[0] is not ticket:
                                    raise StorageError("live tickets do not follow the job queue")
                                self.live.popleft()
                                ticket.started = now
                    except BaseException as exc:  # review F16: a failed take settles its unit
                        failed, expired = exc, None
                        if ticket is not None and ticket.started is None and ticket.expired is None:
                            if ticket in self.live:
                                self.live.remove(ticket)  # an error path only: O(queue) once
                            ticket.expired = time.monotonic()  # final: every owner reads it as refused
                    if ticket is not None:
                        self.condition.notify_all()  # an owner's bound is now this unit's fixed deadline
                try:
                    if failed is not None:
                        # A cancelled unit is never converted: its diagnostic runs received code that may wait,
                        # holding this worker from the next job (review F20). The conversion is total, so a running
                        # future is always settled (review F19).
                        if future.set_running_or_notify_cancel():
                            future.set_exception(converted_failure(failed))
                    elif stopped:
                        future.cancel()
                        future.set_running_or_notify_cancel()
                    elif expired is not None:  # review F8, F12: an expired unit never runs
                        if future.set_running_or_notify_cancel():
                            assert ticket is not None
                            future.set_exception(
                                Unsettled(f"unsettled {ticket.name}: expired in the queue at {expired}")
                            )
                    elif future.set_running_or_notify_cancel():
                        try:
                            value = action()
                        except BaseException as exc:
                            future.set_exception(exc)
                        else:
                            future.set_result(value)
                            del value
                finally:
                    del action, future, ticket, failed
                    with self.condition:
                        self.running -= 1
                        self.renew()
                        self.condition.notify_all()
        finally:
            with self.condition:
                self.count -= 1
                self.condition.notify_all()

    def submit(self, action: Callable[[], R], ticket: Ticket | None = None) -> Future[R]:
        """Queue `action`; a `ticket` is admitted in the same section as the queue entry (review F12)."""
        future: Future[R] = Future()
        context = copy_context()
        with self.condition:
            if self.stopped:
                raise RuntimeError("cannot schedule new futures after shutdown")
            if self.count < self.size and len(self.jobs) >= self.count - self.running:
                self.serial += 1
                self.count += 1
                thread = threading.Thread(target=self.serve, daemon=True, name=f"{self.name}_{self.serial}")
                try:
                    _thread.start_new_thread(thread.start, ())
                except BaseException:
                    self.count -= 1
                    raise
            job = (future, partial(context.run, action), ticket)
            if ticket is not None:
                ticket.admitted = time.monotonic()
            self.jobs.append(job)
            if ticket is not None:
                try:
                    self.live.append(ticket)
                except BaseException:
                    self.jobs.pop()  # review F16: no partial admission; nothing ran or saw it under the lock
                    raise
            self.condition.notify_all()
        return future


class BoundedPool:
    def __init__(
        self,
        size: int,
        name: str,
        *,
        map_timeout_s: float,
        teardown_timeout_s: float,
        writer_gate: mmap.mmap | None = None,
    ) -> None:
        self.size = size
        self.writer_gate = writer_gate
        self.map_timeout_s = map_timeout_s
        self.teardown_timeout_s = teardown_timeout_s
        self._state = _Workers(size, name, map_timeout_s)
        weakref.finalize(self, self._state.finalize)

    def submit(self, fn: Callable[..., R], *args: object) -> Future[R]:
        return self._state.submit(partial(fn, *args))

    def progress(self) -> float:
        """The last time a worker of this pool started or ended a job (monotonic seconds); submissions never count."""
        with self._state.condition:
            return self._state.progress

    def enqueue(self, ticket: Ticket, fn: Callable[..., R], *args: object) -> Future[R]:
        """Submit a timed unit: `ticket` is admitted with the queue entry, in one section. A unit whose queued
        deadline is due at its take never runs: its future fails with `Unsettled` and `ticket.expired` is set."""
        return self._state.submit(partial(fn, *args), ticket)

    def queue_due(self, ticket: Ticket) -> float:
        """The deadline of a unit enqueued with `ticket` (monotonic): while queued, `map_timeout_s` after its
        admission, renewed by each worker start or end of this pool only while it is still live; latched for good
        once expired (review F8); from its take, `map_timeout_s` after the take, fixed."""
        with self._state.condition:
            return self._state.queue_due(ticket)

    def map(
        self, fn: Callable[[T], R], items: Iterable[T], *, preserve: tuple[type[Exception], ...] = ()
    ) -> list[R]:
        try:
            return self._map(fn, items, preserve)
        except BaseException as exc:
            # the descriptor, never a received override: an inline nested map re-raises a unit's own failure
            failure = BaseException.with_traceback(exc, None)
        finally:
            del self, fn, items
        try:
            raise failure
        finally:
            del failure

    def _map(
        self, fn: Callable[[T], R], items: Iterable[T], preserve: tuple[type[Exception], ...]
    ) -> list[R]:
        # `storage.map_timeout_s` bounds each unit of the map, never the whole map (decision 468): one call of `fn`
        # from its take (a fixed deadline), one source step from its own call (`iter`, then each `next`), and a
        # queued item from its own admission (its queue entry), renewed by an actual worker start or end in the pool
        # only while it is still live (an expired queue is latched on its `Ticket`). A unit that ends after its own
        # cutoff, or whose queue expired, is refused whenever the owner observes it. A map of any length that keeps
        # progressing never times out; a stuck unit fails within the window. A nested map is also capped by its
        # parent unit; stops and closes keep their own cutoffs (`runtime.teardown_timeout_s`).
        state = self._state
        window = self.map_timeout_s
        parent = borrow.get()
        limit = parent.deadline if parent is not None else math.inf
        scope = Borrow(f"{state.name} map", limit, parent)
        if getattr(state.local, "worker", False):
            token = borrow.set(scope)
            try:
                return [
                    self._unit(state, window, scope, i, fn, item, None, None) for i, item in enumerate(items)
                ]
            finally:
                borrow.reset(token)

        values: dict[int, R] = {}
        errors: dict[int, BaseException] = {}
        published: dict[int, float] = {}
        due: dict[int, float] = {}  # end of each started item's unit
        running: dict[int, float] = {}  # the started, unpublished subset of `due` (at most the pool size)
        pending: set[int] = set()
        admitted: deque[tuple[int, Ticket]] = deque()  # (index, ticket), oldest first
        scheduled: dict[int, Future[R]] = {}
        exhausted = False
        # A failure is known and its later units are cancelled; its diagnostic may still be converting (QA follow-up
        # of review F20). The producer admits nothing more, and a cancelled unit records no error of its own.
        failing = False
        stepping: float | None = None  # end of the current source step while the producer reads the source
        # A publication inside `next` sees the current step's end.
        source = Borrow(f"{scope.name} source", limit, scope)

        def complete(index: int, future: Future[R]) -> None:
            # Only disposable submitters/workers invoke callbacks. Project before publishing the index.
            nonlocal failing
            if future.cancelled():
                with state.condition:
                    if not errors and not failing:
                        errors[index] = Unsettled(
                            f"{scope.name} index {index} was cancelled before execution"
                        )
            else:
                try:
                    value = future.result()
                except BaseException as exc:
                    # Cancel first: the conversion runs received code that may wait. No unit is admitted once this
                    # failure is known and every later queued one is cancelled; one a worker took before its
                    # cancellation may still start (QA follow-up of review F20, W11; review 9 F26).
                    with state.condition:
                        failing = True
                        later = [f for i, f in scheduled.items() if i > index]
                    for queued in later:
                        queued.cancel()
                    error = converted_failure(exc, preserve)  # total: the bookkeeping below always runs (F22)
                    with state.condition:
                        errors[index] = error
                else:
                    with state.condition:
                        values[index] = value
            with state.condition:
                published[index] = time.monotonic()
                pending.remove(index)
                scheduled.pop(index, None)
                running.pop(index, None)
                if exhausted and not pending:
                    state.borrows.discard(scope)
                state.condition.notify_all()

        def started(index: int, end: float) -> None:
            due[index] = running[index] = end  # the caller holds the condition

        def step(call: Callable[[], S]) -> S:
            # One source step from its own call (review F3). Its end is checked under the condition before the
            # result is used, so an overrun step (a terminal `StopIteration` or an error included) is refused even
            # when the owner wakes only after it returned.
            nonlocal stepping
            with state.condition:
                end = source.deadline = stepping = min(limit, time.monotonic() + window)
                state.condition.notify_all()  # the owner's wait now ends at this step's end
            try:
                return call()
            finally:
                with state.condition:
                    if time.monotonic() > end:
                        raise Unsettled(f"{source.name} step overran its cutoff {end}")

        def produce() -> None:
            nonlocal exhausted, stepping, failing
            token = borrow.set(source)
            index = 0
            try:
                iterator: Iterator[T] = step(lambda: iter(items))
                while True:
                    try:
                        item = step(lambda: next(iterator))
                    except StopIteration:
                        break
                    # One registration section (decision 498, review F12): the step's own cutoff (SD1: an expired
                    # step never hands on an item), the scope, the admission with the queue entry, and the owner's
                    # records. An error published before it stops the source; one published after it cancels this
                    # future from `scheduled` (`complete`), so no later check is needed.
                    with state.condition:
                        if stepping is not None and time.monotonic() > stepping:
                            raise Unsettled(f"{source.name} step overran its cutoff {stepping}")
                        stepping = None
                        scope.check()
                        if errors or failing:
                            break
                        pending.add(index)
                        ticket = Ticket(f"{scope.name} index {index}")
                        future = state.submit(
                            partial(
                                BoundedPool._unit, state, window, scope, index, fn, item, started, ticket
                            ),
                            ticket,
                        )
                        admitted.append((index, ticket))
                        scheduled[index] = future
                    future.add_done_callback(partial(complete, index))
                    index += 1
            except BaseException as exc:
                with state.condition:  # cancel first, then convert (W13, as in `complete`)
                    failing = True
                    queued = tuple(scheduled.values())
                for future in queued:
                    future.cancel()
                error = converted_failure(exc, preserve)  # total: the failure is always published (F22)
                with state.condition:
                    pending.discard(index)
                    errors[index] = error
                    published[index] = time.monotonic()
            finally:
                borrow.reset(token)
                with state.condition:
                    exhausted = True
                    stepping = None
                    if not pending:
                        state.borrows.discard(scope)
                    state.condition.notify_all()

        with state.condition:
            if state.stopped:
                raise RuntimeError("cannot schedule new futures after shutdown")
            state.borrows.add(scope)
            try:
                _thread.start_new_thread(produce, ())
            except BaseException:
                state.borrows.discard(scope)
                raise
            interrupted: BaseException | None = None
            while True:
                cutoff = min(limit, state.close_deadline or limit)
                # an observation wait (T-GPUSTART fix round 1, W11): the stop cap restarts at the observation epoch
                stop_cap = cancel.observe_cutoff(self.teardown_timeout_s)
                if stop_cap is not None:
                    cutoff = min(cutoff, stop_cap)
                if exhausted and not pending:
                    break
                bound = min(cutoff, min(running.values(), default=cutoff), stepping or cutoff)
                while admitted and (admitted[0][0] in due or admitted[0][0] not in pending):
                    admitted.popleft()  # started or published: no longer queued (amortized, no scan)
                if admitted:  # oldest unstarted item: its own ticket (queued, latched, or taken: fixed)
                    bound = min(bound, state.queue_due(admitted[0][1]))
                try:
                    if not cancel.wait_due(state.condition, bound if bound < math.inf else None):
                        cutoff = bound
                        break
                except (KeyboardInterrupt, SystemExit) as exc:
                    if interrupted is None:
                        interrupted = exc
                        limit = min(limit, time.monotonic() + self.teardown_timeout_s)
                        scope.revoked = True

            def settled(i: int) -> bool:  # published by the cutoff and within its own unit
                return i in published and published[i] <= min(cutoff, due.get(i, math.inf))

            late = sorted(pending.union(i for i in published if not settled(i)))
            failures = [i for i in errors if settled(i)]
            if late or not exhausted:
                scope.revoked = True
                if self.writer_gate is not None:
                    self.writer_gate[0] = 1
                note = f"unsettled {scope.name} at cutoff {cutoff}; unresolved indices {late}"
                if not exhausted:
                    note += "; source iteration unsettled"
                if interrupted is not None:
                    interrupted.add_note(note)
                    raise interrupted
                if not failures:
                    raise Unsettled(note)
                errors[min(failures)].add_note(note)
            if interrupted is not None:
                raise interrupted
            if failures:
                raise copy_diagnostic(errors[min(failures)])  # map state may outlive this caller
            return [values[i] for i in sorted(values)]

    @staticmethod
    def _unit(
        state: _Workers,
        window: float,
        scope: Borrow,
        index: int,
        fn: Callable[[T], R],
        item: T,
        started: Callable[[int, float], None] | None,
        ticket: Ticket | None,
    ) -> R:
        """One item from its start; a writer claim inside `fn` records this unit's end (`authority.claim`). An item
        whose queue expired never reaches this (the worker's take refused it). A queued item's window runs from its
        take, a fixed deadline, and `unit.check()` refuses an entry at or after it (SD2); an inline nested item
        (no ticket) starts its window here."""
        with state.condition:
            start = ticket.started if ticket is not None and ticket.started is not None else time.monotonic()
            end = min(scope.deadline, start + window)
            unit = Borrow(f"{scope.name} index {index}", end, scope)
            if started is not None:
                started(index, unit.deadline)
                state.condition.notify_all()  # the owner's wait now ends at this unit's end
        unit.check()
        token = borrow.set(unit)
        try:
            return fn(item)
        finally:
            borrow.reset(token)

    def fence(self, deadline: float) -> None:
        state = self._state
        with state.condition:
            state.close_deadline = min(state.close_deadline or deadline, deadline)
            state.stop()

    def close(self) -> None:
        state = self._state
        worker = getattr(state.local, "worker", False)
        with state.condition:
            if state.close_deadline is None:
                now = time.monotonic()
                state.close_deadline = min(now, cancel.observe_origin() or now) + self.teardown_timeout_s
            state.stop()
            if worker:
                state.closers += 1
            try:
                while state.count > (state.closers if worker else 0) or (not worker and state.borrows):
                    if not cancel.wait_due(state.condition, state.close_deadline):
                        for scope in state.borrows:
                            scope.revoked = True
                        raise Unsettled(f"unsettled {state.name} close at cutoff {state.close_deadline}")
                if worker:
                    raise RuntimeError("cannot join current thread")
            finally:
                if worker:
                    state.closers -= 1
                    state.condition.notify_all()

    def wait_released(self) -> None:
        """Private resource owner, called only after close has fenced new submissions."""
        with self._state.condition:
            while self._state.count or self._state.borrows:
                self._state.condition.wait()
