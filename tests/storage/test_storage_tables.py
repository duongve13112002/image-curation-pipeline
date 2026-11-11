"""Parquet and Arrow through the layer on both backends, ranged reads, read pool, prefetch, write pool."""

from __future__ import annotations

import io
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from curation.storage import Storage, StorageError, shard_id_for
from storage_helpers import override, settings_of

MIB = 1024 * 1024


def wide_table(rows: int = 60_000) -> pa.Table:
    raw = os.urandom(rows * 8)
    cols = {name: pa.array(list(memoryview(raw).cast("Q")), type=pa.uint64()) for name in ("a", "b", "c")}
    return pa.table(cols)


def commit_table(store: Storage, name: str, table: pa.Table, kind: str = "parquet") -> Any:
    shard = shard_id_for("tables", name)
    with store.shard_writer("s1", shard, "h", "d") as w:
        if kind == "parquet":
            w.write_parquet("t.parquet", table, row_group_size=10_000, compression="none")
        else:
            w.write_arrow("t.arrow", table)
    assert w.state is not None
    return w.state


def test_a_parquet_table_round_trips_on_both_backends(store: Storage) -> None:
    table = wide_table(5000)
    state = commit_table(store, "rt", table)
    with store.open_parquet(state, state.files[0].key) as pf:
        assert pf.read().equals(table)
        assert pf.metadata.num_row_groups == 1


def test_an_arrow_table_round_trips_on_both_backends(store: Storage) -> None:
    table = wide_table(5000)
    state = commit_table(store, "arrow", table, kind="arrow")
    assert store.read_arrow(state, state.files[0].key).equals(table)


def test_read_table_reads_parquet_and_arrow_on_both_backends(store: Storage) -> None:
    table = wide_table(3000)
    parquet = commit_table(store, "rt-any-parquet", table)
    arrow = commit_table(store, "rt-any-arrow", table, kind="arrow")
    assert store.read_table(parquet, parquet.files[0].key).equals(table)
    assert store.read_table(arrow, arrow.files[0].key).equals(table)
    with pytest.raises(pa.ArrowInvalid):  # the existing calls keep their format
        store.read_arrow(parquet, parquet.files[0].key)


def test_read_table_refuses_other_bytes_naming_the_formats(store: Storage) -> None:
    shard = shard_id_for("rt-bad")
    stream = io.BytesIO()
    with pa.ipc.new_stream(stream, pa.schema([("a", pa.int64())])) as sink:
        sink.write_table(pa.table({"a": [1, 2]}))
    with store.shard_writer("s1", shard, "h", "d") as w:
        w.write_bytes("text.bin", b"hello world, not a table")
        w.write_bytes("stream.bin", stream.getvalue())
        w.write_bytes("tiny.bin", b"PA")
    state = w.state
    assert state is not None
    for name, seen in (("text.bin", "b'hello '"), ("tiny.bin", "b'PA'")):
        key = next(f.key for f in state.files if f.key.endswith(name))
        with pytest.raises(StorageError, match="Parquet") as caught:
            store.read_table(state, key)
        assert "Arrow IPC" in str(caught.value) and seen in str(caught.value)
    key = next(f.key for f in state.files if f.key.endswith("stream.bin"))
    with pytest.raises(StorageError, match="Arrow IPC stream"):
        store.read_table(state, key)


def test_read_table_wraps_a_body_that_does_not_decode_naming_the_key_and_the_format(store: Storage) -> None:
    """F6: a file with the right magic and a broken body raises `StorageError` (key, format, library error as the
    cause), not a bare `pyarrow.ArrowInvalid`."""
    shard = shard_id_for("rt-broken")
    good = io.BytesIO()
    pq.write_table(pa.table({"a": list(range(200))}), good)
    with store.shard_writer("s1", shard, "h", "d") as w:
        w.write_bytes("broken.parquet", b"PAR1" + b"garbage" * 20)
        w.write_bytes("cut.parquet", good.getvalue()[:60])  # truncated: magic present, footer missing
        w.write_bytes("broken.arrow", b"ARROW1" + b"garbage" * 20)
    state = w.state
    assert state is not None
    for name, fmt in (
        ("broken.parquet", "Parquet"),
        ("cut.parquet", "Parquet"),
        ("broken.arrow", "Arrow IPC"),
    ):
        key = next(f.key for f in state.files if f.key.endswith(name))
        with pytest.raises(StorageError) as caught:
            store.read_table(state, key)
        assert repr(key) in str(caught.value) and fmt in str(caught.value)
        assert isinstance(caught.value.__cause__, pa.ArrowException)


def test_a_commit_that_fails_while_encoding_discards_the_partial_file(store: Storage) -> None:
    shard = shard_id_for("badtable")
    with pytest.raises(pa.ArrowException):
        with store.shard_writer("s1", shard, "h", "d") as w:
            w.write_bytes("ok.bin", b"fine")
            w.write_parquet(
                "bad.parquet", pa.table({"x": [1]}), compression="no-such-codec"
            )  # pyarrow refuses
    assert store.read_state("s1", shard) is None
    assert not list(store.scratch.staging_dir.iterdir())


def count_ranged_reads(store: Storage) -> list[tuple[int, int]]:
    calls: list[tuple[int, int]] = []
    original = store.backend.read_range

    def counting(key: str, offset: int, length: int) -> bytes:
        calls.append((offset, length))
        return original(key, offset, length)

    store.backend.read_range = counting  # type: ignore[method-assign]
    return calls


def test_direct_reads_fetch_only_the_column_chunks_that_are_asked_for(root: Path, store: Storage) -> None:
    table = wide_table(400_000)
    state = commit_table(store, "direct", table)
    store.settings = settings_of_direct(store)
    size = state.files[0].size
    calls = count_ranged_reads(store)
    with store.open_parquet(state, state.files[0].key) as pf:
        column = pf.read_row_group(0, columns=["a"])
    assert column.num_rows == 10_000
    fetched = sum(length for _, length in calls)
    assert 0 < fetched < size // 2, (fetched, size)  # one column of one row group, not the whole file


def settings_of_direct(store: Storage) -> Any:
    from dataclasses import replace

    return replace(store.settings, read=replace(store.settings.read, cache="direct"))


@pytest.mark.parametrize(("range_mb", "expected_requests"), [(1, 4), (2, 2), (4, 1)])
def test_range_read_mb_sets_the_size_of_the_ranged_requests_of_a_scratch_fill(
    root: Path, posix_values: dict[str, Any], range_mb: int, expected_requests: int
) -> None:
    values = override(
        override(posix_values, "read.range_read_mb", range_mb), "scratch.path", str(root / f"s{range_mb}")
    )
    store = Storage.open(settings_of(values), root, f"run-{range_mb}", sleep=lambda s: None)
    try:
        shard = shard_id_for("range", str(range_mb))
        with store.shard_writer("s1", shard, "h", "d") as w:
            w.write_bytes("big.bin", os.urandom(4 * MIB))
        calls = count_ranged_reads(store)
        with store.open_listed(w.result, w.result.files[0].key) as handle:
            assert len(handle.read()) == 4 * MIB
        assert len(calls) == expected_requests and all(length == range_mb * MIB for _, length in calls)
    finally:
        store.close()


def run_peak(store: Storage, work: Callable[[int], int], items: list[int], pool: str) -> int:
    lock = threading.Lock()
    state = {"running": 0, "peak": 0}

    def tracked(item: int) -> int:
        with lock:
            state["running"] += 1
            state["peak"] = max(state["peak"], state["running"])
        time.sleep(0.05)
        with lock:
            state["running"] -= 1
        return work(item)

    (store.map_reads if pool == "read" else store.map_writes)(tracked, items)
    return state["peak"]


@pytest.mark.parametrize("size", [1, 3])
def test_parallel_reads_and_writes_bound_the_two_pools(
    root: Path, posix_values: dict[str, Any], size: int
) -> None:
    values = override(override(posix_values, "read.parallel_reads", size), "write.parallel_writes", size)
    store = Storage.open(settings_of(values), root, f"run-pool-{size}", sleep=lambda s: None)
    try:
        for pool in ("read", "write"):
            peak = run_peak(store, lambda i: i, list(range(9)), pool)
            assert peak <= size and (size == 1 or peak > 1), (pool, peak)
    finally:
        store.close()


def test_a_scratch_fill_reads_ranges_in_parallel_up_to_parallel_reads(
    root: Path, posix_values: dict[str, Any]
) -> None:
    peaks: dict[int, int] = {}
    for parallel in (1, 4):
        values = override(
            override(posix_values, "read.parallel_reads", parallel),
            "scratch.path",
            str(root / f"sp{parallel}"),
        )
        store = Storage.open(settings_of(values), root, f"run-par-{parallel}", sleep=lambda s: None)
        try:
            with store.shard_writer("s1", shard_id_for("par", str(parallel)), "h", "d") as w:
                w.write_bytes("big.bin", os.urandom(4 * MIB))
            lock = threading.Lock()
            running = peak = 0
            original = store.backend.read_range

            def slow(
                key: str, offset: int, length: int, original: Any = original, lock: threading.Lock = lock
            ) -> bytes:
                nonlocal running, peak
                with lock:
                    running += 1
                    peak = max(peak, running)
                time.sleep(0.1)
                data: bytes = original(key, offset, length)
                with lock:
                    running -= 1
                return data

            store.backend.read_range = slow  # type: ignore[method-assign]
            with store.open_listed(w.result, w.result.files[0].key):
                pass
            peaks[parallel] = peak
        finally:
            store.close()
    assert peaks[1] == 1 and 1 < peaks[4] <= 4, peaks


@pytest.mark.parametrize("depth", [1, 3])
def test_prefetch_keeps_prefetch_shards_loads_in_flight_and_keeps_order(
    root: Path, posix_values: dict[str, Any], depth: int
) -> None:
    values = override(override(posix_values, "read.prefetch_shards", depth), "read.parallel_reads", 8)
    store = Storage.open(settings_of(values), root, f"run-pre-{depth}", sleep=lambda s: None)
    try:
        lock = threading.Lock()
        started: list[int] = []
        consumed: list[int] = []
        peak_ahead = 0

        def load(item: int) -> int:
            with lock:
                started.append(item)
            time.sleep(0.05)
            return item

        for result in store.prefetch(list(range(8)), load):
            with lock:
                peak_ahead = max(peak_ahead, len(started) - len(consumed))
            consumed.append(result)
            time.sleep(0.1)  # a slow consumer: the loader runs ahead as far as the setting lets it
        assert consumed == list(range(8))
        assert peak_ahead <= depth + 1 and (depth == 1 or peak_ahead > 1), peak_ahead
    finally:
        store.close()


def test_shard_target_bytes_follows_the_profile(root: Path, posix_values: dict[str, Any]) -> None:
    for mb in (64, 7):
        store = Storage.open(
            settings_of(override(posix_values, "write.shard_target_mb", mb)),
            root,
            f"run-t-{mb}",
            sleep=lambda s: None,
        )
        try:
            assert store.shard_target_bytes == mb * MIB
        finally:
            store.close()


def test_the_parquet_reader_gets_a_seekable_file_over_a_range_reader(store: Storage) -> None:
    table = wide_table(2000)
    state = commit_table(store, "seek", table)
    store.settings = settings_of_direct(store)
    with store.open_listed(state, state.files[0].key) as handle:
        handle.seek(-4, os.SEEK_END)
        assert handle.read(4) == b"PAR1"  # the Parquet magic closes the footer
        assert pq.ParquetFile(handle).metadata.num_rows == 2000


def test_the_range_reader_reads_ahead_one_block_and_serves_nearby_reads_from_it() -> None:
    from curation.storage import RangeReader

    data = bytes(range(256)) * 40
    fetches: list[tuple[int, int]] = []

    def fetch(offset: int, length: int) -> bytes:
        fetches.append((offset, length))
        return data[offset : offset + length]

    reader = RangeReader(fetch, len(data), block_bytes=1000)
    assert reader.read(10) == data[:10] and fetches == [(0, 1000)]  # one block fetched for ten bytes
    assert reader.read(20) == data[10:30] and len(fetches) == 1  # served from the block
    reader.seek(5000)
    assert reader.read(5) == data[5000:5005] and fetches[-1] == (5000, 1000)
    reader.seek(-3, os.SEEK_END)
    assert reader.read() == data[-3:] and fetches[-1] == (
        len(data) - 3,
        3,
    )  # the last block is cut at the end
    assert reader.read(10) == b"" and reader.tell() == len(data)
    with pytest.raises(ValueError):
        reader.seek(-1)
    with pytest.raises(ValueError):
        reader.seek(0, 9)
    buffer = bytearray(4)
    reader.seek(100)
    assert reader.readinto(buffer) == 4 and bytes(buffer) == data[100:104]


def test_the_range_reader_refuses_a_short_ranged_answer() -> None:
    from curation.storage import RangeReader, StorageError

    reader = RangeReader(lambda offset, length: b"x", 100, block_bytes=10)
    with pytest.raises(StorageError, match="short ranged read"):
        reader.read(5)
    with pytest.raises(StorageError, match="at least one byte"):
        RangeReader(lambda o, n: b"", 10, block_bytes=0)
