"""Bounded concurrency and bounded retries with backoff, both sized by profile values and counted."""

from __future__ import annotations

import _thread
import bisect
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


def detached_failure(exc: BaseException, preserve: tuple[type[Exception], ...] = ()) -> BaseException:
    hidden = terminal_in(exc)
    if hidden is not None and (is_genuine(hidden) or not is_genuine(exc)):
        exc = hidden
    if isinstance(exc, SystemExit):
        code, note = detached_exit(exc)
        result = SystemExit(code)
        if note is not None:
            result.add_note(note)
        return result
    if type(exc) is ReadOnlyError:
        return ReadOnlyError(exc.operation, exc.key, exc.backend)
    if isinstance(exc, cancel.Cancelled):
        return cancel.Cancelled("storage operation cancelled")
    if isinstance(exc, KeyboardInterrupt):
        return KeyboardInterrupt()
    try:
        text = str(exc)
    except BaseException:
        text = "storage operation failed (diagnostic unavailable)"
    if not isinstance(exc, Exception):
        return RecordedInterrupt(f"{type(exc).__name__}: {text}")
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
        if type(exc) is kind:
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


class _Workers:
    """No executor exit hook. A dropped pool wakes its idle daemons through the weakref finalizer."""

    def __init__(self, size: int, name: str, window: float) -> None:
        self.size, self.name, self.window = size, name, window
        self.local = threading.local()
        self.condition = cancel.publications
        self.jobs: deque[tuple[Future[Any], Callable[[], Any]]] = deque()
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
        # Latched queue expiry (reviews F8, F10, F11): every gap of at least `window` between two worker events, as
        # the pair (`lapse_from[k]`, `lapse_to[k]`), in order. A unit admitted at `a` and still queued expired in the
        # first such gap with `max(a, from) + window <= to`: the same forward sum as every expiry check (a subtracted
        # threshold rounds), and a later gap never replaces it. Cleared when the pool drains (`renew`).
        self.lapse_from: list[float] = []
        self.lapse_to: list[float] = []

    def renew(self) -> None:
        """A genuine worker start or end (the caller holds the condition): latch a lapsed queue, then renew. A drained
        pool (an end with no queued job and no running worker) holds no queued unit, so its latches are dropped:
        at most one entry per gap within one busy period."""
        now = time.monotonic()
        if self.progress + self.window <= now:
            self.lapse_from.append(self.progress)
            self.lapse_to.append(now)
        self.progress = now
        if not self.jobs and not self.running:
            self.lapse_from.clear()
            self.lapse_to.clear()

    def queued_due(self, admitted: float) -> float:
        """The deadline of a unit admitted at `admitted` and not started yet (the caller holds the condition): the
        moment it expired in its first latching gap, else `window` after its admission or the last worker event."""
        k = bisect.bisect_left(self.lapse_to, admitted)  # the first gap that ends at or after the admission
        if k < len(self.lapse_to):
            expiry = max(admitted, self.lapse_from[k]) + self.window
            if expiry <= self.lapse_to[k]:
                return expiry
            if k + 1 < len(self.lapse_to):  # a gap that starts after the admission always latches it
                return self.lapse_from[k + 1] + self.window
        return max(admitted, self.progress) + self.window

    def stop(self) -> None:
        with self.condition:
            self.stopped = True
            self.condition.notify_all()

    def serve(self) -> None:
        self.local.worker = True
        try:
            while True:
                with self.condition:
                    while not self.stopped and not self.jobs:
                        self.condition.wait()
                    if not self.jobs:
                        return
                    future, action = self.jobs.popleft()
                    stopped = self.stopped
                    self.running += 1
                    self.renew()
                try:
                    if stopped:
                        future.cancel()
                        future.set_running_or_notify_cancel()
                    elif future.set_running_or_notify_cancel():
                        try:
                            value = action()
                        except BaseException as exc:
                            future.set_exception(exc)
                        else:
                            future.set_result(value)
                            del value
                finally:
                    del action, future
                    with self.condition:
                        self.running -= 1
                        self.renew()
                        self.condition.notify_all()
        finally:
            with self.condition:
                self.count -= 1
                self.condition.notify_all()

    def submit(self, action: Callable[[], R]) -> Future[R]:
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
            self.jobs.append((future, partial(context.run, action)))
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
        weakref.finalize(self, self._state.stop)

    def submit(self, fn: Callable[..., R], *args: object) -> Future[R]:
        return self._state.submit(partial(fn, *args))

    def progress(self) -> float:
        """The last time a worker of this pool started or ended a job (monotonic seconds); submissions never count."""
        with self._state.condition:
            return self._state.progress

    def queued_due(self, admitted: float) -> float:
        """The deadline of a job admitted at `admitted` (monotonic) that has not started: `map_timeout_s` after its
        admission, renewed by each worker start or end of this pool only while it is still live; once a gap expired
        it, the expiry is latched and returned for good (review F8)."""
        with self._state.condition:
            return self._state.queued_due(admitted)

    def map(
        self, fn: Callable[[T], R], items: Iterable[T], *, preserve: tuple[type[Exception], ...] = ()
    ) -> list[R]:
        try:
            return self._map(fn, items, preserve)
        except BaseException as exc:
            failure = exc.with_traceback(None)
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
        # from its start (a fixed deadline), one source step from its own call (`iter`, then each `next`), and a
        # queued item from its own admission, renewed by an actual worker start or end in the pool only while it is
        # still live (an expired queue is latched: `_Workers.queued_due`). A unit that ends after its own cutoff, or
        # starts after its queue expired, is refused whenever the owner observes it. A map of any length that keeps progressing never times
        # out; a stuck unit fails within the window. A nested map is also capped by its parent unit; stops and closes
        # keep their own cutoffs (`runtime.teardown_timeout_s`).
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
        admitted: deque[tuple[int, float]] = deque()  # (index, admission time), oldest first
        scheduled: dict[int, Future[R]] = {}
        exhausted = False
        stepping: float | None = None  # end of the current source step while the producer reads the source
        # A publication inside `next` sees the current step's end.
        source = Borrow(f"{scope.name} source", limit, scope)

        def complete(index: int, future: Future[R]) -> None:
            # Only disposable submitters/workers invoke callbacks. Project before publishing the index.
            if future.cancelled():
                with state.condition:
                    if not errors:
                        errors[index] = Unsettled(
                            f"{scope.name} index {index} was cancelled before execution"
                        )
            else:
                try:
                    value = future.result()
                except BaseException as exc:
                    error = detached_failure(exc, preserve)
                    with state.condition:
                        errors[index] = error
                        later = [f for i, f in scheduled.items() if i > index]
                    for queued in later:
                        queued.cancel()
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
            nonlocal exhausted, stepping
            token = borrow.set(source)
            index = 0
            try:
                iterator: Iterator[T] = step(lambda: iter(items))
                while True:
                    try:
                        item = step(lambda: next(iterator))
                    except StopIteration:
                        break
                    with state.condition:
                        stepping = None
                        scope.check()
                        if errors:
                            break
                        pending.add(index)
                        admission = time.monotonic()
                        admitted.append((index, admission))
                    future = state.submit(
                        partial(BoundedPool._unit, state, window, scope, index, fn, item, started, admission)
                    )
                    with state.condition:
                        scheduled[index] = future
                        skip = any(i < index for i in errors)
                    if skip:
                        future.cancel()
                    future.add_done_callback(partial(complete, index))
                    index += 1
            except BaseException as exc:
                error = detached_failure(exc, preserve)
                with state.condition:
                    pending.discard(index)
                    errors[index] = error
                    published[index] = time.monotonic()
                    queued = tuple(scheduled.values())
                for future in queued:
                    future.cancel()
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
                stop = cancel.first_stop()
                if stop is not None:
                    cutoff = min(cutoff, stop + self.teardown_timeout_s)
                if exhausted and not pending:
                    break
                bound = min(cutoff, min(running.values(), default=cutoff), stepping or cutoff)
                while admitted and (admitted[0][0] in due or admitted[0][0] not in pending):
                    admitted.popleft()  # started or published: no longer queued (amortized, no scan)
                if admitted:  # oldest queued item: renewed only while live, latched once expired
                    bound = min(bound, state.queued_due(admitted[0][1]))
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
        admission: float | None,
    ) -> R:
        """One item from its start; a writer claim inside `fn` records this unit's end (`authority.claim`). An item
        whose queue expired before this start (latched by the worker start that runs it at the latest) never runs."""
        with state.condition:
            now = time.monotonic()
            if admission is not None and now >= state.queued_due(admission):
                raise Unsettled(
                    f"unsettled {scope.name} index {index}: expired in the queue at {state.queued_due(admission)}"
                )
            end = min(scope.deadline, now + window)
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
                state.close_deadline = min(now, cancel.first_stop() or now) + self.teardown_timeout_s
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
