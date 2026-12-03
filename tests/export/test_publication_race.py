"""F-001, R-002: a delayed old export must not replace the current committed export pointer."""

import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "storage"))
from curation.export.errors import ExportPublishError
from curation.export.run import LATEST_KEY, expected_latest, publish
from curation.storage import Storage, StorageError
from curation.storage.authority import REVOKED
from curation.storage.errors import CommitError
from storage_helpers import settings_of, storage_values


def test_delayed_old_publisher_cannot_overwrite_new(tmp_path, monkeypatch):
    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "owner")
    entered, release = threading.Event(), threading.Event()
    errors = []
    try:

        def commit(run):
            with store.shard_writer("export", "all", "sha256:" + "1" * 64, "sha256:" + "2" * 64) as writer:
                writer.write_bytes(
                    "report.json", json.dumps({"built_by_run": run, "format": "parquet"}).encode()
                )
                writer.write_bytes("a/manifest.parquet", b"synthetic manifest")
            return writer.result

        old = commit("old")
        original = store.open_writer

        def scheduled_writer(key):
            writer = original(key)
            if key == LATEST_KEY and threading.current_thread().name == "old-publisher":
                original_commit = writer.commit

                def wait_then_commit():
                    entered.set()
                    if not release.wait(10):
                        raise TimeoutError("publisher was not released")
                    return original_commit()

                # test double: scheduling seam only; actual atomic writer commits the bytes.
                writer.commit = wait_then_commit
            return writer

        monkeypatch.setattr(store, "open_writer", scheduled_writer)

        def old_publish():
            try:
                publish(store, old)
            except Exception as exc:
                errors.append(exc)

        thread = threading.Thread(target=old_publish, name="old-publisher")
        thread.start()
        try:
            assert entered.wait(10)
            result = []
            starting = threading.Event()

            def newer():
                try:
                    starting.set()
                    new = commit("new")
                    publish(store, new)
                    result.append(new)
                except Exception as exc:
                    errors.append(exc)

            newer_thread = threading.Thread(target=newer)
            newer_thread.start()
            assert starting.wait(10)
            newer_thread.join(0.2)
            assert newer_thread.is_alive()
        finally:
            release.set()
            thread.join(12)
            newer_thread.join(12)
        assert not thread.is_alive() and not newer_thread.is_alive() and not errors
        new = result[0]
        assert json.loads(store.backend.read(LATEST_KEY)) == expected_latest(store, new)
    finally:
        store.close()


def test_obsolete_shard_is_refused(tmp_path):
    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "owner")
    try:
        with store.shard_writer("export", "all", "sha256:" + "1" * 64, "sha256:" + "2" * 64) as writer:
            writer.write_bytes("report.json", b"{}")
        old = writer.result
        with store.shard_writer("export", "all", "sha256:" + "1" * 64, "sha256:" + "2" * 64) as writer:
            writer.write_bytes("report.json", b"{}")
        with pytest.raises(ExportPublishError, match="obsolete"):
            publish(store, old)
    finally:
        store.close()


def test_recovered_claim_refuses_pointer(tmp_path, monkeypatch):
    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "owner")
    try:
        with store.shard_writer("export", "all", "sha256:" + "1" * 64, "sha256:" + "2" * 64) as writer:
            writer.write_bytes("report.json", b'{"built_by_run":"run","format":"parquet"}')
        state = writer.result
        original = store.open_writer

        def recovering_writer(key):
            result = original(key)
            if key == LATEST_KEY:
                commit = result.commit

                def recover_then_commit():
                    claim = next(iter(store.authority.held))
                    marker = f"{REVOKED}/{claim.rsplit('/', 1)[-1]}"
                    assert store.backend.create_if_absent(marker, b"recovered")
                    return commit()

                result.commit = recover_then_commit
            return result

        monkeypatch.setattr(store, "open_writer", recovering_writer)
        with pytest.raises(CommitError, match="recovered"):
            publish(store, state)
        assert store.stat(LATEST_KEY) is None
    finally:
        store.close()


def test_reused_run_interruption_preserves_old_files_and_retry(tmp_path, monkeypatch):
    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "owner")
    try:

        def commit(content):
            with store.shard_writer("export", "all", "sha256:" + "1" * 64, "sha256:" + "2" * 64) as writer:
                writer.write_bytes("report.json", b'{"built_by_run":"run","format":"parquet"}')
                writer.write_bytes("a/manifest.parquet", content)
            return writer.result

        old = commit(b"old manifest")
        old_doc = publish(store, old)
        before = {key: store.backend.read(key) for key in old_doc["files"]}
        new = commit(b"new manifest")
        original = store.open_writer

        def fail_pointer(key):
            writer = original(key)
            if key == LATEST_KEY:

                def fail():
                    raise OSError("injected pointer failure")

                writer.commit = fail
            return writer

        with monkeypatch.context() as patch:
            patch.setattr(store, "open_writer", fail_pointer)
            with pytest.raises(OSError, match="injected"):
                publish(store, new)
        assert json.loads(store.backend.read(LATEST_KEY)) == old_doc
        assert {key: store.backend.read(key) for key in before} == before
        new_doc = publish(store, new)
        assert new_doc["manifests"]["a"] != old_doc["manifests"]["a"]
        assert store.backend.read(new_doc["manifests"]["a"]) == b"new manifest"
    finally:
        store.close()


@pytest.mark.parametrize("damage", ["short", "altered"])
def test_copy_refuses_unverified_source_bytes(tmp_path, monkeypatch, damage):
    store = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "owner")
    try:
        with store.shard_writer("export", "all", "sha256:" + "1" * 64, "sha256:" + "2" * 64) as writer:
            writer.write_bytes("report.json", b'{"built_by_run":"run","format":"parquet"}')
            writer.write_bytes("a/manifest.parquet", b"source bytes")
        state = writer.result
        original = store.backend.read_range

        def damaged(key, offset, length):
            data = original(key, offset, length)
            if key.endswith("manifest.parquet"):
                return data[:-1] if damage == "short" else bytes([data[0] ^ 1]) + data[1:]
            return data

        monkeypatch.setattr(store.backend, "read_range", damaged)
        with pytest.raises(StorageError, match="short read|checksum"):
            publish(store, state)
        assert store.stat(LATEST_KEY) is None
    finally:
        store.close()
