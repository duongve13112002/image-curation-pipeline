"""Scratch under concurrency (QA round 1: F2 quota, F3 claims, F7 rollback, F8 leaks, F9 poll, long paths).

Scratch is a one-node cache; nothing here makes a durable result depend on it. Tests that claim something about
processes run real separate processes.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from test_storage_scratch import filler, make_cache

from curation.storage import QuotaError, StorageConfigError
from curation.storage import scratch as scratch_module
from curation.storage.pool import Counters
from curation.storage.scratch import ScratchCache
from storage_helpers import scratch_settings

GIB = 2**30


def child_env() -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(Path(__file__).parents[2] / "src"), str(Path(__file__).parent)]),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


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
    procs = [
        subprocess.Popen(
            [
                sys.executable,
                "-X",
                "faulthandler",
                "-B",
                str(child),
                str(scratch),
                "1000",
                "6",
                "100",
                str(release),
            ],
            env=child_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(3)
    ]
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
    results = [p.communicate(timeout=60) for p in procs]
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
            time.sleep(2.0)  # more than three times the stale age: only the heartbeat keeps the claim alive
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
    procs = [
        subprocess.Popen(
            [
                sys.executable,
                "-X",
                "faulthandler",
                "-B",
                str(child),
                str(tmp_path / "s"),
                str(log),
                str(payload),
                "2.5",
                "0.8",
                "0.1",
            ],
            env=child_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(3)
    ]
    results = [p.communicate(timeout=120) for p in procs]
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
