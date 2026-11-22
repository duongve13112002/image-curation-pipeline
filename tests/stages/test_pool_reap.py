"""T-030PP N-1: `DecodePool._reap_started` ends every started worker through a settlement record
(`teardown.ProcessEnd`), whatever the kill or the wait of another worker raised; `_reap` always closes the worker's
pipe. No worker process: the processes are labelled doubles."""

from __future__ import annotations

import threading
import time

import pytest

from curation.cancel import Cancelled
from curation.decode import pool as pool_mod


class Proc:
    """TEST DOUBLE of a `multiprocessing.Process`: a signal stores an exit code unless the test makes it raise or
    makes the process survive."""

    def __init__(self, pid: int, *, error: BaseException | None = None, dies: bool = True) -> None:
        self.pid, self.error, self.dies = pid, error, dies
        self.exitcode: int | None = None
        self.calls: list[str] = []

    def _signal(self, name: str, code: int) -> None:
        self.calls.append(name)
        if self.error is not None:
            raise self.error
        if self.dies:
            self.exitcode = code

    def terminate(self) -> None:
        self._signal("terminate", -15)

    def kill(self) -> None:
        self._signal("kill", -9)

    def is_alive(self) -> bool:
        return self.exitcode is None

    def join(self, timeout: float | None = None) -> None:
        if self.exitcode is None and timeout:
            time.sleep(timeout)


class Pipe:
    """TEST DOUBLE of a worker's connection."""

    def __init__(self) -> None:
        self.closes = 0

    def close(self) -> None:
        self.closes += 1


GRACE_S = 0.3  # test-only: `KILL_GRACE_S` shortened, so a worker that never exits costs a test this long


@pytest.fixture(autouse=True)
def _short_grace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pool_mod, "KILL_GRACE_S", GRACE_S)


def _pool(procs: list[Proc]) -> pool_mod.DecodePool:
    """Only the state `_reap_started` uses."""
    pool = pool_mod.DecodePool.__new__(pool_mod.DecodePool)
    pool._lock, pool._started = threading.Lock(), list(procs)
    return pool


def test_n1_an_error_of_one_workers_signal_never_leaves_the_other_workers_running() -> None:
    refused = Proc(11, error=RuntimeError("signal refused"))  # not an OSError: the old loop let it out
    others = [Proc(12), Proc(13)]
    alive = _pool([refused, *others])._reap_started()
    assert alive == [11] and all(p.exitcode is not None for p in others)


def test_n1_a_terminal_error_of_one_signal_is_raised_after_every_other_worker_was_ended() -> None:
    stop = Cancelled("stopped at a safe point")
    others = [Proc(22), Proc(23)]
    with pytest.raises(Cancelled) as caught:
        _pool([Proc(21, error=stop), *others])._reap_started()
    assert caught.value is stop and all(p.exitcode is not None for p in others)


def test_n1_a_genuine_interrupt_outranks_a_cooperative_stop_raised_before_it() -> None:
    interrupt = KeyboardInterrupt()
    last = Proc(33)
    with pytest.raises(KeyboardInterrupt) as caught:
        _pool([Proc(31, error=Cancelled("stop")), Proc(32, error=interrupt), last])._reap_started()
    assert caught.value is interrupt and last.exitcode is not None


def test_n1_the_waits_of_all_workers_share_one_deadline() -> None:
    grace = GRACE_S
    stuck = [Proc(40 + i, dies=False) for i in range(4)]
    began = time.monotonic()
    alive = _pool(stuck)._reap_started()
    elapsed = time.monotonic() - began
    assert alive == [40, 41, 42, 43] and all("kill" in p.calls for p in stuck)
    # one deadline for all of them, never one per worker; and the bound was waited for (a worker without an exit
    # code is never read as ended)
    assert grace * 0.5 <= elapsed < grace * len(stuck)


def test_n1_exited_workers_get_no_signal_and_nothing_is_reported() -> None:
    gone = Proc(51)
    gone.exitcode = 0
    assert _pool([gone])._reap_started() == [] and gone.calls == []


def test_n1_reap_closes_the_pipe_also_when_the_signal_raised() -> None:
    pipe = Pipe()
    worker = pool_mod._Worker(Proc(61, error=RuntimeError("signal refused")), pipe)
    with pytest.raises(RuntimeError, match="signal refused"):
        _pool([])._reap(worker)
    assert pipe.closes == 1
