"""Decode pool lifecycle with real worker processes: parity with the in-process decode, deadline kill, crash retry,
no process left behind after any outcome (including a killed parent), no lost or duplicated row."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

import stage_helpers as h
from curation.decode import DecodePool, PoolError, analyse, run_decode_pass
from curation.decode import run as run_mod
from curation.decode import shard as shard_mod
from curation.decode.settings import DecodeSettings
from curation.storage import Storage
from pool_workers import cue_main, never_ready_main

HERE = Path(__file__).resolve().parent


def pid_alive(pid: int) -> bool:
    """Operating-system liveness of a process id (no third-party package)."""
    if os.name == "nt":
        import ctypes

        kernel = getattr(ctypes, "WinDLL")("kernel32", use_last_error=True)  # noqa: B009
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_until(predicate: Any, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return bool(predicate())


@pytest.fixture
def settings(root: Path, inp: Path) -> DecodeSettings:
    values = h.override(h.profile_values(root, inp), "integrity.decode_time_limit_s", 1.5)
    return h.settings_of(values)


def test_workers_give_the_same_answers_as_the_in_process_decode(settings: DecodeSettings) -> None:
    payloads = [h.png(1), h.jpeg(2), b"junk" * 40, h.jpeg(3)[:300], h.solid(), b""]
    analyse.configure_process(settings)
    expected = [analyse.analyse(p, settings) for p in payloads]
    with DecodePool(settings, workers=2) as pool:
        got = [f.result(timeout=60) for f in [pool.submit(p) for p in payloads]]
    assert [g.facts for g in got] == [e.facts for e in expected]
    assert [g.features for g in got] == [e.features for e in expected]
    assert [g.thumbnail for g in got] == [e.thumbnail for e in expected]


def test_a_hung_decode_is_killed_recorded_and_the_pool_goes_on(settings: DecodeSettings) -> None:
    pool = DecodePool(settings, workers=1, worker_target=cue_main)
    try:
        started = time.monotonic()
        hung = pool.submit(b"HANG" + h.png(1))
        after = pool.submit(h.png(2))
        res = hung.result(timeout=60)
        assert (res.facts.status, res.facts.problem) == ("unprocessed", "decode_timeout")
        assert time.monotonic() - started < 30
        assert after.result(timeout=60).facts.status == "ok"  # the replacement worker answered the next file
        first = pool.started_pids()[0]
        assert not pid_alive(first) and len(pool.started_pids()) == 2
    finally:
        pool.close()
    assert pool.alive_pids() == [] and not any(pid_alive(p) for p in pool.started_pids())


def test_a_crashing_decode_is_retried_in_a_fresh_worker_then_recorded(settings: DecodeSettings) -> None:
    pool = DecodePool(settings, workers=1, worker_target=cue_main)  # retry_limit is 1: two attempts
    try:
        res = pool.submit(b"CRASH" + h.png(1)).result(timeout=60)
        assert (res.facts.status, res.facts.problem) == ("unprocessed", "worker_crash")
        assert wait_until(
            lambda: len(pool.started_pids()) == 3, 30
        )  # the first worker and one replacement per death
        assert pool.submit(h.png(2)).result(timeout=60).facts.status == "ok"
    finally:
        pool.close()
    assert pool.alive_pids() == []


def test_workers_that_cannot_start_fail_the_pool_instead_of_looping(settings: DecodeSettings) -> None:
    pool = DecodePool(settings, workers=1, worker_target=never_ready_main)
    try:
        with pytest.raises(PoolError):
            pool.submit(h.png(1)).result(timeout=120)
        with pytest.raises(PoolError):
            pool.submit(h.png(2)).result(timeout=10)
    finally:
        pool.close()
    assert pool.alive_pids() == []


def test_submit_after_close_fails_and_close_is_idempotent(settings: DecodeSettings) -> None:
    pool = DecodePool(settings, workers=1)
    pool.close()
    pool.close()
    with pytest.raises(PoolError):
        pool.submit(h.png(1)).result(timeout=5)
    assert pool.alive_pids() == []


def test_no_row_is_lost_or_duplicated_when_workers_are_killed(
    root: Path, inp: Path, store: Storage, settings: DecodeSettings
) -> None:
    files = {f"f{i:02d}.png": h.png(i, size=(40 + i, 30)) for i in range(8)}
    files["f03.png"] = b"HANG" + h.png(3)  # stays a file that starts with HANG: not an image either way
    files["f06.png"] = b"CRASH" + h.png(6)
    h.write_tree(inp, files)
    pool = DecodePool(settings, workers=2, worker_target=cue_main)
    try:
        report = run_decode_pass(store, settings, pool=pool)
    finally:
        pool.close()
    frows, grows = h.read_all(store, report)
    rows = h.by_path(frows)
    assert sorted(rows) == sorted(files) and len(frows) == len(
        files
    )  # exactly one row per listed file, in one shard
    assert (rows["f03.png"]["status"], rows["f03.png"]["problem"]) == ("unprocessed", "decode_timeout")
    assert (rows["f06.png"]["status"], rows["f06.png"]["problem"]) == ("unprocessed", "worker_crash")
    assert {p for p, r in rows.items() if r["status"] == "ok"} == set(files) - {"f03.png", "f06.png"}
    assert len(grows) == 6 and pool.alive_pids() == []


class RecordingPool(DecodePool):
    """TEST DOUBLE: a real pool that remembers every instance, so a test can look at its workers after the run."""

    instances: list[DecodePool] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        RecordingPool.instances.append(self)


@pytest.mark.parametrize(
    "failure", [RuntimeError("shard failed"), KeyboardInterrupt()], ids=["error", "interrupt"]
)
def test_no_worker_survives_a_failed_run(
    root: Path,
    inp: Path,
    store: Storage,
    settings: DecodeSettings,
    monkeypatch: pytest.MonkeyPatch,
    failure: BaseException,
) -> None:
    h.write_tree(inp, {"a.png": h.png(1), "b.png": h.png(2)})
    RecordingPool.instances = []
    monkeypatch.setattr(run_mod, "DecodePool", RecordingPool)

    def broken(self: Any, plan: Any) -> Any:
        raise failure

    monkeypatch.setattr(shard_mod.ShardRunner, "run", broken)
    with pytest.raises(type(failure)):
        run_decode_pass(store, settings)
    (pool,) = RecordingPool.instances
    assert pool.started_pids() and pool.alive_pids() == []
    assert not any(pid_alive(p) for p in pool.started_pids())


def test_workers_end_when_their_parent_is_killed(root: Path) -> None:
    (root / "in").mkdir(exist_ok=True)
    child = subprocess.Popen(
        [sys.executable, "-X", "faulthandler", str(HERE / "parent_child.py"), str(root)],
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "PYTHONPATH": str(HERE.parents[1] / "src")},
    )
    pids: list[int] = []
    try:
        assert child.stdout is not None
        pids = json.loads(child.stdout.readline())
        assert len(pids) == 2 and all(pid_alive(p) for p in pids)
        child.kill()  # no cleanup runs in the parent
        child.wait(timeout=30)
        assert wait_until(lambda: not any(pid_alive(p) for p in pids), 30), "a worker outlived its parent"
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=30)
        for p in pids:  # last resort, by recorded pid only
            if pid_alive(p):
                try:
                    os.kill(p, 9)
                except OSError:
                    pass
