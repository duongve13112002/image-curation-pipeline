"""T-MAPTO fix round 1 of review 5 (F14, F15, F16 and the sites of the F14 class found by the site audit).

A cutoff check must sit at the last point before the act it guards: a prefetch producer that stalls past its phase's
cutoff is refused in the section that would replace that phase (step entry F14, the awaiting entry, the handoff
publication, the room entry); a read-ahead action rechecks its ticket after the lease wait (F15); a failed queue
append or take leaves the pool consistent and every future settled (F16). The private clock, the lock gate, the owner
wait, the lease park, the failing deques and the thread hook are labelled test doubles: they impose an ordering or a
fault, they are not live evidence. A harness timeout is asserted on its own and is never the failure being tested."""

from __future__ import annotations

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

    def __exit__(self, *exc: object) -> None:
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
    real_start = layer_mod._thread.start_new_thread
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
        record = store.read_ahead("late lease", lambda: ran.append("ran") or "too late", StopClock(5))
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


@pytest.mark.parametrize("fault", ["jobs append", "live append", "take"])
def test_a_failed_admission_or_take_leaves_the_pool_consistent_and_settles_its_future(
    monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Review F16: a `MemoryError` in either queue append of an admission, or in the worker's take, never leaves a
    ticket in `live` without its job, never kills the next worker on the FIFO invariant, and settles every future of an
    admitted unit. On `dfc0ba67` (`live` appended first) a failed `jobs` append or take killed the worker with its
    future pending; the `live append` case covers the rollback of the other order."""
    pool = BoundedPool(1, "fault", map_timeout_s=60, teardown_timeout_s=1)
    state = pool._state
    release, held = threading.Event(), threading.Event()
    try:
        if fault != "take":
            pool.submit(lambda: held.set() or release.wait(PARK))  # busy worker: a job stays queued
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
                    raise MemoryError("injected take failure")
                return real_renew(workers)

            monkeypatch.setattr(pool_mod._Workers, "renew", renew)
            first = pool.enqueue(Ticket("first"), lambda: "first")
            wait_futures([first], timeout=PARK)
            assert first.done()  # dfc0ba67: pending, its worker died in the take
            assert isinstance(first.exception(), BaseException)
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
