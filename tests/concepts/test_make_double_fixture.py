"""The `make_double` fixture of `tests/concepts/conftest.py` checks its own doubles only (T-TEARDOWN9).

Before, its teardown stopped the doubles one after another, each with its own budget, and then failed when ANY thread
named `vlm-test-double` was alive in the process: one test failed for another test's leftovers and the teardown time grew
with the number of doubles. The fixture function is driven by hand here (a generator: setup, then the teardown on the
next step), so the teardown outcome is an observable value instead of an error of this test."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

import doubles
from doubles import Double


def _make_double_generator(request: pytest.FixtureRequest) -> Callable[[], Iterator[Callable[..., Double]]]:
    """The undecorated generator of the sibling `conftest.py` fixture, found through the plugin manager."""
    here = Path(__file__).with_name("conftest.py").resolve()
    for plugin in request.config.pluginmanager.get_plugins():
        module_file = getattr(plugin, "__file__", None)
        if module_file and Path(module_file).resolve() == here:
            wrapped: Callable[[], Iterator[Callable[..., Double]]] = plugin.make_double.__wrapped__
            return wrapped
    raise AssertionError("the concepts conftest is not loaded")


@pytest.fixture
def foreign_thread() -> Iterator[threading.Thread]:
    """A live thread with the double's name that is not owned by the fixture under test."""
    release = threading.Event()
    thread = threading.Thread(target=release.wait, name="vlm-test-double", daemon=True)
    thread.start()
    yield thread
    release.set()
    thread.join(timeout=10)


def test_concepts_make_double_ignores_another_tests_thread_and_stops_its_own(
    request: pytest.FixtureRequest, foreign_thread: threading.Thread
) -> None:
    gen = _make_double_generator(request)()
    factory = next(gen)
    made = [factory(), factory()]
    assert all(d.thread.is_alive() for d in made) and foreign_thread.is_alive()
    with pytest.raises(StopIteration):  # the teardown passes although a foreign thread has the double's name
        next(gen)
    assert not any(d.thread.is_alive() for d in made)
    assert foreign_thread.is_alive()  # never touched


def test_concepts_make_double_names_only_the_stalled_double_and_still_stops_the_others(
    request: pytest.FixtureRequest, foreign_thread: threading.Thread, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(doubles, "STOP_WAIT_S", 0.3)  # the fixture reads the budget at teardown time
    gen = _make_double_generator(request)()
    factory = next(gen)
    stalled, other = factory(), factory()
    entered, release = threading.Event(), threading.Event()

    def stall() -> None:  # in place of one `handle_request` pass of the stalled double
        entered.set()
        release.wait(30)  # test-only ceiling: the `finally` below always releases it

    monkeypatch.setattr(stalled.server, "handle_request", stall)
    failure: AssertionError | None = None
    try:
        assert entered.wait(10), "the stalled loop never ran"
        started = time.monotonic()
        try:
            next(gen)
        except AssertionError as exc:
            failure = exc
        elapsed = time.monotonic() - started
    finally:
        release.set()
        stalled.thread.join(timeout=10)
        other.thread.join(timeout=10)
    assert failure is not None, "the teardown did not report the stalled double"
    message: Any = str(failure)
    assert stalled.url in message and other.url not in message, message  # named alone, no thread scan
    assert elapsed < 0.3 + 2.0, elapsed  # one budget for the whole teardown
    assert not stalled.thread.is_alive() and not other.thread.is_alive()
    assert foreign_thread.is_alive()
