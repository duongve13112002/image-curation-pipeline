"""T-AF-24 PF-005: a staged upload's quota accounting costs O(log n) cache scans, stays shared and survives its writer.

The reservation is the staged file's length on the scratch folder (what every process's scan counts); these tests
check the scan count, that spare bytes never evict, that `finish` cuts the spare and that a dead writer's spare is
reclaimed by another cache instance (the process-exit case: the handle is closed, the file stays).
"""

from __future__ import annotations

import math
import os
import time
from pathlib import Path
from typing import Any

import pytest

from curation.storage import QuotaError
from curation.storage import scratch as scratch_module
from curation.storage.pool import Counters
from curation.storage.scratch import ScratchCache
from storage_helpers import Children, scratch_settings

GIB = 2**30


def _cache(root: Path, limit: int, **kw: object) -> ScratchCache:
    return ScratchCache(root, scratch_settings(max_gb=limit / GIB, claim_stale_s=5), Counters(), **kw)  # type: ignore[arg-type]


def test_staged_writes_scan_the_cache_a_logarithmic_number_of_times(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Old bytes: two full scans per write, 64 writes x 2 x 10 entries = 1280 stats; now one scan pair per doubling."""
    entries, writes = 10, 64
    cache = _cache(tmp_path, 10_000)
    for i in range(entries):
        (cache.cache_dir / f"{i}.data").write_bytes(b"x")
    real = os.stat
    seen: list[str] = []

    def observed(path: str | os.PathLike[str], *args: Any, **kwargs: Any) -> os.stat_result:
        if str(path).endswith(".data"):
            seen.append(str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", observed)
    staged = cache.staging_file()
    try:
        for _ in range(writes):
            staged.write(memoryview(b"a"))
        monkeypatch.setattr(os, "stat", real)
        assert len(seen) <= 2 * entries * (math.log2(writes) + 1), len(seen)  # 140 here
        # the spare is cut before the upload reads the file
        assert staged.finish().read_bytes() == b"a" * writes
        assert os.stat(staged.path).st_size == writes == cache.used_bytes() - entries
    finally:
        staged.discard()


def test_spare_comes_only_from_free_room_and_never_evicts(tmp_path: Path) -> None:
    cache = _cache(tmp_path, 1000)
    entry = cache.cache_dir / "e.data"
    entry.write_bytes(b"e" * 600)  # unheld: evictable, so only the spare rule keeps it
    staged = cache.staging_file()
    try:
        for _ in range(4):
            staged.write(memoryview(b"s" * 100))
        assert entry.exists() and cache.counters.snapshot().get("scratch.evicted", 0) == 0
        assert 400 <= cache.used_bytes() - 600 <= 400 // 2 + 400  # spare at most half of the free room seen
        assert cache.used_bytes() <= cache.limit_bytes
    finally:
        staged.discard()


def test_spare_leaves_half_the_free_room_to_other_writers(tmp_path: Path) -> None:
    cache = _cache(tmp_path, 1000)
    first, second = cache.staging_file(), cache.staging_file()
    try:
        first.write(memoryview(b"f" * 400))  # nothing written before: exactly 400, no spare
        first.write(memoryview(b"f" * 100))  # free room after the 100 needed is 500: spare min(400, 500 // 2)
        assert os.stat(first.path).st_size == 500 and os.stat(first.spare_path).st_size == 250
        second.write(memoryview(b"s" * 250))  # the half left over still fits another writer
        assert cache.used_bytes() == 1000 <= cache.limit_bytes
    finally:
        first.discard()
        second.discard()


def test_a_live_spare_never_refuses_bytes_that_fit(tmp_path: Path) -> None:
    """Sonnet probe (AF24-C4): limit 700, A writes 16 x 10 bytes and holds spare, B's 400 bytes fit beside A's 160;
    old bytes (fix round 0): `QuotaError` (A's file held 310)."""
    cache = _cache(tmp_path, 700)
    a, b = cache.staging_file(), cache.staging_file()
    try:
        for _ in range(16):
            a.write(memoryview(b"a" * 10))
        assert cache.used_bytes() > 160  # A holds spare
        b.write(memoryview(b"b" * 400))  # drops A's spare instead of refusing
        assert cache.counters.snapshot().get("scratch.spare_dropped") == 1
        for _ in range(14):  # A goes on after losing its spare: every growth is checked again
            a.write(memoryview(b"a" * 10))
        assert cache.used_bytes() <= cache.limit_bytes
        assert a.finish().read_bytes() == b"a" * 300 and b.finish().read_bytes() == b"b" * 400
        assert cache.used_bytes() == 700
    finally:
        a.discard()
        b.discard()


def test_a_write_into_a_dropped_spare_is_checked_and_refused_when_full(tmp_path: Path) -> None:
    cache = _cache(tmp_path, 1000)
    first, second = cache.staging_file(), cache.staging_file()
    try:
        first.write(memoryview(b"f" * 400))
        first.write(memoryview(b"f" * 100))  # 250 bytes of spare
        second.write(memoryview(b"s" * 500))  # drops the spare: the folder is now full of real bytes
        with pytest.raises(QuotaError):  # its spare is gone: the growth is checked, rolled back, refused
            first.write(memoryview(b"f" * 10))
        assert os.stat(first.path).st_size == 500 and cache.used_bytes() == 1000
    finally:
        first.discard()
        second.discard()


def test_two_uploads_that_fit_side_by_side_still_fit(tmp_path: Path) -> None:
    """Codex probe (AF24-C4): 400 then 100 bytes held open, then a second 500-byte upload under a 1000-byte limit."""
    cache = _cache(tmp_path, 1000)
    first, second = cache.staging_file(), cache.staging_file()
    try:
        first.write(memoryview(b"f" * 400))
        first.write(memoryview(b"f" * 100))
        second.write(memoryview(b"s" * 500))
        assert cache.used_bytes() == 1000
    finally:
        first.discard()
        second.discard()


def test_a_dead_writers_reservation_stays_counted_until_another_instance_reclaims_it(tmp_path: Path) -> None:
    now = [0.0]
    writer = _cache(tmp_path, 1000)
    staged = writer.staging_file()
    for _ in range(4):
        staged.write(memoryview(b"d" * 100))
    reserved = writer.used_bytes()
    assert reserved > 400 and staged.spare_path.exists()  # it holds spare beyond the written bytes
    staged.file.close()  # the writer dies: the kernel drops its handle, the files and their lengths stay
    other = _cache(tmp_path, 1000, clock=lambda: now[0])
    assert other.used_bytes() == reserved  # the shared accounting still counts the dead writer's reservation
    now[0] = os.stat(staged.path).st_mtime + 6  # older than claim_stale_s on the folder's clock
    other.make_room(1000)  # needs the whole limit: only reclaiming the dead file and its spare makes it fit
    assert not staged.path.exists() and not staged.spare_path.exists() and other.used_bytes() == 0
    snap = other.counters.snapshot()
    assert snap.get("scratch.dead_reclaimed") == 1 and snap.get("scratch.spare_dropped") == 1


# ---- AF24-N1: a peer deleting the spare never crashes its owner (Windows refuses path operations on such a file) ----
def _refusing(path: Path, real: Any, *, delete: bool) -> Any:
    """A double of a path operation on `path` that fails like Windows while a peer's `os.unlink` holds the file: the
    peer's delete then completes (`delete`) or the file stays. Other paths go to the real call."""

    def refuse(target: Any, *args: Any, **kw: Any) -> Any:
        if Path(target) != path:
            return real(target, *args, **kw)
        if delete and path.exists():
            os.unlink(path)
        raise PermissionError(13, "Permission denied (test double of a delete-pending file)", str(path))

    return refuse


def test_a_spare_refused_while_writing_into_it_counts_as_lost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _cache(tmp_path, 1000)
    staged = cache.staging_file()
    try:
        staged.write(memoryview(b"a" * 100))
        staged.write(memoryview(b"b" * 100))  # reserves 100 bytes of spare
        assert staged._spare == 100
        monkeypatch.setattr(os, "truncate", _refusing(staged.spare_path, os.truncate, delete=True))
        staged.write(memoryview(b"c" * 10))  # a peer dropped the spare mid-write: checked like a reservation
        assert staged._spare == 0 and cache.used_bytes() == 210
        monkeypatch.undo()
        assert staged.finish().read_bytes() == b"a" * 100 + b"b" * 100 + b"c" * 10
    finally:
        staged.discard()


def test_a_spare_refused_while_reserving_it_reserves_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _cache(tmp_path, 1000)
    staged = cache.staging_file()
    refuse = _refusing(staged.spare_path, open, delete=False)
    try:
        staged.write(memoryview(b"a" * 100))
        monkeypatch.setattr(scratch_module, "open", refuse, raising=False)  # shadows the builtin
        staged.write(memoryview(b"b" * 100))  # would reserve spare; the old spare's name is being deleted
        assert staged._spare == 0 and not staged.spare_path.exists() and cache.used_bytes() == 200
        monkeypatch.undo()
        assert staged.finish().read_bytes() == b"a" * 100 + b"b" * 100
    finally:
        staged.discard()


def test_a_spare_that_refuses_removal_stays_counted_and_is_dropped_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _cache(tmp_path, 1000)
    staged = cache.staging_file()
    try:
        staged.write(memoryview(b"a" * 100))
        staged.write(memoryview(b"b" * 100))  # 100 bytes of spare
        monkeypatch.setattr(os, "unlink", _refusing(staged.spare_path, os.unlink, delete=False))
        staged.finish()  # the spare cannot be removed now: no crash, and the scan still counts it (never under)
        assert cache.used_bytes() == 300
        monkeypatch.undo()
        cache.make_room(800)  # a writer short of room drops it
        assert not staged.spare_path.exists() and cache.used_bytes() == 200
    finally:
        staged.discard()


def test_a_peer_dropping_spares_in_a_loop_never_crashes_the_owner(tmp_path: Path) -> None:
    """Delta review probe (AF24-N1): a second process drops spares in a tight loop while this one stages 4,000 small
    writes; on Windows the owner's spare operations then hit a file being deleted."""
    scratch, ready, stop, limit = tmp_path / "shared", tmp_path / "ready", tmp_path / "stop", 10_000_000
    cache = _cache(scratch, limit)
    child = Path(__file__).with_name("spare_drop_child.py")
    with Children() as children:
        dropper = children.start(child, scratch, limit, ready, stop)
        deadline = time.time() + 60
        while not ready.exists() and dropper.poll() is None and time.time() < deadline:
            time.sleep(0.01)
        assert ready.exists(), "the dropping process did not start"
        staged = cache.staging_file()
        written = 0
        try:
            for i in range(4000):
                staged.write(memoryview(b"x" * (1 + i % 7)))
                written += 1 + i % 7
            stop.write_text("stop")
            assert os.stat(staged.finish()).st_size == written
            assert cache.used_bytes() <= limit
        finally:
            stop.write_text("stop")
            staged.discard()
        ((out, err),) = children.finish(timeout=60)
    assert dropper.returncode == 0, err
    assert int(out) > 0  # the race happened: live spares were dropped under the owner
