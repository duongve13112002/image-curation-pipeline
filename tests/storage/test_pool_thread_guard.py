"""The per-test pool-thread guard (T-TESTHYG2): it names a test that leaves a `Storage` or a pool open, tells a race from
a leak, and ignores the pools that existed before the test. Real stores and pools; the stray threads are labelled doubles."""

from __future__ import annotations

import _thread
import threading
import time
from pathlib import Path
from typing import Any

import owned_stores
import pool_threads
import pytest

from curation.storage import Storage
from curation.storage.pool import BoundedPool
from storage_helpers import settings_of, storage_values

SHORT_GRACE_S = 1.0  # test-only: enough for the doubles below, short enough to keep a failing run fast


def _use_pools(store: Storage) -> None:
    """Start workers in both pools (workers are created on the first submissions)."""
    assert list(store.write_pool.map(lambda n: n, range(6))) == list(range(6))
    assert list(store.read_pool.map(lambda n: n, range(6))) == list(range(6))


def test_a_test_that_leaves_nothing_behind_is_clean() -> None:
    assert pool_threads.leaked_since(pool_threads.snapshot(), SHORT_GRACE_S) is None


def test_an_open_storage_is_named_and_a_closed_one_is_clean(root: Path, posix_values: dict[str, Any]) -> None:
    before = pool_threads.snapshot()
    store = Storage.open(settings_of(posix_values), root, "run-1", sleep=lambda s: None)
    _use_pools(store)
    try:
        message = pool_threads.leaked_since(before, SHORT_GRACE_S)
        assert message is not None
        # both pools are named; the serial is not pinned: an idle worker can retire and a later one takes its place
        # (`BoundedPool.serial` only grows), so on a loaded host `_1` may be gone (CI run 46198913774, T-CIFIX-1129)
        assert "'storage-read_" in message and "'storage-write_" in message
        assert "still referenced" in message
    finally:
        store.close()
    assert pool_threads.leaked_since(before, SHORT_GRACE_S) is None


def test_an_unreachable_unclosed_storage_is_told_apart_from_a_referenced_one(
    root: Path, posix_values: dict[str, Any]
) -> None:
    """A store kept alive only by a reference cycle (an exception traceback does this) ends its workers at the next
    collection: still a leak, and the message says that closing was skipped."""
    before = pool_threads.snapshot()
    store = Storage.open(settings_of(posix_values), root, "run-1", sleep=lambda s: None)
    _use_pools(store)
    cycle: list[object] = [store]
    cycle.append(cycle)
    del store, cycle
    message = pool_threads.leaked_since(before, SHORT_GRACE_S)
    assert message is not None and "only after gc.collect()" in message


def test_a_bounded_pool_of_another_owner_is_named_too() -> None:
    before = pool_threads.snapshot()
    pool = BoundedPool(2, "flags-input", map_timeout_s=30, teardown_timeout_s=5)
    try:
        assert pool.map(lambda n: n, range(4)) == [0, 1, 2, 3]
        message = pool_threads.leaked_since(before, SHORT_GRACE_S)
        assert message is not None and "flags-input_" in message
    finally:
        pool.close()
    assert pool_threads.leaked_since(before, SHORT_GRACE_S) is None


class _SlowStart(threading.Thread):
    """Labelled double of a worker `BoundedPool` just started: it stays in the interpreter's limbo list (listed by
    `threading.enumerate()`, `is_alive()` False, no `ident`) until `gate` opens, then runs `target`."""

    def __init__(self, name: str, gate: threading.Event, target: Any) -> None:
        super().__init__(target=target, name=name, daemon=True)
        self._gate = gate

    def _bootstrap_inner(self) -> None:
        self._gate.wait(10)
        super()._bootstrap_inner()  # type: ignore[misc]  # CPython-internal hook, absent from the typeshed stub


def test_a_worker_that_has_not_begun_to_run_is_seen_named_and_waited_for() -> None:
    """T-SUITEFIX-1129: a pool starts workers asynchronously, so one can be listed but not yet alive when the test
    ends. It must be named in a leak message and, once it runs and ends, count as a race, never be missed."""
    before = pool_threads.snapshot()
    gate, release = threading.Event(), threading.Event()
    stray = _SlowStart("storage-starting_1", gate, release.wait)
    # as `BoundedPool` does: `start` itself waits for the thread to begin
    _thread.start_new_thread(stray.start, ())
    deadline = time.monotonic() + 5
    while stray not in threading.enumerate() and time.monotonic() < deadline:
        time.sleep(0.001)  # `start` registers the thread in limbo before it blocks
    try:
        assert not stray.is_alive() and stray in pool_threads.pool_threads()
        message = pool_threads.leaked_since(before, 0.3)
        assert message is not None and "storage-starting_1" in message
        threading.Timer(0.2, gate.set).start()  # it begins to run, then ends 0.2 s later: a race, not a leak
        threading.Timer(0.4, release.set).start()
        assert pool_threads.leaked_since(before, 5.0) is None
        assert not stray.is_alive()
    finally:
        gate.set()
        release.set()
        stray.join(timeout=5)


def test_a_worker_that_is_still_winding_down_is_a_race_not_a_leak() -> None:
    """The window between a pool's last notify and its worker's return: a labelled double that ends 0.3 s later."""
    before = pool_threads.snapshot()
    release = threading.Event()
    stray = threading.Thread(target=release.wait, name="storage-winding-down_1", daemon=True)
    stray.start()
    threading.Timer(0.3, release.set).start()
    assert pool_threads.leaked_since(before, 5.0) is None
    assert not stray.is_alive()


def test_close_since_closes_only_the_stores_opened_after_the_mark(
    root: Path, posix_values: dict[str, Any]
) -> None:
    """The per-test owner closes what a helper opened for the test and never a module fixture's store."""
    start = owned_stores.mark()
    earlier = owned_stores.own(Storage.open(settings_of(posix_values), root, "run-1", sleep=lambda s: None))
    position = owned_stores.mark()
    other = root.parent / "q"
    other.mkdir()
    later = owned_stores.own(
        Storage.open(
            settings_of(storage_values(other, backend="posix")), other, "run-1", sleep=lambda s: None
        )
    )
    try:
        _use_pools(later)
        owned_stores.close_since(position)
        assert all(pool._state.stopped for pool in (later.read_pool, later.write_pool))
        assert not any(pool._state.stopped for pool in (earlier.read_pool, earlier.write_pool))
        owned_stores.close_since(position)  # nothing left after the mark: a no-op
    finally:
        owned_stores.close_since(start)
    assert all(pool._state.stopped for pool in (earlier.read_pool, earlier.write_pool))


def test_close_since_tries_every_store_and_raises_the_first_failure() -> None:
    """A store whose close fails does not keep the later ones open (labelled doubles: `close` raises or records)."""
    closed: list[str] = []

    class Failing:
        def close(self) -> None:
            closed.append("failing")
            raise RuntimeError("close failed")

    class Fine:
        def close(self) -> None:
            closed.append("fine")

    position = owned_stores.mark()
    fine, failing = Fine(), Failing()
    owned_stores.own(fine)  # type: ignore[type-var]  # a double: only `close` is used
    owned_stores.own(failing)  # type: ignore[type-var]
    with pytest.raises(RuntimeError, match="close failed"):
        owned_stores.close_since(position)
    assert closed == ["failing", "fine"]
    assert owned_stores.mark() == position


def test_a_worker_a_fixtures_pool_grew_after_the_snapshot_is_not_blamed_on_the_test() -> None:
    """A module-scoped store starts workers on demand: the first test sees one, a later one sees four more."""
    pool = BoundedPool(4, "flags-input", map_timeout_s=30, teardown_timeout_s=5)
    try:
        assert pool.map(lambda n: n, [1]) == [1]
        before = pool_threads.snapshot()
        gate = threading.Barrier(4, timeout=10)
        assert pool.map(lambda n: gate.wait(), range(4)) == [0, 1, 2, 3]
        assert len(pool_threads.pool_threads() - before.threads) == 3  # new threads exist ...
        assert (
            pool_threads.leaked_since(before, SHORT_GRACE_S) is None
        )  # ... and belong to a pool of the baseline
    finally:
        pool.close()


def test_a_worker_alive_before_the_test_is_not_blamed_on_it() -> None:
    release = threading.Event()
    stray = threading.Thread(target=release.wait, name="storage-module-fixture_1", daemon=True)
    stray.start()
    try:
        assert pool_threads.leaked_since(pool_threads.snapshot(), SHORT_GRACE_S) is None
    finally:
        release.set()
        stray.join(timeout=5)
