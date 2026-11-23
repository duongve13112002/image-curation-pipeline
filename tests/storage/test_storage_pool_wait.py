"""G6 and the two follow-ups of T-005c: nothing of a failed map outlives the call, nested maps do not starve the
pool, and an early exit of `prefetch` leaves no running load and no open result."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from curation.storage import Storage, shard_id_for
from curation.storage.pool import BoundedPool
from storage_helpers import override, settings_of


# ---- G6: a failed map leaves no task running ----------------------------------------------------------------------
@pytest.mark.parametrize("failing_index", [0, 1])
def test_map_waits_for_running_tasks_before_it_raises(failing_index: int) -> None:
    pool = BoundedPool(2, "test-wait", map_timeout_s=30, teardown_timeout_s=5)
    finished, slow_started = threading.Event(), threading.Event()

    def work(i: int) -> int:
        if i == failing_index:
            assert slow_started.wait(
                10
            )  # fail only once the other task is running (it cannot be cancelled then)
            raise RuntimeError("boom")
        slow_started.set()
        time.sleep(0.4)  # the slow task is still running when the failing one has failed
        finished.set()
        return i

    try:
        with pytest.raises(RuntimeError, match="boom"):
            pool.map(work, [0, 1])
        assert finished.is_set()  # no task of the map is running when it raises
    finally:
        pool.close()


def test_map_raises_the_failure_of_the_lowest_index() -> None:
    pool = BoundedPool(3, "test-lowest", map_timeout_s=30, teardown_timeout_s=5)

    def work(i: int) -> int:
        if i == 0:
            time.sleep(0.2)  # fails last
        if i in (0, 1):
            raise RuntimeError(f"task {i}")
        return i

    try:
        with pytest.raises(RuntimeError, match="task 0"):
            pool.map(work, [0, 1, 2])
    finally:
        pool.close()


def test_map_cancels_tasks_that_have_not_started_and_returns_results_in_order() -> None:
    pool = BoundedPool(1, "test-cancel", map_timeout_s=30, teardown_timeout_s=5)
    started: list[int] = []

    def work(i: int) -> int:
        started.append(i)
        if i == 1:
            raise RuntimeError("boom")
        time.sleep(0.05)
        return i * 10

    try:
        assert pool.map(work, [3, 2]) == [30, 20]
        assert pool.map(work, []) == []
        started.clear()
        with pytest.raises(RuntimeError):
            pool.map(work, range(40))
        assert len(started) < 40  # the tasks that had not started were cancelled
    finally:
        pool.close()


def test_an_iterable_that_raises_midway_leaves_no_task_running_or_queued() -> None:
    """The submit loop is inside the guarded block: items already submitted are cancelled or awaited."""
    pool = BoundedPool(1, "test-iter", map_timeout_s=30, teardown_timeout_s=5)
    started, finished = threading.Event(), threading.Event()
    ran: list[int] = []

    def work(i: int) -> int:
        ran.append(i)
        started.set()
        time.sleep(0.4)  # still running when the iterable fails
        finished.set()
        return i

    def items() -> Any:
        yield 0
        yield 1  # queued behind the running task (one worker)
        yield 2
        assert started.wait(10)
        raise ValueError("the iterable failed")

    try:
        with pytest.raises(ValueError, match="the iterable failed"):
            pool.map(work, items())
        assert finished.is_set(), "map raised while a submitted task was still running"
        time.sleep(0.6)  # a task left queued would run now
        assert ran == [0], "a submitted task that had not started was not cancelled"
    finally:
        pool.close()


def test_an_interrupt_of_the_caller_waits_for_the_running_tasks(monkeypatch: pytest.MonkeyPatch) -> None:
    pool = BoundedPool(2, "test-interrupt", map_timeout_s=30, teardown_timeout_s=5)
    finished = threading.Event()
    entered = threading.Event()
    condition = pool._state.condition
    real_wait = condition.wait
    owner = threading.get_ident()
    calls: list[int] = []

    def interrupted(*args: Any, **kwargs: Any) -> Any:
        if threading.get_ident() == owner and not calls:
            while not entered.is_set():
                real_wait(0.01)
            calls.append(1)
            raise KeyboardInterrupt  # the first wait (for the results) is interrupted
        return real_wait(*args, **kwargs)

    def work(i: int) -> int:
        entered.set()
        time.sleep(0.3)
        finished.set()
        return i

    monkeypatch.setattr(condition, "wait", interrupted)
    try:
        with pytest.raises(KeyboardInterrupt):
            pool.map(work, [0, 1])
        assert finished.is_set()
    finally:
        pool.close()


# ---- item 7: a map called from a task of its own pool -------------------------------------------------------------
def run_bounded(fn: Any, seconds: float = 20) -> Any:
    """Run `fn` in a daemon thread; fail (not hang) when it does not finish."""
    result: list[Any] = []
    errors: list[BaseException] = []

    def target() -> None:
        try:
            result.append(fn())
        except BaseException as exc:  # handed to the calling thread
            errors.append(exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(seconds)
    assert not thread.is_alive(), "deadlock: the call did not finish"
    if errors:
        raise errors[0]
    return result[0]


@pytest.mark.parametrize(("size", "outer"), [(1, 1), (2, 2), (2, 1)])
def test_a_map_inside_a_task_of_the_same_pool_does_not_deadlock(size: int, outer: int) -> None:
    pool = BoundedPool(size, "test-nested", map_timeout_s=30, teardown_timeout_s=5)

    def inner(x: int) -> int:
        return x + 1

    def task(_: int) -> list[int]:
        return pool.map(inner, [1, 2, 3])

    assert run_bounded(lambda: pool.map(task, list(range(outer)))) == [[2, 3, 4]] * outer
    pool.close()


def test_a_failure_inside_a_nested_map_reaches_the_outer_call() -> None:
    pool = BoundedPool(1, "test-nested-fail", map_timeout_s=30, teardown_timeout_s=5)

    def inner(x: int) -> int:
        raise RuntimeError(f"inner {x}")

    try:
        with pytest.raises(RuntimeError, match="inner 1"):
            run_bounded(lambda: pool.map(lambda _: pool.map(inner, [1, 2]), [0]))
    finally:
        pool.close()


def test_prefetch_loads_that_fill_the_scratch_cache_do_not_starve_a_small_read_pool(
    root: Path, posix_values: dict[str, Any]
) -> None:
    """`prefetch` -> `open_listed` -> a scratch fill that maps block reads on the read pool, from a read-pool task."""
    values = override(override(posix_values, "read.parallel_reads", 1), "read.prefetch_shards", 2)
    store = Storage.open(settings_of(values), root, "run-nested", sleep=lambda s: None)
    states = []
    for name in ("one", "two"):
        with store.shard_writer("s1", shard_id_for("nested", name), "h", "d") as w:
            w.write_bytes("big.bin", os.urandom(3 * 1024 * 1024 + 5))  # four blocks of range_read_mb = 1
        assert w.state is not None
        states.append(w.state)

    def load(state: Any) -> bytes:
        with store.open_listed(state, state.files[0].key) as handle:
            return bytes(handle.read(16))

    results = run_bounded(lambda: list(store.prefetch(states, load)))
    assert len(results) == 2 and all(len(r) == 16 for r in results)
    store.close()


# ---- item 6: prefetch leaves nothing running or open after an early exit -----------------------------------------
class Lease:
    """What a load returns: something the consumer closes (a scratch lease, in real use)."""

    def __init__(self, item: int) -> None:
        self.item, self.closed = item, False

    def close(self) -> None:
        self.closed = True


def prefetch_store(root: Path, posix_values: dict[str, Any], depth: int, tag: str) -> Storage:
    values = override(override(posix_values, "read.prefetch_shards", depth), "read.parallel_reads", 4)
    return Storage.open(settings_of(values), root, f"run-{tag}", sleep=lambda s: None)


def test_an_early_exit_of_prefetch_waits_for_running_loads_and_closes_their_results(
    root: Path, posix_values: dict[str, Any]
) -> None:
    store = prefetch_store(root, posix_values, 3, "early")
    running = 0
    lock = threading.Lock()
    made: list[Lease] = []

    def load(item: int) -> Lease:
        nonlocal running
        with lock:
            running += 1
        time.sleep(0.05 if item == 0 else 0.4)  # the later loads are still running at the early exit
        lease = Lease(item)
        with lock:
            made.append(lease)
            running -= 1
        return lease

    try:
        stream = store.prefetch(list(range(6)), load)
        first = next(stream)
        stream.close()  # an early exit
        assert running == 0  # nothing is running when the call returns
        assert not first.closed  # the consumer's own result stays the consumer's
        assert len(made) >= 3  # loads were in flight beside the consumed one
        assert all(x.closed for x in made if x is not first)
    finally:
        store.close()


def test_a_failed_load_leaves_no_running_load_and_no_open_result(
    root: Path, posix_values: dict[str, Any]
) -> None:
    store = prefetch_store(root, posix_values, 3, "failed")
    running = 0
    lock = threading.Lock()
    made: list[Lease] = []

    def load(item: int) -> Lease:
        nonlocal running
        with lock:
            running += 1
        try:
            if item == 0:
                raise RuntimeError("load failed")
            time.sleep(0.3)
            lease = Lease(item)
            made.append(lease)
            return lease
        finally:
            with lock:
                running -= 1

    try:
        with pytest.raises(RuntimeError, match="load failed"):
            list(store.prefetch(list(range(4)), load))
        assert running == 0 and made and all(x.closed for x in made)
    finally:
        store.close()
