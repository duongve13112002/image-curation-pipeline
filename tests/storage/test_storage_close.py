"""T-030PP P-1: `Storage.close` and `BoundedPool.close` run every close step whatever an earlier one raised, and the
first terminal error wins (`teardown.rank`). No backend: the pools and the client are labelled doubles."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation.cancel import Cancelled
from curation.storage import layer as layer_mod
from curation.storage import probe as probe_mod
from curation.storage.pool import BoundedPool


class Closer:
    """TEST DOUBLE of a pool or a backend: records its close and raises what the test gave it."""

    def __init__(self, name: str, log: list[str], error: BaseException | None = None) -> None:
        self.name, self.log, self.error = name, log, error

    def fence(self, deadline: float) -> None:
        pass

    def wait_released(self) -> None:
        pass

    def close(self) -> None:
        self.log.append(self.name)
        if self.error is not None:
            raise self.error


def _layer(log: list[str], **errors: BaseException) -> layer_mod.Storage:
    """Only the state `close` uses."""
    layer = layer_mod.Storage.__new__(layer_mod.Storage)
    layer.settings = SimpleNamespace(teardown_timeout_s=5)  # type: ignore[assignment]
    layer._authority = SimpleNamespace(close=lambda: None)  # type: ignore[assignment]
    layer._close_deadline = None
    layer._close_error = None
    layer._close_done = threading.Event()
    layer._leases = 0
    layer.read_pool = Closer("read", log, errors.get("read"))  # type: ignore[assignment]
    layer.write_pool = Closer("write", log, errors.get("write"))  # type: ignore[assignment]
    layer.backend = Closer("backend", log, errors.get("backend"))  # type: ignore[assignment]
    return layer


def _detached_copy(raised: BaseException, original: BaseException) -> bool:
    """Fix round 3, class c: the caller receives its own copy of the sealed close error, never the stored one."""
    return raised is not original and type(raised) is type(original) and raised.args == original.args


def test_p1_an_error_of_the_read_pool_close_still_closes_the_write_pool_and_the_client() -> None:
    log: list[str] = []
    failure = OSError("read pool close failed")
    with pytest.raises(OSError) as caught:
        _layer(log, read=failure).close()
    assert log == ["read", "write", "backend"] and _detached_copy(caught.value, failure)


def test_p1_the_first_genuine_terminal_wins_and_the_other_errors_are_its_notes() -> None:
    log: list[str] = []
    interrupt = KeyboardInterrupt()
    layer = _layer(log, read=OSError("read failed"), write=Cancelled("stop"), backend=interrupt)
    with pytest.raises(KeyboardInterrupt) as caught:
        layer.close()
    assert log == ["read", "write", "backend"] and _detached_copy(caught.value, interrupt)
    notes = " | ".join(getattr(caught.value, "__notes__", []))
    assert "read failed" in notes and "Cancelled" in notes


def test_p1_a_cooperative_stop_outranks_an_ordinary_error_raised_before_it() -> None:
    log: list[str] = []
    stop = Cancelled("stopped at a safe point")
    with pytest.raises(Cancelled) as caught:
        _layer(log, read=RuntimeError("first"), backend=stop).close()
    assert log == ["read", "write", "backend"] and _detached_copy(caught.value, stop)
    assert any("first" in note for note in getattr(caught.value, "__notes__", []))


def test_p1_a_failed_record_write_still_closes_everything_and_is_the_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log: list[str] = []
    layer = _layer(log, write=OSError("write pool close failed"))
    layer.process_id = "p"
    layer.capabilities = SimpleNamespace(to_json=lambda counters: b"{}")  # type: ignore[assignment]
    layer.counters = SimpleNamespace(snapshot=dict)  # type: ignore[assignment]
    failure = RuntimeError("record write failed")

    def refuse(*args: Any) -> None:
        log.append("record")
        raise failure

    monkeypatch.setattr(layer_mod, "write_bytes", refuse)
    monkeypatch.setattr(probe_mod, "record_key", lambda run_id, process_id: "k")
    with pytest.raises(RuntimeError) as caught:
        layer.close("run")
    assert log == ["record", "read", "write", "backend"] and _detached_copy(caught.value, failure)
    assert any("write pool close failed" in note for note in getattr(failure, "__notes__", []))


def test_p1_a_clean_close_runs_each_step_once_and_raises_nothing() -> None:
    log: list[str] = []
    _layer(log).close()
    assert log == ["read", "write", "backend"]


SLEEPERS = 7  # test-only: tasks still running when a worker of the pool closes it
TASK_S = 0.3  # test-only: how long each of them runs


def test_p1_a_pool_closed_from_its_own_worker_still_waits_for_every_other_task() -> None:
    """The stdlib joins its threads in set order and stops at the first join that raises (the caller's own thread:
    `cannot join current thread`), so the tasks behind it were left running; every other thread is now waited for
    before the error leaves."""
    pool = BoundedPool(SLEEPERS + 1, "t030pp", map_timeout_s=30, teardown_timeout_s=5)
    running = [threading.Event() for _ in range(SLEEPERS)]
    done = [threading.Event() for _ in range(SLEEPERS)]

    def sleeper(i: int) -> None:
        running[i].set()
        time.sleep(TASK_S)
        done[i].set()

    def closer() -> tuple[BaseException | None, int]:
        assert all(event.wait(30) for event in running)
        try:
            pool.close()
        except BaseException as exc:  # noqa: BLE001 - returned to the test
            return exc, sum(event.is_set() for event in done)
        return None, sum(event.is_set() for event in done)

    # first: the stdlib's set of threads then tends to list the closer's thread early
    closing = pool.submit(closer)
    for i in range(SLEEPERS):
        pool.submit(sleeper, i)
    error, finished = closing.result(timeout=60)
    assert isinstance(error, RuntimeError) and "join" in str(error)  # the caller cannot wait for itself
    assert finished == SLEEPERS  # no task was still running when the close raised


# Runs in a child process: two workers that deadlock are executor threads nothing can release, and the
# interpreter's exit joins them, so the child reports and leaves through `os._exit`.
TWO_CLOSERS = """
import os, sys, threading
from concurrent.futures import wait
sys.path.insert(0, sys.argv[1])
from curation.storage.pool import BoundedPool

pool = BoundedPool(2, "t030pp-r1", map_timeout_s=30, teardown_timeout_s=5)
gate = threading.Barrier(2)

def closer():
    gate.wait(30)  # both workers are in their task before either closes
    pool.close()

futures = [pool.submit(closer) for _ in range(2)]
done, pending = wait(futures, timeout=float(sys.argv[2]))
errors = sorted(type(f.exception()).__name__ for f in done)
print(f"done={len(done)} pending={len(pending)} errors={errors}", flush=True)
os._exit(0)
"""
CLOSERS_S = 10.0  # test-only: how long the child waits for the two closes (measured before the fix: never)


def test_r1_two_workers_that_each_close_their_own_pool_never_wait_for_each_other() -> None:
    """Review 1, R1: each worker skipped its own thread and joined the other, which was joining it: 0 of 2 closes
    returned. A closing worker now polls a peer and stops waiting once the peer is closing too; each close then
    raises the stdlib's own refusal to join the current thread."""
    src = Path(layer_mod.__file__).resolve().parents[2]
    answer = subprocess.run(  # noqa: S603 - this interpreter, a fixed script
        [sys.executable, "-X", "faulthandler", "-c", TWO_CLOSERS, str(src), str(CLOSERS_S)],
        capture_output=True,
        text=True,
        timeout=CLOSERS_S * 6,
        check=False,
    )
    assert answer.stdout.strip() == "done=2 pending=0 errors=['RuntimeError', 'RuntimeError']", answer.stderr


def test_p1_a_pool_close_cancels_queued_tasks_and_waits_for_the_running_one() -> None:
    pool = BoundedPool(1, "t030pp-one", map_timeout_s=30, teardown_timeout_s=5)
    release, entered = threading.Event(), threading.Event()

    def held() -> str:
        entered.set()
        assert release.wait(30)
        return "ran"

    first = pool.submit(held)
    queued = pool.submit(lambda: "never")
    assert entered.wait(30)
    threading.Timer(0.2, release.set).start()
    pool.close()
    assert first.result(0) == "ran" and queued.cancelled()
    pool.close()  # a second close does nothing
