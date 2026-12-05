"""Posix backend: atomic replace and its Windows retry, placement of the data root, the orphan sweep, input roots."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from curation.storage import ObjectNotFound, Storage, StorageConfigError, StorageError, anchored, shard_id_for
from curation.storage.base import write_bytes
from curation.storage.pool import Counters, RetryPolicy
from curation.storage.posix import PosixBackend, replace_with_retries
from storage_helpers import (
    SimulatedKill,
    make_dir_link,
    make_file_link,
    override,
    settings_of,
    storage_values,
    sweep_at,
)

STAGE = "s1"


def real_replace() -> Callable[..., None]:
    return os.replace


def flaky_replace(
    failures: int, error: type[OSError] = PermissionError
) -> tuple[Callable[..., None], list[int]]:
    """An `os.replace` that fails `failures` times, then works. The list counts the calls."""
    calls: list[int] = []
    original = real_replace()

    def replace(src: Any, dst: Any) -> None:
        calls.append(1)
        if len(calls) <= failures:
            raise error(13, "sharing violation (test double)")
        original(src, dst)

    return replace, calls


def flaky_anchored_replace(
    monkeypatch: pytest.MonkeyPatch, failures: int, error: type[OSError] = PermissionError
) -> list[int]:
    """The backend's replace (the anchored rename with `replace=True`, T-ANCHORWRITE) fails `failures` times,
    then works. The list counts the replace calls."""
    calls: list[int] = []
    original = anchored.PlatformDir.rename

    def rename(self: Any, name: str, destination: Any, new_name: str, *, replace: bool) -> None:
        if replace:
            calls.append(1)
            if len(calls) <= failures:
                raise error(13, "sharing violation (test double)")
        original(self, name, destination, new_name, replace=replace)

    monkeypatch.setattr(anchored.PlatformDir, "rename", rename)
    return calls


def test_the_replace_is_retried_a_bounded_number_of_times(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    counters = Counters()
    sleeps: list[float] = []
    policy = RetryPolicy(3, 0.25, sleeps.append)
    src, dst = tmp_path / "a", tmp_path / "b"
    src.write_bytes(b"new")
    dst.write_bytes(b"old")
    fake, calls = flaky_replace(2)
    monkeypatch.setattr(os, "replace", fake)
    replace_with_retries(src, dst, policy, counters, retry_permission=True)
    assert dst.read_bytes() == b"new" and len(calls) == 3
    assert sleeps == [0.25, 0.5]  # backoff doubles
    assert counters.snapshot()["posix.replace.retries"] == 2


def test_the_replace_gives_up_after_the_configured_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    counters = Counters()
    src, dst = tmp_path / "a", tmp_path / "b"
    src.write_bytes(b"new")
    fake, calls = flaky_replace(99)
    monkeypatch.setattr(os, "replace", fake)
    with pytest.raises(PermissionError):
        replace_with_retries(src, dst, RetryPolicy(1, 0.0, lambda s: None), counters, retry_permission=True)
    assert len(calls) == 2  # the first try and one retry
    assert counters.snapshot()["posix.replace.retries_exhausted"] == 1


def test_a_permission_error_is_not_retried_where_it_is_a_real_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src, dst = tmp_path / "a", tmp_path / "b"
    src.write_bytes(b"new")
    fake, calls = flaky_replace(99)
    monkeypatch.setattr(os, "replace", fake)
    with pytest.raises(PermissionError):
        replace_with_retries(
            src, dst, RetryPolicy(5, 0.0, lambda s: None), Counters(), retry_permission=False
        )
    assert len(calls) == 1


def test_the_default_retries_only_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, posix_values: dict[str, Any], root: Path
) -> None:
    settings = settings_of(override(posix_values, "posix.replace_retries.max", 4))
    backend = PosixBackend(tmp_path / "data", settings.posix, Counters(), lambda s: None)  # type: ignore[arg-type]
    calls = flaky_anchored_replace(monkeypatch, 2)
    if os.name == "nt":
        write_bytes(backend, "k/v", b"x")
        assert len(calls) == 3
    else:
        with pytest.raises(PermissionError):
            write_bytes(backend, "k/v", b"x")
        assert len(calls) == 1
    assert not list((tmp_path / "data").rglob("*.tmp"))  # a failed write leaves no temporary file behind


@pytest.mark.skipif(os.name != "nt", reason="Python's open() omits delete sharing only on Windows")
def test_a_commit_replaces_a_state_file_that_a_reader_has_open_once_the_reader_lets_go(
    root: Path, posix_values: dict[str, Any]
) -> None:
    handles: list[Any] = []

    def release(_: float) -> None:
        for handle in handles:
            handle.close()
        handles.clear()

    store = Storage.open(
        settings_of(override(posix_values, "posix.replace_retries.max", 2)), root, "run-w", sleep=release
    )
    try:
        shard = shard_id_for("held")
        with store.shard_writer(STAGE, shard, "h", "d") as w:
            w.write_bytes("a", b"1")
        state_path = store.stat_path(f"registry/state/{STAGE}/{shard}.json")
        handles.append(open(state_path, "rb"))  # a reader that keeps the old state file open
        with store.shard_writer(STAGE, shard, "h", "d") as w:
            w.write_bytes("a", b"2")
        assert store.counters.snapshot()["posix.replace.retries"] >= 1
        assert store.read_state(STAGE, shard) is not None
    finally:
        store.close()


def test_remove_empty_dir_skips_a_directory_swapped_for_a_link_after_its_kind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review item 4: `kind` saw a directory, then `rmdir` met a link (`AnchorRefused`, a StorageError, not an
    OSError). The sweep skips it as it skips a vanished directory; nothing is followed or removed. Labelled
    double: the race is forced by `rmdir` raising the refusal its native link check raises."""
    backend = PosixBackend(tmp_path, settings_of(storage_values(tmp_path)).posix, Counters())  # type: ignore[arg-type]
    (tmp_path / "parent" / "empty").mkdir(parents=True)

    def refused(self: anchored.AnchoredDir, name: str) -> None:
        raise anchored.AnchorRefused(f"{name!r} is a reparse point, not a directory")

    monkeypatch.setattr(anchored.PlatformDir, "rmdir", refused)
    backend.remove_empty_dir("parent/empty")  # returns quietly
    assert (tmp_path / "parent" / "empty").is_dir()


def test_a_writer_that_is_aborted_or_fails_leaves_nothing_visible(tmp_path: Path) -> None:
    backend = PosixBackend(tmp_path, settings_of(storage_values(tmp_path)).posix, Counters())  # type: ignore[arg-type]
    writer = backend.open_writer("k/v")
    writer.write(b"partial")
    writer.abort()
    assert backend.stat("k/v") is None and not list(tmp_path.rglob("*.tmp"))
    with pytest.raises(StorageError, match="already"):
        writer.write(b"more")
    done = backend.open_writer("k/w")
    done.write(b"x")
    done.commit()
    with pytest.raises(StorageError, match="already"):
        done.commit()
    assert backend.read("k/w") == b"x" and backend.read_range("k/w", 0, 5) == b"x"
    with pytest.raises(ObjectNotFound):
        backend.read("k/missing")


# ---- placement of the data root and scratch ------------------------------------------------------------------
def open_with(root: Path, values: dict[str, Any]) -> Storage:
    return Storage.open(settings_of(values), root, "run-p", sleep=lambda s: None)


def test_a_relative_data_root_stays_inside_the_project_and_an_absolute_one_may_leave_it(
    root: Path, tmp_path: Path
) -> None:
    base = storage_values(root)
    with pytest.raises(StorageConfigError, match="outside the project root"):
        open_with(root, override(base, "data_root", "../outside"))
    inside = open_with(root, override(base, "data_root", "work/data"))
    inside.close()
    assert (root / "work" / "data" / "registry").is_dir()
    elsewhere = tmp_path / "elsewhere"
    far = open_with(root, override(base, "data_root", str(elsewhere)))
    far.close()
    assert (elsewhere / "registry").is_dir()


def test_a_relative_data_root_that_reaches_outside_through_a_link_is_refused(
    root: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    make_dir_link(root / "link", outside)
    with pytest.raises(StorageConfigError, match="outside the project root"):
        open_with(root, override(storage_values(root), "data_root", "link/data"))
    assert not list(outside.iterdir())


@pytest.mark.parametrize(
    ("backend", "data_root", "message"),
    [
        ("posix", "s3://bucket/prefix", "filesystem path"),
        ("object", "plain/path", "s3://bucket/prefix"),
        ("object", "s3://", "no bucket"),
        ("object", "s3:///prefix", "no bucket"),
        ("object", "ftp://bucket/x", "not registered"),
    ],
)
def test_the_backend_and_the_data_root_must_agree(
    root: Path, backend: str, data_root: str, message: str
) -> None:
    values = override(storage_values(root, backend=backend), "data_root", data_root)
    with pytest.raises(StorageConfigError, match=message):
        open_with(root, values)


def test_scratch_and_data_root_must_not_contain_one_another(root: Path) -> None:
    base = storage_values(root)
    with pytest.raises(StorageConfigError, match="contain one another"):
        open_with(root, override(base, "scratch.path", str(root / "data" / "scratch")))
    with pytest.raises(StorageConfigError, match="contain one another"):
        open_with(root, override(base, "data_root", str(root / "scratch" / "data")))


# ---- the orphan sweep ------------------------------------------------------------------------------------------
FAR = 7200  # seconds the store clock is moved ahead by `sweep_at`


def committed_plus_orphans(store: Storage, name: str) -> tuple[str, Any, Any, Path]:
    shard = shard_id_for("sweep", name)
    with store.shard_writer(STAGE, shard, "h", "d") as good:
        good.write_bytes("keep.bin", b"kept")
    with pytest.raises(SimulatedKill), store.shard_writer(STAGE, shard, "h", "d") as orphan:
        orphan.write_bytes("lost.bin", b"orphan")
        orphan.write_bytes("sub/lost2.bin", b"orphan")
        raise SimulatedKill
    shard_path = store.stat_path(f"shards/{shard}/{STAGE}/x").parent
    return shard, good.state, orphan, shard_path


def test_the_sweep_removes_orphans_and_their_empty_directory_and_keeps_the_committed_attempt(
    posix_store: Storage,
) -> None:
    shard, state, orphan, shard_path = committed_plus_orphans(posix_store, "basic")
    temp = posix_store.stat_path(f"registry/state/{STAGE}/{shard}.json").with_name(
        f"{shard}.json.{'0' * 32}.tmp"
    )
    temp.write_bytes(b"left by a killed writer")
    old = time.time() - 7200
    os.utime(temp, (old, old))
    report = sweep_at(posix_store, STAGE, shard, FAR)
    assert len(report.deleted) == 3  # two orphan files and the temporary state file
    assert not (shard_path / orphan.attempt_id).exists()  # emptied directories are removed too
    assert posix_store.read_listed(state, state.files[0].key) == b"kept"
    assert not temp.exists()


def test_the_sweep_leaves_foreign_files_and_unrelated_state_names_alone(posix_store: Storage) -> None:
    shard, state, orphan, shard_path = committed_plus_orphans(posix_store, "foreign")
    foreign = shard_path / "foreign.txt"
    foreign.write_bytes(b"a person put this here")
    notes = shard_path / "notes"
    notes.mkdir()
    (notes / "readme.md").write_bytes(b"also not ours")
    not_hex = shard_path / ("g" * 32)  # looks like an attempt directory but is not hexadecimal
    not_hex.mkdir()
    (not_hex / "x.bin").write_bytes(b"x")
    state_dir = posix_store.stat_path(f"registry/state/{STAGE}/{shard}.json").parent
    bystanders = [
        state_dir / f"{shard}.json.bak",
        state_dir / f"{shard}.json.{'1' * 31}.tmp",
        state_dir / "other-shard.json",
    ]
    for path in bystanders:
        path.write_bytes(b"not a temporary of this layer")
    old = time.time() - 7200
    for path in [foreign, notes / "readme.md", not_hex / "x.bin", *bystanders]:
        os.utime(path, (old, old))
    report = sweep_at(posix_store, STAGE, shard, FAR)
    assert len(report.deleted) == 2  # only the orphan attempt's two files
    for path in [foreign, notes / "readme.md", not_hex / "x.bin", *bystanders]:
        assert path.exists(), f"{path.name} must survive the sweep"


def test_the_sweep_never_follows_or_removes_links(posix_store: Storage, tmp_path: Path) -> None:
    shard, state, orphan, shard_path = committed_plus_orphans(posix_store, "links")
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    precious = outside_dir / "precious.bin"
    precious.write_bytes(b"outside the data root")
    inside_orphan = shard_path / orphan.attempt_id
    link_a = shard_path / "dir-link"
    link_b = inside_orphan / "sub" / "dir-link2"
    make_dir_link(link_a, outside_dir)
    make_dir_link(link_b, outside_dir)
    file_link = inside_orphan / "file-link"
    has_file_link = make_file_link(file_link, precious)  # needs the symlink privilege on Windows
    report = sweep_at(posix_store, STAGE, shard, FAR)
    assert len(report.deleted) == 2  # the two real orphan files, nothing reached through a link
    assert precious.read_bytes() == b"outside the data root"
    assert [p.name for p in outside_dir.iterdir()] == ["precious.bin"]
    for link in [link_a, link_b, *([file_link] if has_file_link else [])]:
        assert os.path.lexists(link), f"{link.name} (a link) must survive the sweep"
    assert (inside_orphan / "sub").is_dir()  # the directory holding a link is not removed


def test_the_sweep_keeps_young_orphans_and_stops_on_an_unreadable_state(posix_store: Storage) -> None:
    shard, state, orphan, shard_path = committed_plus_orphans(posix_store, "young")
    young = posix_store.sweep_orphans(STAGE, shard)  # real clock: every file is younger than orphan_min_age_s
    assert young.deleted == [] and young.kept_young == 2
    posix_store.stat_path(f"registry/state/{STAGE}/{shard}.json").write_bytes(b"{broken")
    refused = sweep_at(posix_store, STAGE, shard, FAR)
    assert refused.deleted == [] and refused.skipped_reason.startswith("invalid_state_file")
    assert (shard_path / orphan.attempt_id / "lost.bin").exists()


def test_the_sweep_age_follows_the_profile_value(root: Path, posix_values: dict[str, Any]) -> None:
    store = Storage.open(
        settings_of(override(posix_values, "write.orphan_min_age_s", 10_000)),
        root,
        "run-a",
        sleep=lambda s: None,
    )
    try:
        shard, state, orphan, shard_path = committed_plus_orphans(store, "age")
        assert sweep_at(store, STAGE, shard, FAR).deleted == []  # 7200 s old < 10000 s
        assert len(sweep_at(store, STAGE, shard, 20_000).deleted) == 2
    finally:
        store.close()


def test_key_prefix_spread_changes_the_layout(root: Path, posix_values: dict[str, Any]) -> None:
    for spread, expected in (("shard_id", "shards/{shard}/s1/"), ("none", "shards/s1/{shard}/")):
        store = Storage.open(
            settings_of(override(posix_values, "write.key_prefix_spread", spread)),
            root,
            f"run-{spread}",
            sleep=lambda s: None,
        )
        try:
            shard = shard_id_for("spread", spread)
            with store.shard_writer(STAGE, shard, "h", "d") as w:
                w.write_bytes("a", b"1")
            assert w.state is not None and w.state.files[0].key.startswith(expected.format(shard=shard))
        finally:
            store.close()


# ---- input roots are read only -----------------------------------------------------------------------------------
def test_an_input_root_offers_no_write_call_and_is_not_modified(posix_store: Storage, tmp_path: Path) -> None:
    inputs = tmp_path / "inputs"
    (inputs / "folder").mkdir(parents=True)
    (inputs / "folder" / "a.jpg").write_bytes(b"image bytes")
    view = posix_store.input_view(str(inputs))
    assert view.read("folder/a.jpg") == b"image bytes"
    assert view.read_range("folder/a.jpg", 6, 5) == b"bytes"
    stat = view.stat("folder/a.jpg")
    assert stat is not None and stat.size == 11
    assert [i.key for p in view.list_pages("folder") for i in p.items] == ["folder/a.jpg"]
    with view.open_reader("folder/a.jpg") as reader:
        assert reader.read() == b"image bytes"
    public = {n for n in dir(view) if not n.startswith("_")}
    assert public == {"read", "read_range", "stat", "list_pages", "open_reader"}
    before = sorted(p.name for p in inputs.rglob("*"))
    posix_store.sweep_orphans(STAGE, shard_id_for("none"))  # the sweep reaches only the data root
    assert sorted(p.name for p in inputs.rglob("*")) == before


def test_an_input_root_must_match_the_backend_kind(posix_store: Storage) -> None:
    with pytest.raises(StorageConfigError, match="filesystem path"):
        posix_store.input_view("s3://bucket/prefix")


def test_the_posix_retry_count_and_backoff_come_from_the_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for limit, backoff in ((1, 0.5), (3, 0.125)):
        values = override(
            override(storage_values(tmp_path), "posix.replace_retries.max", limit),
            "posix.replace_retries.backoff_s",
            backoff,
        )
        sleeps: list[float] = []
        backend = PosixBackend(
            tmp_path / f"d{limit}",
            settings_of(values).posix,  # type: ignore[arg-type]
            Counters(),
            sleeps.append,
            retry_permission=True,
        )
        calls = flaky_anchored_replace(monkeypatch, 99)
        with pytest.raises(PermissionError):
            write_bytes(backend, "k/v", b"x")
        assert len(calls) == limit + 1
        assert sleeps == [backoff * 2**n for n in range(limit)]
        monkeypatch.undo()


def test_the_tier_is_recorded_in_the_run_record(root: Path, posix_values: dict[str, Any]) -> None:
    import json

    store = Storage.open(settings_of(posix_values), root, "run-tier", sleep=lambda s: None)
    try:
        key = f"registry/storage/run-tier/{store.process_id}.json"
        assert json.loads(store.backend.read(key))["scratch_tier"] == "node_local"
    finally:
        store.close()


def test_every_new_directory_is_synced_into_its_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F10: after a power loss on Linux a state file must not outlive the directory entry that holds it. The sync
    itself is a no-op on Windows, so the calls are recorded here; the Linux effect is proven by the next CI run."""
    synced: list[Path] = []
    # The backend syncs through its pinned directories (T-ANCHORWRITE); the recorded name is the synced directory.
    monkeypatch.setattr(anchored, "_fsync_dir", lambda handle, where: synced.append(Path(where)))
    (tmp_path / "root").mkdir()
    backend = PosixBackend(tmp_path / "root", settings_of(storage_values(tmp_path)).posix, Counters())  # type: ignore[arg-type]
    with backend.open_writer("a/b/c/file.bin") as writer:
        writer.write(b"x")
        writer.commit()
    root = tmp_path / "root"
    assert synced[:3] == [
        root,
        root / "a",
        root / "a" / "b",
    ]  # parents of the three new directories, in order
    assert synced[3] == root / "a" / "b" / "c"  # then the directory of the file itself, after the rename
    synced.clear()
    with backend.open_writer("a/b/c/second.bin") as writer:
        writer.write(b"y")
        writer.commit()
    assert synced == [root / "a" / "b" / "c"]  # nothing new to create: only the file's own directory entry


def test_a_temporary_file_still_open_shows_its_real_modification_time_in_a_listing(tmp_path: Path) -> None:
    backend = PosixBackend(tmp_path, settings_of(storage_values(tmp_path)).posix, Counters())  # type: ignore[arg-type]
    writer = backend.open_writer("k/v")
    try:
        writer.write(b"partial")
        writer.flush()
        listed = [i for page in backend.list_pages("k") for i in page.items]
        assert len(listed) == 1 and listed[0].key.endswith(".tmp")
        assert abs(listed[0].modified - time.time()) < 30
    finally:
        writer.abort()
