"""Public generation cutoffs using actual spawned workers, committed frames and an unread OS pipe."""

from __future__ import annotations

import gc
import os
import subprocess
import threading
import time
import weakref
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import IO, Any

import pytest

from curation.decode import DecodePool, DecodeSettings, PoolError, frames
from curation.decode.analyse import Analysis, unknown_facts
from curation.gpu_pass import stdio


@pytest.fixture
def settings(root: Path, inp: Path) -> DecodeSettings:
    import stage_helpers as h

    return h.settings_of(h.profile_values(root, inp))


def worker(marker: Path, hold_first: bool, conn: Any, settings: DecodeSettings) -> None:
    if hold_first:
        try:
            marker.touch(exist_ok=False)
        except FileExistsError:
            pass
        else:
            marker.write_text(str(os.getpid()), encoding="ascii")
            conn.send("ready")
            threading.Event().wait()
    conn.send("ready")
    while conn.recv_bytes():
        conn.send(Analysis(unknown_facts("unprocessed", "fixture"), None, None, 1))


def test_held_decode_preflight_returns_with_lease_then_releases_store(
    root: Path, inp: Path, settings: DecodeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    import stage_helpers as h
    from curation import cancel
    from curation.decode import run_decode_pass
    from curation.storage import Storage

    store = h.open_store(root)
    reference = weakref.ref(store)
    keep = [store]
    entered, release, ended = (threading.Event() for _ in range(3))
    errors: list[BaseException] = []

    def read(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        assert release.wait(10)
        raise OSError("released")

    def run() -> None:
        try:
            run_decode_pass(keep[0], replace(settings, teardown_timeout_s=0.2))
        except BaseException as exc:
            errors.append(exc)
        finally:
            ended.set()

    monkeypatch.setattr(Storage, "input_view", read)
    with cancel.scope():
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        try:
            assert entered.wait(10), errors
            cancel.request("decode preflight control")
            assert ended.wait(1) and isinstance(errors[0], cancel.Cancelled)
            assert "decode preflight reads" in str(errors[0])
        finally:
            release.set()
            thread.join(5)
    store.close()
    keep.clear()
    del store
    deadline = time.monotonic() + 5
    while reference() is not None and time.monotonic() < deadline:
        gc.collect()
        time.sleep(0.01)
    assert reference() is None


def test_confirmed_exit_admits_a_replacement_while_original_request_write_is_borrowed(
    tmp_path: Path, settings: DecodeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Retain one reader on the first actual child's input. Killing it cannot finish the original write.
    readers: list[IO[bytes]] = []
    recorded: list[subprocess.Popen[bytes]] = []
    real = subprocess.Popen
    killed: list[int] = []
    kill = real.kill

    def terminate(proc: subprocess.Popen[bytes]) -> None:
        assert any(proc is owned for owned in recorded), "kill must use an adopted process handle"
        killed.append(proc.pid)
        kill(proc)

    def forbid_signal(pid: int, sig: int) -> None:
        pytest.fail(f"unexpected Windows PID or console signal ({pid}, {sig})")

    if os.name == "nt":
        monkeypatch.setattr(os, "kill", forbid_signal)
        monkeypatch.setattr(real, "kill", terminate)

    def start(argv: list[str], **kwargs: Any) -> subprocess.Popen[bytes]:
        if stdio.__file__ not in argv or readers:
            proc = real(argv, **kwargs)
        else:
            r, w = os.pipe()
            reader, writer = os.fdopen(r, "rb"), os.fdopen(w, "wb")
            try:
                proc = real(argv, **(kwargs | {"stdin": reader}))
            except BaseException:
                reader.close()
                writer.close()
                raise
            proc.stdin = writer
            readers.append(reader)
        recorded.append(proc)
        return proc

    monkeypatch.setattr(subprocess, "Popen", start)
    cfg = replace(settings, decode_time_limit_s=0.4, teardown_timeout_s=5.0)
    pool = DecodePool(
        cfg, workers=1, scratch=tmp_path, worker_target=partial(worker, tmp_path / "first", True)
    )
    try:
        timed = pool.submit(bytes(8 * 1024 * 1024)).result(40)
        assert timed.facts.problem == "decode_timeout"
        assert pool.submit(b"next").result(40).facts.problem == "fixture"
        assert len(recorded) == 2 and recorded[0].poll() is not None
        assert int((tmp_path / "first").read_text(encoding="ascii")) == recorded[0].pid
        if os.name == "nt":
            assert killed == [recorded[0].pid]
        with pytest.raises(PoolError, match="request pipe write"):
            pool.close()
        (row,) = pool.unsettled
        assert row.pid == recorded[0].pid and row.exit_code is not None and row.signal_entered is not None
        assert recorded[0].stdin is not None and not recorded[0].stdin.closed
    finally:
        for reader in readers:
            reader.close()
        for proc in recorded:
            if proc.poll() is None:
                proc.kill()
            proc.wait(10)
        try:
            pool.close()
        except PoolError:
            pass


@pytest.mark.parametrize("visible", [True, False])
def test_first_due_observation_uses_committed_sequence(
    tmp_path: Path, settings: DecodeSettings, monkeypatch: pytest.MonkeyPatch, visible: bool
) -> None:
    from curation import cancel
    from curation.decode.generation import Generation

    now = [100.0]
    observed: list[tuple[float, int]] = []
    assigned, scan_due = threading.Event(), threading.Event()
    scan = DecodePool._scan

    def gated(pool: DecodePool, gen: Generation) -> float:
        if gen.task is not None and not observed:
            assigned.set()
            if not scan_due.is_set():
                return cancel.POLL_S
            assert gen.sequence is not None
            observed.append((now[0] - gen.deadline, gen.sequence.read()))
        return scan(pool, gen)

    monkeypatch.setattr(DecodePool, "_scan", gated)
    cfg = replace(settings, decode_time_limit_s=1.0, teardown_timeout_s=5.0)
    pool = DecodePool(
        cfg,
        workers=1,
        clock=lambda: now[0],
        scratch=tmp_path,
        worker_target=partial(worker, tmp_path / "first", not visible),
    )
    try:
        future = pool.submit(b"x")
        assert assigned.wait(30)
        with cancel.publications:
            gen = pool._workers[0]
            assert gen.sequence is not None
            if visible:
                assert cancel.publications.wait_for(
                    lambda: gen.sequence is not None and gen.sequence.read() == 2, 10
                )
            now[0] = gen.deadline
            scan_due.set()
            cancel.publications.notify_all()
        assert future.result(10).facts.problem == ("fixture" if visible else "decode_timeout")
        assert observed == [(0.0, 2 if visible else 1)]
    finally:
        pool.close()


def test_complete_frame_reserves_projection_until_its_original_limit(
    tmp_path: Path, settings: DecodeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, release = threading.Event(), threading.Event()
    read = frames.read_frame

    def held(folder: Path, number: int) -> Any:
        if number == 2:
            entered.set()
            assert release.wait(15)
        return read(folder, number)

    monkeypatch.setattr(frames, "read_frame", held)
    cfg = replace(settings, decode_time_limit_s=0.3, teardown_timeout_s=3.0)
    pool = DecodePool(
        cfg, workers=1, scratch=tmp_path, worker_target=partial(worker, tmp_path / "first", False)
    )
    try:
        future = pool.submit(b"x")
        assert entered.wait(30)
        with pytest.raises(PoolError, match="projection"):
            future.result(8)
        assert len(pool.started_pids()) == 1 and not release.is_set()
        with pytest.raises(PoolError, match="unresolved"):
            pool.close()
        sealed = pool.unsettled
    finally:
        release.set()
    with pytest.raises(PoolError):
        pool.close()
    assert pool.unsettled == sealed
