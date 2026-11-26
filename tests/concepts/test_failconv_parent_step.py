"""T-FAILCONV (decision 523): a parent step whose failure has a raising `__class__` getter still records a failure."""

from __future__ import annotations

import queue
import threading
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any, cast

from curation.concepts import schedule
from curation.concepts.schedule import Node, ParentStep, _Scheduler
from curation.gpu_pass.bounds import WorkerBounds
from curation.gpu_pass.channel import ResultChannel

ORDER = (0, 0)


def _thrower(text: str) -> BaseException:
    """TEST DOUBLE: an ordinary received failure whose `__class__` getter raises."""

    def getter(self: object) -> type:
        raise RuntimeError("getter raised")

    return type("Thrower", (ValueError,), {"__class__": property(getter)})(text)


def test_a_parent_step_failed_by_a_throwing_getter_keeps_a_failure_record() -> None:
    def start() -> list[Any]:
        raise _thrower("parent start failed")

    # TEST DOUBLE state: only what `_call` uses (no worker, no storage)
    sched = _Scheduler.__new__(_Scheduler)
    authority = SimpleNamespace(session="test", claim=lambda *args: nullcontext())
    sched.ex = cast(Any, SimpleNamespace(store=SimpleNamespace(lease=nullcontext, authority=authority)))
    sched.nodes = {ORDER: Node(ORDER, "text", cast(Any, start))}
    sched.state = {ORDER: schedule._WAITING}
    sched.lock, sched.steps, sched.closed = threading.Lock(), [], False
    sched.parent_errors, sched.stop = [], False
    sched.results = ResultChannel(queue.Queue(), WorkerBounds(1.0, 1.0, 1.0, 1.0))  # test-only bounds
    step = ParentStep(ORDER, "start")
    try:
        sched._call(step)
    except BaseException as exc:  # noqa: BLE001 - the defect: the handler itself raised
        raised: BaseException | None = exc
    else:
        raised = None
    assert step.ended.is_set() and step.effects_done
    assert step.error is not None, f"no failure record (handler raised {type(raised).__name__})"
    assert "parent start failed" in str(step.error)
    assert raised is None
