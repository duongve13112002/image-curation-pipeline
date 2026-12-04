"""PF-016, R-027: a decode answer must not create one OS thread per callback."""

import threading
from typing import Any

import pytest

from curation import cancel
from curation.decode import pool
from curation.storage.pool import BoundedPool


def test_answer_does_not_start_a_thread_per_item(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    calls: list[Any] = []

    # test double: record OS thread creation while still executing the actual callback.
    def start(fn: Any, args: Any) -> int:
        calls.append(fn)
        fn(*args)
        return 1

    monkeypatch.setattr("_thread.start_new_thread", start)
    answered: list[Any] = []
    for _ in range(3):
        answer: Any = pool._Answer()
        answer.add_done_callback(lambda future: answered.append(future.result()))
        answer.set_result("ok")
    assert answered == ["ok"] * 3
    assert len(calls) == 0, f"created {len(calls)} callback threads for 3 answers"


def test_dispatch_is_bounded_and_preserves_callback_results() -> None:
    owner: Any = object.__new__(pool.DecodePool)
    owner._callbacks = BoundedPool(2, "test-callback", map_timeout_s=2, teardown_timeout_s=2)
    owner._callback_condition = cancel.publications
    owner._callback_pending = 0
    owner._callbacks_closed = False
    gate = threading.Event()
    entered = threading.Event()
    completed: list[int] = []
    lock = threading.Lock()

    def receive(future: Any) -> None:
        entered.set()
        assert gate.wait(2)
        with lock:
            completed.append(future.result())

    for value in range(20):
        answer: Any = pool._Answer(owner._dispatch_callback)
        answer.add_done_callback(receive)
        answer.set_result(value)
    assert entered.wait(2)
    assert owner._callbacks._state.count <= 2
    gate.set()
    with owner._callback_condition:
        assert owner._callback_condition.wait_for(lambda: not owner._callback_pending, 2)
        owner._callbacks_closed = True
    owner._callbacks.close()
    assert sorted(completed) == list(range(20))


def test_callback_runs_outside_admission_lock() -> None:
    owner: Any = object.__new__(pool.DecodePool)
    owner._callbacks = BoundedPool(1, "test-callback-lock", map_timeout_s=2, teardown_timeout_s=2)
    owner._callback_condition = cancel.publications
    owner._callback_pending = 0
    owner._callbacks_closed = False
    observed: list[bool] = []
    owner._dispatch_callback(lambda: observed.append(getattr(cancel.publications, "_is_owned")()))  # noqa: B009
    with cancel.publications:
        assert cancel.publications.wait_for(lambda: not owner._callback_pending, 2)
    owner._callbacks.close()
    assert observed == [False]


def test_callback_timeout_stops_pool() -> None:
    owner: Any = object.__new__(pool.DecodePool)
    owner._interval = 0.05
    owner._callbacks = BoundedPool(1, "test-callback-timeout", map_timeout_s=1, teardown_timeout_s=0.05)
    owner._callback_condition = cancel.publications
    owner._callback_pending = 0
    owner._callbacks_closed = False
    owner._close_workers = lambda: None
    entered = threading.Event()
    release = threading.Event()

    def blocked() -> None:
        entered.set()
        release.wait(2)

    owner._dispatch_callback(blocked)
    assert entered.wait(2)
    try:
        with pytest.raises(pool.PoolError, match="callbacks unsettled"):
            owner.close()
        assert owner._callbacks._state.stopped
    finally:
        release.set()
        with cancel.publications:
            assert cancel.publications.wait_for(lambda: owner._callbacks._state.count == 0, 2)


def test_close_waits_for_pending_callback() -> None:
    owner: Any = object.__new__(pool.DecodePool)
    owner._interval = 2
    owner._callbacks = BoundedPool(1, "test-callback-drain", map_timeout_s=2, teardown_timeout_s=2)
    owner._callback_condition = cancel.publications
    owner._callback_pending = 0
    owner._callbacks_closed = False
    entered = threading.Event()
    release = threading.Event()

    def callback() -> None:
        entered.set()
        assert release.wait(2)

    owner._dispatch_callback(callback)
    assert entered.wait(2)
    timer = threading.Timer(0.05, release.set)
    timer.start()
    try:
        owner._close_callbacks()
    finally:
        release.set()
        timer.join()
    assert owner._callback_pending == 0


@pytest.mark.parametrize("terminal_from", ["worker", "callback"])
def test_close_preserves_terminal_failure(terminal_from: str) -> None:
    owner: Any = object.__new__(pool.DecodePool)

    def worker() -> None:
        if terminal_from == "worker":
            raise KeyboardInterrupt()
        raise pool.PoolError("worker failure")

    def callbacks() -> None:
        if terminal_from == "callback":
            raise KeyboardInterrupt()
        raise pool.PoolError("callback failure")

    owner._close_workers = worker
    owner._close_callbacks = callbacks
    with pytest.raises(KeyboardInterrupt):
        owner.close()
