"""T-MAPTO fix round 1 (review F1-F5 of `8fcc296a`): each unit owns its `storage.map_timeout_s` deadline.

A queued unit's window starts at its own admission and only an actual worker start or end extends it (F1); a blocked
prefetch head load is bounded from its own start, whatever later loads or source steps do (F2); `iter()` and each
`next()` of an ordered map's source own a window, and an overrun step is refused even when the owner wakes after it
(F3); a read-ahead result sealed after its deadline is refused when observed (F4); the prefetch consumer and release
waits end at the first recorded stop plus `runtime.teardown_timeout_s` (F5). The clock and wait doubles below are
labelled test doubles: they impose an ordering, they are not live evidence."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation import cancel
from curation.storage import Storage
from curation.storage import completion as completion_mod
from curation.storage import pool as pool_mod
from curation.storage.completion import Completion, StopClock
from curation.storage.pool import BoundedPool, Unsettled
from storage_helpers import override, settings_of

WINDOW = 0.5  # test-only unit window of the timed cases
SLACK = 0.3  # test-only scheduling allowance on top of a cutoff
HOLD = 30  # test-only: an event wait that only `release.set()` ends


def _clock(monkeypatch: pytest.MonkeyPatch, module: Any) -> SimpleNamespace:
    """Labelled double: a private monotonic clock of `module` that only the test advances."""
    clock = SimpleNamespace(now=time.monotonic())
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock.now))
    return clock


def _park_until_settled(pool: BoundedPool) -> Any:
    """Labelled double of `cancel.wait_due`: the owner sleeps until the map's state is all published."""

    def park(condition: threading.Condition, cutoff: float | None, **_: object) -> bool:
        assert condition.wait_for(lambda: not pool._state.borrows, 5)
        return True

    return park


def _hold(held: threading.Event, release: threading.Event) -> None:
    held.set()
    release.wait(HOLD)


# ---- F1: submissions are no progress -----------------------------------------------------------------------------


def test_a_submission_never_moves_the_pool_progress_clock() -> None:
    pool = BoundedPool(1, "progress", map_timeout_s=WINDOW, teardown_timeout_s=5)
    release, held = threading.Event(), threading.Event()
    try:
        pool.submit(_hold, held, release)
        assert held.wait(5)
        before = pool.progress()
        time.sleep(0.01)
        pool.submit(lambda: None)  # queued behind the held worker: nothing started or ended
        assert pool.progress() == before
    finally:
        release.set()
        pool.close()


def test_unrelated_submissions_never_keep_a_starved_queued_map_alive() -> None:
    pool = BoundedPool(1, "starved-traffic", map_timeout_s=WINDOW, teardown_timeout_s=5)
    release, quiet = threading.Event(), threading.Event()

    def traffic() -> None:
        while not quiet.wait(0.05):
            pool.submit(lambda: None)

    sender = threading.Thread(target=traffic, name="mapto-traffic", daemon=True)
    try:
        with pytest.raises(Unsettled):
            pool.map(lambda i: release.wait(HOLD), [0])  # the only worker stays held
        sender.start()
        started = time.monotonic()
        with pytest.raises(Unsettled, match=r"unresolved indices \[0\]"):
            pool.map(lambda i: i, [0])
        assert time.monotonic() - started < WINDOW + SLACK  # 0f3007f9: lived as long as the traffic
    finally:
        quiet.set()
        if sender.is_alive():
            sender.join(5)
        release.set()
        pool.close()


def test_a_queued_item_window_starts_at_its_own_admission() -> None:
    """A worker busy since before the map was admitted is no fault until the item's own window passes."""
    pool = BoundedPool(1, "admission", map_timeout_s=WINDOW, teardown_timeout_s=5)
    release, held = threading.Event(), threading.Event()
    timer = threading.Timer(0.7 * WINDOW, release.set)  # ends the held job 0.35 s after admission
    try:
        pool.submit(_hold, held, release)
        assert held.wait(5)
        time.sleep(0.7 * WINDOW)  # the worker started 0.35 s before the map is admitted
        timer.start()
        assert pool.map(lambda i: i, [0]) == [0]
    finally:
        timer.cancel()
        release.set()
        pool.close()


# ---- F2: a blocked head load owns its deadline -------------------------------------------------------------------


class _SlowSource:
    """A sequence whose iteration steps take `STEP_S` after the first item: each step is well inside the window."""

    STEP_S = 0.15

    def __init__(self, count: int) -> None:
        self.count = count

    def __len__(self) -> int:
        return self.count

    def __iter__(self) -> Iterator[int]:
        for i in range(self.count):
            if i:
                time.sleep(self.STEP_S)
            yield i


def test_later_prefetch_loads_and_source_steps_never_extend_a_blocked_head_load(
    root: Path, posix_values: dict[str, Any]
) -> None:
    values = override(posix_values, "read.prefetch_shards", 8)
    store = Storage.open(replace(settings_of(values), map_timeout_s=WINDOW), root, "head-load")
    release = threading.Event()

    def load(i: int) -> int:
        if i == 0:
            release.wait(HOLD)
        return i

    try:
        started = time.monotonic()
        with pytest.raises(Unsettled, match="unsettled prefetch"):
            list(store.prefetch(_SlowSource(8), load))  # type: ignore[arg-type]  # a sequence by iteration only
        assert time.monotonic() - started < WINDOW + SLACK  # 0f3007f9: the steps kept it alive about 1.5 s
    finally:
        release.set()
        store.close()


def test_a_head_load_sealed_in_its_window_never_expires_while_the_producer_fills_the_batch(
    root: Path, posix_values: dict[str, Any]
) -> None:
    """Healthy control of the blocked-head test (re-review F7): the same source, every load returns at once. The head
    is sealed inside its window, so its deadline stops; the seven later steps (about 1.05 s in all, each 0.15 s)
    are the producer's own phases."""
    values = override(override(posix_values, "read.prefetch_shards", 8), "read.parallel_reads", 8)
    store = Storage.open(replace(settings_of(values), map_timeout_s=WINDOW), root, "healthy-head")
    try:
        # 5c13dad7: `unsettled prefetch` about WINDOW after the head's start, no value delivered
        assert list(store.prefetch(_SlowSource(8), lambda i: i)) == list(range(8))  # type: ignore[arg-type]
    finally:
        store.close()


# ---- F3: each source step owns its window and an overrun is refused ---------------------------------------------


class _SlowIter:
    """`__iter__` and the first `__next__` each take `STEP_S`: together more than the window, each under it."""

    STEP_S = 0.3

    def __iter__(self) -> Iterator[int]:
        time.sleep(self.STEP_S)
        return self._items()

    def _items(self) -> Iterator[int]:
        time.sleep(self.STEP_S)
        yield 0
        yield 1


def test_iter_and_the_first_next_own_separate_windows() -> None:
    pool = BoundedPool(1, "steps", map_timeout_s=WINDOW, teardown_timeout_s=5)
    try:
        assert pool.map(lambda i: i, _SlowIter()) == [0, 1]  # 0f3007f9: one shared window, Unsettled
    finally:
        pool.close()


class _OverrunSource:
    """Labelled double: the named step advances the pool's private clock past its one-second window."""

    def __init__(self, clock: SimpleNamespace, where: str) -> None:
        self.clock, self.where, self.calls = clock, where, 0

    def __iter__(self) -> _OverrunSource:
        if self.where == "iter":
            self.clock.now += 2
        return self

    def __next__(self) -> int:
        self.calls += 1
        if self.calls > 1:
            raise StopIteration
        if self.where == "stop":  # the terminal step of an empty source overruns
            self.clock.now += 2
            raise StopIteration
        if self.where == "next":
            self.clock.now += 2
        return 0


@pytest.mark.parametrize("where", ["iter", "next", "stop"])
def test_a_source_step_that_overran_is_refused_even_when_the_owner_wakes_after_it(
    monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    pool = BoundedPool(1, f"late-{where}", map_timeout_s=1, teardown_timeout_s=1)
    clock = _clock(monkeypatch, pool_mod)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(cancel, "wait_due", _park_until_settled(pool))
            with pytest.raises(Unsettled, match="step overran"):  # 0f3007f9: returned the map
                pool.map(lambda i: i, _OverrunSource(clock, where))
    finally:
        pool.close()


def test_a_late_item_is_refused_even_if_published_before_the_owner_wakes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reviewer's deterministic test that killed M4 (`published <= cutoff` without the item's own end)."""
    pool = BoundedPool(1, "late-item", map_timeout_s=1, teardown_timeout_s=1)
    clock = _clock(monkeypatch, pool_mod)

    def finish_late(_: int) -> int:
        with cancel.publications:
            clock.now += 2
        return 1

    try:
        with monkeypatch.context() as patch:
            patch.setattr(cancel, "wait_due", _park_until_settled(pool))
            with pytest.raises(Unsettled):
                pool.map(finish_late, [0])
    finally:
        pool.close()


# ---- F4: a read-ahead result sealed after its deadline is refused ------------------------------------------------


@pytest.mark.parametrize("outcome", ["value", "error"])
def test_a_result_sealed_after_its_window_is_refused_once_observed(
    monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    clock = _clock(monkeypatch, completion_mod)
    taken = clock.now  # the pool's take, for a record whose queue reader is a fixed take deadline
    record: Completion[str] = Completion("late read", StopClock(5), 1.0, lambda: taken + 1.0)

    def action() -> str:
        clock.now += 2  # the action overruns its one-second window
        if outcome == "error":
            raise ValueError("late failure")
        return "payload"

    record.run(action)  # synchronous: the record is finished before the consumer looks
    assert record.finished
    with pytest.raises(Unsettled, match="after its cutoff"):  # 0f3007f9: returned the payload
        record.value()
    assert record.discarded and record.values == []


def test_a_result_inside_its_window_and_a_record_without_window_are_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _clock(monkeypatch, completion_mod)
    taken = clock.now
    timed: Completion[str] = Completion("timed read", StopClock(5), 1.0, lambda: taken + 1.0)

    def action() -> str:
        clock.now += 0.5
        return "payload"

    timed.run(action)
    assert timed.value() == "payload"
    generic: Completion[int] = Completion("generic", StopClock(5))  # no window: generic use, never late
    clock.now += 100
    generic.publish(7)
    assert generic.value() == 7


# ---- F5: prefetch honours the recorded stop ----------------------------------------------------------------------


def _stop_store(root: Path, posix_values: dict[str, Any], name: str, teardown: float) -> Storage:
    settings = replace(settings_of(posix_values), map_timeout_s=2.0, teardown_timeout_s=teardown)
    return Storage.open(settings, root, name)


def test_the_prefetch_consumer_ends_at_the_first_stop_plus_the_teardown(
    root: Path, posix_values: dict[str, Any]
) -> None:
    teardown = 0.2
    store = _stop_store(root, posix_values, "stop-consume", teardown)
    release, loading = threading.Event(), threading.Event()
    stopped: list[float] = []

    def load(i: int) -> int:
        loading.set()
        release.wait(HOLD)
        return i

    def stop_after_start() -> None:
        assert loading.wait(5)
        cancel.request("mapto stop")
        stopped.append(time.monotonic())

    try:
        with cancel.scope():
            stopper = threading.Thread(target=stop_after_start, name="mapto-stop", daemon=True)
            stopper.start()
            with pytest.raises(Unsettled, match="unsettled prefetch"):
                next(store.prefetch([0, 1], load))
            ended = time.monotonic()
            stopper.join(5)
            assert ended - stopped[0] < teardown + SLACK  # 0f3007f9: waited the whole 2 s window
    finally:
        release.set()
        store.close()


def test_the_prefetch_release_keeps_the_first_stop_cutoff(root: Path, posix_values: dict[str, Any]) -> None:
    teardown = 0.4
    store = _stop_store(root, posix_values, "stop-release", teardown)
    release = threading.Event()

    def load(i: int) -> int:
        if i:
            release.wait(HOLD)
        return i

    try:
        with cancel.scope():
            generator = store.prefetch([0, 1], load)
            assert next(generator) == 0
            cancel.request("mapto stop")
            time.sleep(teardown + 0.1)  # the stop cutoff has passed before the consumer exits
            started = time.monotonic()
            with pytest.raises(Unsettled, match="unsettled prefetch release"):
                generator.close()
            assert time.monotonic() - started < teardown / 2  # 0f3007f9: a fresh teardown from now
    finally:
        release.set()
        store.close()
