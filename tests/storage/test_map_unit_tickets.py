"""T-MAPTO redesign (decision 498): review4 F12 and F13.

F12: a unit stamped as admitted but not yet in its pool's queue, across a latch and a drain, must never run once its
window expired (ordered map, read-ahead, prefetch), and a prefetch producer never commits a load after its consumer
gave up. F13: serial maps beside a permanently held worker retain no per-gap state. The private clock, the owner
wait, the submit-entry park and the thread hook are labelled test doubles: they impose an ordering, they are not live
evidence. A harness timeout is asserted on its own and is never the failure being tested (Codex Step 0 read SD3)."""

from __future__ import annotations

import gc
import threading
import time
import tracemalloc
from collections.abc import Callable, Iterator
from contextlib import contextmanager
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
from curation.storage.pool import BoundedPool
from storage_helpers import override, settings_of

BASE = 100.0  # test-only private-clock start (review4's schedule)
WINDOW = 1.0  # test-only unit window
JUMP = 2.0  # test-only private-clock advance: twice the window, with no worker start or end inside it
PARK = 5.0  # test-only wall bound of every harness wait
EARLY, LATE = 128, 1024  # test-only F13 sample points (serial one-item maps)
ALLOWANCE = 4096  # test-only bytes; measured: see the task file (base 8a6d0610 versus the redesign)


class _Clock:
    """Labelled double of the `time` module: `monotonic` is a private clock that only the test advances (the real
    clock once `real` is set, for teardown); every other attribute is the real module's."""

    def __init__(self) -> None:
        self.now, self.real = BASE, False

    def monotonic(self) -> float:
        return time.monotonic() if self.real else self.now

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)


def _install(monkeypatch: pytest.MonkeyPatch, *modules: Any) -> _Clock:
    clock = _Clock()
    for module in modules:
        monkeypatch.setattr(module, "time", clock)
    return clock


def _until(condition: threading.Condition, ready: Callable[[], bool]) -> None:
    """Wait (holding `condition`) until `ready()`, polling, within the harness bound."""
    limit = time.monotonic() + PARK
    while not ready():
        assert time.monotonic() < limit, "harness timeout (not a finding)"
        condition.wait(0.01)


def _track(monkeypatch: pytest.MonkeyPatch, module: Any) -> threading.Event:
    """Labelled double of `module._thread`: sets the event once a producer thread (`produce`) has returned."""
    done = threading.Event()
    real: Callable[..., int] = module._thread.start_new_thread

    def start(fn: Callable[..., Any], args: tuple[Any, ...]) -> int:
        if getattr(fn, "__name__", "") != "produce":
            return real(fn, args)

        def run() -> None:
            try:
                fn(*args)
            finally:
                done.set()

        return real(run, ())

    monkeypatch.setattr(module, "_thread", SimpleNamespace(start_new_thread=start))
    return done


def _hold(held: threading.Event, release: threading.Event) -> None:
    held.set()
    release.wait(PARK * 6)


class _SubmitPark:
    """Labelled double of `_Workers.submit` for one pool: once armed, the first call from another thread parks at the
    method's entry until `resume` (bounded), then runs the real submit. Every armed commit is logged in `events`."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, state: Any) -> None:
        self.parked, self.resume = threading.Event(), threading.Event()
        self.armed, self.used = False, False
        self.events: list[str] = []
        self.timeouts: list[str] = []
        test_thread = threading.get_ident()
        real = pool_mod._Workers.submit

        def submit(workers: Any, *args: Any, **kwargs: Any) -> Any:
            if workers is not state or not self.armed or threading.get_ident() == test_thread:
                return real(workers, *args, **kwargs)
            if not self.used:
                self.used = True
                self.parked.set()
                if not self.resume.wait(PARK):
                    self.timeouts.append("submit park")
            future = real(workers, *args, **kwargs)
            self.events.append("commit")
            return future

        monkeypatch.setattr(pool_mod._Workers, "submit", submit)


class _OwnerWait:
    """Labelled double of `cancel.wait_due` on the private clock: until `go` the owner is parked (it releases the
    condition and re-reads, never gives up: a delayed wake); afterwards it gives up once its bound is due."""

    def __init__(self, clock: _Clock) -> None:
        self.clock, self.go = clock, threading.Event()

    def __call__(self, condition: threading.Condition, cutoff: float | None, **kwargs: Any) -> bool:
        if self.go.is_set() and cutoff is not None and self.clock.monotonic() >= cutoff:
            return False
        condition.wait(0.01)
        return True


def _store(root: Path, posix_values: dict[str, Any], name: str) -> Storage:
    values = override(override(posix_values, "read.parallel_reads", 1), "read.prefetch_shards", 1)
    return Storage.open(replace(settings_of(values), map_timeout_s=WINDOW), root, name)


def _atomic(state: Any, park: _SubmitPark) -> bool:
    """After the park: True when the parked submitter holds the pool condition, so its admission stamp and queue entry
    cannot be observed apart (the redesign); False when the stamp was taken outside it (base `8a6d0610`)."""
    assert park.parked.wait(PARK), "harness timeout (not a finding): the submitter never reached the pool"
    if state.condition.acquire(timeout=0.5):
        state.condition.release()
        return False
    return True


@contextmanager
def _quiet_collection() -> Iterator[None]:
    """T-SUITEFIX-1129: no cyclic collection while a submitter is parked holding the pool condition. A pool that an
    earlier test dropped unclosed is stopped by its weakref finalizer, which takes the same process-wide condition
    (`cancel.publications`) on whichever thread triggers the collection: the test thread then blocked behind the parked
    submitter until the submitter's own bound ran out (`park.timeouts == ['submit park']`, seen in 3 of 5 runs of
    `tests/storage -n 2`). Dropped pools are finalized first, outside any park, then collection stays off."""
    gc.collect()
    enabled = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if enabled:
            gc.enable()


@pytest.fixture
def no_collection() -> Iterator[None]:
    with _quiet_collection():
        yield


def _drop_a_used_store_in_a_cycle(root: Path, posix_values: dict[str, Any], name: str) -> Any:
    """An unclosed `Storage` that only a reference cycle keeps alive (an exception traceback does this); returns its
    read pool's state so a test can see the weakref finalizer's effect (`stopped`)."""
    store = Storage.open(settings_of(posix_values), root, name, sleep=lambda s: None)
    assert store.read_pool.map(lambda n: n, [0, 1]) == [0, 1]
    state = store.read_pool._state
    cycle: list[object] = [store]
    cycle.append(cycle)
    return state


def _stopped_within(state: Any, seconds: float) -> bool:
    with cancel.publications:
        return bool(cancel.publications.wait_for(lambda: state.stopped, seconds))


def test_a_collection_that_finalizes_a_dropped_pool_never_waits_for_the_shared_condition(
    root: Path, posix_values: dict[str, Any], no_collection: None
) -> None:
    """T-STGHANG (replaces the T-SUITEFIX-1129 mechanism test, which pinned the defect): while another thread holds
    `cancel.publications` (a labelled double: a holder that waits on an event), a collection that finalizes a dropped
    pool returns at once; the stop is deferred to a thread of its own and lands as soon as the holder lets go."""
    state = _drop_a_used_store_in_a_cycle(root, posix_values, "dropped-deferred")
    held, release, expired = threading.Event(), threading.Event(), threading.Event()

    def holder() -> None:
        with cancel.publications:
            held.set()
            if not release.wait(PARK * 6):
                expired.set()

    blocked = threading.Thread(target=holder, daemon=True)
    blocked.start()
    assert held.wait(PARK)
    collector = threading.Thread(target=gc.collect, daemon=True)
    try:
        collector.start()
        collector.join(PARK)
        assert not collector.is_alive()  # the collector never queued behind the holder
        acquired = cancel.publications.acquire(blocking=False)
        if acquired:
            cancel.publications.release()
        assert not acquired and not expired.is_set()  # holder still owns the condition
    finally:
        release.set()
        blocked.join(PARK)
        collector.join(PARK)
    assert _stopped_within(state, PARK)
    assert not expired.is_set()


def test_finalizer_thread_refusal_still_stops_idle_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    """A labelled thread-launch double refuses the deferred stop once while the condition is held."""
    pool = BoundedPool(1, "refusal", map_timeout_s=WINDOW, teardown_timeout_s=PARK)
    assert pool.submit(lambda: 1).result(timeout=PARK) == 1
    state = pool._state
    held, release = threading.Event(), threading.Event()
    calls: list[int] = []

    def holder() -> None:
        with state.condition:
            held.set()
            release.wait(PARK * 6)

    def refuse(fn: Callable[..., Any], args: tuple[Any, ...]) -> int:
        calls.append(1)
        raise RuntimeError("test thread refusal")

    blocked = threading.Thread(target=holder, daemon=True)
    blocked.start()
    try:
        assert held.wait(PARK)
        monkeypatch.setattr(pool_mod, "_thread", SimpleNamespace(start_new_thread=refuse))
        state.finalize()
        assert calls == [1]
        release.set()
        blocked.join(PARK)
        with state.condition:
            assert state.condition.wait_for(lambda: state.count == 0, PARK)
    finally:
        release.set()
        blocked.join(PARK)
        state.stop()


def test_a_thread_starting_under_the_shared_condition_survives_a_finalizer(
    root: Path, posix_values: dict[str, Any], no_collection: None
) -> None:
    """T-STGHANG, the CI hang (runs 47507710733 and 47511092633, `tests/stages/test_pool_reap.py` on Windows 3.12): the
    test thread holds `cancel.publications` and waits in `Thread.start` for a new thread, and the collector runs a
    dropped pool's finalizer inside that new thread before it reports started. The blocking finalizer deadlocked both
    threads. Here the holder waits (bounded) for the new thread's explicit collection instead of its start; automatic
    collection is off (`no_collection`) so only that collection finalizes the dropped pool."""
    state = _drop_a_used_store_in_a_cycle(root, posix_values, "dropped-starting")
    ran = threading.Event()

    def starting() -> None:
        gc.collect()
        ran.set()

    with cancel.publications:
        # `Thread.start` returns once the new thread is running; the target then finalizes under the held condition
        started = threading.Thread(target=starting, daemon=True)
        started.start()
        assert ran.wait(PARK)  # the finalizer returned while this thread still holds the condition
        assert state.stopped  # published without waiting for the condition
    started.join(PARK)
    assert _stopped_within(state, PARK)


def test_quiet_collection_finalizes_dropped_pools_first_and_then_pauses_collection(
    root: Path, posix_values: dict[str, Any]
) -> None:
    """T-SUITEFIX-1129, the remedy: on entry the dropped pool is already stopped (the finalizer ran outside any park)
    and automatic collection is off; on exit it is restored."""
    state = _drop_a_used_store_in_a_cycle(root, posix_values, "dropped-first")
    assert not state.stopped and gc.isenabled()
    with _quiet_collection():
        assert state.stopped and not gc.isenabled()
    assert gc.isenabled()


@pytest.mark.parametrize("path", ["map", "read-ahead", "prefetch"])
def test_an_admitted_unit_never_runs_after_its_window_expired_across_a_drain(
    monkeypatch: pytest.MonkeyPatch,
    root: Path,
    posix_values: dict[str, Any],
    path: str,
    no_collection: None,
) -> None:
    """Review4 F12: the unit is admitted at 100 s behind two holders on one worker; the first holder ends at 102 s
    (the unit's window ended at 101 s), the second ends at once, so the pool drains; the submitter resumes. The expired
    action never runs and its owner fails. On base the stamp is taken outside the pool, so the drain dropped the
    latch: the queue deadline became 103 s and the action ran."""
    modules = {"map": [], "read-ahead": [completion_mod], "prefetch": [layer_mod]}[path]
    clock = _install(monkeypatch, pool_mod, *modules)
    store = None if path == "map" else _store(root, posix_values, f"drain-{path}")
    pool = (
        store.read_pool
        if store is not None
        else BoundedPool(1, "drain", map_timeout_s=WINDOW, teardown_timeout_s=1)
    )
    state = pool._state
    produced = _track(monkeypatch, pool_mod)
    release1, held1, release2, held2 = (threading.Event() for _ in range(4))
    ran: list[object] = []
    outcome: dict[str, object] = {}
    wait = _OwnerWait(clock)

    def action(i: object = None) -> str:
        ran.append(i)
        return "too late"

    def owner() -> None:
        try:
            if path == "map":
                outcome["value"] = pool.map(action, [0])
            elif path == "read-ahead":
                assert store is not None
                outcome["value"] = store.read_ahead("drain read", action, StopClock(5)).value()
            else:
                assert store is not None
                outcome["value"] = list(store.prefetch([0], action))
        except BaseException as exc:  # noqa: BLE001 - the owner's outcome is the assertion
            outcome["error"] = exc

    committed = {
        "map": lambda: produced.is_set() and len(state.jobs) >= 2,
        "read-ahead": lambda: len(state.jobs) >= 2,
        "prefetch": lambda: len(state.jobs) >= 2,
    }[path]
    thread = threading.Thread(target=owner, daemon=True)
    park: _SubmitPark | None = None
    try:
        pool.submit(_hold, held1, release1)  # its start is the last progress, at BASE
        assert held1.wait(PARK)
        pool.submit(_hold, held2, release2)
        park = _SubmitPark(monkeypatch, state)
        park.armed = True
        with monkeypatch.context() as patch:
            patch.setattr(cancel, "wait_due", wait)
            thread.start()
            if _atomic(state, park):
                park.resume.set()  # the admission and the queue entry commit together, at BASE
                with state.condition:
                    _until(state.condition, committed)
            clock.now = BASE + JUMP  # the unit's window ended at BASE + WINDOW
            release1.set()  # the first holder ends (latches), the second starts
            assert held2.wait(PARK)
            release2.set()  # the second ends at once: the pool drains
            with state.condition:
                _until(state.condition, lambda: not state.running and not state.jobs)
            park.resume.set()  # base: the parked submission enters the queue only now
            wait.go.set()
            thread.join(PARK * 2)
            assert not thread.is_alive(), "harness timeout (not a finding): the owner never returned"
        assert park.timeouts == []
        assert ran == []  # 8a6d0610: the action ran once at 102 s
        assert isinstance(outcome.get("error"), StorageError), outcome  # 8a6d0610: returned 'too late'
    finally:
        release1.set()
        release2.set()
        if park is not None:
            park.resume.set()
        clock.real = True
        if store is not None:
            store.close()
        else:
            pool.close()


def test_a_prefetch_producer_never_commits_a_load_after_its_consumer_gave_up(
    monkeypatch: pytest.MonkeyPatch, root: Path, posix_values: dict[str, Any], no_collection: None
) -> None:
    """Review4 F12, real consumer wait: the producer chose to submit load 0 at 100 s; the consumer gives up at its
    101 s cutoff and returns; the producer resumes afterwards. No load commits after the give-up and none runs."""
    clock = _install(
        monkeypatch, pool_mod, layer_mod, cancel
    )  # the consumer's real wait reads the private clock
    store = _store(root, posix_values, "gave-up")
    state = store.read_pool._state
    produced = _track(monkeypatch, layer_mod)
    release, held = threading.Event(), threading.Event()
    ran: list[int] = []
    outcome: dict[str, object] = {}

    def load(i: int) -> str:
        ran.append(i)
        return "too late"

    park = _SubmitPark(monkeypatch, state)

    def consumer() -> None:
        try:
            outcome["value"] = list(store.prefetch([0, 1], load))
        except BaseException as exc:  # noqa: BLE001 - the consumer's outcome is the assertion
            outcome["error"] = exc
        finally:
            park.events.append("returned")

    thread = threading.Thread(target=consumer, daemon=True)
    try:
        store.read_pool.submit(_hold, held, release)  # keeps a committed load queued
        assert held.wait(PARK)
        park.armed = True
        thread.start()
        if _atomic(state, park):
            park.resume.set()
            with state.condition:
                _until(state.condition, lambda: len(state.jobs) >= 1)
        clock.now = BASE + JUMP  # past the consumer's 101 s cutoff: its real wait gives up
        thread.join(PARK * 2)
        assert not thread.is_alive(), "harness timeout (not a finding): the consumer never returned"
        release.set()  # the holder ends at 102 s: the pool drains unless a load is queued
        with state.condition:
            _until(state.condition, lambda: not state.running and not state.jobs)
        park.resume.set()  # base: the parked producer resumes only now
        assert produced.wait(PARK), "harness timeout (not a finding): the producer never ended"
        assert park.timeouts == []
        assert isinstance(outcome.get("error"), StorageError), outcome
        returned = park.events.index("returned")
        assert "commit" not in park.events[returned:], park.events  # 8a6d0610: committed after the give-up
        assert ran == []  # 8a6d0610: load 0 ran once after the consumer returned
    finally:
        release.set()
        park.resume.set()
        clock.real = True
        store.close()


class _ParkedSecondStep:
    """Labelled double of a source: the second `next()` parks until `resume` (bounded), then returns 1."""

    def __init__(self) -> None:
        self.calls, self.parked, self.resume = 0, threading.Event(), threading.Event()

    def __iter__(self) -> _ParkedSecondStep:
        return self

    def __next__(self) -> int:
        self.calls += 1
        if self.calls == 1:
            return 0
        if self.calls == 2:
            self.parked.set()
            self.resume.wait(PARK)
            return 1
        raise StopIteration


def test_a_prefetch_step_that_ends_after_the_give_up_admits_nothing(
    monkeypatch: pytest.MonkeyPatch, root: Path, posix_values: dict[str, Any]
) -> None:
    """SD1 control (passes on base too): load 0 is queued behind a holder and the producer is inside its next step
    when the consumer gives up at 101 s; the step ends in time (at its cutoff), and the producer admits no load."""
    clock = _install(monkeypatch, pool_mod, layer_mod, cancel)
    values = override(override(posix_values, "read.parallel_reads", 1), "read.prefetch_shards", 2)
    store = Storage.open(replace(settings_of(values), map_timeout_s=WINDOW), root, "step-after-give-up")
    state = store.read_pool._state
    produced = _track(monkeypatch, layer_mod)
    release, held = threading.Event(), threading.Event()
    source = _ParkedSecondStep()
    ran: list[int] = []
    outcome: dict[str, Any] = {}
    park = _SubmitPark(monkeypatch, state)
    park.used = True  # log commits only, never park

    def step(i: int) -> int:
        ran.append(i)
        return i

    def consumer() -> None:
        try:
            outcome["value"] = list(store.prefetch(source, step))  # type: ignore[arg-type]  # test double iterator
        except BaseException as exc:  # noqa: BLE001 - the consumer's outcome is the assertion
            outcome["error"] = exc
        finally:
            park.events.append("returned")

    thread = threading.Thread(target=consumer, daemon=True)
    try:
        store.read_pool.submit(_hold, held, release)
        assert held.wait(PARK)
        park.armed = True
        thread.start()
        assert source.parked.wait(PARK), "harness timeout (not a finding)"
        clock.now = BASE + WINDOW  # the consumer's cutoff, and exactly the step's own end (in time)
        thread.join(PARK * 2)
        assert not thread.is_alive(), "harness timeout (not a finding): the consumer never returned"
        source.resume.set()
        release.set()
        assert produced.wait(PARK), "harness timeout (not a finding): the producer never ended"
        assert isinstance(outcome.get("error"), StorageError), outcome
        assert "commit" not in park.events[park.events.index("returned") :], park.events
        assert ran == []
    finally:
        source.resume.set()
        release.set()
        clock.real = True
        store.close()


def test_serial_maps_beside_a_held_worker_retain_no_state_per_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review4 F13: one worker of two stays held; serial one-item maps run on the other with a two-window gap before
    each. Memory attributed to `storage/pool.py` that is retained from map 128 to map 1,024 stays under a fixed
    test-only allowance (8a6d0610 kept one gap per map). Both samples see the same state: every map returned its
    value, the queue is empty and exactly one worker runs."""
    clock = _install(monkeypatch, pool_mod, cancel)  # the owner's real wait reads the private clock
    pool = BoundedPool(2, "retained", map_timeout_s=WINDOW, teardown_timeout_s=1)
    state = pool._state
    release, held = threading.Event(), threading.Event()
    only = tracemalloc.Filter(True, pool_mod.__file__)

    def run(first: int, last: int) -> None:
        for k in range(first, last):
            clock.now += JUMP
            assert pool.map(lambda i: i * 2, [k]) == [k * 2]

    def sample() -> int:
        with state.condition:
            _until(state.condition, lambda: state.running == 1 and not state.jobs)
            assert len(getattr(state, "live", ())) <= len(state.jobs)  # the redesign's queue invariant
        gc.collect()
        return sum(s.size for s in tracemalloc.take_snapshot().filter_traces([only]).statistics("filename"))

    try:
        pool.submit(_hold, held, release)
        assert held.wait(PARK)
        tracemalloc.start()
        try:
            run(0, EARLY)
            early = sample()
            run(EARLY, LATE)
            late = sample()
        finally:
            tracemalloc.stop()
        print(f"retained by storage/pool.py from map {EARLY} to {LATE}: {late - early} bytes")
        assert late - early < ALLOWANCE, late - early
    finally:
        release.set()
        clock.real = True
        pool.close()
