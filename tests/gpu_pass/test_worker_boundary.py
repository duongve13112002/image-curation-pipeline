"""CPU controls for the S2/S3 result cursor, independent kill tickets and profile clocks."""

from __future__ import annotations

import queue
import threading
import time
from typing import Any

import pytest

from curation import cancel
from curation.gpu_pass.channel import ResultChannel
from curation.profile.waits import local_interval


def test_parent_wake_and_two_fifo_exits() -> None:
    raw: queue.Queue[Any] = queue.Queue()
    from curation.gpu_pass.bounds import WorkerBounds

    reader = ResultChannel(raw, WorkerBounds(1, 1, 1, 1))  # test-only bounds
    reader.wake_parent()
    with pytest.raises(queue.Empty):
        reader.get(1)
    assert raw.empty()
    for wid in (2, 1):
        raw.put(("exit", wid, "failed"))
    try:
        assert reader.drain(time.monotonic() + 1) == [("exit", 2, "failed"), ("exit", 1, "failed")]
    finally:
        assert reader.retire()


@pytest.mark.parametrize(
    "value", [None, False, "deploy_required", 0, -1, float("nan"), float("inf"), 10**100]
)
def test_local_interval_refuses(value: Any) -> None:
    with pytest.raises(ValueError, match="runtime.teardown_timeout_s"):
        local_interval(value, "runtime.teardown_timeout_s")


@pytest.mark.parametrize("value", [0.4, 0.8, 1.2])
def test_local_interval_override(value: float) -> None:
    assert local_interval(value, "storage.map_timeout_s") == value


@pytest.mark.parametrize("held", [True, False])
def test_failed_kill_cannot_delay_second_ticket(held: bool) -> None:
    release, second, entered = (threading.Event() for _ in range(3))

    class ChildDouble:
        def __init__(self, pid: int) -> None:
            self.pid = pid
            self.done = threading.Event()

        def wait(self) -> None:
            self.done.wait(5)

        def poll(self) -> int | None:
            return 0 if self.done.is_set() else None

        def kill(self) -> None:
            if self.pid == 1:
                entered.set()
                if held:
                    assert release.wait(5)
                raise OSError("signal failure")
            second.set()
            self.done.set()

    a, b = ChildDouble(1), ChildDouble(2)
    with cancel.scope():
        with cancel.children.starting("test", "a") as first:
            first.adopt(a)
        with cancel.children.starting("test", "b") as other:
            other.adopt(b)
        try:
            cancel.children.close()
            lines = cancel.children.sweep(time.monotonic() + 0.1)
            assert entered.is_set() and second.is_set()
            assert any("not seen to exit" in line and "pid 1" in line for line in lines)
            assert not release.is_set()
            assert first.record is not None and other.record is not None
            assert first.record.issued is not None and other.record.issued is not None
            assert other.record.entered is not None and other.record.code == 0
            assert first.record.code is None and first.record.kill_returned is (not held)
            assert any("signal failure" in line for line in lines) is (not held)
        finally:
            release.set()
            a.done.set()
