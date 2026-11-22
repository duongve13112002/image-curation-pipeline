"""T-030 extra round 2, J3: `DecodePool.close` stops admission and fails every admitted future while a replacement
worker is held inside its native start. No worker process: the process is a labelled proxy whose `start` blocks."""

from __future__ import annotations

import multiprocessing
import queue
import threading
import time
from collections import deque
from concurrent.futures import Future
from types import SimpleNamespace
from typing import Any

import pytest

from curation.decode import pool as pool_mod
from curation.teardown import Body, wait_ended


class HeldProcess:
    """TEST DOUBLE of a `multiprocessing.Process` whose native start does not return until the test releases it."""

    pid = 5151

    def __init__(self) -> None:
        self.entered, self.release = threading.Event(), threading.Event()
        self.exitcode: int | None = None
        self.calls: list[str] = []

    def start(self) -> None:
        self.entered.set()
        assert self.release.wait(60)

    def is_alive(self) -> bool:
        return self.exitcode is None

    def terminate(self) -> None:
        self.calls.append("terminate")
        self.exitcode = -15

    def kill(self) -> None:
        self.calls.append("kill")

    def join(self, timeout: float | None = None) -> None:
        pass


def _bare_pool(proc: HeldProcess) -> pool_mod.DecodePool:
    """Only the state `_spawn` and `close` use; the manager body never started (its record is settled)."""
    pool = pool_mod.DecodePool.__new__(pool_mod.DecodePool)
    pool._lock, pool._closed, pool._close_done = threading.Lock(), False, False
    pool._stop, pool._workers, pool._retry = threading.Event(), [], deque()
    pool._queue, pool._failed, pool._starting, pool._wake_pending = queue.Queue(), None, 0, False
    pool._wake_r, pool._wake_w = multiprocessing.Pipe(duplex=False)
    pool._manager = Body("decode-pool", lambda: None)
    pool._started, pool._admitted = [], set()
    pool._ends, pool._reap_notes = {}, []
    pool._target, pool._settings, pool._clock = pool_mod.worker_main, None, time.monotonic  # type: ignore[assignment]
    pool._ctx = SimpleNamespace(Pipe=multiprocessing.Pipe, Process=lambda **kw: proc)  # type: ignore[assignment]
    return pool


def test_j3_close_fails_an_admitted_future_while_a_replacement_start_is_held() -> None:
    proc = HeldProcess()
    pool = _bare_pool(proc)
    waiting: Future[Any] = Future()
    task = pool_mod._Task(b"x", waiting)
    pool._admitted.add(task)
    pool._queue.put(task)
    spawner = Body("held-replacement", pool._spawn)  # what the manager does when it replaces a worker
    spawner.start()
    try:
        assert proc.entered.wait(30)
        assert not pool._lock.locked()  # the pool lock is not held across the native start
        with pytest.raises(pool_mod.PoolError, match=r"pool unresolved.*1 worker start\(s\) in flight"):
            pool.close()
        # the consumer waiting on the future woke up while the start is still held
        assert isinstance(waiting.exception(timeout=0), pool_mod.PoolError)
        assert not proc.release.is_set() and not spawner.ended.is_set() and not pool._close_done
        refused = pool.submit(b"y")  # task admission is closed
        assert isinstance(refused.exception(timeout=0), pool_mod.PoolError)
    finally:
        proc.release.set()
    assert wait_ended([spawner], deadline=time.monotonic() + 30)
    # the admitted start kept its owner: the start returned after the close, so the starter ended its own worker
    assert spawner.error is None and spawner.result is None and proc.calls == ["terminate"]
    assert pool._spawn() is None  # no replacement is admitted after the close
    pool.close()  # every started process has an exit code and no start is in flight: the close completes
    assert pool._close_done and pool._starting == 0 and pool.alive_pids() == []


def test_j3_a_task_is_resolved_exactly_once_wherever_the_manager_holds_it() -> None:
    pool = _bare_pool(HeldProcess())
    done: Future[Any] = Future()
    task = pool_mod._Task(b"x", done)
    pool._admitted.add(task)
    failure = pool_mod.PoolError("the pool was closed with work pending")
    pool._fail_admitted(failure)
    assert done.exception(timeout=0) is failure
    # a late answer of a worker for the same task is dropped: no second completion, no InvalidStateError
    assert pool._resolve(task, error=pool_mod.PoolError("late")) is False
    pool._retry.append(task)
    assert pool._next_task() is None  # a task `close` failed is never handed to a worker


def test_r6_5_a_cancelled_future_is_settled_and_close_fails_the_rest_and_finishes() -> None:
    pool = _bare_pool(HeldProcess())
    futures: list[Future[Any]] = [Future(), Future()]
    for future in futures:
        pool._admitted.add(pool_mod._Task(b"x", future))
    first = next(iter(pool._admitted)).future  # the first in the set's iteration order
    assert first.cancel()  # the caller gave up on it before the close
    other = next(f for f in futures if f is not first)
    pool.close()
    assert pool._close_done  # the teardown went on to its end
    assert first.cancelled()
    with pytest.raises(pool_mod.PoolError, match="closed with work pending"):
        other.result(timeout=0)
    # the resolver has the same guard: a future cancelled while its task was still admitted
    late = pool_mod._Task(b"y", Future())
    pool._admitted.add(late)
    assert late.future.cancel()
    assert pool._resolve(late, error=pool_mod.PoolError("late")) is True
