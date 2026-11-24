"""T-MAPTO fix round 2 (re-review F8 of `5c13dad7`, and the two tests fix round 1 left missing).

A unit queued past its `storage.map_timeout_s` window is latched as expired at the next worker start or end of its
pool and never runs, even when that worker progress comes before its owner wakes (F8: ordered map, read-ahead,
prefetch, and the owner's own wake path). A prefetch source step that overruns its window is refused, and so is a
prefetch load that is not the head when it seals late. The clocks, the wait double and the thread hook below are
labelled test doubles: they impose an ordering, they are not live evidence."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation import cancel
from curation.storage import Storage
from curation.storage import completion as completion_mod
from curation.storage import layer as layer_mod
from curation.storage import pool as pool_mod
from curation.storage.completion import StopClock
from curation.storage.errors import StorageError
from curation.storage.pool import BoundedPool, Unsettled
from storage_helpers import override, settings_of

WINDOW = 1.0  # test-only unit window of the private-clock cases
JUMP = 2.0  # test-only private-clock advance: twice the window, with no worker start or end inside it
HOLD = 30  # test-only: an event wait that only `release.set()` ends
REAL_WAIT = cancel.wait_due


class _Clock:
    """Labelled double of the `time` module: `monotonic` is a private clock that only the test advances (or, with
    `frozen=False`, the real clock), plus a per-thread offset; every other attribute is the real module's."""

    def __init__(self, frozen: bool = True) -> None:
        self.frozen, self.now, self.offset = frozen, time.monotonic(), {}

    def monotonic(self) -> float:
        base = self.now if self.frozen else time.monotonic()
        return base + self.offset.get(threading.get_ident(), 0.0)

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)


def _install(monkeypatch: pytest.MonkeyPatch, clock: _Clock, *modules: Any) -> _Clock:
    for module in modules:
        monkeypatch.setattr(module, "time", clock)
    return clock


def _until(condition: threading.Condition, ready: Callable[[], bool]) -> None:
    """Wait (holding `condition`, as the owner does) until `ready()`, polling: some events notify nobody."""
    limit = time.monotonic() + 5
    while not ready():
        assert time.monotonic() < limit, "test double timed out"
        condition.wait(0.01)


def _park_once(before: Callable[[threading.Condition], None], after: Callable[[], bool]) -> Any:
    """Labelled double of `cancel.wait_due`: the owner's first wait runs `before` (the test's ordering), then sleeps
    until `after()` holds, modelling a delayed wake; every later wait is the real one."""
    calls: list[float | None] = []

    def park(condition: threading.Condition, cutoff: float | None, **kwargs: Any) -> bool:
        calls.append(cutoff)
        if len(calls) > 1:
            return REAL_WAIT(condition, cutoff, **kwargs)
        before(condition)
        _until(condition, after)
        return True

    return park


def _track_producer(monkeypatch: pytest.MonkeyPatch) -> threading.Event:
    """Labelled double of `pool._thread`: sets the event once an ordered map's producer thread has returned."""
    done = threading.Event()
    real = pool_mod._thread.start_new_thread

    def start(fn: Callable[..., Any], args: tuple[Any, ...]) -> int:
        if getattr(fn, "__name__", "") != "produce":
            return real(fn, args)

        def run() -> None:
            try:
                fn(*args)
            finally:
                done.set()

        return real(run, ())

    monkeypatch.setattr(pool_mod, "_thread", SimpleNamespace(start_new_thread=start))
    return done


def _hold(held: threading.Event, release: threading.Event) -> None:
    held.set()
    release.wait(HOLD)


def _text(exc: BaseException) -> str:
    return " ".join([str(exc), *(n for n in getattr(exc, "__notes__", ()) if isinstance(n, str))])


# ---- F8: an expired queued unit is latched and never runs ---------------------------------------------------------


def test_an_ordered_map_item_whose_queue_expired_never_runs_after_later_worker_progress(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _install(monkeypatch, _Clock(), pool_mod)
    pool = BoundedPool(1, "latched-map", map_timeout_s=WINDOW, teardown_timeout_s=1)
    produced = _track_producer(monkeypatch)
    release, held = threading.Event(), threading.Event()
    ran: list[int] = []

    def before(condition: threading.Condition) -> None:
        _until(condition, produced.is_set)  # item queued, source done: no step straddles the jump
        clock.now += JUMP  # the sole worker stays held: no start or end for twice the window
        release.set()  # its end, then the item's start, come after the expiry

    try:
        pool.submit(_hold, held, release)
        assert held.wait(5)
        with monkeypatch.context() as patch:
            patch.setattr(cancel, "wait_due", _park_once(before, lambda: not pool._state.borrows))
            with pytest.raises(Unsettled, match="expired in the queue"):  # 5c13dad7: returned ['too late']
                pool.map(lambda i: ran.append(i) or "too late", [0])
        assert ran == []
    finally:
        release.set()
        pool.close()


def _store(root: Path, posix_values: dict[str, Any], name: str, reads: int, depth: int) -> Storage:
    values = override(override(posix_values, "read.parallel_reads", reads), "read.prefetch_shards", depth)
    return Storage.open(replace(settings_of(values), map_timeout_s=WINDOW), root, name)


@pytest.mark.parametrize("path", ["map", "read-ahead", "prefetch"])
def test_the_owner_never_revives_a_latched_queue_on_its_wake_path(
    monkeypatch: pytest.MonkeyPatch, root: Path, posix_values: dict[str, Any], path: str
) -> None:
    """The unit is still queued (behind a second held job) when its owner wakes after the expiry was latched: the
    owner's next bound is the latched expiry, never the later worker start."""
    modules = {"map": [], "read-ahead": [completion_mod], "prefetch": [layer_mod]}[path]
    clock = _install(monkeypatch, _Clock(), pool_mod, *modules)
    store = None if path == "map" else _store(root, posix_values, f"latched-{path}", 1, 1)
    target = (
        store.read_pool
        if store is not None
        else BoundedPool(1, "latched-owner", map_timeout_s=WINDOW, teardown_timeout_s=1)
    )
    produced = _track_producer(monkeypatch)
    ready = {
        "map": produced.is_set,  # the item is queued and the source is done
        "read-ahead": lambda: True,  # the record is queued before its owner waits
        "prefetch": lambda: len(target._state.jobs) >= 2,  # the load is queued behind the second held job
    }[path]
    release, held, release2, held2 = (threading.Event() for _ in range(4))
    bounds: list[float | None] = []

    def park(condition: threading.Condition, cutoff: float | None, **kwargs: Any) -> bool:
        bounds.append(cutoff)
        if len(bounds) == 1:
            _until(condition, ready)
            condition.wait(0.05)  # a prefetch producer reaches its wait for the head load
            clock.now += JUMP
            release.set()  # the first job ends (latches the gap), the second starts (renews nothing it latched)
            _until(condition, held2.is_set)
            return True
        return False  # the owner's second wait: report its bound and give up

    def owner() -> object:
        if store is None:
            return target.map(lambda i: i, [0])
        if path == "read-ahead":
            return store.read_ahead("latched read", lambda: "too late", StopClock(5)).value()
        return list(store.prefetch([0], lambda i: "too late"))

    try:
        target.submit(_hold, held, release)
        assert held.wait(5)
        target.submit(_hold, held2, release2)
        with monkeypatch.context() as patch:
            patch.setattr(cancel, "wait_due", park)
            with pytest.raises(Unsettled):
                owner()
        # 5c13dad7: renewed from the later worker start, so now + WINDOW
        assert len(bounds) >= 2 and bounds[1] is not None and bounds[1] <= clock.now
    finally:
        release.set()
        release2.set()
        if store is not None:
            store.close()
        else:
            target.close()


def test_a_read_ahead_whose_queue_expired_never_runs_after_later_worker_progress(
    monkeypatch: pytest.MonkeyPatch, root: Path, posix_values: dict[str, Any]
) -> None:
    clock = _install(monkeypatch, _Clock(), pool_mod, completion_mod)
    store = _store(root, posix_values, "latched-read", 1, 1)
    release, held = threading.Event(), threading.Event()
    ran: list[str] = []

    def before(condition: threading.Condition) -> None:
        clock.now += JUMP
        release.set()

    try:
        store.read_pool.submit(_hold, held, release)
        assert held.wait(5)
        record = store.read_ahead("latched read", lambda: ran.append("ran") or "too late", StopClock(5))
        with monkeypatch.context() as patch:
            patch.setattr(cancel, "wait_due", _park_once(before, lambda: record.finished))
            with pytest.raises(Unsettled, match="expired in the queue"):  # 5c13dad7: returned 'too late'
                record.value()
        assert ran == []
    finally:
        release.set()
        store.close()


def test_a_prefetch_load_whose_queue_expired_never_runs_after_later_worker_progress(
    monkeypatch: pytest.MonkeyPatch, root: Path, posix_values: dict[str, Any]
) -> None:
    clock = _install(monkeypatch, _Clock(), pool_mod, layer_mod)
    store = _store(root, posix_values, "latched-prefetch", 1, 1)
    state = store.read_pool._state
    release, held = threading.Event(), threading.Event()
    ran: list[int] = []

    def before(condition: threading.Condition) -> None:
        _until(condition, lambda: bool(state.jobs))  # depth 1: the producer submitted the load and awaits it
        clock.now += JUMP
        release.set()

    try:
        store.read_pool.submit(_hold, held, release)
        assert held.wait(5)
        with monkeypatch.context() as patch:
            idle = lambda: not state.jobs and not state.running  # noqa: E731 - the load ran or was refused
            patch.setattr(cancel, "wait_due", _park_once(before, idle))
            with pytest.raises(Unsettled):  # 5c13dad7: delivered ['too late']
                list(store.prefetch([0], lambda i: ran.append(i) or "too late"))
        assert ran == []
    finally:
        release.set()
        store.close()


# ---- prefetch: an overrun source step and a late load that is not the head --------------------------------------


class _OverrunStep:
    """Labelled double: the second `next()` advances the layer's private clock past its window."""

    def __init__(self, clock: _Clock) -> None:
        self.clock, self.calls = clock, 0

    def __iter__(self) -> _OverrunStep:
        return self

    def __next__(self) -> int:
        self.calls += 1
        if self.calls == 2:
            self.clock.now += JUMP
            return 1
        if self.calls > 2:
            raise StopIteration
        return 0


def test_a_prefetch_source_step_that_overran_its_window_is_refused(
    monkeypatch: pytest.MonkeyPatch, root: Path, posix_values: dict[str, Any]
) -> None:
    clock = _install(monkeypatch, _Clock(), layer_mod)
    store = _store(root, posix_values, "step-overrun", 2, 2)
    loaded: list[int] = []
    delivered: list[int] = []
    try:
        with pytest.raises(StorageError) as info:
            for value in store.prefetch(_OverrunStep(clock), lambda i: loaded.append(i) or i):  # type: ignore[arg-type]
                delivered.append(value)
        assert "overran" in _text(info.value)
        assert 1 not in loaded and 1 not in delivered  # the overrun step's item is never scheduled
    finally:
        store.close()


class _Value:
    def __init__(self, index: int) -> None:
        self.index, self.closed = index, 0

    def close(self) -> None:
        self.closed += 1


def test_a_late_load_that_is_not_the_head_is_refused_and_closed_by_the_producer(
    monkeypatch: pytest.MonkeyPatch, root: Path, posix_values: dict[str, Any]
) -> None:
    """Load 1 seals twice its window after its start while load 0, the head, is still running; load 0 is in its
    window and is delivered, load 1 is refused when it reaches the head and its value is closed once."""
    clock = _install(monkeypatch, _Clock(frozen=False), layer_mod)
    store = _store(root, posix_values, "late-second", 2, 2)
    values = [_Value(0), _Value(1)]
    sealed_late = threading.Event()

    def load(i: int) -> _Value:
        if i == 1:
            clock.offset[threading.get_ident()] = JUMP  # this worker's seal reads JUMP seconds later
            sealed_late.set()
        else:
            assert sealed_late.wait(5)
            time.sleep(0.05)  # load 1 seals first, while load 0 is the head
        return values[i]

    try:
        generator = store.prefetch([0, 1], load)
        assert next(generator) is values[0]
        with pytest.raises(StorageError) as info:
            next(generator)
        assert "after its cutoff" in _text(info.value)
        assert values[1].closed == 1 and values[0].closed == 0
    finally:
        clock.offset.clear()
        store.close()
