"""Decode pool lifecycle with real worker processes: parity with the in-process decode, deadline kill, crash retry,
no process left behind after any outcome (including a killed parent), no lost or duplicated row."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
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
from pool_workers import cue_main, hang_before_ready_main, hang_first_start_main, never_ready_main
from stage_helpers import ConfigureProcess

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
    try:  # Linux: an exited process nobody has reaped yet (a zombie, e.g. under a container without an init) is gone
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="ascii", errors="replace")
    except OSError:  # no /proc (macOS) or the process vanished: the answer of os.kill stands
        return True
    return stat.rpartition(")")[2].split()[:1] != ["Z"]


class ManualClock:
    """TEST DOUBLE of the pool's `clock`: time moves only when the test advances it."""

    def __init__(self) -> None:
        self._now = 1000.0
        self._lock = threading.Lock()

    def __call__(self) -> float:
        with self._lock:
            return self._now

    def advance(self, seconds: float) -> None:
        with self._lock:
            self._now += seconds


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


def test_workers_give_the_same_answers_as_the_in_process_decode(
    root: Path, settings: DecodeSettings, configure_process: ConfigureProcess
) -> None:
    payloads = [h.png(1), h.jpeg(2), b"junk" * 40, h.jpeg(3)[:300], h.solid(), b""]
    configure_process(settings)
    expected = [analyse.analyse(p, settings) for p in payloads]
    with DecodePool(settings, workers=2, scratch=root) as pool:
        got = [f.result(timeout=60) for f in [pool.submit(p) for p in payloads]]
    assert [g.facts for g in got] == [e.facts for e in expected]
    assert [g.features for g in got] == [e.features for e in expected]
    assert [g.thumbnail for g in got] == [e.thumbnail for e in expected]


def test_a_hung_decode_is_killed_recorded_and_the_pool_goes_on(root: Path, settings: DecodeSettings) -> None:
    pool = DecodePool(settings, workers=1, worker_target=cue_main, scratch=root)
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


def test_a_crashing_decode_is_retried_in_a_fresh_worker_then_recorded(
    root: Path, settings: DecodeSettings
) -> None:
    pool = DecodePool(
        settings, workers=1, worker_target=cue_main, scratch=root
    )  # retry_limit is 1: two attempts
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


def test_workers_that_cannot_start_fail_the_pool_instead_of_looping(
    root: Path, settings: DecodeSettings
) -> None:
    pool = DecodePool(settings, workers=1, worker_target=never_ready_main, scratch=root)
    try:
        # D-N5: workers that EXIT before ready are named as that (not as killed by the start limit)
        with pytest.raises(PoolError, match=r"cannot start.*exited before becoming ready") as info:
            pool.submit(h.png(1)).result(timeout=120)
        assert "worker_start_timeout_s" not in str(info.value)
        with pytest.raises(PoolError):
            pool.submit(h.png(2)).result(timeout=10)
    finally:
        pool.close()
    assert pool.alive_pids() == []


def test_a_worker_that_hangs_before_ready_is_killed_and_the_pool_fails_after_the_startup_bound(
    root: Path, inp: Path
) -> None:
    """Real spawned workers that stay alive but never report ready: each is killed after
    `integrity.worker_start_timeout_s`, counted as a startup failure, and the pool gives up after retry_limit + 2."""
    values = h.override(h.profile_values(root, inp), "integrity.worker_start_timeout_s", 0.5)
    pool = DecodePool(h.settings_of(values), workers=1, worker_target=hang_before_ready_main, scratch=root)
    started = time.monotonic()
    try:
        # D-N5: workers the start limit killed are named as that, with the key and its value (never "exited")
        with pytest.raises(
            PoolError,
            match=r"cannot start.*not ready within integrity\.worker_start_timeout_s \(0\.5 s\).*killed",
        ) as info:
            pool.submit(h.png(1)).result(timeout=120)
        assert "exited" not in str(info.value)
        elapsed = time.monotonic() - started
        assert len(pool.started_pids()) == 3  # retry_limit 1: the first start and two replacements
        assert elapsed >= 3 * 0.5  # no worker was given up on before its bound ran out
    finally:
        pool.close()
    assert pool.alive_pids() == []


def test_a_slow_first_start_is_replaced_and_the_work_still_completes(
    root: Path, inp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = root / "first-worker.marker"
    monkeypatch.setenv("STAGES_HANG_ONCE_MARKER", str(marker))
    # D-N4: the pool's start bound runs on a clock the test moves (a labelled test double), so no wall-clock margin
    # decides the outcome: the normal replacement worker can take any time to start (a slow CI runner), and the hung
    # first worker is given up on exactly when the test says the bound has passed.
    clock = ManualClock()
    values = h.override(
        h.profile_values(root, inp), "integrity.worker_start_timeout_s", 8.0
    )  # virtual seconds
    pool = DecodePool(
        h.settings_of(values), workers=1, clock=clock, worker_target=hang_first_start_main, scratch=root
    )
    try:
        future = pool.submit(h.png(1))
        assert wait_until(marker.exists, 120)  # the first worker started and hangs (120 s only bounds a hang)
        assert not future.done() and len(pool.started_pids()) == 1
        clock.advance(
            7.9
        )  # inside the bound: the hung worker is not given up on (the pool polls every 0.5 s)
        time.sleep(1.2)  # a negative check only: it can miss a defect, it can never fail a correct pool
        assert not future.done() and len(pool.started_pids()) == 1
        clock.advance(0.2)  # past 8.0: killed, one replacement starts normally and does the file
        result = future.result(timeout=120)
        assert result.facts.status == "ok"
        assert len(pool.started_pids()) == 2  # the hung one was killed and one replacement did the file
    finally:
        pool.close()
    assert pool.alive_pids() == []


def test_a_failure_while_building_the_runner_leaves_no_worker(
    store: Storage, settings: DecodeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    created: list[DecodePool] = []

    class SpyPool(DecodePool):
        """Records the pools the pass creates (labelled test double around the real pool)."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            created.append(self)

    class BrokenRunner:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError("runner cannot be built")

    monkeypatch.setattr(run_mod, "DecodePool", SpyPool)
    monkeypatch.setattr(run_mod, "ShardRunner", BrokenRunner)
    with pytest.raises(RuntimeError, match="runner cannot be built"):
        run_decode_pass(store, settings)
    assert len(created) == 1 and created[0].started_pids() != []  # workers really were started ...
    assert created[0].alive_pids() == []  # ... and every one was stopped


def test_submit_after_close_fails_and_close_is_idempotent(root: Path, settings: DecodeSettings) -> None:
    pool = DecodePool(settings, workers=1, scratch=root)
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
    pool = DecodePool(settings, workers=2, worker_target=cue_main, scratch=root)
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
        [sys.executable, "-X", "faulthandler", str(HERE / "parent_child.py"), str(root), str(root)],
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
