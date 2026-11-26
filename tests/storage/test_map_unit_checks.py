"""T-MAPTO fix round 1 of review 5 (F14, F15, F16 and the sites of the F14 class found by the site audit).

A cutoff check must sit at the last point before the act it guards: a prefetch producer that stalls past its phase's
cutoff is refused in the section that would replace that phase (step entry F14, the awaiting entry, the handoff
publication, the room entry); a read-ahead action rechecks its ticket after the lease wait (F15); a failed queue
append or take leaves the pool consistent and every future settled (F16). The private clock, the lock gate, the owner
wait, the lease park, the failing deques and the thread hook are labelled test doubles: they impose an ordering or a
fault, they are not live evidence. A harness timeout is asserted on its own and is never the failure being tested."""

from __future__ import annotations

import _thread
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import wait as wait_futures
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
from curation.storage.pool import BoundedPool, Ticket
from storage_helpers import override, settings_of

BASE = 100.0  # test-only private-clock start
WINDOW = 1.0  # test-only unit window
JUMP = 2.0  # test-only private-clock advance: twice the window
PARK = 5.0  # test-only wall bound of every harness wait


def _record(log: list[Any], item: Any, result: Any) -> Any:
    """Append `item` to `log`, then return `result` (a typed stand-in for `log.append(item) or result`)."""
    log.append(item)
    return result


def _hold(held: threading.Event, release: threading.Event) -> bool:
    """Signal `held`, then wait for `release` (a typed stand-in for `held.set() or release.wait(PARK)`)."""
    held.set()
    return release.wait(PARK)


class _Clock:
    """Labelled double of the `time` module: `monotonic` is a private clock only the test advances (the real clock
    once `real` is set, for teardown); every other attribute is the real module's."""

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


def _until(ready: Callable[[], bool], what: str) -> None:
    limit = time.monotonic() + PARK
    while not ready():
        assert time.monotonic() < limit, f"harness timeout (not a finding): {what}"
        time.sleep(0.005)


class _Gate:
    """Labelled double of `cancel.publications` (the same lock underneath): counts the producer thread's section
    entries per calling function and parks the producer at the entry `park_at` (function name, ordinal) until
    `resume`, bounded. The pool keeps the real condition it captured at construction."""

    def __init__(self, real: threading.Condition, park_at: tuple[str, int]) -> None:
        self.real, self.park_at = real, park_at
        self.producer: int | None = None
        self.counts: dict[str, int] = {}
        self.total = 0
        self.parked_total: int | None = None
        self.parked, self.resume = threading.Event(), threading.Event()
        self.timeouts: list[str] = []

    def __enter__(self) -> bool:
        if threading.get_ident() == self.producer:
            name = sys._getframe(1).f_code.co_name
            self.counts[name] = self.counts.get(name, 0) + 1
            self.total += 1
            if (name, self.counts[name]) == self.park_at:
                self.parked_total = self.total
                self.parked.set()
                if not self.resume.wait(PARK):
                    self.timeouts.append("producer park")
        return self.real.__enter__()

    def __exit__(self, *exc: Any) -> None:
        self.real.__exit__(*exc)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.real, name)


class _ConsumerWait:
    """Labelled double of `cancel.wait_due` on the private clock: until `go` the consumer is parked (it releases the
    condition and re-waits, never re-reads its state: a delayed wake), except that each `allow` lets one wait return
    so the consumer takes a ready value; after `go` it gives up once its bound is due."""

    def __init__(self, clock: _Clock) -> None:
        self.clock, self.go, self.allow = clock, threading.Event(), 0

    def __call__(self, condition: Any, cutoff: float | None, **kwargs: Any) -> bool:
        limit = time.monotonic() + PARK * 2
        parked = False
        while not self.go.is_set() and not self.allow and time.monotonic() < limit:
            parked = True
            condition.wait(0.01)
        if self.allow:
            self.allow -= 1
            return True
        if parked:  # the delayed wake itself: like the real wait, the caller re-reads its state and its bound
            return True
        if cutoff is not None and self.clock.monotonic() >= cutoff:
            return False
        condition.wait(0.01)
        return True


def _store(root: Path, posix_values: dict[str, Any], name: str) -> Storage:
    values = override(override(posix_values, "read.parallel_reads", 1), "read.prefetch_shards", 1)
    return Storage.open(replace(settings_of(values), map_timeout_s=WINDOW), root, name)


# (section to park the producer at, values the consumer may hold before the refusal). Producer sections, counted per
# function: `step` 1-2 the `iter` step, `step` 3 the first `next` entry; `produce` 1 the registration of load 0,
# 2 the wait for the head, 3 the head's publication, 4 the wait for room once the consumer holds load 0.
SITES = {
    "F14 step entry": (("step", 3), []),
    "awaiting entry": (("produce", 2), []),
    "handoff publication": (("produce", 3), []),
    "room entry": (("produce", 4), [0]),
}


@pytest.mark.parametrize("site", sorted(SITES))
def test_a_prefetch_producer_stalled_past_its_phase_cutoff_is_refused_at_its_next_section(
    monkeypatch: pytest.MonkeyPatch, root: Path, posix_values: dict[str, Any], site: str
) -> None:
    """The producer's current phase ends at 100 s (cutoff 101 s); it stalls before its next section and enters it at
    102 s, while the consumer has not woken. The section that would replace the phase (or publish the head) refuses:
    the consumer gets `Unsettled` and no value delivered after the stall. On `dfc0ba67` the section replaced the
    expired cutoff with a fresh one and the consumer received every value."""
    park_at, expected = SITES[site]
    clock = _install(monkeypatch, pool_mod, layer_mod)
    store = _store(root, posix_values, f"stall-{park_at[0]}-{park_at[1]}")
    state = store.read_pool._state
    gate = _Gate(cancel.publications, park_at)
    real_start: Callable[..., int] = _thread.start_new_thread  # the module `layer` imports as `_thread`
    produced = threading.Event()

    def start(fn: Callable[..., Any], args: tuple[Any, ...]) -> int:
        if getattr(fn, "__name__", "") != "produce":
            return real_start(fn, args)

        def run() -> None:
            gate.producer = threading.get_ident()
            try:
                fn(*args)
            finally:
                produced.set()

        return real_start(run, ())

    ran: list[int] = []
    values: list[int] = []
    outcome: dict[str, object] = {}
    wait = _ConsumerWait(clock)

    def load(i: int) -> int:
        ran.append(i)
        return i

    def consumer() -> None:
        try:
            for value in store.prefetch([0, 1], load):
                values.append(value)
        except BaseException as exc:  # noqa: BLE001 - the consumer's outcome is the assertion
            outcome["error"] = exc

    thread = threading.Thread(target=consumer, daemon=True)
    try:
        monkeypatch.setattr(layer_mod, "_thread", SimpleNamespace(start_new_thread=start))
        monkeypatch.setattr(cancel, "publications", gate)
        monkeypatch.setattr(cancel, "wait_due", wait)
        thread.start()
        assert gate.parked.wait(PARK), "harness timeout (not a finding): no producer park"
        if expected:  # the consumer takes load 0 now, before the producer's room section (no room wait yet)
            wait.allow = 1
            _until(lambda: values == expected, "the consumer never took load 0")
        # every load committed so far has run and sealed at 100 s
        _until(lambda: not state.running and not state.jobs, "the pool never went idle")
        clock.now = BASE + JUMP  # the producer resumes at 102 s, past its phase cutoff (101 s)
        gate.resume.set()
        parked = gate.parked_total
        assert parked is not None
        _until(lambda: gate.total > parked or produced.is_set(), "the parked section never ended")
        wait.go.set()
        thread.join(PARK * 2)
        assert not thread.is_alive(), "harness timeout (not a finding): the consumer never returned"
        assert gate.timeouts == []
        assert values == expected  # dfc0ba67: the consumer received [0, 1]
        assert isinstance(outcome.get("error"), StorageError), outcome  # dfc0ba67: no error
        if site == "F14 step entry":
            assert ran == []  # dfc0ba67: load 0 ran at 102 s (review F14)
    finally:
        gate.resume.set()
        wait.go.set()
        clock.real = True
        thread.join(PARK)
        monkeypatch.setattr(cancel, "publications", gate.real)
        store.close()


class _RoomGate(_Gate):
    """Labelled double: `_Gate` whose producer-thread `wait` (the room wait) is a delayed wake. It releases the
    condition and re-waits until `resume`, bounded, and sets `in_room` on the first call."""

    def __init__(self, real: threading.Condition) -> None:
        super().__init__(real, ("never", 1))
        self.in_room = threading.Event()

    def wait(self, timeout: float | None = None) -> bool:
        if threading.get_ident() != self.producer or self.resume.is_set():
            return self.real.wait(timeout)
        self.in_room.set()
        limit = time.monotonic() + PARK
        while not self.resume.is_set():
            if time.monotonic() >= limit:
                self.timeouts.append("room park")
                break
            self.real.wait(0.01)
        return True


def test_a_second_take_in_one_room_wait_never_restarts_the_producer_phase(
    monkeypatch: pytest.MonkeyPatch, root: Path, posix_values: dict[str, Any]
) -> None:
    """Review F18: depth 2, window 1 s. The producer holds two values and parks in its room wait. The consumer takes
    one at 100 s, which starts the producer's phase (cutoff 101 s), and another at 102 s. The producer resumes at
    102 s and is refused: the consumer gets the two values and then `Unsettled`, and load 2 never runs. On `c86b7dd3`
    the second take re-stamped the phase start at 102 s, so load 2 ran and was delivered."""
    clock = _install(monkeypatch, pool_mod, layer_mod)
    values_in = override(override(posix_values, "read.parallel_reads", 1), "read.prefetch_shards", 2)
    store = Storage.open(replace(settings_of(values_in), map_timeout_s=WINDOW), root, "room-retake")
    gate = _RoomGate(cancel.publications)
    real_start: Callable[..., int] = _thread.start_new_thread  # the module `layer` imports as `_thread`
    produced, first_load, second_take = threading.Event(), threading.Event(), threading.Event()

    def start(fn: Callable[..., Any], args: tuple[Any, ...]) -> int:
        if getattr(fn, "__name__", "") != "produce":
            return real_start(fn, args)

        def run() -> None:
            gate.producer = threading.get_ident()
            try:
                fn(*args)
            finally:
                produced.set()

        return real_start(run, ())

    ran: list[int] = []
    values: list[int] = []
    outcome: dict[str, object] = {}
    wait = _ConsumerWait(clock)

    def load(i: int) -> int:
        if i == 0 and not first_load.wait(PARK):  # the consumer is in its wait before any value exists
            gate.timeouts.append("first load")
        ran.append(i)
        return i

    def consumer() -> None:
        try:
            for value in store.prefetch([0, 1, 2, 3], load):
                values.append(value)
                if value == 0 and not second_take.wait(PARK):  # consumer think time between the two takes
                    gate.timeouts.append("second take")
        except BaseException as exc:  # noqa: BLE001 - the consumer's outcome is the assertion
            outcome["error"] = exc

    thread = threading.Thread(target=consumer, daemon=True)
    try:
        monkeypatch.setattr(layer_mod, "_thread", SimpleNamespace(start_new_thread=start))
        monkeypatch.setattr(cancel, "publications", gate)
        monkeypatch.setattr(cancel, "wait_due", wait)
        thread.start()
        first_load.set()
        assert gate.in_room.wait(PARK), "harness timeout (not a finding): the producer never waited for room"
        wait.allow = 1  # take load 0 at 100 s: the producer's phase starts (cutoff 101 s)
        _until(lambda: values == [0], "the consumer never took load 0")
        clock.now = BASE + JUMP
        second_take.set()  # take load 1 at 102 s, the producer still parked in the same room wait
        _until(lambda: values == [0, 1], "the consumer never took load 1")
        gate.resume.set()  # the producer leaves the room wait at 102 s, past its 101 s cutoff
        _until(lambda: produced.is_set() or len(ran) > 2, "the producer neither ended nor loaded again")
        wait.go.set()
        thread.join(PARK * 2)
        assert not thread.is_alive(), "harness timeout (not a finding): the consumer never returned"
        assert gate.timeouts == []
        assert values == [0, 1]  # c86b7dd3: [0, 1, 2, 3]
        assert ran == [0, 1]  # c86b7dd3: load 2 ran at 102 s
        assert isinstance(outcome.get("error"), StorageError), outcome
    finally:
        first_load.set()
        second_take.set()
        gate.resume.set()
        wait.go.set()
        clock.real = True
        thread.join(PARK)
        monkeypatch.setattr(cancel, "publications", gate.real)
        store.close()


class _JudgingWait(_ConsumerWait):
    """`_ConsumerWait` that counts its calls after `go`, so the test knows the consumer judged its bound."""

    def __init__(self, clock: _Clock) -> None:
        super().__init__(clock)
        self.judged = 0

    def __call__(self, condition: Any, cutoff: float | None, **kwargs: Any) -> bool:
        result = super().__call__(condition, cutoff, **kwargs)
        if self.go.is_set():
            self.judged += 1
        return result


def test_a_take_while_the_producer_awaits_its_head_never_bounds_the_consumer(
    monkeypatch: pytest.MonkeyPatch, root: Path, posix_values: dict[str, Any]
) -> None:
    """The `room` part of the F18 guard (mutant M2 of round 2): a take while the producer awaits its head is not the
    end of a room wait, so it starts no producer phase. One read worker: load 0 runs and is handed over at 100 s, then
    a foreign job holds the worker. The consumer takes load 0 at 100.5 s. The job ends at 100.8 s, so load 1 starts
    then (fixed deadline 101.8 s). The consumer judges its bound at 101.6 s, and load 1 seals in its window at
    101.6 s. Both values are delivered and nothing is refused. With the take stamping the phase (M2), the consumer
    gave up at the 101.5 s cutoff."""
    clock = _install(monkeypatch, pool_mod, layer_mod)
    values_in = override(override(posix_values, "read.parallel_reads", 1), "read.prefetch_shards", 2)
    store = Storage.open(replace(settings_of(values_in), map_timeout_s=WINDOW), root, "await-take")
    gate = _Gate(cancel.publications, ("produce", 2))  # parked before load 1's registration
    real_start: Callable[..., int] = _thread.start_new_thread  # the module `layer` imports as `_thread`
    started, release, foreign = threading.Event(), threading.Event(), threading.Event()

    def start(fn: Callable[..., Any], args: tuple[Any, ...]) -> int:
        if getattr(fn, "__name__", "") != "produce":
            return real_start(fn, args)

        def run() -> None:
            gate.producer = threading.get_ident()
            fn(*args)

        return real_start(run, ())

    values: list[int] = []
    outcome: dict[str, object] = {}
    wait = _JudgingWait(clock)

    def load(i: int) -> int:
        if i == 1:
            started.set()
            if not release.wait(PARK):
                gate.timeouts.append("load 1")
        return i

    def consumer() -> None:
        try:
            for value in store.prefetch([0, 1], load):
                values.append(value)
        except BaseException as exc:  # noqa: BLE001 - the consumer's outcome is the assertion
            outcome["error"] = exc

    thread = threading.Thread(target=consumer, daemon=True)
    try:
        monkeypatch.setattr(layer_mod, "_thread", SimpleNamespace(start_new_thread=start))
        monkeypatch.setattr(cancel, "publications", gate)
        monkeypatch.setattr(cancel, "wait_due", wait)
        thread.start()
        assert gate.parked.wait(PARK), "harness timeout (not a finding): no producer park"
        store.read_pool.submit(lambda: foreign.wait(PARK))  # queued behind load 0, ahead of load 1
        gate.resume.set()
        # sections 3-5: the wait for head 0, its handoff, the wait for head 1 (the producer awaits its head)
        _until(lambda: gate.counts.get("produce", 0) >= 5, "the producer never awaited load 1")
        clock.now = BASE + 0.5
        wait.allow = 1  # the take at 100.5 s while the producer awaits head 1
        _until(lambda: values == [0], "the consumer never took load 0")
        clock.now = BASE + 0.8
        foreign.set()  # the worker's job ends at 100.8 s: load 1 starts then, deadline 101.8 s
        assert started.wait(PARK), "harness timeout (not a finding): load 1 never started"
        clock.now = BASE + 1.6
        wait.go.set()
        _until(lambda: wait.judged >= 2 or not thread.is_alive(), "the consumer never judged its bound")
        release.set()  # load 1 seals at 101.6 s, inside its window
        thread.join(PARK * 2)
        assert not thread.is_alive(), "harness timeout (not a finding): the consumer never returned"
        assert gate.timeouts == []
        assert "error" not in outcome, outcome  # M2: `Unsettled` at the 101.5 s cutoff of the take's stamp
        assert values == [0, 1]
    finally:
        foreign.set()
        release.set()
        gate.resume.set()
        wait.go.set()
        clock.real = True
        thread.join(PARK)
        monkeypatch.setattr(cancel, "publications", gate.real)
        store.close()


def test_a_read_ahead_action_whose_lease_entry_comes_after_its_cutoff_never_runs(
    monkeypatch: pytest.MonkeyPatch, root: Path, posix_values: dict[str, Any]
) -> None:
    """Review F15: the read is taken and its entry checked at 100 s (fixed cutoff 101 s); its lease entry is delayed
    to 102 s. The action never runs and the owner fails. On `dfc0ba67` the action ran at 102 s."""
    clock = _install(monkeypatch, pool_mod, completion_mod, layer_mod)
    store = _store(root, posix_values, "lease-late")
    state = store.read_pool._state
    parked, resume = threading.Event(), threading.Event()
    timeouts: list[str] = []
    real_lease = Storage.lease

    def lease(self: Storage) -> Any:
        if threading.current_thread().name.startswith("storage-read") and not parked.is_set():
            parked.set()
            if not resume.wait(PARK):
                timeouts.append("lease park")
        return real_lease(self)

    ran: list[str] = []
    try:
        monkeypatch.setattr(Storage, "lease", lease)
        record = store.read_ahead("late lease", lambda: _record(ran, "ran", "too late"), StopClock(5))
        assert parked.wait(PARK), "harness timeout (not a finding): the read never reached its lease"
        clock.now = BASE + JUMP
        resume.set()
        _until(lambda: not state.running and not state.jobs, "the pool never went idle")
        assert timeouts == []
        assert ran == []  # dfc0ba67: the action ran at 102 s
        with pytest.raises(StorageError):
            record.value()
    finally:
        resume.set()
        clock.real = True
        store.close()


class _FailingDeque(deque):  # type: ignore[type-arg]
    """Labelled double of one pool deque (`jobs` or `live`): its first append raises `MemoryError`."""

    def __init__(self) -> None:
        super().__init__()
        self.failed = False

    def append(self, item: Any) -> None:
        if not self.failed:
            self.failed = True
            raise MemoryError("injected append failure")
        super().append(item)


class _Opaque(Exception):
    """Labelled double: a take failure whose `__class__` lookup raises, as `isinstance` reads it during conversion."""

    @property  # type: ignore[misc]
    def __class__(self) -> type:
        raise RuntimeError("injected __class__ failure")


FAULTS = ["jobs append", "live append", "take", "take opaque", "take opaque, no record"]


@pytest.mark.parametrize("fault", FAULTS)
def test_a_failed_admission_or_take_leaves_the_pool_consistent_and_settles_its_future(
    monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Review F16: a `MemoryError` in either queue append of an admission, or in the worker's take, never leaves a
    ticket in `live` without its job, never kills the next worker on the FIFO invariant, and settles every future of an
    admitted unit. On `dfc0ba67` (`live` appended first) a failed `jobs` append or take killed the worker with its
    future pending; the `live append` case covers the rollback of the other order. Review F19 (`take opaque`): a take
    failure whose diagnostic conversion itself raises still settles its future with a trusted failure and keeps the
    worker; on `c86b7dd3` the future stayed pending and the worker exited."""
    pool = BoundedPool(1, "fault", map_timeout_s=60, teardown_timeout_s=1)
    state = pool._state
    release, held = threading.Event(), threading.Event()
    try:
        if not fault.startswith("take"):
            pool.submit(lambda: _hold(held, release))  # busy worker: a job stays queued
            assert held.wait(PARK)
            with state.condition:
                setattr(state, fault.split()[0], _FailingDeque())
            with pytest.raises(MemoryError):
                pool.enqueue(Ticket("first"), lambda: "first")
            with state.condition:  # no partial admission: neither the job nor its ticket is left behind
                assert (len(state.jobs), len(state.live)) == (0, 0)  # dfc0ba67 (`jobs append`): (0, 1)
            release.set()
        else:
            real_renew = pool_mod._Workers.renew
            failed = [False]

            def renew(workers: Any) -> float:
                if not failed[0] and threading.current_thread().name.startswith("fault"):
                    failed[0] = True
                    opaque = fault.startswith("take opaque")
                    raise _Opaque() if opaque else MemoryError("injected take failure")
                return real_renew(workers)

            def unrecorded(exc: BaseException, preserve: tuple[type[Exception], ...] = ()) -> BaseException:
                raise RuntimeError("injected record failure")  # labelled double: the trusted record fails too

            monkeypatch.setattr(pool_mod._Workers, "renew", renew)
            if fault == "take opaque, no record":
                monkeypatch.setattr(pool_mod, "reserved_failure", unrecorded)
            first = pool.enqueue(Ticket("first"), lambda: "first")
            wait_futures([first], timeout=PARK)
            # dfc0ba67: pending, its worker died in the take (c86b7dd3 too for both `take opaque` cases)
            assert first.done()
            assert type(first.exception()) is StorageError
        second = pool.enqueue(Ticket("second"), lambda: "second")
        wait_futures([second], timeout=PARK)
        assert second.done()  # dfc0ba67: pending, the worker died on the FIFO assertion
        assert second.result() == "second"
        _until(lambda: not state.running, "the worker never ended its job")
        with state.condition:
            assert (len(state.live), len(state.jobs), state.count) == (0, 0, 1)
    finally:
        release.set()
        pool.close()


def test_a_cancelled_unit_whose_take_fails_never_runs_its_diagnostic_before_the_next_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review F20: a take failure of a future cancelled while queued is never converted. On `6edff06d` the
    conversion ran first: a `__class__` lookup that waits held the only worker, so the next queued job stayed pending
    behind a job nobody wanted."""
    pool = BoundedPool(1, "fault", map_timeout_s=60, teardown_timeout_s=1)
    state = pool._state
    release, held, entered, gate = (threading.Event() for _ in range(4))

    class _Waiting(Exception):
        """Labelled double: a take failure whose `__class__` lookup waits, as `isinstance` reads it."""

        @property  # type: ignore[misc]
        def __class__(self) -> type:
            entered.set()
            gate.wait(PARK)
            return Exception

    first_ticket = Ticket("first")
    real_renew = pool_mod._Workers.renew

    def renew(workers: Any) -> float:
        # the take of `first`: its job left the queue, its ticket is still the live head
        taking = workers.live and workers.live[0] is first_ticket
        if taking and all(job[2] is not first_ticket for job in workers.jobs):
            raise _Waiting()
        return real_renew(workers)

    try:
        pool.submit(lambda: _hold(held, release))  # busy worker: both jobs stay queued
        assert held.wait(PARK)
        first = pool.enqueue(first_ticket, lambda: "first")
        assert first.cancel()
        second = pool.enqueue(Ticket("second"), lambda: "second")
        monkeypatch.setattr(pool_mod._Workers, "renew", renew)
        release.set()
        wait_futures([second], timeout=1.0)
        assert second.done()  # 6edff06d: pending, the worker waits in the cancelled job's diagnostic
        assert second.result() == "second"
        assert not entered.is_set()
        _until(lambda: not state.running, "the worker never ended its job")
        with state.condition:
            assert (len(state.live), len(state.jobs), first_ticket.started) == (0, 0, None)
            assert first_ticket.expired is not None  # the failed take still refuses its unit for good
    finally:
        gate.set()
        release.set()
        pool.close()


def _waiting(entered: threading.Event, gate: threading.Event) -> BaseException:
    """Labelled double: a failure whose rendering (`str`, run by the conversion) waits for `gate`. T-FAILCONV: the
    conversion no longer reads `__class__` (review 9 F24), so the hold moved from that lookup to `__str__`."""

    class _Slow(Exception):
        def __str__(self) -> str:
            entered.set()
            gate.wait(PARK)
            return "slow diagnostic"

    return _Slow("slow diagnostic")


def _hold_conversion(
    entered: threading.Event, gate: threading.Event, release: threading.Event
) -> Callable[[threading.Event], bool]:
    """While the failure's conversion waits, free the busy worker; report whether a later unit started meanwhile."""

    def watch(later: threading.Event) -> bool:
        assert entered.wait(PARK), "harness timeout (not a finding): the conversion never started"
        release.set()
        try:
            return later.wait(0.5)  # a later unit that starts does so at once: the worker is free
        finally:
            gate.set()

    return watch


@pytest.mark.parametrize("site", ["unit failure", "source failure"])
def test_a_map_failure_cancels_the_later_units_before_its_diagnostic(site: str) -> None:
    """QA follow-up of review F20 (W11 `complete`, W13 the producer handler): once a unit or the source has failed,
    no later unit starts, even while a slow diagnostic converts. Before the fix the conversion came first, so a freed
    worker took the queued later index and ran it."""
    entered, gate, release, ready, later = (threading.Event() for _ in range(5))
    unit = site == "unit failure"
    pool = BoundedPool(2 if unit else 1, "fault", map_timeout_s=60, teardown_timeout_s=1)
    outcome: dict[str, BaseException] = {}

    def source() -> Any:
        yield from (0, 1, 2) if unit else (0, 1)
        ready.set()
        if not unit:
            raise _waiting(entered, gate)

    def fn(i: int) -> int:
        if unit and i == 0:
            ready.wait(PARK)  # every index is registered before index 0 fails
            raise _waiting(entered, gate)
        if i == (2 if unit else 1):
            later.set()
        else:
            release.wait(PARK)
        return i

    def run() -> None:
        try:
            pool.map(fn, source())
        except BaseException as exc:  # noqa: BLE001 - the map's outcome is the assertion
            outcome["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    try:
        thread.start()
        started = _hold_conversion(entered, gate, release)(later)
        thread.join(PARK * 2)
        assert not thread.is_alive(), "harness timeout (not a finding): the map never returned"
        assert not started  # before the fix: the later index ran while the diagnostic converted
        assert "error" in outcome
        # a cancelled index never outranks the failure
        assert type(outcome["error"]) is not pool_mod.Unsettled
    finally:
        gate.set()
        release.set()
        ready.set()
        thread.join(PARK)
        pool.close()


def test_a_prefetch_source_failure_cancels_its_queued_loads_before_its_diagnostic(
    root: Path, posix_values: dict[str, Any]
) -> None:
    """QA follow-up of review F20 (W12): the producer's failure cancels its queued loads before the slow conversion.
    One read worker, depth 3: load 0 holds the worker, load 1 is queued, then the source fails. Before the fix the
    freed worker took load 1 and loaded it while the diagnostic converted."""
    values_in = override(override(posix_values, "read.parallel_reads", 1), "read.prefetch_shards", 3)
    store = Storage.open(replace(settings_of(values_in), map_timeout_s=60), root, "slow-diagnostic")
    entered, gate, release, later = (threading.Event() for _ in range(4))
    outcome: dict[str, BaseException] = {}

    def source() -> Any:
        yield from (0, 1)
        raise _waiting(entered, gate)

    def load(i: int) -> int:
        if i == 1:
            later.set()
        else:
            release.wait(PARK)
        return i

    def consumer() -> None:
        try:
            list(store.prefetch(source(), load))
        except BaseException as exc:  # noqa: BLE001 - the consumer's outcome is the assertion
            outcome["error"] = exc

    thread = threading.Thread(target=consumer, daemon=True)
    try:
        thread.start()
        started = _hold_conversion(entered, gate, release)(later)
        thread.join(PARK * 2)
        assert not thread.is_alive(), "harness timeout (not a finding): the consumer never returned"
        assert not started  # before the fix: load 1 ran while the diagnostic converted
        assert "error" in outcome
    finally:
        gate.set()
        release.set()
        thread.join(PARK)
        store.close()


@pytest.mark.parametrize("site", ["unit failure", "source failure"])
def test_a_map_failure_whose_diagnostic_raises_still_fails_the_map(site: str) -> None:
    """Review F22 (X2 `complete`, X3 the producer handler): a received failure whose conversion raises still fails
    the map with a trusted failure. On `8913f6e3` the source case returned the partial `[0]` (index 0 held, index 1
    queued and cancelled), and the unit case lost the failure: its callback died before the bookkeeping, so the map
    raised `Unsettled` at the unit cutoff."""
    unit = site == "unit failure"
    raised = threading.Event()
    pool = BoundedPool(1, "fault", map_timeout_s=3, teardown_timeout_s=1)

    def source() -> Any:
        yield from (0,) if unit else (0, 1)
        if not unit:
            raised.set()
            raise _Opaque()

    def fn(i: int) -> int:
        if unit:
            raise _Opaque()
        raised.wait(PARK)  # index 0 holds the only worker until the source fails
        time.sleep(0.2)  # the producer handler cancels the queued index 1 meanwhile
        return i

    try:
        with pytest.raises(StorageError) as caught:
            pool.map(fn, source())  # 8913f6e3 (source failure): returned [0]
        assert type(caught.value) is StorageError  # 8913f6e3 (unit failure): `Unsettled` at the cutoff
    finally:
        raised.set()
        pool.close()


class _Retraced(Exception):
    """Labelled double: a received failure whose `with_traceback` override raises."""

    def with_traceback(self, tb: Any) -> Any:
        raise ValueError("injected with_traceback failure")


def test_an_inline_nested_map_reraises_the_received_failure_itself() -> None:
    """Review F22 class (X4): a nested map on a worker re-raises its unit's failure through the `BaseException`
    descriptor, never a received override. On `8913f6e3` the override's `ValueError` replaced the failure."""
    pool = BoundedPool(1, "fault", map_timeout_s=60, teardown_timeout_s=1)

    def fn(i: int) -> int:
        raise _Retraced("nested")

    try:
        future = pool.submit(lambda: pool.map(fn, [0]))
        wait_futures([future], timeout=PARK)
        assert type(future.exception()) is _Retraced  # 8913f6e3: ValueError
    finally:
        pool.close()


def test_a_prefetch_failure_whose_diagnostic_raises_still_fails_the_consumer(
    root: Path, posix_values: dict[str, Any]
) -> None:
    """Review F22 class (X5): a source failure whose conversion raises fails the consumer with a trusted failure.
    On `8913f6e3` the outer handler converted the getter's own error, so the consumer saw its `RuntimeError`."""
    store = Storage.open(replace(settings_of(posix_values), map_timeout_s=60), root, "opaque-source")

    def source() -> Any:
        yield 0
        raise _Opaque()

    try:
        with pytest.raises(StorageError) as caught:
            list(store.prefetch(source(), lambda i: i))
        assert "injected __class__ failure" not in str(caught.value)
    finally:
        store.close()


def test_every_orphan_is_closed_when_a_close_failure_diagnostic_raises(
    root: Path, posix_values: dict[str, Any]
) -> None:
    """Review F22 class (X6, X7): an orphan whose `close()` failure cannot be converted never stops the release of
    the other orphans, and the consumer gets a trusted release failure. On `8913f6e3` the loop ended at the first
    such failure, so the other orphan stayed open."""
    values_in = override(override(posix_values, "read.parallel_reads", 1), "read.prefetch_shards", 3)
    store = Storage.open(replace(settings_of(values_in), map_timeout_s=60), root, "opaque-close")
    loaded: list[int] = []
    closed: list[int] = []

    class _Value:
        def __init__(self, i: int) -> None:
            self.i = i

        def close(self) -> None:
            closed.append(self.i)
            raise _Opaque()

    def load(i: int) -> _Value:
        loaded.append(i)
        return _Value(i)

    try:
        stream = store.prefetch([0, 1, 2], load)
        assert next(stream).i == 0
        _until(lambda: len(loaded) == 3, "the loads never ran")
        with pytest.raises(StorageError) as caught:
            stream.close()
        assert sorted(closed) == [1, 2]  # 8913f6e3: one orphan closed
        assert "injected __class__ failure" not in str(caught.value)
    finally:
        store.close()


def test_a_read_ahead_failure_whose_diagnostic_raises_is_sealed(
    root: Path, posix_values: dict[str, Any]
) -> None:
    """Review F22 class (X8): `Completion.fail` seals a trusted failure even when the received failure cannot be
    converted. On `8913f6e3` the record never sealed and `value()` raised `Unsettled` at the cutoff."""
    store = Storage.open(replace(settings_of(posix_values), map_timeout_s=3), root, "opaque-read")

    def action() -> int:
        raise _Opaque()

    try:
        record = store.read_ahead("opaque read", action, StopClock(5))
        with pytest.raises(StorageError) as caught:
            record.value()
        assert type(caught.value) is StorageError  # 8913f6e3: `Unsettled`
    finally:
        store.close()
