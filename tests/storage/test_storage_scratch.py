"""Scratch cache: LRU eviction, files in use, quota, claims, several processes on one node, staging.

Scratch is a one-node cache; none of these tests (and nothing in the module) makes a durable result depend on it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.storage import QuotaError, Storage, shard_id_for
from curation.storage import scratch as scratch_module
from curation.storage.errors import StorageConfigError
from curation.storage.pool import Counters
from curation.storage.scratch import ScratchCache, entry_name
from storage_helpers import Children, override, scratch_settings, settings_of

GIB = 2**30


@pytest.mark.parametrize("site", ["lease", "stat"])
def test_denied_entry_is_absent_only_after_confirmed_disappearance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: str
) -> None:
    cache = make_cache(tmp_path, 10000)
    entry = cache.cache_dir / "gone.data"
    denial = PermissionError(13, "access denied")
    denial.winerror = 5  # type: ignore[attr-defined,unused-ignore]  # TEST DOUBLE: Windows delete race (typed on win32 only)
    monkeypatch.setattr(scratch_module, "IS_WINDOWS", True)
    if site == "lease":
        monkeypatch.setattr("builtins.open", lambda *args, **kwargs: (_ for _ in ()).throw(denial))
        assert cache._open_lease(entry, 1) is None
    else:
        real_stat = Path.stat
        calls = 0

        def stat(path: Path, *args: Any, **kwargs: Any) -> Any:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise denial
            return real_stat(path, *args, **kwargs)

        monkeypatch.setattr(Path, "stat", stat)
        assert cache._open_ok(entry, 1) is False


def test_access_denial_for_existing_entry_propagates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = make_cache(tmp_path, 10000)
    entry = cache.cache_dir / "held.data"
    entry.write_bytes(b"x")
    denial = PermissionError(13, "access denied")
    denial.winerror = 5  # type: ignore[attr-defined,unused-ignore]  # TEST DOUBLE: genuine access denial (typed on win32 only)
    monkeypatch.setattr(scratch_module, "IS_WINDOWS", True)
    monkeypatch.setattr("builtins.open", lambda *args, **kwargs: (_ for _ in ()).throw(denial))
    with pytest.raises(PermissionError):
        cache._open_lease(entry, 1)


@pytest.mark.parametrize("child", ["cache", "staging", ".clock"])
def test_scratch_child_link_outside_root_is_refused(tmp_path: Path, child: str) -> None:
    root = tmp_path / "scratch"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = root / child
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            pytest.skip("directory links unavailable")
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True
        )
    with pytest.raises(StorageConfigError, match="outside"):
        make_cache(tmp_path, 10000)
    assert not list(outside.iterdir())


def make_cache(
    tmp: Path,
    limit_bytes: int,
    *,
    one_writer: bool = True,
    claim_stale_s: float = 5,
    claim_poll_s: float = 1,
    sleep: Callable[[float], None] = lambda s: None,
    clock: Callable[[], float] | None = None,
) -> ScratchCache:
    settings = scratch_settings(
        max_gb=limit_bytes / GIB,
        one_writer=one_writer,
        claim_stale_s=claim_stale_s,
        claim_poll_s=claim_poll_s,
    )
    return ScratchCache(tmp / "scratch", settings, Counters(), sleep=sleep, clock=clock)


def filler(data: bytes) -> Callable[[Path], None]:
    def fill(part: Path) -> None:
        part.write_bytes(data)

    return fill


def data_files(cache: ScratchCache) -> set[str]:
    return {p.name.split(".")[0] for p in cache.cache_dir.glob("*.data")}


def test_a_miss_fills_once_and_a_second_lease_hits(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 10_000)
    with cache.lease("a", 100, filler(b"x" * 100)) as lease:
        assert lease.file.read() == b"x" * 100
    with cache.lease("a", 100, filler(b"WRONG")) as lease:  # a hit never calls the filler
        assert lease.file.read() == b"x" * 100
    assert cache.counters.snapshot() == {"scratch.fills": 1, "scratch.hits": 1}
    assert not list(cache.cache_dir.glob("*.part")) and not list(cache.cache_dir.glob("*.claim"))


def test_the_entry_name_separates_key_size_and_checksum() -> None:
    names = {
        entry_name("k", 1, "a"),
        entry_name("k", 2, "a"),
        entry_name("k", 1, "b"),
        entry_name("j", 1, "a"),
        entry_name("k", 1, None),
    }
    assert len(names) == 5


def test_the_least_recently_used_unheld_entry_is_evicted_first(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 2500)
    for name in ("a", "b"):
        cache.lease(name, 1000, filler(name.encode() * 1000)).close()
    now = time.time()
    os.utime(cache.cache_dir / "a.data", (now - 200, now - 200))
    os.utime(cache.cache_dir / "b.data", (now - 100, now - 100))
    cache.lease("a", 1000, filler(b"")).close()  # a was used last: it is now the most recent
    cache.lease("c", 1000, filler(b"c" * 1000)).close()  # no room: the least recent, b, goes
    assert data_files(cache) == {"a", "c"}
    assert cache.counters.snapshot()["scratch.evicted"] == 1
    assert cache.used_bytes() <= cache.limit_bytes


def test_a_held_entry_is_never_evicted_and_a_full_scratch_of_held_files_stops_with_a_clear_message(
    tmp_path: Path,
) -> None:
    cache = make_cache(tmp_path, 2500)
    held_a = cache.lease("a", 1000, filler(b"a" * 1000))
    held_b = cache.lease("b", 1000, filler(b"b" * 1000))
    with pytest.raises(QuotaError) as info:
        cache.lease("c", 1000, filler(b"c" * 1000))
    message = str(info.value)
    assert (
        "2500" in message and "2000" in message and "1000" in message and "storage.scratch.max_gb" in message
    )
    assert data_files(cache) == {"a", "b"} and cache.used_bytes() == 2000  # nothing written past the limit
    assert not list(cache.cache_dir.glob("*.claim")) and not list(cache.cache_dir.glob("*.part"))
    held_a.close()
    cache.lease("c", 1000, filler(b"c" * 1000)).close()  # a is free now and is evicted
    assert data_files(cache) == {"b", "c"}
    held_b.close()


def test_a_file_larger_than_the_limit_is_refused(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 500)
    with pytest.raises(QuotaError, match="500"):
        cache.lease("big", 1000, filler(b"x" * 1000))
    assert cache.used_bytes() == 0


def test_the_limit_value_decides_what_fits(tmp_path: Path) -> None:
    for limit, fits in ((1999, 1), (2000, 2), (2999, 2), (3000, 3)):
        cache = make_cache(tmp_path / str(limit), limit)
        for i in range(3):
            cache.lease(f"e{i}", 1000, filler(b"x" * 1000)).close()
        assert len(data_files(cache)) == fits


@given(st.lists(st.integers(1, 900), min_size=1, max_size=15))
def test_property_the_used_size_never_passes_the_limit(
    tmp_path_factory: pytest.TempPathFactory, sizes: list[int]
) -> None:
    # The session-scoped factory is allowed under @given; a function-scoped `tmp_path` would be shared by all
    # examples (Hypothesis health check). One fresh numbered directory per example, under pytest's base temp.
    cache = make_cache(tmp_path_factory.mktemp("used-size"), 2000)
    for i, size in enumerate(sizes):
        cache.lease(f"e{i}", size, filler(b"x" * size)).close()
        assert cache.used_bytes() <= cache.limit_bytes


def test_an_entry_of_the_wrong_size_is_refilled(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 10_000)
    (cache.cache_dir / "a.data").write_bytes(b"short")
    with cache.lease("a", 100, filler(b"y" * 100)) as lease:
        assert lease.file.read() == b"y" * 100


def test_a_fill_that_fails_leaves_no_claim_and_no_part_and_a_later_lease_works(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 10_000)

    def failing(part: Path) -> None:
        part.write_bytes(b"half")
        raise RuntimeError("download broke")

    with pytest.raises(RuntimeError, match="download broke"):
        cache.lease("a", 100, failing)
    assert not list(cache.cache_dir.glob("*.claim")) and not list(cache.cache_dir.glob("*.part"))
    with cache.lease("a", 100, filler(b"z" * 100)) as lease:
        assert lease.file.read() == b"z" * 100


def test_a_fill_of_the_wrong_length_is_refused(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 10_000)
    with pytest.raises(Exception, match="expected 100"):
        cache.lease("a", 100, filler(b"x" * 99))
    assert data_files(cache) == set()


# ---- claims -----------------------------------------------------------------------------------------------------------
def test_a_waiter_polls_at_the_profile_interval_until_the_other_writer_finishes(
    tmp_path: Path,
) -> None:
    sleeps: list[float] = []
    cache_holder: list[ScratchCache] = []

    def other_process_finishes(seconds: float) -> None:
        sleeps.append(seconds)
        cache = cache_holder[0]
        (cache.cache_dir / "a.data").write_bytes(b"w" * 100)  # the writer that held the claim completed
        os.unlink(cache.cache_dir / "a.claim")

    cache = make_cache(tmp_path, 10_000, claim_stale_s=8, claim_poll_s=2, sleep=other_process_finishes)
    cache_holder.append(cache)
    (cache.cache_dir / "a.claim").write_text("{}")  # a live writer's claim (fresh)
    with cache.lease("a", 100, filler(b"NOT USED")) as lease:
        assert lease.file.read() == b"w" * 100
    assert sleeps == [2]  # storage.scratch.claim_poll_s, a profile value
    assert cache.counters.snapshot().get("scratch.fills") is None


def test_a_claim_older_than_the_profile_value_is_taken_over(tmp_path: Path) -> None:
    cache = make_cache(
        tmp_path, 10_000, claim_stale_s=5, clock=lambda: time.time() + 100
    )  # the claim looks 100 s old
    (cache.cache_dir / "a.claim").write_text("{}")  # the writer died
    with cache.lease("a", 100, filler(b"t" * 100)) as lease:
        assert lease.file.read() == b"t" * 100
    snap = cache.counters.snapshot()
    assert snap["scratch.claims_taken_over"] == 1 and snap["scratch.fills"] == 1
    assert not list(cache.cache_dir.glob("*.claim*"))


def test_a_younger_claim_is_not_taken_over_with_a_larger_stale_age(tmp_path: Path) -> None:
    sleeps: list[float] = []

    def stop_waiting(seconds: float) -> None:
        sleeps.append(seconds)
        raise TimeoutError("test ends the wait")

    cache = make_cache(
        tmp_path, 10_000, claim_stale_s=500, clock=lambda: time.time() + 100, sleep=stop_waiting
    )
    (cache.cache_dir / "a.claim").write_text("{}")
    with pytest.raises(TimeoutError):
        cache.lease("a", 100, filler(b"x" * 100))
    assert (cache.cache_dir / "a.claim").exists() and sleeps == [1]


@pytest.mark.parametrize("one_writer", [True, False])
def test_one_writer_per_file_creates_a_claim_only_when_the_profile_asks(
    tmp_path: Path, one_writer: bool
) -> None:
    cache = make_cache(tmp_path, 10_000, one_writer=one_writer)
    seen: list[bool] = []

    def fill(part: Path) -> None:
        seen.append(any(cache.cache_dir.glob("*.claim")))
        part.write_bytes(b"x" * 10)

    cache.lease("a", 10, fill).close()
    assert seen == [one_writer]


def test_several_processes_share_one_scratch_and_fill_a_file_once(tmp_path: Path) -> None:
    payload = tmp_path / "payload.bin"
    payload.write_bytes(os.urandom(4096))
    log = tmp_path / "fills.log"
    scratch = tmp_path / "shared-scratch"
    child = Path(__file__).with_name("scratch_child.py")
    with Children() as children:
        procs = [children.start(child, scratch, log, payload) for _ in range(3)]
        results = children.finish(timeout=120)
    assert [p.returncode for p in procs] == [0, 0, 0], results
    assert [out.strip() for out, _ in results] == ["4096"] * 3
    assert log.read_text(encoding="utf-8").splitlines() == [
        "fill"
    ]  # one writer, two processes waited and hit
    assert not list((scratch / "cache").glob("*.claim")) and not list((scratch / "cache").glob("*.part"))


# ---- through the layer ------------------------------------------------------------------------------------------------
def commit_big(store: Storage, name: str, size: int) -> Any:
    shard = shard_id_for("big", name)
    with store.shard_writer("s1", shard, "h", "d") as w:
        w.write_bytes("big.bin", os.urandom(size))
    return w.state


def test_scratch_max_gb_stops_an_upload_that_cannot_be_staged_and_leaves_nothing(
    root: Path, object_values: dict[str, Any]
) -> None:
    values = override(object_values, "scratch.max_gb", 100_000 / GIB)  # 100 kB
    store = Storage.open(settings_of(values), root, "run-q", sleep=lambda s: None)
    try:
        with pytest.raises(QuotaError, match="storage.scratch.max_gb"):
            commit_big(store, "toobig", 500_000)
        assert not list(store.scratch.staging_dir.iterdir())  # the staged bytes are gone
        assert store.scratch.used_bytes() <= store.scratch.limit_bytes
        assert store.read_state("s1", shard_id_for("big", "toobig")) is None
        assert commit_big(store, "fits", 50_000) is not None  # a smaller object still goes through
    finally:
        store.close()


def test_the_read_cache_setting_chooses_scratch_or_direct_reads(
    root: Path, posix_values: dict[str, Any]
) -> None:
    for cache_mode in ("scratch", "direct"):
        values = override(
            override(posix_values, "read.cache", cache_mode),
            "scratch.path",
            str(root / f"scratch-{cache_mode}"),
        )
        store = Storage.open(settings_of(values), root, f"run-{cache_mode}", sleep=lambda s: None)
        try:
            state = commit_big(store, cache_mode, 3000)
            key = state.files[0].key
            with store.open_listed(state, key) as handle:
                assert len(handle.read()) == 3000
            filled = store.counters.snapshot().get("scratch.fills", 0)
            assert filled == (1 if cache_mode == "scratch" else 0)
            assert bool(list(store.scratch.cache_dir.glob("*.data"))) is (cache_mode == "scratch")
        finally:
            store.close()


def test_a_scratch_copy_that_does_not_match_its_checksum_is_refused(posix_store: Storage) -> None:
    state = commit_big(posix_store, "corrupt", 3000)
    key = state.files[0].key
    with posix_store.backend.open_writer(key) as writer:
        writer.write(b"X" * 3000)  # same size, other bytes: the size check cannot see it, the checksum can
        writer.commit()
    with pytest.raises(Exception, match="checksum"):
        with posix_store.open_listed(state, key):
            pass
    assert not list(posix_store.scratch.cache_dir.glob("*.data"))
