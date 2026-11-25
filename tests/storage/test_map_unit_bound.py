"""T-MAPTO (decision 468): `storage.map_timeout_s` bounds each unit of an ordered map (one item from its start, one
source step), and queued work by pool progress, so a map of any length that keeps progressing never times out."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from curation.storage import Storage
from curation.storage.completion import StopClock
from curation.storage.pool import BoundedPool, Unsettled
from storage_helpers import override, settings_of

WINDOW = 0.5  # test-only: every unit below sleeps at most STEP, far under the window
STEP = 0.02
COUNT = 60  # serial total of about COUNT * STEP = 1.2 s plus scheduling, well over WINDOW


def test_a6_shape_many_short_items_outlast_the_window() -> None:
    """The A6 build shape: 1,417 small copies failed after 410 under a whole-map deadline."""
    pool = BoundedPool(1, "a6-shape", map_timeout_s=WINDOW, teardown_timeout_s=5)

    def copy(i: int) -> int:
        time.sleep(STEP)
        return i

    try:
        started = time.monotonic()
        assert pool.map(copy, range(COUNT)) == list(range(COUNT))
        assert time.monotonic() - started > 2 * WINDOW  # the shape really outlasts the window
    finally:
        pool.close()


def test_a_slow_but_progressing_source_outlasts_the_window() -> None:
    pool = BoundedPool(2, "a6-source", map_timeout_s=WINDOW, teardown_timeout_s=5)

    def source() -> Iterator[int]:
        for i in range(COUNT):
            time.sleep(STEP)
            yield i

    try:
        assert pool.map(lambda i: i, source()) == list(range(COUNT))
    finally:
        pool.close()


def test_a_stuck_item_fails_within_the_window_while_others_progress() -> None:
    pool = BoundedPool(2, "stuck-item", map_timeout_s=WINDOW, teardown_timeout_s=5)
    release = threading.Event()

    def work(i: int) -> int:
        if i == 3:
            release.wait(30)
        else:
            time.sleep(STEP)
        return i

    try:
        started = time.monotonic()
        # Index 3 is the lowest unresolved one; the later indices still queued at the cutoff are listed too.
        with pytest.raises(Unsettled, match=r"unresolved indices \[3\b"):
            pool.map(work, range(COUNT))
        assert time.monotonic() - started < WINDOW + COUNT * STEP  # never waits for the stuck item
    finally:
        release.set()
        pool.close()


def test_a_blocking_source_fails_within_the_window() -> None:
    pool = BoundedPool(2, "stuck-source", map_timeout_s=WINDOW, teardown_timeout_s=5)
    release = threading.Event()

    def source() -> Iterator[int]:
        yield 0
        yield 1
        release.wait(30)
        yield 2

    try:
        started = time.monotonic()
        with pytest.raises(Unsettled, match="source iteration unsettled"):
            pool.map(lambda i: i, source())
        assert time.monotonic() - started < 2 * WINDOW
    finally:
        release.set()
        pool.close()


def test_work_queued_behind_an_abandoned_worker_fails_within_the_window() -> None:
    """No item of the second map ever starts: the pool makes no progress, so the queued work is unsettled."""
    pool = BoundedPool(1, "starved", map_timeout_s=WINDOW, teardown_timeout_s=5)
    release = threading.Event()
    try:
        with pytest.raises(Unsettled):
            pool.map(lambda i: release.wait(30), [0])  # the only worker stays held after the map gave up
        started = time.monotonic()
        with pytest.raises(Unsettled, match=r"unresolved indices \[0, 1\]"):
            pool.map(lambda i: i, [0, 1])
        assert time.monotonic() - started < 2 * WINDOW
    finally:
        release.set()
        pool.close()


def test_an_item_published_after_its_own_window_is_unsettled() -> None:
    pool = BoundedPool(1, "late-item", map_timeout_s=WINDOW, teardown_timeout_s=5)
    try:
        last = COUNT - 1  # reached well after the start of the map, so only its own window can fail it
        with pytest.raises(Unsettled, match=rf"unresolved indices \[{last}\]"):
            pool.map(lambda i: time.sleep(WINDOW * 1.6 if i == last else STEP), range(COUNT))
    finally:
        pool.close()


def test_prefetch_of_many_short_loads_with_consumer_time_outlasts_the_window(
    root: Path, posix_values: dict[str, Any]
) -> None:
    # Depth 1 and loads slower than the consumer: the consumer waits for every value, COUNT * 2 * STEP in total.
    values = override(posix_values, "read.prefetch_shards", 1)
    store = Storage.open(replace(settings_of(values), map_timeout_s=WINDOW), root, "a6-prefetch")

    def load(i: int) -> int:
        time.sleep(2 * STEP)
        return i

    try:
        got = []
        for value in store.prefetch(list(range(COUNT)), load):
            time.sleep(STEP / 2)  # the consumer's own time between deliveries
            got.append(value)
        assert got == list(range(COUNT))
    finally:
        store.close()


def test_a_stuck_read_ahead_fails_within_the_window(root: Path, posix_values: dict[str, Any]) -> None:
    store = Storage.open(replace(settings_of(posix_values), map_timeout_s=WINDOW), root, "stuck-read")
    release = threading.Event()
    try:
        record = store.read_ahead("stuck read", lambda: release.wait(30), StopClock(5))
        started = time.monotonic()
        with pytest.raises(Unsettled, match="unsettled stuck read"):
            record.value()
        assert time.monotonic() - started < 2 * WINDOW
    finally:
        release.set()
        store.close()


def test_prefetch_with_a_stuck_load_fails_within_the_window(root: Path, posix_values: dict[str, Any]) -> None:
    store = Storage.open(replace(settings_of(posix_values), map_timeout_s=WINDOW), root, "stuck-prefetch")
    release = threading.Event()

    def load(i: int) -> int:
        if i == 2:
            release.wait(30)
        return i

    try:
        started = time.monotonic()
        with pytest.raises(Unsettled, match="unsettled prefetch"):
            list(store.prefetch(list(range(5)), load))
        assert time.monotonic() - started < 2 * WINDOW
    finally:
        release.set()
        store.close()
