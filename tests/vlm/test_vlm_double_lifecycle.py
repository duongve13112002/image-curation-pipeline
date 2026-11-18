"""The loopback double's stop: it checks its own thread, never the threads of other tests (T-TESTFIX).

Before, the `make_double` teardown failed when ANY thread named `vlm-test-double` was alive in the process, so a leftover of
one test (or of another test tree in the same xdist worker) turned an unrelated test into an error. Fixtures that a test
requests BEFORE `make_double` are torn down AFTER it: that order lets a test observe the state the teardown left."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator

import pytest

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
    """F4: with a stalled loop, a healthy peer and a 0.05 s budget the only thread of the stalled double that is alive
    after the teardown is its serving thread (no helper blocked on the stalled loop); once released, none is alive."""
    before = set(threading.enumerate())
    stalled, other = Double().start(), Double().start()
    entered, release = threading.Event(), threading.Event()

    def stall() -> None:
        entered.set()
        release.wait(30)  # test-only ceiling: the `finally` below always releases it

    monkeypatch.setattr(stalled.server, "handle_request", stall)
    try:
        assert entered.wait(10), "the stalled loop never ran"
        other.stop()  # the healthy peer is already down, so a 0.05 s budget cannot misname it on a loaded machine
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
