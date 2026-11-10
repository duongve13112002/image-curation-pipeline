"""Bounded retries with exponential backoff, counters, and the bounded pool."""

from __future__ import annotations

import threading
import time

import pytest

from curation.storage.pool import BoundedPool, Counters, RetryPolicy, call_with_retries


class Transient(Exception):
    pass


def test_retries_wait_with_doubling_backoff_and_are_counted() -> None:
    sleeps: list[float] = []
    counters = Counters()
    tries = []

    def flaky() -> str:
        tries.append(1)
        if len(tries) < 4:
            raise Transient
        return "ok"

    assert (
        call_with_retries(
            flaky, RetryPolicy(5, 0.5, sleeps.append), counters, "op", lambda e: isinstance(e, Transient)
        )
        == "ok"
    )
    assert sleeps == [0.5, 1.0, 2.0]
    assert counters.snapshot() == {"op.retries": 3}


def test_the_retry_limit_is_the_profile_value() -> None:
    for limit in (0, 1, 3):
        tries: list[int] = []

        def always(tries: list[int] = tries) -> None:
            tries.append(1)
            raise Transient

        counters = Counters()
        with pytest.raises(Transient):
            call_with_retries(always, RetryPolicy(limit, 0.0, lambda s: None), counters, "op", lambda e: True)
        assert len(tries) == limit + 1
        assert counters.snapshot().get("op.retries_exhausted") == 1


def test_an_error_that_is_not_retryable_is_raised_at_once() -> None:
    tries = []

    def fails() -> None:
        tries.append(1)
        raise ValueError("permanent")

    with pytest.raises(ValueError):
        call_with_retries(
            fails, RetryPolicy(5, 0.0, lambda s: None), Counters(), "op", lambda e: isinstance(e, Transient)
        )
    assert tries == [1]


@pytest.mark.parametrize("size", [1, 2, 5])
def test_the_pool_never_runs_more_than_its_size_at_once(size: int) -> None:
    pool = BoundedPool(size, "test-pool")
    lock = threading.Lock()
    running = peak = 0

    def work(i: int) -> int:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.02)
        with lock:
            running -= 1
        return i * i

    try:
        assert pool.map(work, range(12)) == [i * i for i in range(12)]
    finally:
        pool.close()
    assert 1 <= peak <= size
    if size > 1:
        assert peak > 1  # the work really overlapped


def test_a_failure_in_the_pool_is_raised_and_pending_work_is_cancelled() -> None:
    pool = BoundedPool(1, "test-pool")
    started: list[int] = []

    def work(i: int) -> int:
        started.append(i)
        if i == 0:
            raise RuntimeError("boom")
        time.sleep(0.05)
        return i

    try:
        with pytest.raises(RuntimeError, match="boom"):
            pool.map(work, range(50))
    finally:
        pool.close()
    assert len(started) < 50
