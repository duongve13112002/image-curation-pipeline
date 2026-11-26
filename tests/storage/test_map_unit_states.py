"""T-MAPTO fix round 2 (re-review F8 of `5c13dad7`, and the two tests fix round 1 left missing).

A unit queued past its `storage.map_timeout_s` window is latched as expired at the next worker start or end of its
pool and never runs, even when that worker progress comes before its owner wakes (F8: ordered map, read-ahead,
prefetch, and the owner's own wake path). A prefetch source step that overruns its window is refused, and so is a
prefetch load that is not the head when it seals late. The clocks, the wait double and the thread hook below are
labelled test doubles: they impose an ordering, they are not live evidence."""

from __future__ import annotations

import _thread
import itertools
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import hypothesis
import pytest
from hypothesis import strategies as st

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
        self.frozen, self.now = frozen, time.monotonic()
        self.offset: dict[int, float] = {}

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


def _record(log: list[Any], item: Any, result: Any) -> Any:
    """Append `item` to `log`, then return `result` (a typed stand-in for `log.append(item) or result`)."""
    log.append(item)
    return result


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
    real: Callable[..., int] = _thread.start_new_thread  # the module `pool` imports as `_thread`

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
                pool.map(lambda i: _record(ran, i, "too late"), [0])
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
        record = store.read_ahead("latched read", lambda: _record(ran, "ran", "too late"), StopClock(5))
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
                list(store.prefetch([0], lambda i: _record(ran, i, "too late")))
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
            for value in store.prefetch(_OverrunStep(clock), lambda i: _record(loaded, i, i)):  # type: ignore[arg-type]  # test double iterator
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


# ---- fix round 3 (re-review F10, F11): the exact boundary and the first latched expiry ----------------------------

EDGE_PROGRESS = 32766.0  # test-only private-clock times where `(a + WINDOW) - WINDOW` rounds below `a` (F10)
EDGE_ADMISSION = 32767.9999997


def _private_waits(
    clock: _Clock, first: Callable[[threading.Condition], None], bounds: list[float | None]
) -> Any:
    """Labelled double of `cancel.wait_due` on the private clock: the owner's first wait runs `first` (the test's
    ordering); every later wait records its bound and reports it due once the private clock reached it, else polls."""

    def wait(condition: threading.Condition, cutoff: float | None, **kwargs: Any) -> bool:
        bounds.append(cutoff)
        if len(bounds) == 1:
            first(condition)
            return True
        if cutoff is not None and clock.monotonic() >= cutoff:
            return False
        condition.wait(0.01)
        return True

    return wait


def _owner_of(path: str, store: Storage | None, pool: BoundedPool, ran: list[object]) -> Callable[[], object]:
    def action(i: object = None) -> str:
        ran.append(i)
        return "too late"

    if path == "map":
        return lambda: pool.map(action, [0])
    assert store is not None
    if path == "read-ahead":
        return lambda: store.read_ahead("latched read", action, StopClock(5)).value()
    return lambda: list(store.prefetch([0], action))


def _pool_of(store: Storage | None, name: str) -> BoundedPool:
    if store is not None:
        return store.read_pool
    return BoundedPool(1, name, map_timeout_s=WINDOW, teardown_timeout_s=1)


@pytest.mark.parametrize("path", ["map", "read-ahead", "prefetch"])
def test_a_unit_whose_window_ends_exactly_at_the_latching_event_never_runs(
    monkeypatch: pytest.MonkeyPatch, root: Path, posix_values: dict[str, Any], path: str
) -> None:
    """F10: the holder ends at exactly `admission + window` (float sum); the queued unit is expired then, on every
    owner path, although `now - window` rounds below its admission."""
    assert (EDGE_ADMISSION + WINDOW) - WINDOW < EDGE_ADMISSION  # the rounding case itself
    modules = {"map": [], "read-ahead": [completion_mod], "prefetch": [layer_mod]}[path]
    clock = _install(monkeypatch, _Clock(), pool_mod, *modules)
    clock.now = EDGE_PROGRESS
    store = None if path == "map" else _store(root, posix_values, f"edge-{path}", 1, 1)
    pool = _pool_of(store, "edge")
    state = pool._state
    produced = _track_producer(monkeypatch)
    ready = {"map": produced.is_set, "read-ahead": lambda: True, "prefetch": lambda: bool(state.jobs)}[path]
    release, held = threading.Event(), threading.Event()
    ran: list[object] = []
    bounds: list[float | None] = []
    calls: list[float] = []  # prefetch: each deadline the consumer (this thread) read from its load's ticket
    consumer = threading.get_ident()
    head_read = threading.Event()  # prefetch: the consumer read the head's ticket once after the refusal
    timeouts: list[str] = []
    if path == "prefetch":
        real_due = pool.queue_due
        real_result = Future.result

        def spy(ticket: pool_mod.Ticket) -> float:
            due = real_due(ticket)
            if threading.get_ident() == consumer:
                calls.append(due)
                if refused_at:
                    head_read.set()
            return due

        def result(future: Future[Any], timeout: float | None = None) -> Any:
            # Labelled double (review F17): the producer keeps the refused head in `loads` until the consumer has
            # read it once, so the post-refusal read below is never an empty slice.
            try:
                return real_result(future, timeout)
            finally:
                if threading.get_ident() != consumer and threading.current_thread().name.startswith("Dummy"):
                    if not head_read.wait(5):
                        timeouts.append("head hold")

        monkeypatch.setattr(pool, "queue_due", spy)
        monkeypatch.setattr(Future, "result", result)
    settled = lambda: not state.jobs and not state.running  # noqa: E731 - the take ran: the unit was refused
    refused_at: list[int] = []

    def first(condition: threading.Condition) -> None:
        _until(condition, ready)
        condition.wait(0.05)  # a prefetch producer reaches its wait for the head load
        clock.now = EDGE_ADMISSION + WINDOW  # the unit's own cutoff, exactly
        release.set()  # the holder ends (latches the gap), then the unit's start is refused
        _until(condition, settled)
        refused_at.append(len(calls))

    try:
        pool.submit(_hold, held, release)  # its start is the last progress, at EDGE_PROGRESS
        assert held.wait(5)
        clock.now = EDGE_ADMISSION
        owner = _owner_of(path, store, pool, ran)
        with monkeypatch.context() as patch:
            patch.setattr(cancel, "wait_due", _private_waits(clock, first, bounds))
            with pytest.raises(Unsettled):  # cd428aa0: each action ran once and returned 'too late'
                owner()
        assert ran == []
        # every deadline the consumer reads after the refusal is the latched expiry itself, final (SD4); the prefetch
        # consumer read it at least once (F17: an explicit read, never an empty slice)
        assert timeouts == []
        if path == "prefetch":
            assert len(calls) > refused_at[0], (calls, refused_at)
            assert calls[refused_at[0]] == EDGE_ADMISSION + WINDOW
        assert all(due == EDGE_ADMISSION + WINDOW for due in calls[refused_at[0] :])
    finally:
        release.set()
        clock.frozen = False
        if store is not None:
            store.close()
        else:
            pool.close()


@pytest.mark.parametrize("path", ["map", "read-ahead", "prefetch"])
def test_a_second_gap_never_moves_the_first_latched_expiry(
    monkeypatch: pytest.MonkeyPatch, root: Path, posix_values: dict[str, Any], path: str
) -> None:
    """F11: the unit queues behind three held jobs; two gaps of twice the window pass (each ended by one holder,
    then the next holder starts) before its owner wakes. The owner's bound is the first expiry, admission + window."""
    modules = {"map": [], "read-ahead": [completion_mod], "prefetch": [layer_mod]}[path]
    clock = _install(monkeypatch, _Clock(), pool_mod, *modules)
    store = None if path == "map" else _store(root, posix_values, f"twogap-{path}", 1, 1)
    pool = _pool_of(store, "twogap")
    state = pool._state
    produced = _track_producer(monkeypatch)
    ready = {
        "map": produced.is_set,
        "read-ahead": lambda: True,
        "prefetch": lambda: len(state.jobs) >= 3,
    }[path]
    releases, helds = [threading.Event() for _ in range(3)], [threading.Event() for _ in range(3)]
    ran: list[object] = []
    bounds: list[float | None] = []
    admitted = clock.now

    def first(condition: threading.Condition) -> None:
        _until(condition, ready)
        condition.wait(0.05)  # a prefetch producer reaches its wait for the head load
        for k in (0, 1):  # gap k ends with holder k's end, then holder k + 1 starts
            clock.now += JUMP
            releases[k].set()
            _until(condition, helds[k + 1].is_set)

    try:
        for release, held in zip(releases, helds, strict=True):
            pool.submit(_hold, held, release)
        assert helds[0].wait(5)
        owner = _owner_of(path, store, pool, ran)
        with monkeypatch.context() as patch:
            patch.setattr(cancel, "wait_due", _private_waits(clock, first, bounds))
            with pytest.raises(Unsettled):
                owner()
        assert len(bounds) >= 2 and bounds[1] == admitted + WINDOW  # cd428aa0: admitted + 3 * WINDOW
        assert ran == []
    finally:
        for release in releases:
            release.set()
        clock.frozen = False
        if store is not None:
            store.close()
        else:
            pool.close()


def _reference_due(events: list[float], admitted: float, after: int, window: float) -> float:
    """The queued deadline by direct simulation: renewed by each later event while live, fixed once expired."""
    due = max(admitted, events[after - 1]) + window
    for event in events[after:]:
        if event >= due:
            return due
        due = max(admitted, event) + window
    return due


def test_the_queued_deadline_matches_a_direct_simulation_for_every_short_event_sequence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every sequence of up to four worker events with gaps of half, one or two windows or ending exactly at the
    unit's own cutoff (`EDGE`, a float sum), and an admission after any event at any of three offsets, from the
    rounding-prone base time: the ticket's deadline, driven by `_Workers.renew`, equals the simulation."""
    clock = _install(monkeypatch, _Clock(), pool_mod)
    edge = -1.0  # marker: the event lands at exactly `admitted + WINDOW`
    steps, offsets = (0.5 * WINDOW, WINDOW, JUMP, edge), (0.0, 0.5 * WINDOW, EDGE_ADMISSION - EDGE_PROGRESS)
    checked = 0
    for length in range(5):
        for gaps in itertools.product(steps, repeat=length):
            for after, offset in itertools.product(range(1, length + 2), offsets):
                clock.now = EDGE_PROGRESS
                state = pool_mod._Workers(1, "reference", WINDOW)
                events, admitted, valid = [clock.now], -1.0, True
                ticket = pool_mod.Ticket("reference")
                for k, gap in enumerate(gaps):
                    if k + 1 == after:
                        admitted = clock.now + offset
                        _admit(state, ticket, admitted)
                    if gap == edge:
                        valid = valid and admitted >= 0 and admitted + WINDOW > clock.now
                        clock.now = admitted + WINDOW
                    else:
                        valid = valid and not (k + 1 == after and offset >= gap)
                        clock.now = events[-1] + gap
                    state.renew()
                    events.append(clock.now)
                if after == length + 1:
                    admitted = clock.now + offset
                    _admit(state, ticket, admitted)
                if not valid:
                    continue  # the admission must come before the next event, and an `EDGE` after it
                expected = _reference_due(events, admitted, after, WINDOW)
                assert state.queue_due(ticket) == expected, (gaps, after, offset)
                assert len(state.live) == (ticket.expired is None)  # a latched ticket left `live` once
                checked += 1
    assert checked > 300


def _admit(state: pool_mod._Workers, ticket: pool_mod.Ticket, admitted: float) -> None:
    """White-box admission at a chosen time (test-only: `submit` stamps the clock and starts a worker thread)."""
    ticket.admitted = admitted
    state.live.append(ticket)


_GAPS = (
    0.25 * WINDOW,
    0.5 * WINDOW,
    WINDOW,
    JUMP,
    -1.0,
)  # test-only; -1.0: exactly at the newest ticket's cutoff
_FRACTIONS = (0.0, 0.5, 0.99)  # test-only: where an admission falls inside the coming gap


@hypothesis.settings(
    derandomize=True, max_examples=300, deadline=None, database=None
)  # the derandomized `ci` shape
@hypothesis.given(
    st.lists(
        st.tuples(st.sampled_from(_GAPS), st.booleans(), st.sampled_from(_FRACTIONS)), min_size=1, max_size=16
    )
)
def test_every_ticket_deadline_matches_the_simulation_over_longer_interleavings(
    plan: list[tuple[float, bool, float]],
) -> None:
    """Several tickets admitted between up to 16 worker events: each ticket's deadline equals the direct simulation,
    latched tickets left `live`, and `live` stays in admission order."""
    clock = _Clock()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pool_mod, "time", clock)
        clock.now = EDGE_PROGRESS
        state = pool_mod._Workers(1, "property", WINDOW)
        events: list[float] = [clock.now]
        tickets: list[tuple[pool_mod.Ticket, int]] = []
        for gap, admit, fraction in plan:
            span = WINDOW if gap < 0 else gap
            if admit:
                ticket = pool_mod.Ticket("property")
                _admit(state, ticket, clock.now + fraction * span)
                tickets.append((ticket, len(events)))
            if gap < 0:
                clock.now = (
                    max(clock.now, tickets[-1][0].admitted + WINDOW) if tickets else clock.now + WINDOW
                )
            else:
                clock.now = events[-1] + gap
            state.renew()
            events.append(clock.now)
        for ticket, after in tickets:
            assert state.queue_due(ticket) == _reference_due(events, ticket.admitted, after, WINDOW)
        assert [t for t, _ in tickets if t.expired is None] == list(state.live)
