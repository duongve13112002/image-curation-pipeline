"""T-030 Part 3, fix round 2 (review finding P3R1-2): `Storage.open_read_only` holds a backend that refuses every call
that changes the data root, before the root is touched.

Posix: the root is compared file by file and directory by directory around every mutating entry point of the layer and
of its backend. Object: an OWNED STUB CLIENT (no object store, no network) records every request; no write request is
sent, and a store that ignores the Range header fails the ranged read with its own error.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import curation.storage.layer as layer_mod
from curation.storage import ReadOnlyError, Storage, StorageError
from curation.storage.base import write_bytes
from curation.storage.state import FileEntry, ShardState
from storage_helpers import settings_of, storage_values

STAGE, SHARD = "probe_stage", "shard-0"
OUTSIDE = "run-level/table.bin"  # a key outside the layer's own folders, as `open_writer` writes them
EMPTY_DIR = "run-level/empty"


def _snapshot(root: Path) -> dict[str, Any]:
    """Every file (size, modification time, SHA-256) and every directory under `root`."""
    found: dict[str, Any] = {}
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if path.is_dir():
            found[name + "/"] = "dir"
        else:
            data = path.read_bytes()
            found[name] = (len(data), path.stat().st_mtime_ns, hashlib.sha256(data).hexdigest())
    return found


@pytest.fixture
def finished(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Any, ShardState]:
    """(project root, storage settings, a committed shard state) of a root a run wrote and closed."""
    root = tmp_path_factory.mktemp("ro") / "p"
    root.mkdir()
    settings = settings_of(storage_values(root, backend="posix"))
    store = Storage.open(settings, root, "run-1", sleep=lambda s: None)
    try:
        with store.shard_writer(STAGE, SHARD, "sha256:stage", "sha256:inputs") as writer:
            writer.write_bytes("a.bin", b"committed bytes")
        state = writer.result
        write_bytes(store.backend, OUTSIDE, b"run level")
    finally:
        store.close("run-1")
    (root / "data" / "run-level" / "empty").mkdir()
    return root, settings, state


def _shard_file(store: Storage) -> None:
    with store.shard_writer(STAGE, "shard-1", "sha256:stage", "sha256:inputs") as writer:
        writer.write_bytes("staged.bin", b"staged")


def _shard_block(store: Storage) -> None:
    with store.shard_writer(STAGE, "shard-1", "sha256:stage", "sha256:inputs") as writer:
        with writer.open("staged.bin") as sink:
            sink.write(b"staged")


def _shard_commit(store: Storage) -> None:
    store.shard_writer(STAGE, "shard-1", "sha256:stage", "sha256:inputs").commit()  # the state file alone


def _writer(store: Storage) -> None:
    with store.open_writer("review-probe/report.bin") as writer:
        writer.write(b"abc")
        writer.commit()


# name -> a call that would change the root on a writable layer
MUTATIONS: dict[str, Callable[[Storage], Any]] = {
    "open_writer": _writer,
    "delete": lambda s: s.delete(OUTSIDE),
    "remove_empty_dir": lambda s: s.remove_empty_dir(EMPTY_DIR),
    "shard_writer.write_bytes": _shard_file,
    "shard_writer.open": _shard_block,
    "shard_writer.commit": _shard_commit,
    "store_time": lambda s: s.store_time(),
    "map_writes": lambda s: s.map_writes(
        lambda key: write_bytes(s.backend, key, b"x"), ["w/a.bin", "w/b.bin"]
    ),
    "backend.open_writer": lambda s: s.backend.open_writer("review-probe/direct.bin"),
    "backend.create_if_absent": lambda s: s.backend.create_if_absent("review-probe/new.bin", b"x"),
    "backend.delete": lambda s: s.backend.delete(OUTSIDE),
    "backend.copy": lambda s: s.backend.copy(OUTSIDE, "review-probe/copy.bin"),
    "backend.remove_empty_dir": lambda s: s.backend.remove_empty_dir(EMPTY_DIR),
}


# the operation a `ReadOnlyError` names, where it is not a write
OPERATIONS = {
    "delete": "delete",
    "backend.delete": "delete",
    "remove_empty_dir": "remove",
    "backend.remove_empty_dir": "remove",
    "backend.copy": "copy to",
    "backend.create_if_absent": "create",
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_p3r1_2_a_read_only_layer_refuses_every_mutation_before_it_touches_the_root(
    finished: tuple[Path, Any, ShardState], name: str
) -> None:
    root, settings, state = finished
    data_root = root / "data"
    before = _snapshot(data_root)
    assert len(before) > 3
    store = Storage.open_read_only(settings, root, sleep=lambda s: None)
    try:
        # the state file of a commit is refused by the capability record first; every other call by the backend
        refusal = StorageError if name == "shard_writer.commit" else ReadOnlyError
        with pytest.raises(refusal) as caught:
            MUTATIONS[name](store)
        if isinstance(caught.value, ReadOnlyError):  # the refusal names the call that was made
            assert caught.value.operation == OPERATIONS.get(name, "write") and caught.value.backend == "posix"
        assert _snapshot(data_root) == before
        # reads work as before
        assert store.read_listed(state, state.files[0].key) == b"committed bytes"
        assert store.read_state(STAGE, SHARD) == state and store.stat(OUTSIDE) is not None
    finally:
        store.close()
    assert _snapshot(data_root) == before


def test_p3r1_2_close_with_a_run_id_stores_no_run_record_on_a_read_only_layer(
    finished: tuple[Path, Any, ShardState],
) -> None:
    root, settings, _ = finished
    data_root = root / "data"
    before = _snapshot(data_root)
    store = Storage.open_read_only(settings, root, sleep=lambda s: None)
    with pytest.raises(ReadOnlyError, match="read-only"):
        store.close("read-only-probe")
    assert _snapshot(data_root) == before
    assert store.read_only is True
    # the pools were stopped all the same: nothing of the layer keeps running after the refusal
    with pytest.raises(RuntimeError):
        store.read_pool.submit(lambda: None)


def test_p3r1_2_a_writable_layer_still_performs_the_same_calls(
    finished: tuple[Path, Any, ShardState],
) -> None:
    """The control of the snapshot test: on `Storage.open` the same calls do change the root."""
    root, settings, _ = finished
    data_root = root / "data"
    store = Storage.open(settings, root, "run-2", sleep=lambda s: None)
    try:
        assert store.read_only is False
        for name in ("open_writer", "shard_writer.write_bytes", "backend.copy", "delete", "remove_empty_dir"):
            before = _snapshot(data_root)
            MUTATIONS[name](store)
            assert _snapshot(data_root) != before, name
    finally:
        store.close()


class StubClient:
    """OWNED STUB of the object client (no object store): it records the name of every request. Its `get_object`
    ignores the Range header, as an endpoint without ranged reads does: the whole body, no `ContentRange`."""

    WRITES = frozenset(
        {
            "upload_file",
            "put_object",
            "delete_object",
            "delete_objects",
            "copy",
            "copy_object",
            "create_multipart_upload",
            "upload_part",
            "complete_multipart_upload",
            "create_bucket",
        }
    )

    def __init__(self, body: bytes) -> None:
        self.body = body
        self.calls: list[str] = []

    def list_objects_v2(self, **request: Any) -> dict[str, Any]:
        assert request["Prefix"].endswith("registry/custody/")
        self.calls.append("list_objects_v2")
        return {"Contents": []}

    def get_object(self, **request: Any) -> dict[str, Any]:
        import io

        self.calls.append("get_object")
        return {"Body": io.BytesIO(self.body)}

    def close(self) -> None:
        self.calls.append("close")

    def __getattr__(self, name: str) -> Any:
        if name not in self.WRITES:
            raise AttributeError(name)

        def record(*args: Any, **kwargs: Any) -> dict[str, Any]:
            self.calls.append(name)
            return {}

        return record


def test_p3r1_2_a_read_only_object_layer_sends_no_write_and_fails_an_unsupported_ranged_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = b"0123456789"
    stub = StubClient(body)
    monkeypatch.setattr(layer_mod, "build_client", lambda settings, root, pool_connections: stub)
    settings = settings_of(storage_values(tmp_path, backend="object"))
    store = Storage.open_read_only(settings, tmp_path, sleep=lambda s: None)
    staged: list[int] = []
    monkeypatch.setattr(store.scratch, "staging_file", lambda: staged.append(1))
    key = "shards/probe_stage/shard-0/attempt/a.bin"
    state = ShardState(
        stage=STAGE,
        shard=SHARD,
        stage_hash="sha256:stage",
        input_digest="sha256:inputs",
        attempt_id="attempt",
        created_at="2026-11-22T00:00:00+00:00",
        files=(FileEntry(key, len(body), hashlib.sha256(body).hexdigest()),),
    )
    try:
        assert store.read_only is True
        store.require("range_get")  # recorded as supported without a probe: a probe needs a written object
        # the endpoint ignores Range: the read the record let through fails with the backend's own error
        with pytest.raises(StorageError, match="ignored the Range header"):
            store.backend.read_range(key, 2, 4)
        with pytest.raises(StorageError, match="ignored the Range header"):
            with store.open_listed(state, key) as handle:
                handle.read()
        assert store.read_listed(state, key) == body  # a whole-object read needs no ranged GET
        for name, call in sorted(MUTATIONS.items()):
            refusal = StorageError if name == "shard_writer.commit" else ReadOnlyError
            with pytest.raises(refusal):
                call(store)
        with pytest.raises(ReadOnlyError):
            store.backend.upload_file(tmp_path / "absent.bin", key)  # type: ignore[attr-defined]
        with pytest.raises(ReadOnlyError):
            store.close("read-only-probe")
    finally:
        if "close" not in stub.calls:
            store.close()
    assert staged == []  # no byte was staged for an upload
    assert [c for c in stub.calls if c in StubClient.WRITES] == []
    assert set(stub.calls) == {"list_objects_v2", "get_object", "close"}
