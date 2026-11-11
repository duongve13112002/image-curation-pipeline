"""Orphan sweep under concurrency and clock skew (QA round 1: F1, F6, F7).

The sweep ages everything on the STORE's clock. Tests move that clock with `sweep_at` (a labelled test double of
time passing) and, on the posix backend, back-date files with `os.utime`; the local clock is never the reference.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from curation.storage import CommitError, StateFileError, Storage, shard_id_for
from curation.storage import shards as shards_module
from curation.storage.base import write_bytes
from curation.storage.state import state_key
from storage_helpers import files_v, sweep_at

STAGE = "s1"
AGE = 60  # `write.orphan_min_age_s` of the test profile (storage_helpers.storage_values)


def commit(store: Storage, shard: str, stage_hash: str = "h") -> Any:
    with store.shard_writer(STAGE, shard, stage_hash, "d") as writer:
        for name, data in files_v("v1").items():
            writer.write_bytes(name, data)
    return writer.result


def hook_first_listing(store: Storage, action: Callable[[], None]) -> Callable[[], None]:
    """Run `action` once, inside the first listing under `shards/`; returns the function that undoes the hook."""
    original = store.backend.list_pages
    fired: list[int] = []

    def hooked(prefix: str, *, shallow: bool = False) -> Any:
        if not fired and prefix.startswith("shards/"):
            fired.append(1)
            action()
        return original(prefix, shallow=shallow)

    store.backend.list_pages = hooked  # type: ignore[method-assign]
    return lambda: store.backend.__dict__.pop("list_pages", None) and None


def test_a_commit_between_the_sweeps_state_read_and_its_listing_is_never_swept(store: Storage) -> None:
    shard = shard_id_for("p1")
    commit(store, shard)  # attempt B is named
    slow = store.shard_writer(STAGE, shard, "h2", "d")  # attempt A is being written
    slow.write_bytes("x.bin", b"a slow attempt")

    def commit_slow() -> None:
        slow.commit()

    undo = hook_first_listing(store, commit_slow)  # A commits after the sweep read the state, before it lists
    try:
        sweep_at(store, STAGE, shard, AGE)
    finally:
        undo()
    state = store.read_state(STAGE, shard)
    assert state is not None and state.attempt_id == slow.attempt_id
    assert store.resume_check(STAGE, shard, "h2", "d").done
    assert store.verify_shard(state).ok


def test_an_attempt_is_aged_as_a_whole_by_its_newest_file(posix_store: Storage) -> None:
    store = posix_store
    shard = shard_id_for("slow-writer")
    writer = store.shard_writer(STAGE, shard, "h", "d")
    writer.write_bytes("first.bin", b"written long ago")
    old = time.time() - 5 * AGE  # the writer is slower than the age: its first file is far older than it
    os.utime(store.stat_path(writer.key_of("first.bin")), (old, old))
    writer.write_bytes("second.bin", b"written just now")
    report = sweep_at(store, STAGE, shard, AGE // 6)
    assert report.deleted == [] and report.kept_young == 2  # the old first file did not condemn the attempt
    writer.commit()  # nothing was removed from under it
    assert store.resume_check(STAGE, shard, "h", "d").done
    once_idle = sweep_at(store, STAGE, shard, 2 * AGE)  # committed: named, never removed
    assert once_idle.deleted == []


def test_the_previous_result_is_kept_while_a_reader_may_still_hold_the_old_state(
    posix_store: Storage,
) -> None:
    store = posix_store
    shard = shard_id_for("reader")
    old_state = commit(store, shard, "h-old")
    for entry in old_state.files:  # the old result's files are old: their own age says "delete me"
        past = time.time() - 5 * AGE
        os.utime(store.stat_path(entry.key), (past, past))
    new_state = commit(store, shard, "h-new")  # supersedes the old result now
    assert new_state.attempt_id != old_state.attempt_id
    soon = sweep_at(
        store, STAGE, shard, AGE // 6
    )  # a reader that read the old state a moment ago still reads it
    assert soon.deleted == [] and soon.kept_young == len(old_state.files)
    assert store.read_listed(old_state, old_state.files[0].key)
    later = sweep_at(store, STAGE, shard, 2 * AGE)  # long after the supersede: now it goes
    assert sorted(later.deleted) == sorted(e.key for e in old_state.files)
    assert store.resume_check(STAGE, shard, "h-new", "d").done


def test_a_machine_whose_clock_runs_far_ahead_does_not_age_a_young_attempt(
    store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    shard = shard_id_for("skew")
    commit(store, shard)
    young = store.shard_writer(STAGE, shard, "h2", "d")
    young.write_bytes("x.bin", b"just written")
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 10 * AGE)  # this machine's clock is ten ages ahead
    report = store.sweep_orphans(STAGE, shard)
    monkeypatch.undo()
    assert report.deleted == [] and report.kept_young > 0
    young.commit()
    assert store.resume_check(STAGE, shard, "h2", "d").done


def test_the_store_clock_is_a_marker_written_and_read_back_and_leaves_nothing(store: Storage) -> None:
    before = store.store_time()
    assert abs(before - time.time()) < 60  # same machine here; only the method matters
    assert list(page for page in store.backend.list_pages("registry/clock") for _ in page.items) == []


def test_a_landed_file_with_another_size_than_written_is_refused_at_commit(store: Storage) -> None:
    shard = shard_id_for("size")
    writer = store.shard_writer(STAGE, shard, "h", "d")
    writer.write_bytes("a.bin", b"twelve bytes")
    write_bytes(store.backend, writer.key_of("a.bin"), b"short")  # another process rewrote it
    with pytest.raises(CommitError, match="bytes"):
        writer.commit()
    assert store.read_state(STAGE, shard) is None


def test_a_young_state_temporary_survives_and_an_old_one_goes(store: Storage) -> None:
    shard = shard_id_for("tmp")
    commit(store, shard)
    temp_key = f"registry/state/{STAGE}/{shard}.json.{'a' * 32}.tmp"
    write_bytes(store.backend, temp_key, b"left by a killed writer")
    assert sweep_at(store, STAGE, shard, AGE // 6).deleted == []
    assert store.backend.stat(temp_key) is not None
    assert sweep_at(store, STAGE, shard, 2 * AGE).deleted == [temp_key]


def test_a_named_attempt_is_never_removed_however_old(store: Storage, root: Path) -> None:
    shard = shard_id_for("named")
    state = commit(store, shard)
    report = sweep_at(store, STAGE, shard, 100 * AGE)
    assert report.deleted == [] and store.verify_shard(state).ok


def test_an_oversize_state_file_is_refused_before_any_byte_of_it_is_read(
    store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    shard = shard_id_for("big")
    write_bytes(store.backend, state_key(STAGE, shard), b" " * 300)
    monkeypatch.setattr(shards_module, "MAX_STATE_BYTES", 100)  # the cap is a parser limit; a small one here

    def must_not_read(key: str) -> bytes:
        raise AssertionError("the state file was read although its size is over the cap")

    monkeypatch.setattr(store.backend, "read", must_not_read)
    with pytest.raises(StateFileError, match="larger than"):
        store.read_state(STAGE, shard)


def test_a_clock_marker_of_a_process_that_died_is_removed_when_old_and_kept_when_young(
    store: Storage,
) -> None:
    shard = shard_id_for("clk")
    commit(store, shard)
    young = "registry/clock/" + "a" * 32
    write_bytes(store.backend, young, b"")
    sweep_at(store, STAGE, shard, AGE // 6)
    assert store.backend.stat(young) is not None
    sweep_at(store, STAGE, shard, AGE * 2)
    assert store.backend.stat(young) is None
    assert store.counters.snapshot()["sweep.clock_markers_removed"] == 1


def test_the_longest_gap_inside_an_attempt_is_recorded_for_the_run(
    store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N6: the operator checks the `orphan_min_age_s` rule from the run record (`commit.max_gap_ms`)."""
    from types import SimpleNamespace

    ticks = iter(
        [100.0, 100.5, 102.0]
    )  # first file lands, second 0.5 s later, the state is written 1.5 s later
    monkeypatch.setattr(shards_module, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    with store.shard_writer(STAGE, shard_id_for("gap"), "h", "d") as writer:
        writer.write_bytes("a.bin", b"1")
        writer.write_bytes("b.bin", b"2")
    assert store.counters.snapshot()["commit.max_gap_ms"] == 1500
