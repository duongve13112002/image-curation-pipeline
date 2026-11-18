"""The loopback double's stop: it checks its own thread, never the threads of other tests (T-TESTFIX).

Before, the `make_double` teardown failed when ANY thread named `vlm-test-double` was alive in the process, so a leftover of
one test (or of another test tree in the same xdist worker) turned an unrelated test into an error. Fixtures that a test
requests BEFORE `make_double` are torn down AFTER it: that order lets a test observe the state the teardown left."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import NoReturn

import pytest

import doubles
from doubles import Double, Reply, stop_all


@pytest.fixture
def foreign_thread() -> Iterator[threading.Thread]:
    """A thread with the double's name that outlives the `make_double` teardown (it ends after it)."""
    release = threading.Event()
    thread = threading.Thread(target=release.wait, name="vlm-test-double", daemon=True)
    thread.start()
    yield thread
    release.set()
    thread.join(timeout=10)


@pytest.fixture
def seen_after_teardown() -> Iterator[list[Double]]:
    """Collects the doubles a test made; after `make_double` was torn down, every one must be stopped."""
    seen: list[Double] = []
    yield seen
    assert seen, "the test made no double"
    assert not any(d.thread.is_alive() for d in seen), "the fixture left a double running"


def test_vlm_double_a_foreign_thread_with_the_double_name_does_not_fail_the_teardown(
    foreign_thread: threading.Thread, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, {"ok": True}))
    assert d.thread.is_alive() and d.thread is not foreign_thread and foreign_thread.is_alive()
    # the `make_double` teardown after this body runs while `foreign_thread` is alive and must pass


def test_vlm_double_the_fixture_stops_every_double_it_made(
    seen_after_teardown: list[Double], make_double: Callable[..., Double]
) -> None:
    seen_after_teardown.extend([make_double(), make_double()])
    assert all(d.thread.is_alive() for d in seen_after_teardown)


def test_vlm_double_stop_reports_its_own_thread_when_it_does_not_end(monkeypatch: pytest.MonkeyPatch) -> None:
    d = Double().start()
    real_thread = d.thread

    class Stuck:
        """Labelled stand-in for a serving thread that outlives the wait."""

        def join(self, timeout: float | None = None) -> None:
            return None

        def is_alive(self) -> bool:
            return True

    monkeypatch.setattr(d, "thread", Stuck())
    try:
        with pytest.raises(RuntimeError, match="did not stop"):
            d.stop()
    finally:
        real_thread.join(timeout=10)  # the real server did shut down inside `stop`
    assert not real_thread.is_alive()


def test_vlm_double_a_stalled_serving_loop_is_bounded_end_to_end_and_never_delays_another_double(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A serving loop that stalls: the teardown of two doubles stays inside one budget, names only the stalled double
    and still stops the other one."""
    stalled, other = Double().start(), Double().start()
    entered, release = threading.Event(), threading.Event()

    def stall() -> (
        None
    ):  # runs inside the stalled double's serving loop, in place of one `handle_request` pass
        entered.set()
        release.wait(30)  # test-only ceiling: the `finally` below always releases it

    monkeypatch.setattr(stalled.server, "handle_request", stall)
    try:
        assert entered.wait(10), "the stalled loop never ran"
        budget = 0.5
        started = time.monotonic()
        leaked = stop_all([stalled, other], budget)
        elapsed = time.monotonic() - started
        assert len(leaked) == 1 and stalled.url in leaked[0] and other.url not in leaked[0], leaked
        assert elapsed < budget + 2.0, elapsed  # the whole teardown, not only its last wait, is bounded
        assert not other.thread.is_alive()  # cleaned up although the first double failed
        assert stalled.thread.is_alive()  # still stalled: the leak report is true
    finally:
        release.set()
        stalled.thread.join(timeout=10)
        other.thread.join(timeout=10)
    assert not stalled.thread.is_alive() and not other.thread.is_alive()


def test_vlm_double_the_fixture_teardown_reports_every_double_that_outlives_the_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two stalled doubles: both are named (the first failure does not hide the second one)."""
    first, second = Double().start(), Double().start()
    release = threading.Event()
    entered = {id(d): threading.Event() for d in (first, second)}

    def stall_in(d: Double) -> Callable[[], None]:
        def stall() -> None:
            entered[id(d)].set()
            release.wait(30)  # test-only ceiling: the `finally` below always releases it

        return stall

    for d in (first, second):
        monkeypatch.setattr(d.server, "handle_request", stall_in(d))
    try:
        assert all(e.wait(10) for e in entered.values()), "a stalled loop never ran"
        leaked = stop_all([first, second], 0.3)
        assert len(leaked) == 2 and first.url in leaked[0] and second.url in leaked[1], leaked
    finally:
        release.set()
        first.thread.join(timeout=10)
        second.thread.join(timeout=10)
    assert not first.thread.is_alive() and not second.thread.is_alive()


def test_vlm_double_a_stalled_loop_leaves_no_helper_thread_behind_and_ends_cleanly_after_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F4 and F6: with a stalled loop, a healthy peer that keeps RUNNING and a 0.05 s budget, only the stalled double is
    named and the only thread alive after the teardown is its serving thread (no helper blocked on the stalled loop);
    once released, none is alive."""
    before = set(threading.enumerate())
    stalled, other = Double().start(), Double().start()
    entered, release = threading.Event(), threading.Event()

    def stall() -> None:
        entered.set()
        release.wait(30)  # test-only ceiling: the `finally` below always releases it

    monkeypatch.setattr(stalled.server, "handle_request", stall)
    try:
        assert entered.wait(10), "the stalled loop never ran"
        leaked = stop_all([stalled, other], 0.05)
        assert len(leaked) == 1 and stalled.url in leaked[0], leaked
        alive = {t for t in threading.enumerate() if t.is_alive()} - before
        assert alive == {stalled.thread}, sorted(t.name for t in alive)
    finally:
        release.set()
        stalled.thread.join(timeout=10)
        other.thread.join(timeout=10)
    assert not ({t for t in threading.enumerate() if t.is_alive()} - before)
    assert stalled.server.socket.fileno() == -1  # closed by the serving thread on its way out


def test_vlm_double_a_serving_thread_released_after_the_teardown_ends_quietly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F5: the serving thread is held back before its first instruction, the teardown gives up on it, and the thread is
    released afterwards: it raises nothing (an exception of a late thread would surface in a later test) and the
    socket ends closed."""
    gate = threading.Event()
    real_run = threading.Thread.run
    raised: list[BaseException] = []

    def gated_run(self: threading.Thread) -> None:
        if self.name == "vlm-test-double":
            gate.wait(30)  # test-only ceiling: the `finally` below always opens the gate
        real_run(self)

    monkeypatch.setattr(threading.Thread, "run", gated_run)
    monkeypatch.setattr(threading, "excepthook", lambda args: raised.append(args.exc_value))
    d = Double().start()
    try:
        leaked = stop_all([d], 0.05)
        assert len(leaked) == 1 and d.url in leaked[0], leaked
    finally:
        gate.set()
        d.thread.join(timeout=10)
    assert not d.thread.is_alive()
    assert raised == [], raised
    assert d.server.socket.fileno() == -1


def test_vlm_double_a_double_that_never_started_is_closed_by_its_stop() -> None:
    d = Double()
    d.stop()
    assert d.server.socket.fileno() == -1


def test_vlm_double_stop_ends_the_thread_and_a_second_stop_does_not_raise(double: Double) -> None:
    double.stop()
    assert not double.thread.is_alive()  # the fixture stops it again after this body


def test_vlm_double_an_idle_loop_in_a_long_poll_stops_at_once_so_a_short_budget_never_names_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F6: the exit of a healthy double must not depend on its idle poll. The poll is 5 s here (deterministic: it is far
    above the budget), so only the stop wake-up can end the loop inside the 1 s budget."""
    monkeypatch.setattr(doubles, "POLL_S", 5.0)
    d = Double().start()
    time.sleep(0.2)  # let the loop reach its idle `select`
    started = time.monotonic()
    leaked = stop_all([d], 1.0)
    assert leaked == [], leaked
    assert time.monotonic() - started < 1.0
    assert not d.thread.is_alive()
    assert d.server.socket.fileno() == -1  # still closed by the serving thread


def test_vlm_double_a_rejected_thread_launch_closes_the_socket_and_a_later_stop_is_a_no_op(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F7: `Thread.start()` fails (the operating system refuses a thread): the start re-raises that error, the socket is
    closed and a later stop neither raises nor joins a thread that never ran."""
    d = Double()
    real_launch = threading._start_new_thread  # type: ignore[attr-defined]

    def refuse_this_thread(function: Callable[..., object], args: tuple[object, ...]) -> int:
        if getattr(function, "__self__", None) is d.thread:  # only this double's thread
            raise RuntimeError("can't start new thread")
        result: int = real_launch(function, args)
        return result

    monkeypatch.setattr(threading, "_start_new_thread", refuse_this_thread)
    with pytest.raises(RuntimeError, match="can't start new thread"):
        d.start()
    monkeypatch.undo()
    assert d.server.socket.fileno() == -1  # closed by the failed start
    d.stop(0.05)
    d.stop(0.05)
    assert not d.thread.is_alive()


def _interrupt_after_the_real_launch(
    monkeypatch: pytest.MonkeyPatch, d: Double, before_raise: Callable[[], object] = lambda: None
) -> list[BaseException]:
    """Test-only injection of F9: `Thread.start()` of this double launches the real OS thread and then raises
    `KeyboardInterrupt` (an interruption delivered while `start` waits for the thread). Returns the list that collects
    what a serving thread raises."""
    raised: list[BaseException] = []
    monkeypatch.setattr(threading, "excepthook", lambda args: raised.append(args.exc_value))
    real_start = d.thread.start

    def start_then_interrupt() -> None:
        real_start()
        before_raise()
        raise KeyboardInterrupt

    monkeypatch.setattr(d.thread, "start", start_then_interrupt)
    return raised


def test_vlm_double_an_interruption_after_the_real_launch_leaves_the_close_to_the_serving_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F9: the serving thread is inside `handle_request` when the interruption surfaces from `start`. The failed start
    must not close the socket under it (that raised `ValueError: Invalid file descriptor: -1` in the serving thread);
    the thread ends quietly, closes the socket itself, and a later stop joins it."""
    d = Double()
    entered, release = threading.Event(), threading.Event()
    real_handle = d.server.handle_request

    def held_handle_request() -> None:
        entered.set()
        release.wait(30)  # test-only ceiling: the `finally` below always releases it
        real_handle()

    monkeypatch.setattr(d.server, "handle_request", held_handle_request)
    raised = _interrupt_after_the_real_launch(monkeypatch, d, lambda: entered.wait(10))
    try:
        with pytest.raises(KeyboardInterrupt):
            d.start()
        assert entered.is_set(), "the serving loop never ran"
        assert d.server.socket.fileno() != -1  # the failed start did not close it under the serving thread
    finally:
        release.set()
        d.thread.join(timeout=10)
    assert not d.thread.is_alive()
    assert raised == [], raised
    assert d.server.socket.fileno() == -1  # closed by the serving thread on its way out
    d.stop(0.5)
    d.stop(0.5)
    with pytest.raises(RuntimeError, match="already started"):  # a live thread counts as started
        d.start()


def test_vlm_double_an_interruption_after_the_launch_but_before_the_first_serving_step_ends_quietly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F9, the other side: the thread is launched but held back before it serves. The failed start may close the
    socket (nothing serves yet); the released thread sees the stop event before its loop, raises nothing and a later
    stop is safe."""
    gate = threading.Event()
    real_run = threading.Thread.run

    def gated_run(self: threading.Thread) -> None:
        if self.name == "vlm-test-double":
            gate.wait(30)  # test-only ceiling: the `finally` below always opens the gate
        real_run(self)

    monkeypatch.setattr(threading.Thread, "run", gated_run)
    d = Double()
    raised = _interrupt_after_the_real_launch(monkeypatch, d)
    try:
        with pytest.raises(KeyboardInterrupt):
            d.start()
        assert d.server.socket.fileno() == -1  # nothing was serving: closed by the failed start
    finally:
        gate.set()
        d.thread.join(timeout=10)
    assert not d.thread.is_alive()
    assert raised == [], raised
    d.stop(0.5)
    d.stop(0.5)


def test_vlm_double_a_second_start_fails_and_leaves_the_running_double_alone() -> None:
    d = Double().start()
    try:
        with pytest.raises(RuntimeError, match="already started"):
            d.start()
        assert d.thread.is_alive() and d.server.socket.fileno() != -1
    finally:
        d.stop()
    assert not d.thread.is_alive()


def test_vlm_double_the_wakes_of_many_non_accepting_doubles_share_the_end_to_end_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F8: a saturated accept queue makes a wake connection block until its timeout. Every stop event must be set before
    the first (possibly blocking) wake, and the wakes together must stay inside the budget. A labelled double stands in
    for the saturated queue: it blocks for the timeout it was given, like a connect that never completes."""
    monkeypatch.setattr(doubles, "WAKE_TIMEOUT_S", 0.4)
    many = [Double().start() for _ in range(5)]
    budget_s = 0.7  # two 0.4 s connects cannot both fit: the third wake must be skipped, never given a negative timeout
    # one entry per wake: (timeout, seconds since the start, was every stop event set so far)
    calls: list[tuple[float, float, list[bool]]] = []

    def blocked_connect(address: tuple[str, int], timeout: float) -> NoReturn:
        calls.append((timeout, time.monotonic() - started, [d.stop_event.is_set() for d in many]))
        time.sleep(timeout)
        raise TimeoutError("timed out")  # an OSError: `wake` ignores it

    monkeypatch.setattr(doubles, "socket", SimpleNamespace(create_connection=blocked_connect))
    started = time.monotonic()
    try:
        leaked = stop_all(many, budget_s)
        elapsed = time.monotonic() - started
    finally:
        monkeypatch.undo()
        for d in many:
            d.stop()
    assert calls, "no wake was attempted"
    assert all(all(events) for _, _, events in calls), calls  # signalling is finished before the first wake
    # each connect is bounded by the time left, never by the fixed timeout alone
    assert all(0 < timeout <= budget_s - since + 0.05 for timeout, since, _ in calls), calls
    assert len(calls) < len(many), calls  # the wakes after the deadline were skipped
    assert elapsed < budget_s + 0.3, elapsed
    assert leaked == [], leaked
