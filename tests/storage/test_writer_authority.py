"""Win32/Linux CPU controls at the store boundary. Gates stay closed through the admission assertions."""

from __future__ import annotations

import json
import os
import queue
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


def test_claim_uses_issuer_fence_and_refuses_fenced_or_missing_gate(tmp_path: Path) -> None:
    from curation.storage.authority import CustodyRegistry

    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "issuer")
    try:
        owner = store.authority
        observer = CustodyRegistry(store.backend, "b" * 32, tmp_path, tmp_path / "other", lease=3600)
        with owner.claim("prepare", "scores/example", "attempt"):
            observer.admit()
            owner.gate[0] = 1
            with pytest.raises(CommitError, match="unsettled writer"):
                observer.admit()
            owner.gate[0] = 0
            row = next(observer.claims())[1]
            assert not observer._healthy(replace(row, gate="c" * 32))
    finally:
        store.close()


def test_live_fence_lookup_uses_issuer_scratch_on_both_backends(store: Storage, tmp_path: Path) -> None:
    from curation.storage.authority import CustodyRegistry

    observer = CustodyRegistry(store.backend, "b" * 32, store.project_root, tmp_path / "observer", lease=3600)
    with store.authority.claim("prepare", "scores/example", "attempt"):
        observer.admit()


def test_claim_rejects_invalid_v3_fence_location() -> None:
    row = Claim(
        "node",
        os.getpid(),
        "a" * 32,
        "prepare",
        "target",
        "attempt",
        "b" * 32,
        0,
        version="3",
        fence_root="relative/writer-fences",
        gate_holder=os.getpid(),
        gate_token="c" * 32,
    )
    with pytest.raises(CommitError, match="invalid writer custody record"):
        Claim.decode(row.encode())


def test_v3_claim_round_trips_a_fence_root_with_newlines(tmp_path: Path) -> None:
    root = tmp_path / "line\nbreak" / "writer-fences"
    row = Claim(
        "node",
        os.getpid(),
        "a" * 32,
        "prepare",
        "target",
        "attempt",
        "b" * 32,
        0,
        version="3",
        fence_root=str(root),
        gate_holder=os.getpid(),
        gate_token="c" * 32,
    )
    assert Claim.decode(row.encode()) == row


@pytest.mark.parametrize("version", ["1", "2", "3"])
def test_claim_decode_rejects_wrong_field_count(tmp_path: Path, version: str) -> None:
    row = Claim(
        "node",
        os.getpid(),
        "a" * 32,
        "prepare",
        "target",
        "attempt",
        "b" * 32,
        0,
        version=version,
        fence_root=str(tmp_path / "writer-fences") if version == "3" else "",
        gate_holder=os.getpid() if version == "3" else 0,
        gate_token="c" * 32 if version == "3" else "",
    )
    raw = row.encode()
    assert Claim.decode(raw) == row
    with pytest.raises(CommitError):
        Claim.decode(raw + b"\nextra")
    with pytest.raises(CommitError):
        Claim.decode(raw.rsplit(b"\n", 1)[0])


@pytest.mark.parametrize("field,value", [(11, "0"), (11, str(2**32)), (12, "f" * 31), (12, "G" * 32)])
def test_claim_decode_rejects_invalid_v3_identity(tmp_path: Path, field: int, value: str) -> None:
    row = Claim(
        "node",
        os.getpid(),
        "a" * 32,
        "prepare",
        "target",
        "attempt",
        "b" * 32,
        0,
        version="3",
        fence_root=str(tmp_path / "writer-fences"),
        gate_holder=os.getpid(),
        gate_token="c" * 32,
    )
    fields = row.encode().split(b"\n")
    fields[field] = value.encode()
    with pytest.raises(CommitError, match="invalid writer custody record"):
        Claim.decode(b"\n".join(fields))


@pytest.mark.parametrize("shape", ["short", "long", "zero_holder"])
def test_worker_rejects_invalid_fence_identity(tmp_path: Path, shape: str) -> None:
    from curation.storage.authority import new_gate_record

    settings = settings_of(storage_values(tmp_path))
    parent = Storage.open(settings, tmp_path, "parent")
    try:
        gate = parent.authority.folder / ("f" * 32)
        record = new_gate_record()
        if shape == "short":
            record = record[:5]
        elif shape == "long":
            record += b"x"
        else:
            record = record[:1] + bytes(4) + record[5:]
        gate.write_bytes(record)
        with pytest.raises(CommitError, match="invalid worker fence identity"):
            Storage.open(
                settings, tmp_path, "child", worker_session=parent.authority.session, worker_fence=str(gate)
            )
    finally:
        parent.close()


@pytest.mark.parametrize("location", [None, 12, [], "relative/writer-fences", "bad\x00/writer-fences"])
def test_claim_decode_rejects_invalid_v3_roots(tmp_path: Path, location: object) -> None:
    row = Claim(
        "node",
        os.getpid(),
        "a" * 32,
        "prepare",
        "target",
        "attempt",
        "b" * 32,
        0,
        version="3",
        fence_root=str(tmp_path / "writer-fences"),
        gate_holder=os.getpid(),
        gate_token="c" * 32,
    )
    fields = row.encode().split(b"\n")
    fields[10] = json.dumps(location).encode()
    raw = b"\n".join(fields)
    with pytest.raises(CommitError):
        Claim.decode(raw)


def test_noncanonical_v3_root_is_unhealthy(tmp_path: Path) -> None:
    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "noncanonical")
    try:
        owner = store.authority
        with owner.claim("prepare", "scores/example", "attempt"):
            row = next(owner.claims())[1]
            root = owner.folder
            noncanonical = str(root.parent / "extra" / ".." / root.name)
            (root.parent / "extra").mkdir()
            assert not owner._healthy(replace(row, fence_root=noncanonical))
            assert not owner._healthy(replace(row, fence_root=str(root.parent / "wrong")))
    finally:
        store.close()


@pytest.mark.parametrize("error", [OSError, ValueError, RuntimeError])
def test_v3_fence_root_resolution_failure_is_unhealthy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    from curation import fspath

    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "resolution")
    try:
        with store.authority.claim("prepare", "scores/example", "attempt"):
            row = next(store.authority.claims())[1]
            with monkeypatch.context() as patch:

                def fail(_path: Path) -> Path:
                    raise error("invalid root")

                patch.setattr(fspath, "resolve", fail)
                assert not store.authority._healthy(row)
    finally:
        store.close()


def test_v3_forged_gate_and_changed_identity_are_refused(tmp_path: Path) -> None:
    from curation.storage.authority import CustodyRegistry, new_gate_record

    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "binding")
    observer = CustodyRegistry(store.backend, "b" * 32, tmp_path, tmp_path / "other", lease=3600)
    try:
        with store.authority.claim("prepare", "scores/example", "attempt"):
            row = next(observer.claims())[1]
            assert observer._healthy(row)
            foreign = tmp_path / "foreign" / "writer-fences"
            foreign.mkdir(parents=True)
            (foreign / row.gate).write_bytes(new_gate_record())
            assert not observer._healthy(replace(row, fence_root=str(foreign)))
            assert not observer._healthy(replace(row, gate_holder=row.gate_holder + 1))
            assert not observer._healthy(replace(row, gate_token="f" * 32))
            gate = store.authority.path
            foreign_gate = foreign / row.gate
            foreign_gate.write_bytes(bytes(5))
            assert not observer._healthy(replace(row, fence_root=str(foreign)))
            with gate.open("r+b") as stream:
                stream.seek(5)
                stream.write(bytes.fromhex("e" * 32))
            with pytest.raises(CommitError, match="unsettled writer"):
                observer.admit()
    finally:
        store.close()


def test_v3_gate_holder_death_is_unhealthy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from curation.storage import authority
    from curation.storage.base import write_bytes

    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "holder")
    try:
        with store.authority.claim("prepare", "scores/example", "attempt"):
            key, row = next(store.authority.claims())
            child_claim = replace(row, pid=row.pid + 1)
            write_bytes(store.backend, key, child_claim.encode())
            monkeypatch.setattr(authority, "_gone", lambda pid: pid == row.gate_holder)
            assert not store.authority._healthy(child_claim)
            with pytest.raises(CommitError, match="unsettled writer"):
                store.authority.admit()
    finally:
        store.close()


def test_parent_gate_accepts_real_child_claim(tmp_path: Path) -> None:
    from curation.storage.authority import CustodyRegistry

    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "parent")
    script = """
import os, sys
from pathlib import Path
from curation.storage import Storage
from storage_helpers import settings_of, storage_values
root = Path(sys.argv[1])
store = Storage.open(settings_of(storage_values(root)), root, 'child', worker_session=sys.argv[2], worker_fence=sys.argv[3])
try:
    with store.authority.claim('prepare', 'scores/child', 'attempt'):
        print(os.getpid(), flush=True)
        sys.stdin.readline()
finally:
    store.close()
"""
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(str(p) for p in sys.path if p))
    proc = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-X",
            "faulthandler",
            "-c",
            script,
            str(tmp_path),
            store.authority.session,
            str(store.authority.path),
        ],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        stdout = proc.stdout
        assert stdout is not None
        ready: queue.Queue[str] = queue.Queue()
        threading.Thread(target=lambda: ready.put(stdout.readline()), daemon=True).start()
        child_pid = int(ready.get(timeout=30).strip())
        observer = CustodyRegistry(store.backend, "b" * 32, tmp_path, tmp_path / "other", lease=3600)
        row = next(row for _, row in observer.claims() if row.target == "scores/child")
        assert row.pid == child_pid and row.pid != row.gate_holder
        assert row.gate_holder == os.getpid() and observer._healthy(row)
        assert proc.stdin is not None
        proc.stdin.write("done\n")
        proc.stdin.flush()
        _, stderr = proc.communicate(timeout=30)
        assert proc.returncode == 0, stderr
    finally:
        if proc.poll() is None:
            if proc.stdin is not None:
                proc.stdin.close()
            proc.wait(30)
        store.close()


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


def test_a_fenced_worker_claim_is_recovered_once_its_process_has_exited(tmp_path: Path) -> None:
    """T-CIFIX-1205B (R-031): a real child retains a fenced claim at close; the parent recovers it after exit."""
    import uuid

    from curation.storage.authority import CustodyRegistry, new_gate_record

    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "parent")
    script = """
import os, sys
from pathlib import Path
from curation.storage import Storage
from storage_helpers import settings_of, storage_values
root = Path(sys.argv[1])
store = Storage.open(settings_of(storage_values(root)), root, 'child', worker_session=sys.argv[2], worker_fence=sys.argv[3])
store.authority.abandon()
store.close()
print(os.getpid(), flush=True)
"""
    try:
        folder = store.authority.folder
        gate = folder / uuid.uuid4().hex  # a per-worker fence, as `WorkerLane` creates one
        gate.write_bytes(new_gate_record())
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(str(p) for p in sys.path if p))
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "faulthandler",
                "-c",
                script,
                str(tmp_path),
                store.authority.session,
                str(gate),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        child = int(proc.stdout.strip())
        custody = tmp_path / "data" / "registry" / "custody"

        def workers() -> list[Claim]:
            rows = [Claim.decode(p.read_bytes()) for p in custody.iterdir() if p.name.isalnum()]
            return [row for row in rows if row.kind == "worker"]

        (kept,) = workers()  # fenced: close kept it
        observer = CustodyRegistry(store.backend, "b" * 32, tmp_path, tmp_path / "other", lease=3600)
        assert kept.pid == child and not observer._healthy(kept) and observer._recoverable(kept)
        with store.authority.claim("publish", "scores/after-worker", "attempt"):
            pass
        assert workers() == []
    finally:
        store.close()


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


@pytest.mark.parametrize("owner", ["worker", "peer"])
@pytest.mark.parametrize("entry", ["claim", "admit"])
def test_a_claim_released_after_it_was_listed_is_not_unsettled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str, owner: str
) -> None:
    """T-S3RESUME (CI 47554849679, `test_s3_overlap.py::test_resume`): the parent lists another writer's claim, and
    before it checks the claim's health that writer ends cleanly: it releases the claim, then its gate file goes (a
    worker: its store close, then `cancel.Child.release_fence` after its exit; a peer writer with its own gate: its
    `prepare` claim ends, then its store close). That health check fails, yet the claim is settled, so neither `claim`
    nor `admit` may refuse it. The interleaving is forced in-line (no thread, no sleep). Counterpart: a worker claim
    that is still recorded while its gate is fenced stays refused."""
    from curation.storage import authority

    settings = settings_of(storage_values(tmp_path))
    store = Storage.open(settings, tmp_path, "parent")
    workers: list[Storage] = []
    try:
        gate = store.authority.folder / ("a" * 32)
        session = store.authority.session
        if owner == "worker":
            gate.write_bytes(authority.new_gate_record())
            other = Storage.open(settings, tmp_path, "worker", worker_session=session, worker_fence=str(gate))
            held: Any = None
        else:
            other = Storage.open(settings, tmp_path, "peer")
            gate = other.authority.path
            held = other.authority.claim("prepare", "scores/peer", "attempt")
            held.__enter__()
        workers.append(other)
        real = authority.CustodyRegistry._healthy
        ended: list[str] = []

        def end_owner_first(self: authority.CustodyRegistry, row: Claim) -> bool:
            if row.kind == owner.replace("peer", "prepare") and row.gate == gate.name and not ended:
                ended.append(row.gate)
                if held is not None:
                    held.__exit__(None, None, None)  # the peer's claim ends
                workers.pop().close(owner)  # a worker's close releases its claim; a peer's removes its gate
                # a worker's gate: removed as the lane's exit observer does once the worker has ended
                gate.unlink(missing_ok=True)
            return real(self, row)

        with monkeypatch.context() as patch:
            patch.setattr(authority.CustodyRegistry, "_healthy", end_owner_first)
            if entry == "claim":
                with store.authority.claim("prepare", "scores/example", "attempt"):
                    pass
            else:
                store.authority.admit()
        assert ended == [gate.name] and not gate.exists()
        fenced = store.authority.folder / ("b" * 32)
        fenced.write_bytes(authority.new_gate_record())
        fence = str(fenced)
        workers.append(Storage.open(settings, tmp_path, "worker", worker_session=session, worker_fence=fence))
        workers[0].authority.gate[0] = 1
        with pytest.raises(CommitError, match="unsettled writer"):
            store.authority.admit()
        workers[0].authority.gate[0] = 0
    finally:
        for worker in workers:
            worker.close("worker")
        store.close()


@pytest.mark.parametrize("released", [True, False], ids=["released", "recorded"])
@pytest.mark.parametrize("entry", ["admit", "sweep"])
def test_a_foreign_publish_released_after_it_was_listed_does_not_contend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str, released: bool
) -> None:
    """T-S3RESUME fix round 1 (review s3resrv2 F1): another writer's `publish` claim on `scores/example` is listed, then
    completed and its owner closed before the observer's health check (forced in-line, no thread, no sleep). Neither
    the object-backend `admit` rule against a foreign publish nor a same-target `sweep` may act on that released row.
    While the claim is still recorded, both keep refusing. The observer's backend name is switched to `object` to
    apply that backend's admission rule to real custody records."""
    from curation.storage import authority

    settings = settings_of(storage_values(tmp_path))
    store = Storage.open(settings, tmp_path, "parent")
    peer = Storage.open(settings, tmp_path, "peer")
    held = peer.authority.claim("publish", "scores/example", "attempt")
    held.__enter__()
    closed: list[bool] = []
    real = authority.CustodyRegistry._healthy

    def end_owner_first(self: authority.CustodyRegistry, row: Claim) -> bool:
        if released and row.kind == "publish" and row.gate == peer.authority.gate_id and not closed:
            closed.append(True)
            held.__exit__(None, None, None)  # the publish completes and releases its claim
            peer.close("peer")  # its owner closes: the gate goes, so the health check below fails
        return real(self, row)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(authority.CustodyRegistry, "_healthy", end_owner_first)
            if entry == "admit":
                patch.setattr(store.authority.backend, "name", "object")
                if released:
                    store.authority.admit()
                else:
                    with pytest.raises(CommitError, match="unsettled writer"):
                        store.authority.admit()
            elif released:
                with store.authority.claim("sweep", "scores/example", "attempt"):
                    pass
            else:
                deferred = "housekeeping deferred while publish owns scores/example"
                with pytest.raises(CommitError, match=deferred):
                    with store.authority.claim("sweep", "scores/example", "attempt"):
                        pass
        assert closed == ([True] if released else [])
    finally:
        if not closed:
            held.__exit__(None, None, None)
            peer.close("peer")
        store.close()
