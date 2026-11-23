"""Bounded retries with exponential backoff, counters, and the bounded pool."""

from __future__ import annotations

import gc
import threading
import time
from pathlib import Path

import pytest

from curation.storage import Storage
from curation.storage.pool import BoundedPool, Counters, RetryPolicy, call_with_retries
from storage_helpers import override, settings_of, storage_values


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
    pool = BoundedPool(size, "test-pool", map_timeout_s=30, teardown_timeout_s=5)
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
    pool = BoundedPool(1, "test-pool", map_timeout_s=30, teardown_timeout_s=5)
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


def _new_threads(before: set[threading.Thread], prefix: str) -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t not in before and t.name.startswith(prefix)]


def _ended(threads: list[threading.Thread]) -> bool:
    """True when every thread has ended; the join is bounded (the stdlib wakes an idle worker once its pool is gone)."""
    for thread in threads:
        thread.join(timeout=10)
    return not any(t.is_alive() for t in threads)


def test_an_unreferenced_pool_ends_its_threads_without_close() -> None:
    """The worker initializer held the pool, so a pool nobody closed kept its threads for the life of the process."""
    before = set(threading.enumerate())
    pool = BoundedPool(3, "unclosed-pool", map_timeout_s=30, teardown_timeout_s=5)
    started = threading.Barrier(3, timeout=10)

    def work(item: int) -> int:
        started.wait()
        return item + 1

    assert pool.map(work, range(6)) == [1, 2, 3, 4, 5, 6]
    threads = _new_threads(before, "unclosed-pool")
    assert threads and all(t.is_alive() for t in threads)  # the workers exist and wait for work
    del pool
    gc.collect()
    assert _ended(threads)


def test_an_unclosed_storage_ends_its_pool_threads(tmp_path: Path) -> None:
    """The review tests open a `Storage` and drop it; its two pools must not leave their workers behind."""
    values = override(
        override(storage_values(tmp_path), "read.parallel_reads", 3), "write.parallel_writes", 2
    )
    before = set(threading.enumerate())
    store = Storage.open(settings_of(values), tmp_path, "run-1", sleep=lambda s: None)
    for pool, width in ((store.read_pool, 3), (store.write_pool, 2)):
        gate = threading.Barrier(width, timeout=10)  # every worker takes one item, so every thread is started
        pool.map(lambda _item, gate=gate: gate.wait(), range(width))  # type: ignore[misc]  # default-arg capture
    threads = _new_threads(before, "storage-")
    assert sorted(t.name.rsplit("_", 1)[0] for t in threads) == ["storage-read"] * 3 + ["storage-write"] * 2
    del store, pool  # `pool` is the loop variable: it would keep the write pool alive
    gc.collect()
    assert _ended(threads)


def test_a_map_from_a_worker_of_the_same_pool_still_runs_inline() -> None:
    """The thread mark survives the initializer that no longer references the pool. A second worker is free here, so a lost
    mark shows as inner items run on another thread (a one-worker pool would deadlock the test instead of failing it)."""
    pool = BoundedPool(2, "nested-pool", map_timeout_s=30, teardown_timeout_s=5)
    try:

        def outer(i: int) -> tuple[str, list[str]]:
            return threading.current_thread().name, pool.map(
                lambda j: threading.current_thread().name, range(3)
            )

        [(outer_name, inner_names)] = pool.map(outer, [1])
        assert outer_name.startswith("nested-pool") and inner_names == [outer_name] * 3
    finally:
        pool.close()
