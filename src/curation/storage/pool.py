"""Bounded concurrency and bounded retries with backoff, both sized by profile values and counted."""

from __future__ import annotations

import _thread
import mmap
import threading
import time
import weakref
from collections import defaultdict, deque
from collections.abc import Callable, Iterable
from concurrent.futures import Future
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from functools import partial
from typing import Any, TypeVar

from .. import cancel
from ..teardown import RecordedInterrupt, detached_exit, is_genuine, terminal_in
from .errors import ReadOnlyError, StorageError

T = TypeVar("T")
R = TypeVar("R")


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


class _Workers:
    """No executor exit hook. A dropped pool wakes its idle daemons through the weakref finalizer."""

    def __init__(self, size: int, name: str) -> None:
        self.size, self.name = size, name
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
        self._state = _Workers(size, name)
        weakref.finalize(self, self._state.stop)

    def submit(self, fn: Callable[..., R], *args: object) -> Future[R]:
        return self._state.submit(partial(fn, *args))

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
        state = self._state
        parent = borrow.get()
        now = time.monotonic()
        deadline = now + self.map_timeout_s
        if parent is not None:
            deadline = min(parent.deadline, deadline)
        scope = Borrow(f"{state.name} map", deadline, parent)
        if getattr(state.local, "worker", False):
            token = borrow.set(scope)
            try:
                return [self._item(scope, fn, item) for item in items]
            finally:
                borrow.reset(token)

        values: dict[int, R] = {}
        errors: dict[int, BaseException] = {}
        published: dict[int, float] = {}
        pending: set[int] = set()
        scheduled: dict[int, Future[R]] = {}
        exhausted = False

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
                if exhausted and not pending:
                    state.borrows.discard(scope)
                state.condition.notify_all()

        def produce() -> None:
            nonlocal exhausted
            token = borrow.set(scope)
            index = 0
            try:
                for item in items:
                    with state.condition:
                        scope.check()
                        if errors:
                            break
                        pending.add(index)
                    future = state.submit(partial(self._item, scope, fn, item))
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
                cutoff = min(deadline, state.close_deadline or deadline)
                stop = cancel.first_stop()
                if stop is not None:
                    cutoff = min(cutoff, stop + self.teardown_timeout_s)
                remaining = cutoff - time.monotonic()
                if (exhausted and not pending) or remaining <= 0:
                    break
                try:
                    state.condition.wait(remaining)
                except (KeyboardInterrupt, SystemExit) as exc:
                    if interrupted is None:
                        interrupted = exc
                        deadline = min(deadline, time.monotonic() + self.teardown_timeout_s)
                        scope.revoked = True
            late = sorted(pending.union(i for i, stamp in published.items() if stamp > cutoff))
            failures = [i for i in errors if i in published and published[i] <= cutoff]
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
                raise errors[min(failures)]
            return [values[i] for i in sorted(values)]

    @staticmethod
    def _item(scope: Borrow, fn: Callable[[T], R], item: T) -> R:
        scope.check()
        return fn(item)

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
                    remaining = state.close_deadline - time.monotonic()
                    if remaining <= 0:
                        for scope in state.borrows:
                            scope.revoked = True
                        raise Unsettled(f"unsettled {state.name} close at cutoff {state.close_deadline}")
                    state.condition.wait(remaining)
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
