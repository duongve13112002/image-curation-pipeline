"""Capability probe and record: statuses, `not_probed`, required capabilities, cleanup, the stored record."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from curation.storage import CapabilityError, Storage, shard_id_for
from curation.storage import probe as storage_probe
from curation.storage.object_store import ObjectBackend
from curation.storage.posix import PosixBackend
from curation.storage.probe import record_key
from storage_helpers import Children, override, settings_of, storage_values

OBJECT_ALL = {"range_get", "multipart_copy", "list_v2", "read_after_write", "server_side_copy"}
POSIX_ALL = {"atomic_replace", "append", "random_write"}


def test_posix_probe_refuses_run_junction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "data"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    parent = root / "registry" / "probes"
    parent.mkdir(parents=True)
    link = parent / "run-other"
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True
        )
    else:
        link.symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(storage_probe, "_cleanup", lambda *args: None)
    caps = storage_probe.probe_posix(
        cast(PosixBackend, SimpleNamespace(root=root)), "run-other", "process-other"
    )
    assert caps["append"].status == caps["random_write"].status == "unsupported"
    assert not list(outside.iterdir())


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
    from curation.storage import anchored

    original = anchored.PlatformDir.rename

    def refuse(self: Any, name: str, destination: Any, new_name: str, *, replace: bool) -> None:
        if replace:  # the backend's replace is the anchored rename with replace=True (T-ANCHORWRITE)
            raise OSError("replace is not supported here (test double)")
        original(self, name, destination, new_name, replace=replace)

    with monkeypatch.context() as patch:
        patch.setattr(anchored.PlatformDir, "rename", refuse)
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
    start = json.loads(store.backend.read(record_key("run-rec", store.process_id)))
    assert (
        start["schema"] == "storage_probe.v1" and start["backend"] == "posix" and start["run_id"] == "run-rec"
    )
    assert set(start["capabilities"]) == POSIX_ALL
    with store.shard_writer("s1", shard_id_for("rec"), "h", "d") as w:
        w.write_bytes("a", b"1")
    store.close("run-rec")  # the final record carries the counters
    stored = json.loads(
        (
            Path(posix_values["data_root"]) / "registry" / "storage" / "run-rec" / f"{store.process_id}.json"
        ).read_text(encoding="utf-8")
    )
    assert stored["counters"]["shards.committed"] == 1


def test_the_record_never_contains_the_credentials(root: Path, object_values: dict[str, Any]) -> None:
    store = Storage.open(settings_of(object_values), root, "run-sec", sleep=lambda s: None)
    try:
        raw = store.backend.read(record_key("run-sec", store.process_id)).decode("utf-8")
        assert "dummy-secret" not in raw and "dummy-access" not in raw
    finally:
        store.close()


def test_an_unknown_capability_name_is_refused(posix_store: Storage) -> None:
    with pytest.raises(CapabilityError, match="unknown"):
        posix_store.require("teleport")


def test_many_processes_of_one_run_open_at_once_and_all_record_the_same_capabilities(
    root: Path, tmp_path: Path
) -> None:
    """Decision 92: several processes share a run id. Each probes under its own prefix and owns one record."""
    import time

    run_id = "run-shared"
    ready_dir, start = tmp_path / "ready", tmp_path / "start"
    ready_dir.mkdir()
    child = Path(__file__).with_name("open_child.py")
    with Children() as children:
        procs = [children.start(child, root, run_id, ready_dir, start) for _ in range(30)]
        deadline = time.time() + 120
        while len(list(ready_dir.iterdir())) < 30 and time.time() < deadline:
            time.sleep(0.05)
        start.write_text("go")  # all thirty open in the same moment
        results = children.finish(timeout=120)
    assert [p.returncode for p in procs] == [0] * 30, [r for r in results if r[0].count("{") != 1][:3]
    statuses = {out.strip() for out, _ in results}
    assert len(statuses) == 1, statuses  # every process recorded the same capabilities
    caps = json.loads(statuses.pop())
    assert caps == {"atomic_replace": "supported", "append": "supported", "random_write": "supported"}
    data = Path(settings_of(storage_values(root)).data_root)
    records = list((data / "registry" / "storage" / run_id).glob("*.json"))
    assert len(records) == 30 and len({r.name for r in records}) == 30  # one file per process
    assert not [
        p for p in (data / "registry" / "probes" / run_id).rglob("*") if p.is_file()
    ]  # all cleaned up


def test_the_run_record_names_the_tls_mode_and_the_process(root: Path, object_values: dict[str, Any]) -> None:
    store = Storage.open(settings_of(object_values), root, "run-tls", sleep=lambda s: None)
    try:
        doc = json.loads(store.backend.read(record_key("run-tls", store.process_id)))
        assert (
            doc["tls"] == "certifi" and doc["process_id"] == store.process_id and len(store.process_id) == 32
        )
    finally:
        store.close()
    off = override(override(object_values, "object.tls.verify", False), "scratch.path", str(root / "s2"))
    # verify=false only changes the client; the double is plain http, so the open still works
    other = Storage.open(settings_of(off), root, "run-tls2", sleep=lambda s: None)
    try:
        assert json.loads(other.backend.read(record_key("run-tls2", other.process_id)))["tls"] == "disabled"
    finally:
        other.close()


def test_the_probe_objects_are_removed_when_a_probe_is_interrupted(
    posix_store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N4: a raise that `_run` does not catch (an interrupt) must not leave the probe prefix behind. A killed
    process cannot clean up; that bounded leftover is documented in docs/storage-backends.md."""
    from curation.storage import probe as probe_module
    from storage_helpers import SimulatedKill

    calls: list[int] = []
    real = probe_module._run

    def interrupted(fn: Any) -> Any:
        calls.append(1)
        if len(calls) == 2:
            raise SimulatedKill
        return real(fn)

    monkeypatch.setattr(probe_module, "_run", interrupted)
    with pytest.raises(SimulatedKill):
        probe_module.run_probes(posix_store.backend, None, "run-int", "p" * 32)
    assert [i for p in posix_store.backend.list_pages("registry/probes/run-int") for i in p.items] == []
