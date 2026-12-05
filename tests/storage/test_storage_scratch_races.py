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
from curation.storage.scratch import ScratchCache, Usage, mark_progress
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
            # real size, also on Windows where a directory entry is stale; the geometric spare (PF-005) is a separate
            # `.spare` file that the used size also counts, never above the limit
            assert os.stat(staged.path).st_size == 100 * i
            assert 100 * i <= cache.used_bytes() <= cache.limit_bytes
        with pytest.raises(QuotaError, match="storage.scratch.max_gb"):
            staged.write(memoryview(b"z" * 300))
        assert cache.used_bytes() == 800  # the refused growth was rolled back and the spare dropped
        staged.write(memoryview(b"y" * 200))  # exactly the rest of the limit still fits
        assert cache.used_bytes() == 1000 <= cache.limit_bytes
        assert staged.finish().read_bytes() == b"y" * 1000
    finally:
        staged.discard()


def test_two_staged_files_written_at_once_never_pass_the_limit(tmp_path: Path) -> None:
    """What the admission guarantees (docs/storage-backends.md, Quota): it is optimistic, a step is reserved first
    (`truncate`), the total is checked afterwards and the step is rolled back when the limit is passed. So (i) the bytes
    actually written never exceed the limit, because a step is written only after its check passed, but (ii) a scan
    that runs between a reservation and its rollback sees the limit plus the steps in flight (one per writer). CI saw
    1100 with two writers and a step of 100: a test that asserted "the sampled total never passes the limit" asserted
    more than the design gives. Platform and Python independent: threads, `os.stat` and `truncate` on any OS."""
    step, writers, limit = 100, 2, 1000
    cache = make_cache(tmp_path, limit)
    errors: list[Exception] = []
    peak = [0]
    stop = threading.Event()
    lock = threading.Lock()
    completed = [0] * writers  # bytes whose write() returned (their check passed), per writer
    held_peak = [0]
    refused_at: list[
        tuple[int, int]
    ] = []  # (size of the staged file, completed bytes) when QuotaError arrived

    def watch() -> None:
        while not stop.is_set():
            peak[0] = max(peak[0], cache.used_bytes())

    def writer(me: int) -> None:
        staged = cache.staging_file()
        try:
            for _ in range(6):  # 600 bytes wanted by each: only one of them fits
                staged.write(memoryview(b"x" * step))
                with lock:  # after the write returned: a step that passed its check
                    completed[me] += step
                    held_peak[0] = max(held_peak[0], sum(completed))
                time.sleep(0.01)
            time.sleep(0.3)  # hold the bytes while the other writer tries
        except QuotaError as exc:
            errors.append(exc)
            with lock:  # the refused step must already be rolled back, before anything is discarded
                refused_at.append((os.stat(staged.path).st_size, completed[me]))
        finally:
            with lock:
                completed[me] = 0  # before the file goes away: the tracker never counts more than is held
            staged.discard()

    watcher = threading.Thread(target=watch)
    watcher.start()
    threads = [threading.Thread(target=writer, args=(i,)) for i in range(writers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stop.set()
    watcher.join()
    assert len(errors) >= 1, "both writers fitted: the limit was passed"  # (iii)
    assert held_peak[0] <= limit, f"bytes written passed the limit: {held_peak[0]}"  # (i)
    assert peak[0] <= limit + writers * step, (
        f"more than the steps in flight above the limit: {peak[0]}"
    )  # (ii)
    # the refusal rolled the step back: the file holds exactly the steps that passed (a missing rollback leaves `+ step`)
    assert refused_at and all(size == done for size, done in refused_at), refused_at
    assert cache.used_bytes() == 0 and not list(cache.staging_dir.iterdir())  # (iv)


def test_two_steps_admitted_at_the_same_moment_overshoot_by_the_steps_in_flight_and_are_both_rolled_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window of the CI failure, forced instead of waited for: a free-running test only reaches the rollback when
    two writers pass `make_room` at the same instant (rare, which is also why the sampled test above never proved the
    rollback). TEST SEAM: two barriers on this cache instance (never in production) make both writers see 900 + 100 in
    `make_room`, reserve, and scan only after both reserved: each scan sees 1100 = limit + two steps in flight, so both
    steps are rolled back, twice (the retry is forced alike), and both writers get `QuotaError`. Asserts the documented
    bound (reached, not exceeded), that the refusal left each file at the bytes that passed (a missing rollback leaves
    one step), and that the total is back to the 900 held before. Platform and Python independent: threads and `os.stat`."""
    step, limit = 100, 1000
    cache = make_cache(tmp_path, limit)
    holder = cache.staging_file()
    for _ in range(9):
        holder.write(memoryview(b"h" * step))  # 900 bytes held by a third file
    gate = threading.Barrier(2, timeout=30)
    writers = threading.local()  # only the two writer threads synchronise; the test thread's own scans do not
    real_room, real_used = cache.make_room, cache.used_bytes
    seen: list[int] = []

    def room(extra: int) -> object:
        if getattr(writers, "on", False):
            # both writers enter each round together: the retry's admission must not run while the other writer has not
            # rolled back yet, or it sees 1000 + 100, is refused in `make_room` and leaves the other alone at the gate
            # (CI window 15, Linux: `BrokenBarrierError` after the 30 s timeout)
            gate.wait()
        use = real_room(extra)  # admitted: 900 + 100 fits for each writer alone
        if getattr(writers, "on", False):
            gate.wait()
        return use

    def used() -> int:
        if not getattr(writers, "on", False):
            return real_used()
        gate.wait()  # both steps are reserved before either scans
        total = real_used()
        gate.wait()  # both scans are done before either rolls back
        seen.append(total)
        return total

    monkeypatch.setattr(cache, "make_room", room)
    monkeypatch.setattr(cache, "used_bytes", used)
    outcomes: list[tuple[str, int]] = []

    def writer() -> None:
        writers.on = True
        staged = cache.staging_file()
        try:
            staged.write(memoryview(b"x" * step))
            outcomes.append(("written", os.stat(staged.path).st_size))
        except QuotaError:
            outcomes.append(
                ("refused", os.stat(staged.path).st_size)
            )  # rolled back before the error is raised
        except Exception as exc:  # noqa: BLE001  a broken barrier or anything else must fail the test, not hang it
            outcomes.append((repr(exc), -1))
        finally:
            staged.discard()

    try:
        threads = [threading.Thread(target=writer) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        assert outcomes == [("refused", 0), ("refused", 0)], outcomes
        # two rounds, two scans each: 900 held + two steps in flight = 1100, above the limit (the window was reached) and
        # inside the documented bound, the limit plus one step per writer in flight (1200)
        assert seen == [900 + 2 * step] * 4, seen
        assert all(limit < total <= limit + 2 * step for total in seen), seen
        assert real_used() == 900  # back to what the third file holds
    finally:
        holder.discard()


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
    # a scan between a step's reservation and its rollback sees the limit plus one step per writer in flight (3 writers,
    # steps of 100); the bytes written never pass the limit, which the "at most one OK" outcome above proves
    assert peak <= 1000 + 3 * 100, f"more than the steps in flight above the shared limit: {peak}"
    assert not list((scratch / "staging").iterdir())


# ---- F3: a claim is never taken over while its owner lives -------------------------------------------------------------
def test_a_fill_slower_than_the_stale_age_with_three_contenders_fills_once(tmp_path: Path) -> None:
    fills: list[int] = []
    results: list[bytes] = []

    def contender() -> None:
        cache = make_cache(tmp_path, 100_000, claim_stale_s=3.0, claim_poll_s=0.05, sleep=time.sleep)

        def fill(part: Path) -> None:
            fills.append(1)
            for _ in range(100):  # 10 s, more than three times the stale age, but always progressing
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
        procs = [children.start(child, tmp_path / "s", log, payload, 10, 3.0, 0.1) for _ in range(3)]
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
        cache = make_cache(tmp_path, 100_000, claim_stale_s=3.0, claim_poll_s=0.05, sleep=time.sleep)

        def fill(part: Path) -> None:
            fills.append(1)
            for _ in range(150):  # 15 s: five stale ages, progress every 0.1 s
                time.sleep(0.1)
                mark_progress(part)
            part.write_bytes(b"p" * 100)

        with cache.lease("slow", 100, fill):
            pass
        done.set()

    thread = threading.Thread(target=owner)
    thread.start()
    time.sleep(0.5)
    waiter = make_cache(tmp_path, 100_000, claim_stale_s=3.0, claim_poll_s=0.05, sleep=time.sleep)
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
    # both passed the room check together: the room scan saw neither file
    monkeypatch.setattr(cache, "make_room", lambda extra: Usage(0, 0))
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
    # both passed the room check together: the room scan saw neither file
    monkeypatch.setattr(cache, "make_room", lambda extra: Usage(0, 0))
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
