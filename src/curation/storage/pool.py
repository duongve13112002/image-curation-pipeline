"""Bounded concurrency and bounded retries with backoff, both sized by profile values and counted."""

from __future__ import annotations

import sys
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import FIRST_EXCEPTION, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from functools import partial
from typing import TypeVar

from ..cancel import POLL_S
from ..teardown import rank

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


def _worker_marker(local: threading.local, threads: list[threading.Thread]) -> Callable[[], None]:
    """A thread initializer that marks the thread in `local` and lists it in `threads`, so `close` can wait for
    each worker on its own (thread identity only: no stage state, decision 92)."""

    def mark() -> None:
        local.worker = True
        threads.append(threading.current_thread())

    return mark


class BoundedPool:
    """A thread pool of a fixed size.

    `map` returns results in input order. When a task fails (or the calling thread is interrupted) it cancels the
    tasks that have not started, **waits for every task that is running**, and then raises the failure of the
    lowest input index: when `map` returns or raises, no task of it is still running. A task that never returns
    therefore blocks `map` (a thread cannot be killed). `submit` hands back the future and the caller waits for it.

    A `map` called from a worker of this same pool runs its items one after another in that worker: queueing them
    behind busy workers that wait for them would deadlock the pool (a prefetch load that downloads blocks).
    """

    def __init__(self, size: int, name: str) -> None:
        self.size = size
        self._local = threading.local()
        # The initializer must not reference `self`: the executor and its worker threads hold it, so a bound method would
        # keep the pool (and the executor) reachable from its own threads and an unclosed pool would never be collected.
        # With only the thread-local object and the thread list captured, a dropped pool is collected and the stdlib
        # wakes its idle workers (they hold the executor by weak reference), so they exit (`close` stays the prompt,
        # deterministic path).
        self._threads: list[threading.Thread] = []  # every worker thread whose initializer ran
        # the workers of this pool that are inside `close` now: a closing worker never waits for one of them
        self._closers: set[threading.Thread] = set()
        self._closers_lock = threading.Lock()
        self._executor = ThreadPoolExecutor(
            max_workers=size, thread_name_prefix=name, initializer=_worker_marker(self._local, self._threads)
        )

    def submit(self, fn: Callable[..., R], *args: object) -> Future[R]:
        return self._executor.submit(fn, *args)

    def map(self, fn: Callable[[T], R], items: Iterable[T]) -> list[R]:
        if getattr(self._local, "worker", False):
            return [fn(item) for item in items]
        futures: list[Future[R]] = []
        try:
            # Inside the guard: an iterable that raises midway must not leave submitted tasks running.
            for item in items:
                futures.append(self._executor.submit(fn, item))
            done, _ = wait(futures, return_when=FIRST_EXCEPTION)
            if not any(f.exception() is not None for f in done):
                return [f.result() for f in futures]
        except BaseException:
            self._settle(futures)
            raise
        self._settle(futures)
        for f in futures:  # the lowest input index, so the same failure on every run
            if not f.cancelled() and (exc := f.exception()) is not None:
                raise exc
        raise AssertionError("a failed map found no failed task")  # pragma: no cover

    @staticmethod
    def _settle(futures: list[Future[R]]) -> None:
        """Cancel what has not started and wait for what is running."""
        for f in futures:
            f.cancel()
        wait([f for f in futures if not f.cancelled()])

    def close(self) -> None:
        """Stop the pool; a second close does nothing. One settlement sequence: admission ends, the queued tasks
        are cancelled and the idle workers are woken without a wait; then every worker thread is waited for, each
        wait on its own, so a wait that raises never leaves the tasks behind it running unwaited (the stdlib joins
        its threads in one loop that stops at the first error: a close called from a worker of this pool cannot
        wait for its own thread). Last, the stdlib's own wait covers a thread whose initializer had not run yet,
        and raises for the caller's own thread. The errors are ranked once (`teardown.rank`).

        No wait cycle (review 1, R1): a caller that is a worker of this pool never waits for another worker that
        is inside `close` too. Such a worker is itself waiting, so two of them would wait for each other for ever;
        each is listed in `_closers` while it closes, and a closing worker polls its peer (`POLL_S`), re-reading
        that list, instead of joining it. A caller that is no worker joins every thread: nothing waits for it. The
        stdlib's last wait joins in one order for every caller and stops at the caller's own thread, so it cannot
        close a cycle either."""
        outer = sys.exception()
        errors: list[BaseException] = []
        me = threading.current_thread()
        worker = getattr(self._local, "worker", False)

        def step(action: Callable[[], None]) -> None:
            try:
                action()
            except BaseException as exc:  # noqa: BLE001 - ranked below, after every step ran
                errors.append(exc)

        def wait_peer(thread: threading.Thread) -> None:
            while thread.is_alive():
                with self._closers_lock:
                    if thread in self._closers:
                        return  # it waits like this caller does: its task ends after its own close
                thread.join(POLL_S)

        if worker:
            with self._closers_lock:
                self._closers.add(me)
        try:
            step(partial(self._executor.shutdown, wait=False, cancel_futures=True))
            if not errors:  # admission did not end: only the stdlib's own shutdown below can wake the workers
                for thread in list(self._threads):
                    if thread is not me:
                        step(partial(wait_peer, thread) if worker else thread.join)
            step(partial(self._executor.shutdown, wait=True))
        finally:
            if worker:
                with self._closers_lock:
                    self._closers.discard(me)
        if errors:
            raise rank(errors, what="closing the pool failed", outer=outer)
