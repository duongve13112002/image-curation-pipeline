"""Capability probe and record: statuses, `not_probed`, required capabilities, cleanup, the stored record."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from curation.storage import CapabilityError, Storage, shard_id_for
from curation.storage.object_store import ObjectBackend
from curation.storage.probe import record_key
from storage_helpers import override, settings_of

OBJECT_ALL = {"range_get", "multipart_copy", "list_v2", "read_after_write", "server_side_copy"}
POSIX_ALL = {"atomic_replace", "append", "random_write"}


def statuses(store: Storage) -> dict[str, str]:
    return {k: v.status for k, v in store.capabilities.capabilities.items()}


def test_the_posix_probe_names_each_capability_once(posix_store: Storage) -> None:
    assert statuses(posix_store) == dict.fromkeys(POSIX_ALL, "supported")
    assert [
        i for p in posix_store.backend.list_pages("registry/probes") for i in p.items
    ] == []  # probe files removed


def test_the_object_probe_names_each_capability_once_against_the_test_double(object_store: Storage) -> None:
    """The moto double is not live evidence: this proves the probe code path, not any real store's behaviour."""
    assert statuses(object_store) == dict.fromkeys(OBJECT_ALL, "supported"), (
        object_store.capabilities.capabilities
    )
    assert [i for p in object_store.backend.list_pages("registry/probes") for i in p.items] == []


@pytest.mark.parametrize("name", ["range_get", "multipart_copy", "list_v2", "read_after_write"])
def test_a_probe_the_profile_switches_off_is_recorded_not_probed_and_never_runs(
    root: Path, object_values: dict[str, Any], name: str
) -> None:
    store = Storage.open(
        settings_of(override(object_values, f"object.probes.{name}", False)),
        root,
        "run-np",
        sleep=lambda s: None,
    )
    try:
        cap = store.capabilities.status(name)
        assert cap.status == "not_probed"
        others = {k: v for k, v in statuses(store).items() if k != name}
        assert set(others.values()) == {"supported"}
        with pytest.raises(CapabilityError) as info:
            store.require(name)
        assert (
            info.value.capability == name
            and info.value.backend == "object"
            and info.value.status == "not_probed"
        )
        assert name in str(info.value) and "object" in str(info.value)
    finally:
        store.close()


def test_server_side_copy_has_no_switch_and_is_always_probed(
    root: Path, object_values: dict[str, Any]
) -> None:
    values = object_values
    for flag in ("range_get", "multipart_copy", "list_v2", "read_after_write"):
        values = override(values, f"object.probes.{flag}", False)
    store = Storage.open(settings_of(values), root, "run-sc", sleep=lambda s: None)
    try:
        assert statuses(store)["server_side_copy"] == "supported"
        assert {v for k, v in statuses(store).items() if k != "server_side_copy"} == {"not_probed"}
    finally:
        store.close()


def test_a_commit_stops_when_read_after_write_was_not_probed(
    root: Path, object_values: dict[str, Any]
) -> None:
    store = Storage.open(
        settings_of(override(object_values, "object.probes.read_after_write", False)),
        root,
        "run-c",
        sleep=lambda s: None,
    )
    try:
        shard = shard_id_for("nocommit")
        writer = store.shard_writer("s1", shard, "h", "d")
        writer.write_bytes("a", b"1")
        with pytest.raises(CapabilityError, match="read_after_write.*object"):
            writer.commit()
        assert store.read_state("s1", shard) is None  # the state file was not written
    finally:
        store.close()


def test_a_direct_read_stops_when_range_get_was_not_probed(root: Path, object_values: dict[str, Any]) -> None:
    store = Storage.open(
        settings_of(override(object_values, "object.probes.range_get", False)),
        root,
        "run-r",
        sleep=lambda s: None,
    )
    try:
        shard = shard_id_for("norange")
        with store.shard_writer("s1", shard, "h", "d") as w:
            w.write_bytes("a", b"1" * 100)
        with pytest.raises(CapabilityError, match="range_get"):
            with store.open_listed(w.result, w.result.files[0].key):
                pass
    finally:
        store.close()


def test_a_failed_probe_is_recorded_with_its_reason_and_stops_only_its_callers(
    root: Path, object_values: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: ObjectBackend, src: str, dst: str) -> None:
        raise RuntimeError("this store has no server-side copy (test double)")

    monkeypatch.setattr(ObjectBackend, "copy", refuse)
    store = Storage.open(settings_of(object_values), root, "run-f", sleep=lambda s: None)
    try:
        cap = store.capabilities.status("server_side_copy")
        assert cap.status == "unsupported" and "no server-side copy" in cap.detail
        with pytest.raises(CapabilityError, match="server_side_copy.*unsupported.*object"):
            store.require("server_side_copy")
        store.require("range_get")  # the other capabilities are unaffected
    finally:
        store.close()


def test_a_posix_directory_without_atomic_replace_stops_the_commit(
    root: Path, posix_values: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(src: Any, dst: Any) -> None:
        raise OSError("replace is not supported here (test double)")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", refuse)
        store = Storage.open(settings_of(posix_values), root, "run-nr", sleep=lambda s: None)
    try:
        assert store.capabilities.status("atomic_replace").status == "unsupported"
        writer = store.shard_writer("s1", shard_id_for("noreplace"), "h", "d")
        with pytest.raises(CapabilityError, match="atomic_replace.*posix"):
            writer.commit()
    finally:
        store.close()


def test_the_record_is_stored_under_registry_with_the_counters(
    root: Path, posix_values: dict[str, Any]
) -> None:
    store = Storage.open(settings_of(posix_values), root, "run-rec", sleep=lambda s: None)
    start = json.loads(store.backend.read(record_key("run-rec")))
    assert (
        start["schema"] == "storage_probe.v1" and start["backend"] == "posix" and start["run_id"] == "run-rec"
    )
    assert set(start["capabilities"]) == POSIX_ALL
    with store.shard_writer("s1", shard_id_for("rec"), "h", "d") as w:
        w.write_bytes("a", b"1")
    store.close("run-rec")  # the final record carries the counters
    stored = json.loads(
        (Path(posix_values["data_root"]) / "registry" / "storage" / "run-rec.json").read_text(
            encoding="utf-8"
        )
    )
    assert stored["counters"]["shards.committed"] == 1


def test_the_record_never_contains_the_credentials(root: Path, object_values: dict[str, Any]) -> None:
    store = Storage.open(settings_of(object_values), root, "run-sec", sleep=lambda s: None)
    try:
        raw = store.backend.read(record_key("run-sec")).decode("utf-8")
        assert "dummy-secret" not in raw and "dummy-access" not in raw
    finally:
        store.close()


def test_an_unknown_capability_name_is_refused(posix_store: Storage) -> None:
    with pytest.raises(CapabilityError, match="unknown"):
        posix_store.require("teleport")
