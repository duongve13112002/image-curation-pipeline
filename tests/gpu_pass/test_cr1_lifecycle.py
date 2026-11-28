from __future__ import annotations

import queue
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from curation import cancel
from curation.gpu_pass.channel import ResultChannel
from curation.gpu_pass.custody import WorkerLane
from curation.gpu_pass.errors import GpuPassError
from curation.gpu_pass.run import PassReport, Worker, teardown


@pytest.mark.parametrize("fault", ["close", "signal"])
def test_effect_settlement_outlives_child_exit(fault: str) -> None:
    child_exit, kill_entered, gate, kill_left = (threading.Event() for _ in range(4))
    closed: list[Any] = []

    class OwnedHandleDouble:
        pid = 97

        def wait(self) -> None:
            assert child_exit.wait(5)

        def poll(self) -> int | None:
            return 0 if child_exit.is_set() else None

        def kill(self) -> None:
            kill_entered.set()
            child_exit.set()
            try:
                assert gate.wait(5)
            finally:
                kill_left.set()

    class LauncherDouble:
        def __init__(self) -> None:
            self.result = queue.Queue[Any]()
            self.job = queue.Queue[Any]()

        def new_queue(self) -> queue.Queue[Any]:
            return self.job

        def start(self, args: Any, jobs: Any, result: Any) -> OwnedHandleDouble:
            return OwnedHandleDouble()

        def close_queue(self, value: Any) -> None:
            closed.append(value)
            if value is self.job and fault == "close":
                raise OSError("injected job writer close failed")

    launcher: Any = LauncherDouble()
    from curation.gpu_pass.bounds import WorkerBounds

    results = ResultChannel(launcher.result, WorkerBounds(0.5, 0.05, 0.5, 0.5))  # test-only bounds
    report = PassReport("probe")
    lane = WorkerLane("review", "scores", 0, launcher)
    with cancel.scope():
        lane.start(SimpleNamespace, results.raw, results.bounds)
        assert lane.child is not None
        child = lane.child
        try:
            if fault == "close":
                child_exit.set()
                assert child.observed.wait(2)
            with pytest.raises(GpuPassError):
                teardown({0: Worker(lane, lane)}, results, launcher, 0.05, report)
            assert lane.ended and child.code == 0
            assert len(report.unsettled) == 1 and report.unsettled[0].exit_code == 0
            if fault == "close":
                assert closed.count(launcher.job) == 1
                assert any("injected job writer close failed" in line for line in report.secondary)
            else:
                assert kill_entered.is_set() and not kill_left.is_set() and not child.kill_returned
                assert report.unsettled[0].resource.endswith("/signal")
        finally:
            child_exit.set()
            gate.set()
            lane.release()
            results.retire()
            if kill_entered.is_set():
                assert kill_left.wait(2)


def test_result_release_keeps_both_pipe_failures() -> None:
    class Pipe:
        def __init__(self, message: str) -> None:
            self.message = message

        def close(self) -> None:
            raise OSError(self.message)

    raw = SimpleNamespace(_writer=Pipe("writer refused"), _reader=Pipe("reader refused"))
    from curation.gpu_pass.bounds import WorkerBounds

    channel = ResultChannel(raw, WorkerBounds(1, 0.1, 1, 1))  # test-only bounds
    launcher = SimpleNamespace(close_queue=lambda q: None)
    with pytest.raises(GpuPassError) as caught:
        channel.release(launcher, time.monotonic() + 1)
    diagnostics = " ".join([str(caught.value), *caught.value.__notes__])
    assert "reader refused" in diagnostics and "writer refused" in diagnostics
    assert channel.reader_done.is_set() and channel.writer_done.is_set()
