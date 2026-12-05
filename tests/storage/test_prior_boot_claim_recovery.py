"""F-068, R-030 to R-032: a writer claim left by a dead owner is recovered with a fencing epoch, and a
recovered (stale) holder cannot publish. Test doubles: `_Delegate` hides one backend capability."""

import math
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.storage import Storage
from curation.storage import authority as authority_mod
from curation.storage.authority import DIRECTORY, REVOKED, Claim, CustodyRegistry
from curation.storage.base import AtomicWriter, write_bytes
from curation.storage.errors import CommitError, StorageConfigError
from curation.storage.posix import PosixBackend
from curation.storage.shards import read_state
from storage_helpers import settings_of, storage_values

TARGET = "registry/state/decode/shard.json"
LEASE = 3600.0
BOOT = "boot-current"
REAL_BOOT = authority_mod._boot  # the real probe, kept before the autouse fixture replaces it
FENCES = str(Path(__file__).resolve().parent / "writer-fences")  # absolute, named as a fence root


@pytest.fixture(autouse=True)
def fixed_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(authority_mod, "_boot", lambda: BOOT)


def dead_pid() -> int:
    child = subprocess.Popen([sys.executable, "-X", "faulthandler", "-c", "pass"])
    child.wait(timeout=30)
    return child.pid


def registry(store: Storage, tmp_path: Path, *, lease: float = LEASE) -> CustodyRegistry:
    return CustodyRegistry(store.backend, "b" * 32, tmp_path, tmp_path / "observer", lease=lease)


def v4(
    observer: CustodyRegistry,
    *,
    pid: int,
    boot: str = BOOT,
    host: str | None = None,
    age: float = 0.0,
    kind: str = "prepare",
    epoch: int = 1,
) -> Claim:
    return Claim(
        observer.node,
        pid,
        "a" * 32,
        kind,
        TARGET,
        "c" * 32,
        "d" * 32,
        0,
        version="4",
        fence_root=FENCES,
        gate_holder=pid,
        gate_token="f" * 32,
        host=observer.host if host is None else host,
        boot=boot,
        created=time.time() - age,
        epoch=epoch,
    )


def plant(store: Storage, claim: Claim, name: str = "e" * 32) -> str:
    key = f"{DIRECTORY}/{name}"
    write_bytes(store.backend, key, claim.encode())
    return key


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Storage]:
    opened = Storage.open(settings_of(storage_values(tmp_path)), tmp_path, "owner")
    yield opened
    opened.close()


def marker_epoch(store: Storage, key: str) -> int:
    name = key.removeprefix(DIRECTORY + "/")
    return int(store.backend.read(f"{REVOKED}/{name}").split(b"\n", 1)[0])


def test_prior_boot_claim_is_recovered_with_a_higher_epoch(store: Storage, tmp_path: Path) -> None:
    observer = registry(store, tmp_path)
    # Same host, a different recorded boot: the owner cannot still run, even if its PID number is in use now.
    key = plant(store, v4(observer, pid=os.getpid(), boot="boot-previous", epoch=5))
    observer.admit()
    assert store.backend.stat(key) is None
    assert marker_epoch(store, key) > 5


def test_same_boot_dead_pid_is_recovered(store: Storage, tmp_path: Path) -> None:
    observer = registry(store, tmp_path)
    key = plant(store, v4(observer, pid=dead_pid()))
    observer.admit()
    assert store.backend.stat(key) is None
    assert marker_epoch(store, key) > 1


def test_live_owner_is_refused_even_past_the_lease(store: Storage, tmp_path: Path) -> None:
    observer = registry(store, tmp_path)
    key = plant(store, v4(observer, pid=os.getpid(), age=10 * LEASE))
    with pytest.raises(CommitError, match="unsettled writer"):
        observer.admit()
    assert store.backend.stat(key) is not None


def test_other_host_is_refused_before_and_recovered_after_the_lease(store: Storage, tmp_path: Path) -> None:
    observer = registry(store, tmp_path)
    foreign = "9" * 64
    key = plant(store, v4(observer, pid=dead_pid(), host=foreign, age=LEASE - 600))
    with pytest.raises(CommitError, match="another host"):
        observer.admit()
    assert store.backend.stat(key) is not None
    plant(store, v4(observer, pid=dead_pid(), host=foreign, age=LEASE + 1), name=key.rsplit("/", 1)[1])
    observer.admit()
    assert store.backend.stat(key) is None


def test_lease_value_is_the_profile_value(store: Storage, tmp_path: Path) -> None:
    claim = v4(registry(store, tmp_path), pid=os.getpid(), host="9" * 64, age=100)
    key = plant(store, claim)
    with pytest.raises(CommitError, match="another host"):
        registry(store, tmp_path, lease=1000).admit()
    registry(store, tmp_path, lease=50).admit()  # the same claim is past a shorter lease
    assert store.backend.stat(key) is None


def test_stale_holder_cannot_publish_after_recovery(store: Storage, tmp_path: Path) -> None:
    other = registry(store, tmp_path, lease=1e-6)
    other.host = "9" * 64  # a recoverer on another host: the owner's claim is past the lease
    with pytest.raises(CommitError, match="recovered by another writer"):
        with store.shard_writer("decode", "shard", "A", "A") as writer:
            writer.write_bytes("part", b"data")
            # the claim is already written: the other host now recovers it (the owner is merely slow)
            other.admit()
    assert read_state(store, "decode", "shard") is None


def test_two_concurrent_recoverers_one_wins(store: Storage, tmp_path: Path) -> None:
    observers = [registry(store, tmp_path), registry(store, tmp_path)]
    claim = v4(observers[0], pid=dead_pid())
    key = plant(store, claim)
    gate, wins = threading.Barrier(2), []

    def run(item: CustodyRegistry) -> None:
        gate.wait(timeout=30)
        wins.append(item.recover(key, claim))

    threads = [threading.Thread(target=run, args=(o,)) for o in observers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(wins) == [False, True]
    assert store.backend.stat(key) is None


def test_epoch_increases_across_nested_claims(store: Storage) -> None:
    owner = store.authority
    with owner.claim("prepare", TARGET, "a" * 32):
        first = next(iter(owner.held.values())).epoch
        with owner.claim("publish", TARGET, "a" * 32):
            assert max(c.epoch for c in owner.held.values()) > first


class _Delegate:
    """Labelled test double: a backend that hides `create_exclusive` and may report another name."""

    def __init__(self, backend: Any, name: str) -> None:
        self._backend = backend
        self.name = name

    def __getattr__(self, attr: str) -> Any:
        if attr == "create_exclusive":
            raise AttributeError(attr)
        return getattr(self._backend, attr)


def test_backend_without_exclusive_create_both_recoverers_win(store: Storage, tmp_path: Path) -> None:
    # The recorded limit: no conditional primitive, so the election is not exclusive (each still fences the owner).
    backend = _Delegate(store.backend, "posix")
    one = CustodyRegistry(backend, "b" * 32, tmp_path, tmp_path / "one", lease=LEASE)
    claim = v4(one, pid=dead_pid())
    key = plant(store, claim)
    assert one.recover(key, claim) is True
    assert one.recover(key, claim) is True
    assert marker_epoch(store, key) > 1


def test_object_backend_publish_claim_waits_for_the_lease(store: Storage, tmp_path: Path) -> None:
    backend = _Delegate(store.backend, "object")
    one = CustodyRegistry(backend, "b" * 32, tmp_path, tmp_path / "one", lease=LEASE)
    plant(store, v4(one, pid=dead_pid(), kind="publish"))
    with pytest.raises(CommitError, match="unsettled writer"):
        one.admit()  # an upload may still land: only the lease bounds it
    plant(store, v4(one, pid=dead_pid(), kind="publish", age=LEASE + 1))
    one.admit()


def test_legacy_claim_without_owner_evidence_requires_manual_recovery(store: Storage, tmp_path: Path) -> None:
    observer = registry(store, tmp_path)
    claim = Claim("prior-boot", dead_pid(), "a" * 32, "prepare", TARGET, "c" * 32, "d" * 32, 0)
    key = plant(store, claim)
    with pytest.raises(CommitError, match="legacy writer claim .* manually remove this claim"):
        observer.admit()
    with pytest.raises(CommitError, match="legacy writer claim .* manually remove this claim"):
        with store.authority.claim("prepare", TARGET, "attempt"):
            pytest.fail("a legacy claim with unknown owner must block admission")
    assert store.backend.stat(key) is not None


def test_fenced_writer_cannot_publish_after_authority_check(
    store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_writer = store.backend.open_writer

    def pause_at_commit(key: str) -> AtomicWriter:
        writer = open_writer(key)
        if key.startswith("registry/state/"):
            commit = writer.commit

            def fence_then_commit() -> Any:
                store.authority.abandon()
                return commit()

            monkeypatch.setattr(writer, "commit", fence_then_commit)
        return writer

    monkeypatch.setattr(store.backend, "open_writer", pause_at_commit)
    with pytest.raises(CommitError):
        with store.shard_writer("decode", "shard", "A", "A") as writer:
            writer.write_bytes("part", b"data")
    assert read_state(store, "decode", "shard") is None


def test_precondition_failure_leaves_no_object_and_no_temporary(store: Storage) -> None:
    def refuse() -> None:
        raise CommitError("refused")

    writer = store.backend.open_writer("scores/x/obj")
    writer.precondition = refuse
    writer.write(b"abc")
    with pytest.raises(CommitError, match="refused"):
        writer.commit()
    assert store.backend.stat("scores/x/obj") is None
    assert not [i for p in store.backend.list_pages("scores/x") for i in p.items]


def test_create_exclusive_keeps_the_first_content(store: Storage) -> None:
    backend = store.backend
    assert isinstance(backend, PosixBackend)
    assert backend.create_exclusive("scores/x/once", b"first") is True
    assert backend.create_exclusive("scores/x/once", b"second") is False
    assert backend.read("scores/x/once") == b"first"
    assert [i.key for p in backend.list_pages("scores/x") for i in p.items] == ["scores/x/once"]


def test_claim_lease_override_reaches_the_authority(tmp_path: Path) -> None:
    values = storage_values(tmp_path)
    values["claim_lease_s"] = 7.5
    opened = Storage.open(settings_of(values), tmp_path, "lease")
    try:
        assert opened.settings.claim_lease_s == 7.5 and opened.authority.lease == 7.5
    finally:
        opened.close()


@pytest.mark.parametrize("bad", [0, -1, True, math.inf, math.nan, "deploy_required", None, "30"])
def test_claim_lease_refusal(tmp_path: Path, bad: object) -> None:
    values = storage_values(tmp_path)
    values["claim_lease_s"] = bad
    with pytest.raises(StorageConfigError, match="claim_lease_s"):
        settings_of(values)
    del values["claim_lease_s"]
    with pytest.raises(StorageConfigError, match="claim_lease_s"):
        settings_of(values)


@pytest.mark.parametrize("bad", [0, -1.0, True, math.inf, math.nan])
def test_registry_refuses_a_bad_lease(store: Storage, tmp_path: Path, bad: float) -> None:
    with pytest.raises(CommitError, match="lease"):
        registry(store, tmp_path, lease=bad)


def sample_claim(pid: int, boot: str, created: float, epoch: int, host: str = "1" * 64) -> Claim:
    return Claim(
        "n",
        pid,
        "a" * 32,
        "prepare",
        TARGET,
        "c" * 32,
        "d" * 32,
        0,
        version="4",
        fence_root=FENCES,
        gate_holder=pid,
        gate_token="f" * 32,
        host=host,
        boot=boot,
        created=created,
        epoch=epoch,
    )


@given(
    pid=st.integers(1, 2**32 - 1),
    epoch=st.integers(1, 10**9),
    created=st.floats(1.0, 4e9, allow_nan=False),
    boot=st.text(st.characters(exclude_characters="\n\r", exclude_categories=["Cs"]), max_size=40),
)
def test_v4_claim_roundtrip(pid: int, epoch: int, created: float, boot: str) -> None:
    claim = sample_claim(pid, boot, created, epoch)
    assert Claim.decode(claim.encode()) == claim


@pytest.mark.parametrize(
    "change", [{"epoch": 0}, {"created": 0.0}, {"host": "xyz"}, {"created": math.inf}, {"boot": "b" * 129}]
)
def test_v4_claim_invalid_fields_are_refused(change: dict[str, Any]) -> None:
    with pytest.raises(CommitError):
        Claim.decode(replace(sample_claim(5, "b", 5.0, 1), **change).encode())


# --- fix round 1 (T-AF-02 reviews) ---


@pytest.mark.parametrize("row_boot, own_boot", [("", BOOT), (BOOT, ""), ("", "")])
def test_live_pid_with_an_unknown_boot_waits_for_the_lease(
    store: Storage, tmp_path: Path, row_boot: str, own_boot: str
) -> None:
    # A PID is not proof of the owner when a boot is unknown: it may be reused after an unseen reboot.
    observer = registry(store, tmp_path)
    observer.boot = own_boot
    key = plant(store, v4(observer, pid=os.getpid(), boot=row_boot, age=LEASE - 600))
    with pytest.raises(CommitError, match="unsettled writer"):
        observer.admit()
    assert store.backend.stat(key) is not None
    plant(store, v4(observer, pid=os.getpid(), boot=row_boot, age=LEASE + 1), name=key.rsplit("/", 1)[1])
    observer.admit()
    assert store.backend.stat(key) is None


def test_live_pid_with_known_equal_boots_is_never_recoverable(store: Storage, tmp_path: Path) -> None:
    observer = registry(store, tmp_path, lease=1e-9)
    key = plant(store, v4(observer, pid=os.getpid(), age=10 * LEASE))
    with pytest.raises(CommitError, match="manually remove claim"):
        observer.admit()
    assert store.backend.stat(key) is not None


def test_linux_host_identity_separates_machines_by_machine_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "localhost")
    monkeypatch.setattr(authority_mod, "_pid_namespace", lambda: "pid:[4026531836]")
    seen = set()
    for machine in ("machine-one", "machine-two", ""):
        monkeypatch.setattr(authority_mod, "_machine_id", lambda found=machine: found)
        seen.add(authority_mod._linux_identity())
    assert len(seen) == 3


def test_machine_id_reader_falls_back_to_the_dbus_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    files = {"/var/lib/dbus/machine-id": "dbus-copy\n"}

    def read(path: str) -> str:
        if path not in files:
            raise OSError(path)
        return files[path]

    monkeypatch.setattr(authority_mod, "_text", read)
    assert authority_mod._machine_id() == "dbus-copy"
    files.clear()
    assert authority_mod._machine_id() == ""
    files["/etc/machine-id"] = "primary\n"
    assert authority_mod._machine_id() == "primary"


def break_identity_input(monkeypatch: pytest.MonkeyPatch, exc: BaseException) -> None:
    def fail(*args: object, **kwargs: object) -> Any:
        raise exc

    if sys.platform == "win32":
        import winreg

        monkeypatch.setattr(winreg, "OpenKey", fail)
    else:
        monkeypatch.setattr(os, "readlink", fail)


@pytest.mark.parametrize("exc", [PermissionError("denied"), FileNotFoundError("missing"), OSError("io")])
def test_unreadable_host_input_refuses_with_a_named_input(
    store: Storage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exc: OSError
) -> None:
    break_identity_input(monkeypatch, exc)
    with pytest.raises(CommitError, match=r"cannot read .*stable host identity"):
        registry(store, tmp_path)


def test_boot_identity_with_an_undecodable_value_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    bad = UnicodeDecodeError("ascii", b"\xff", 0, 1, "bad")
    if sys.platform == "win32":
        import winreg

        def fail(*args: object) -> Any:
            raise bad

        monkeypatch.setattr(winreg, "QueryValueEx", fail)
    else:

        def fail_read(path: str) -> str:
            raise bad

        monkeypatch.setattr(authority_mod, "_text", fail_read)
    assert REAL_BOOT() == ""


def test_object_writer_refuses_a_stale_holder(object_store: Storage, tmp_path: Path) -> None:
    other = CustodyRegistry(object_store.backend, "b" * 32, tmp_path, tmp_path / "obs", lease=1e-6)
    other.host = "9" * 64  # another host past its lease recovers the claim while the writer is open
    with pytest.raises(CommitError, match="recovered by another writer"):
        with object_store.shard_writer("decode", "shard", "A", "A") as writer:
            writer.write_bytes("part", b"data")
            other.admit()
    assert read_state(object_store, "decode", "shard") is None
    assert object_store.backend.stat("registry/state/decode/shard.json") is None


@pytest.mark.parametrize("change", [{"session": "9" * 32}, {"epoch": 99}])
def test_claim_rewritten_under_the_same_key_refuses_publication(
    store: Storage, change: dict[str, Any]
) -> None:
    owner = store.authority
    with owner.claim("prepare", TARGET, "a" * 32):
        key, owned = next(iter(owner.held.items()))
        write_bytes(store.backend, key, replace(owned, **change).encode())
        with pytest.raises(CommitError, match="changed owner"):
            owner.verify(TARGET)


def test_filesystem_refusing_hard_links_fails_closed_with_the_claim_named(
    store: Storage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.storage import anchored

    original = anchored.PlatformDir.rename

    # The no-replace publication is the anchored rename with replace=False (a hard link on Linux, T-ANCHORWRITE).
    def refuse(self: object, src: str, destination: object, dst: str, *, replace: bool) -> None:
        if not replace:
            raise PermissionError("hard links not supported")
        original(self, src, destination, dst, replace=replace)  # type: ignore[arg-type]

    observer = registry(store, tmp_path)
    key = plant(store, v4(observer, pid=dead_pid()))
    monkeypatch.setattr(anchored.PlatformDir, "rename", refuse)
    with pytest.raises(CommitError, match=rf"cannot recover writer claim {key}.*manually remove this claim"):
        observer.admit()
    assert store.backend.stat(key) is not None
    assert not [i for p in store.backend.list_pages(REVOKED) for i in p.items]
