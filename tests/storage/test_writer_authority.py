"""Win32/Linux CPU controls at the store boundary. Gates stay closed through the admission assertions."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from curation.apply.readonly import ReadOnlyExport
from curation.storage import Storage
from curation.storage.authority import Claim
from curation.storage.errors import CommitError
from curation.storage.pool import Unsettled
from curation.storage.state import state_key
from storage_helpers import settings_of, storage_values


def test_held_manifest_refuses_all_new_admissions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from curation.storage import posix

    settings = replace(settings_of(storage_values(tmp_path)), map_timeout_s=0.4)
    store = Storage.open(settings, tmp_path, "first")
    entered, release, finished = (threading.Event() for _ in range(3))
    original = posix._PosixWriter._commit

    def held(writer: Any) -> None:
        if writer.key == state_key("scores", "one"):
            entered.set()
            assert release.wait(10)
        original(writer)

    def write(_: int) -> None:
        try:
            with store.shard_writer("scores", "one", "old", "old") as writer:
                writer.write_bytes("part", b"first")
        finally:
            finished.set()

    monkeypatch.setattr(posix._PosixWriter, "_commit", held)
    try:
        with pytest.raises(Unsettled):
            store.map_writes(write, [0])
        assert entered.is_set() and not finished.is_set()
        for resume in (False, True):
            for run in ("first", "second"):
                with pytest.raises(CommitError, match=f"unsettled writer pid {os.getpid()}"):
                    Storage.open(replace(settings, resume=resume), tmp_path, run)
        with pytest.raises(CommitError, match="unsettled writer"):
            ReadOnlyExport(settings, tmp_path)
        release.set()
        assert finished.wait(5)
        with pytest.raises(CommitError, match="unsettled writer"):
            Storage.open(settings, tmp_path, "after-release")
    finally:
        release.set()
        store.close()


def test_a_reader_does_not_pin_a_released_custody_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import builtins
    from concurrent.futures import ThreadPoolExecutor

    from curation.storage import posix

    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "shared-reader")
    entered, release = threading.Event(), threading.Event()

    def held(path: Any, mode: str, **options: Any) -> Any:
        handle = builtins.open(path, mode, **options)
        if mode == "rb" and threading.current_thread().name.startswith("snapshot"):
            entered.set()
            if not release.wait(5):
                handle.close()
                raise AssertionError("custody reader was needed to release its issuer")
        return handle

    try:
        with ThreadPoolExecutor(1, thread_name_prefix="snapshot") as pool:
            try:
                with store.authority.claim("prepare", "scores/one", "attempt"):
                    monkeypatch.setattr(posix, "open", held, raising=False)
                    rows = pool.submit(lambda: list(store.authority.claims()))
                    assert entered.wait(5)
                assert not list(store.authority.claims())
            finally:
                release.set()
            assert [row.attempt for _, row in rows.result()] == ["attempt"]
    finally:
        store.close()


def test_writer_result_is_visible_only_after_claim_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "release")
    entered, release = threading.Event(), threading.Event()
    original = store.authority._release

    def held(key: str) -> None:
        entered.set()
        assert release.wait(5)
        original(key)

    try:
        writer = store.shard_writer("scores", "one", "v", "input")
        writer.write_bytes("part", b"part")
        monkeypatch.setattr(store.authority, "_release", held)
        with ThreadPoolExecutor(1) as pool:
            job = pool.submit(writer.commit)
            try:
                assert entered.wait(5)
                assert writer.state is None
            finally:
                release.set()
            assert job.result() is writer.result
    finally:
        store.close()


def test_legacy_writer_gate_is_read_in_its_original_directory(tmp_path: Path) -> None:
    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "legacy")
    try:
        folder = tmp_path / ".tmp" / "writer-fences"
        folder.mkdir(parents=True, exist_ok=True)
        gate = folder / ("a" * 32)
        gate.write_bytes(bytes(1) + os.getpid().to_bytes(4, "little"))
        custody = store.authority
        claim = Claim(
            custody.node, os.getpid(), custody.session, "prepare", "key", "attempt", gate.name, 0, version="1"
        )
        assert Claim.decode(claim.encode()) == claim and custody._healthy(claim)
        gate.write_bytes(bytes([1]) + os.getpid().to_bytes(4, "little"))
        assert not custody._healthy(claim)
    finally:
        store.close()


def test_new_run_reclaims_only_after_the_recorded_local_process_has_exited(tmp_path: Path) -> None:
    script = """
import os, sys
from pathlib import Path
from curation.storage import Storage
from storage_helpers import settings_of, storage_values
root = Path(sys.argv[1])
store = Storage.open(settings_of(storage_values(root)), root, "issuer")
with store.authority.claim("publish", "registry/state/scores/one.json", "attempt"):
    print(os.getpid(), flush=True)
    os._exit(0)
"""
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(str(p) for p in sys.path if p))
    proc = subprocess.Popen(
        [sys.executable, "-B", "-X", "faulthandler", "-c", script, str(tmp_path)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        stdout, stderr = proc.communicate(timeout=30)
        assert proc.returncode == 0, stderr
        issuer_pid = int(stdout.strip())
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(10)
    custody = tmp_path / "data" / "registry" / "custody"
    (marker,) = custody.iterdir()
    original = marker.read_bytes()
    assert Claim.decode(original).pid == issuer_pid
    reader = ReadOnlyExport(settings_of(storage_values(tmp_path)), tmp_path)
    reader.close()
    assert marker.read_bytes() == original
    for resume in (True, False):
        store = Storage.open(settings_of(storage_values(tmp_path), resume=resume), tmp_path, "successor")
        store.close()
    assert list(custody.iterdir()) == []


def test_held_cross_attempt_delete_fences_competing_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Storage.open(replace(settings_of(storage_values(tmp_path)), map_timeout_s=0.4), tmp_path, "sweep")
    entered, release = threading.Event(), threading.Event()
    failures: list[BaseException] = []
    with store.shard_writer("scores", "one", "A", "A") as old:
        old.write_bytes("part", b"A")
    with store.shard_writer("scores", "one", "A2", "A2") as current:
        current.write_bytes("part", b"A2")
    old_key = old.result.files[0].key
    delete = store.backend.delete

    def held(key: str) -> None:
        if key == old_key:
            entered.set()
            assert release.wait(10)
        delete(key)

    def sweep() -> None:
        try:
            store.sweep_orphans("scores", "one")
        except BaseException as exc:
            failures.append(exc)

    monkeypatch.setattr(store, "store_time", lambda: time.time() + store.settings.write.orphan_min_age_s + 1)
    monkeypatch.setattr(store.backend, "delete", held)
    thread = threading.Thread(target=sweep, daemon=True)
    thread.start()
    try:
        assert entered.wait(5), failures
        with pytest.raises(CommitError, match="sweep"):
            with store.shard_writer("scores", "one", "B", "B") as blocked:
                blocked.write_bytes("part", b"B")
        assert store.read_state("scores", "one") == current.result
        release.set()
        thread.join(5)
        assert not thread.is_alive() and not failures
        with store.shard_writer("scores", "one", "B", "B") as owner:
            owner.write_bytes("part", b"B")
        assert store.resume_check("scores", "one", "B", "B").done
        assert store.read_listed(owner.result, owner.result.files[0].key) == b"B"
    finally:
        release.set()
        thread.join(5)
        store.close()


def test_iterator_outlives_public_map_and_backend_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = replace(settings_of(storage_values(tmp_path)), map_timeout_s=0.2, teardown_timeout_s=0.1)
    store = Storage.open(settings, tmp_path, "iterator")
    entered, release, closed = (threading.Event() for _ in range(3))
    monkeypatch.setattr(store.backend, "close", closed.set)

    def items() -> Iterator[int]:
        entered.set()
        assert release.wait(8)
        yield 1

    try:
        with pytest.raises(Unsettled, match="map"):
            store.read_pool.map(int, items())
        assert entered.is_set()
        with pytest.raises(Unsettled, match="storage close"):
            store.close()
        assert not closed.is_set()
    finally:
        release.set()
    assert closed.wait(5)
    with pytest.raises(Unsettled, match="storage close"):
        store.close()
