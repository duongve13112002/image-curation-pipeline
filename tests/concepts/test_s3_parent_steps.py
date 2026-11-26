"""T-030 extra round 2, J4: a parent step's completion record is settled whatever a failed `pool.submit` left
behind: withdrawn when no pool thread claimed it (the step can never run), waited for when one already had."""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any, cast

import pytest

from curation.concepts import schedule
from curation.concepts.schedule import Node, ParentStep, _Scheduler
from curation.teardown import wait_ended

ORDER = (0, 0)


def _bare(start: Callable[[], list[Any]]) -> _Scheduler:
    """Only the state `_submit`, `_call` and `_collect` use (no worker, no storage)."""
    sched = _Scheduler.__new__(_Scheduler)
    authority = SimpleNamespace(session="test", claim=lambda *args: nullcontext())
    sched.ex = cast(Any, SimpleNamespace(store=SimpleNamespace(lease=nullcontext, authority=authority)))
    sched.nodes = {ORDER: Node(ORDER, "text", cast(Any, start))}
    sched.state = {ORDER: schedule._WAITING}
    sched.lock, sched.steps, sched.closed = threading.Lock(), [], False
    sched.parent_errors, sched.stop = [], False
    from curation.gpu_pass.channel import ResultChannel

    from curation.gpu_pass.bounds import WorkerBounds

    sched.results = ResultChannel(queue.Queue(), WorkerBounds(1.0, 1.0, 1.0, 1.0))  # test-only bounds
    return sched


class QueuedThenFailed:
    """TEST DOUBLE of a `ThreadPoolExecutor` whose `submit` queued the work and then could not start a thread (the
    order of the installed CPython: enqueue, `_adjust_thread_count`, return)."""

    def __init__(self) -> None:
        self.queued: list[tuple[Callable[..., None], ParentStep]] = []

    def submit(self, fn: Callable[..., None], step: ParentStep) -> None:
        self.queued.append((fn, step))
        raise RuntimeError("can't start new thread")


class ClaimedThenFailed:
    """TEST DOUBLE: an existing pool thread picks the queued work up, then `submit` raises all the same."""

    def __init__(self, entered: threading.Event) -> None:
        self.entered = entered
        self.thread: threading.Thread | None = None

    def submit(self, fn: Callable[..., None], step: ParentStep) -> None:
        self.thread = threading.Thread(target=fn, args=(step,), name="concepts-parent-test", daemon=True)
        self.thread.start()
        assert self.entered.wait(30)  # the step's body is running: the record is claimed
        raise RuntimeError("can't start new thread")


def test_j4_a_failed_submit_that_nobody_claimed_withdraws_the_step_and_settles_its_record() -> None:
    ran: list[str] = []

    def start() -> list[Any]:
        ran.append("start")
        return []

    sched = _bare(start)
    pool = QueuedThenFailed()
    with pytest.raises(RuntimeError, match="can't start new thread"):  # the submit failure is the one raised
        sched._submit(cast(Any, pool), ORDER, "start")
    (step,) = sched.steps
    assert step.withdrawn and not step.claimed and step.settled and step.error is None
    assert wait_ended([step], deadline=time.monotonic())  # teardown's wait returns at once
    fn, queued = pool.queued[0]
    fn(queued)  # a pool thread that drains the queue later: the withdrawn step can no longer enter its target
    assert ran == [] and not step.claimed
    sched._collect(cast(Any, pool))
    assert sched.steps == [] and sched.parent_errors == []  # the record is dropped, with no outcome applied
    assert sched.results.retire()


def test_j4_a_step_claimed_before_the_submit_raised_is_waited_for_and_keeps_its_result() -> None:
    entered, release = threading.Event(), threading.Event()

    def start() -> list[Any]:
        entered.set()
        assert release.wait(60)
        return ["task"]

    sched = _bare(start)
    pool = ClaimedThenFailed(entered)
    try:
        with pytest.raises(RuntimeError, match="can't start new thread"):
            sched._submit(cast(Any, pool), ORDER, "start")
        (step,) = sched.steps
        # a publisher is running: the record is not settled, so the store is not closed under it
        assert step.claimed and not step.withdrawn and not step.settled
        assert not wait_ended([step], deadline=time.monotonic())
    finally:
        release.set()
    assert wait_ended([step], deadline=time.monotonic() + 30)
    assert cast(Any, step.tasks) == ["task"] and step.error is None  # its own end and result, with no Future
    assert sched.results.parent_ready and sched.results.raw.empty()
    assert sched.results.retire()


def test_j4_a_step_error_recorded_after_the_loop_left_keeps_its_place() -> None:
    boom = KeyboardInterrupt()

    def start() -> list[Any]:
        raise boom

    sched = _bare(start)
    step = ParentStep(ORDER, "start")
    sched.steps.append(step)
    sched._call(step)
    assert step.settled and type(step.error) is KeyboardInterrupt and step.claimed
    sched.closed = True  # teardown: a later step posts no wake-up, and its record still ends
    late = ParentStep(ORDER, "start")
    sched._call(late)
    assert late.settled and late.error is None  # fenced before entry: the callback cannot raise again
    assert sched.results.parent_ready and sched.results.raw.empty()
    assert sched.results.retire()
