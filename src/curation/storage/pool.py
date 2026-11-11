"""Bounded concurrency and bounded retries with backoff, both sized by profile values and counted."""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import TypeVar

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


class BoundedPool:
    """A thread pool of a fixed size. `map` returns results in input order and raises the first failure after
    cancelling the work that has not started."""

    def __init__(self, size: int, name: str) -> None:
        self.size = size
        self._executor = ThreadPoolExecutor(max_workers=size, thread_name_prefix=name)

    def submit(self, fn: Callable[..., R], *args: object) -> Future[R]:
        return self._executor.submit(fn, *args)

    def map(self, fn: Callable[[T], R], items: Iterable[T]) -> list[R]:
        futures = [self._executor.submit(fn, item) for item in items]
        try:
            return [f.result() for f in futures]
        except BaseException:
            for f in futures:
                f.cancel()
            raise

    def close(self) -> None:
        self._executor.shutdown(wait=True, cancel_futures=True)
