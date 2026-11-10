"""Scratch under concurrency (QA round 1: F2 quota, F3 claims, F7 rollback, F8 leaks, F9 poll, long paths).

Scratch is a one-node cache; nothing here makes a durable result depend on it. Tests that claim something about
processes run real separate processes.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest
from test_storage_scratch import filler, make_cache

from curation.storage import QuotaError, StorageConfigError
from curation.storage import scratch as scratch_module
from curation.storage.pool import Counters
from curation.storage.scratch import ScratchCache, mark_progress
from storage_helpers import Children, scratch_settings

GIB = 2**30


# ---- F2: the limit holds for staged uploads ---------------------------------------------------------------------------
def test_many_small_writes_to_one_staged_file_stop_at_the_limit_and_are_counted_while_it_is_open(
    tmp_path: Path,
) -> None:
    cache = make_cache(tmp_path, 1000)
    staged = cache.staging_file()
    try:
        for i in range(1, 9):  # eight writes of 100 bytes; the file stays open between them
            staged.write(memoryview(b"y" * 100))
            assert (
                cache.used_bytes() == 100 * i
            )  # real size, also on Windows where a directory entry is stale
            assert os.stat(staged.path).st_size == 100 * i
        with pytest.raises(QuotaError, match="storage.scratch.max_gb"):
            staged.write(memoryview(b"z" * 300))
        assert cache.used_bytes() == 800  # the refused growth was rolled back
        staged.write(memoryview(b"y" * 200))  # exactly the rest of the limit still fits
        assert cache.used_bytes() == 1000 <= cache.limit_bytes
        assert staged.finish().read_bytes() == b"y" * 1000
    finally:
        staged.discard()


def test_two_staged_files_written_at_once_never_pass_the_limit(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 1000)
    errors: list[Exception] = []
    peak = [0]
    stop = threading.Event()

    def watch() -> None:
        while not stop.is_set():
            peak[0] = max(peak[0], cache.used_bytes())

    def writer() -> None:
        staged = cache.staging_file()
        try:
            for _ in range(6):  # 600 bytes wanted by each: only one of them fits
                staged.write(memoryview(b"x" * 100))
                time.sleep(0.01)
            time.sleep(0.3)  # hold the bytes while the other writer tries
        except QuotaError as exc:
            errors.append(exc)
        finally:
            staged.discard()

    watcher = threading.Thread(target=watch)
    watcher.start()
    threads = [threading.Thread(target=writer) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stop.set()
    watcher.join()
    assert len(errors) >= 1, "both writers fitted: the limit was passed"
    assert peak[0] <= cache.limit_bytes
    assert not list(cache.staging_dir.iterdir())


def test_staged_writers_in_separate_processes_never_pass_the_limit(tmp_path: Path) -> None:
    scratch = tmp_path / "shared"
    release = tmp_path / "release"
    child = Path(__file__).with_name("stage_child.py")
    with Children() as children:
        procs = [children.start(child, scratch, 1000, 6, 100, release) for _ in range(3)]
        # a second view of the shared folder, same limit
        watcher_cache = ScratchCache(scratch, scratch_settings(max_gb=1000 / GIB), Counters())
        peak = 0
        deadline = time.time() + 90
        while any(p.poll() is None for p in procs) and time.time() < deadline:
            peak = max(peak, watcher_cache.used_bytes())
            if peak >= 600 and not release.exists():
                time.sleep(1.0)  # let the slower processes run into the limit while the first holds its bytes
                release.write_text("go")
            time.sleep(0.02)
        results = children.finish(timeout=60)
    assert [p.returncode for p in procs] == [0, 0, 0], results
    outcomes = [out.strip() for out, _ in results]
    assert outcomes.count("OK") <= 1 and set(outcomes) <= {"OK", "QUOTA"}, outcomes
    assert peak <= 1000, f"the shared limit was passed: {peak}"
    assert not list((scratch / "staging").iterdir())


# ---- F3: a claim is never taken over while its owner lives -------------------------------------------------------------
def test_a_fill_slower_than_the_stale_age_with_three_contenders_fills_once(tmp_path: Path) -> None:
    fills: list[int] = []
    results: list[bytes] = []

    def contender() -> None:
        cache = make_cache(tmp_path, 100_000, claim_stale_s=0.6, claim_poll_s=0.05, sleep=time.sleep)

        def fill(part: Path) -> None:
            fills.append(1)
            for _ in range(20):  # 2 s, more than three times the stale age, but always progressing
                time.sleep(0.1)
                mark_progress(part)
            part.write_bytes(b"d" * 100)

        with cache.lease("slow", 100, fill) as lease:
            results.append(lease.file.read())

    threads = [threading.Thread(target=contender) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(fills) == 1 and results == [b"d" * 100] * 3


def test_three_processes_and_a_slow_fill_give_exactly_one_fill(tmp_path: Path) -> None:
    payload = tmp_path / "payload.bin"
    payload.write_bytes(os.urandom(2048))
    log = tmp_path / "fills.log"
    child = Path(__file__).with_name("scratch_child.py")
    with Children() as children:
        procs = [children.start(child, tmp_path / "s", log, payload, 2.5, 0.8, 0.1) for _ in range(3)]
        results = children.finish(timeout=120)
    assert [p.returncode for p in procs] == [0, 0, 0], results
    assert [out.strip() for out, _ in results] == ["2048"] * 3
    assert log.read_text(encoding="utf-8").splitlines() == ["fill"]  # fill took 3x the stale age


def test_a_claim_with_another_token_is_given_back_and_never_removed_by_the_old_owner(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 10_000, claim_stale_s=5)
    claim = cache.cache_dir / "a.claim"
    claim.write_text('{"token": "fresh-owner"}')  # a new owner's live claim
    cache._break_claim("a", "old-owner")  # a taker judged the old owner's claim stale, then lost the race
    assert claim.exists() and cache.counters.snapshot()["scratch.claim_break_undone"] == 1
    cache._release_claim("a", "old-owner")  # the old owner finishes late
    assert claim.exists(), "a claim of another owner must survive"
    cache._release_claim("a", "fresh-owner")
    assert not claim.exists()


def test_a_claim_refreshed_after_it_was_judged_stale_is_given_back(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 10_000, claim_stale_s=5)
    claim = cache.cache_dir / "a.claim"
    claim.write_text('{"token": "same"}')
    old = time.time() - 100
    os.utime(claim, (old, old))
    assert cache._claim_state("a") == (True, "same")  # stale ...
    os.utime(claim, None)  # ... the owner's heartbeat lands before the taker renames it
    cache._break_claim("a", "same")
    assert claim.exists() and "scratch.claims_taken_over" not in cache.counters.snapshot()


def test_claim_ages_come_from_the_folder_clock_not_the_local_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = make_cache(tmp_path, 10_000, claim_stale_s=5)
    (cache.cache_dir / "a.claim").write_text('{"token": "t"}')
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 10_000)  # this machine's clock is far ahead
    assert cache._claim_state("a") == (False, "t")  # still a fresh claim on the folder's clock


# ---- N3: a stalled owner cannot hold a claim without bound ----------------------------------------------------------
def test_a_blocked_fill_loses_its_claim_and_never_publishes_over_the_new_owner(tmp_path: Path) -> None:
    """The reviewer's probe C3: process A is alive but its fill makes no progress; a waiter must get the entry."""
    release = threading.Event()
    started = threading.Event()
    a_cache = make_cache(tmp_path, 100_000, claim_stale_s=0.3, claim_poll_s=0.05, sleep=time.sleep)
    b_cache = make_cache(tmp_path, 100_000, claim_stale_s=0.3, claim_poll_s=0.05, sleep=time.sleep)
    a_result: list[bytes] = []

    def a_fill(part: Path) -> None:
        started.set()
        assert release.wait(30)  # no progress at all: no write, no mark_progress
        part.write_bytes(b"A" * 100)

    def a_run() -> None:
        with a_cache.lease("stalled", 100, a_fill) as lease:
            a_result.append(lease.file.read())

    thread = threading.Thread(target=a_run)
    thread.start()
    try:
        assert started.wait(10)
        started_at = time.time()
        with b_cache.lease("stalled", 100, filler(b"B" * 100)) as lease:  # must not wait for A
            assert lease.file.read() == b"B" * 100
        assert time.time() - started_at < 5, "the waiter was held up by a stalled owner"
        release.set()  # A wakes up after B published
        thread.join(30)
        assert not thread.is_alive()
    finally:
        release.set()
        thread.join(30)
    assert a_result == [b"B" * 100]  # A noticed it lost the claim and used the new owner's result
    assert (b_cache.cache_dir / ("stalled.data")).read_bytes() == b"B" * 100
    assert a_cache.counters.snapshot()["scratch.claims_lost"] == 1
    assert not list(a_cache.cache_dir.glob("*.part")) and not list(a_cache.cache_dir.glob("*.claim"))


def test_a_slow_owner_that_keeps_progressing_is_never_taken_over(tmp_path: Path) -> None:
    fills: list[int] = []
    taken: list[int] = []
    done = threading.Event()

    def owner() -> None:
        cache = make_cache(tmp_path, 100_000, claim_stale_s=0.6, claim_poll_s=0.05, sleep=time.sleep)

        def fill(part: Path) -> None:
            fills.append(1)
            for _ in range(30):  # 3 s: five stale ages, progress every 0.1 s
                time.sleep(0.1)
                mark_progress(part)
            part.write_bytes(b"p" * 100)

        with cache.lease("slow", 100, fill):
            pass
        done.set()

    thread = threading.Thread(target=owner)
    thread.start()
    time.sleep(0.5)
    waiter = make_cache(tmp_path, 100_000, claim_stale_s=0.6, claim_poll_s=0.05, sleep=time.sleep)
    with waiter.lease("slow", 100, filler(b"x" * 100)):
        pass
    thread.join(30)
    taken.append(waiter.counters.snapshot().get("scratch.claims_taken_over", 0))
    assert fills == [1] and taken == [0] and done.is_set()


def test_an_exclusive_publish_never_replaces_a_complete_entry(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 10_000)
    entry = cache.cache_dir / "e.data"
    entry.write_bytes(b"first-owner" + b"." * 9)  # 20 bytes, complete
    part = cache.cache_dir / ("e." + "0" * 32 + ".part")
    part.write_bytes(b"x" * 20)
    cache._publish(part, entry, 20)
    assert entry.read_bytes().startswith(b"first-owner")  # not replaced
    wrong = cache.cache_dir / "w.data"
    wrong.write_bytes(b"short")  # a broken entry of another size is replaced
    part2 = cache.cache_dir / ("w." + "1" * 32 + ".part")
    part2.write_bytes(b"y" * 20)
    cache._publish(part2, wrong, 20)
    assert wrong.read_bytes() == b"y" * 20


def test_a_published_part_is_not_counted_twice(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 10_000)
    part = cache.cache_dir / ("e." + "0" * 32 + ".part")
    part.write_bytes(b"x" * 500)
    os.link(part, cache.cache_dir / "e.data")  # between the link and the unlink of a publish
    assert cache.used_bytes() == 500


def test_a_killed_taker_leaves_a_claim_copy_that_is_removed_when_old(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 1000, claim_stale_s=5)
    left = cache.cache_dir / ("a.stale-" + "2" * 32)
    left.write_text("{}")
    cache._reclaim_dead()
    assert left.exists()  # young: a taker may still be checking it
    old = time.time() - 1000
    os.utime(left, (old, old))
    cache._reclaim_dead()
    assert not left.exists() and cache.counters.snapshot()["scratch.taker_leftovers_removed"] == 1


# ---- N2: a staged upload is protected through its whole life -----------------------------------------------------------------
def test_a_finished_staged_file_is_not_reclaimed_by_another_process_while_it_waits_for_its_upload(
    tmp_path: Path,
) -> None:
    cache = make_cache(tmp_path, 100_000, claim_stale_s=5)
    staged = cache.staging_file()
    try:
        staged.write(memoryview(b"u" * 500))
        staged.finish()  # what a commit does just before the upload starts
        child = Path(__file__).with_name("reclaim_child.py")
        with Children() as children:
            children.start(child, cache.root, 5, 10_000)  # its clock says every file is 10,000 s old
            ((out, err),) = children.finish(timeout=60)
        assert "reclaimed=False staged_left=1" in out, (out, err)
        assert staged.path.exists()
    finally:
        staged.discard()
    assert not staged.path.exists()


# ---- F7: the concurrent-reservation rollback ----------------------------------------------------------------------------
def test_a_reservation_that_overshoots_because_of_a_concurrent_process_is_rolled_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = make_cache(tmp_path, 1000)
    other = cache.cache_dir / ("0" * 40 + ".other.part")
    other.write_bytes(b"\0" * 600)  # another process reserved 600 bytes a moment ago (it is alive)
    monkeypatch.setattr(cache, "make_room", lambda extra: None)  # both passed the room check together
    with pytest.raises(QuotaError, match="concurrent processes"):
        cache.lease("late", 600, filler(b"x" * 600))
    assert not [p for p in cache.cache_dir.glob("*.part") if "late" not in p.name and p != other]
    assert cache.used_bytes() == 600 <= cache.limit_bytes  # nothing of ours is left reserved
    assert not list(cache.cache_dir.glob("*.claim"))


def test_a_staged_write_that_overshoots_because_of_a_concurrent_process_is_rolled_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reservation (truncate before the write) is what the other process sees; without it both would fit."""
    cache = make_cache(tmp_path, 1000)
    other = cache.staging_dir / ("4" * 32 + ".stage")
    other.write_bytes(b"\0" * 600)  # another process's upload holds 600 bytes
    staged = cache.staging_file()
    monkeypatch.setattr(cache, "make_room", lambda extra: None)  # both passed the room check together
    try:
        with pytest.raises(QuotaError, match="concurrent processes"):
            staged.write(memoryview(b"x" * 600))
        assert os.stat(staged.path).st_size == 0  # the refused growth was rolled back
        assert cache.used_bytes() == 600 <= cache.limit_bytes
    finally:
        staged.discard()


def test_a_taker_gives_back_a_stale_claim_that_holds_another_token(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 10_000, claim_stale_s=5)
    claim = cache.cache_dir / "a.claim"
    claim.write_text('{"token": "second-owner"}')
    old = time.time() - 100
    os.utime(claim, (old, old))  # stale, but not the claim the taker read
    cache._break_claim("a", "first-owner")
    assert claim.exists() and cache.counters.snapshot()["scratch.claim_break_undone"] == 1
    assert "scratch.claims_taken_over" not in cache.counters.snapshot()


# ---- F8: leftovers of dead processes -----------------------------------------------------------------------------------
def test_dead_partial_and_staged_files_are_reclaimed_and_reported_apart(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 1000, claim_stale_s=5)
    dead_part = cache.cache_dir / ("1" * 40 + ".dead.part")
    dead_stage = cache.staging_dir / ("2" * 32 + ".stage")
    for path in (dead_part, dead_stage):
        path.write_bytes(b"\0" * 400)
        past = time.time() - 1000
        os.utime(path, (past, past))
    with cache.lease("fresh", 900, filler(b"f" * 900)) as lease:  # needs the room the dead files hold
        assert len(lease.file.read()) == 900
    assert not dead_part.exists() and not dead_stage.exists()
    assert cache.counters.snapshot()["scratch.dead_reclaimed"] == 2


def test_running_fills_and_uploads_are_not_reclaimed_and_the_message_names_them(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 1000, claim_stale_s=5)
    live_part = cache.cache_dir / ("3" * 40 + ".live.part")
    live_part.write_bytes(b"\0" * 300)  # refreshed just now: a running fill
    held = cache.staging_file()  # an open upload, even when it looks old
    held.write(memoryview(b"u" * 300))
    past = time.time() - 1000
    os.utime(held.path, (past, past))
    try:
        with pytest.raises(QuotaError) as info:
            cache.lease("big", 900, filler(b"b" * 900))
        text = str(info.value)
        assert "600 bytes belong to fills or uploads that are still running" in text
        assert "0 bytes are cache entries" in text
        assert live_part.exists() and held.path.exists()
    finally:
        held.discard()


# ---- long paths, clock, key ---------------------------------------------------------------------------------------------
def test_a_scratch_path_that_would_pass_the_windows_limit_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scratch_module, "IS_WINDOWS", True)
    long_root = tmp_path / ("d" * 120) / ("e" * 80)
    with pytest.raises(StorageConfigError, match="Windows path limit"):
        ScratchCache(long_root, scratch_settings(), Counters())
    assert not long_root.exists()
    ScratchCache(tmp_path / "short", scratch_settings(), Counters())  # a short path is fine


def test_the_folder_supplies_its_own_clock(tmp_path: Path) -> None:
    cache = make_cache(tmp_path, 1000)
    assert abs(cache.now() - time.time()) < 5  # the same machine here; the source is a touched file
    assert (tmp_path / "scratch" / ".clock").exists()
