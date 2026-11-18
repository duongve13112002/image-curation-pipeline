"""The loopback double's stop: it checks its own thread, never the threads of other tests (T-TESTFIX).

Before, the `make_double` teardown failed when ANY thread named `vlm-test-double` was alive in the process, so a leftover of
one test (or of another test tree in the same xdist worker) turned an unrelated test into an error. Fixtures that a test
requests BEFORE `make_double` are torn down AFTER it: that order lets a test observe the state the teardown left."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator

import pytest

from doubles import Double, Reply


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


def test_vlm_double_stop_ends_the_thread_and_a_second_stop_does_not_raise(double: Double) -> None:
    double.stop()
    assert not double.thread.is_alive()  # the fixture stops it again after this body
