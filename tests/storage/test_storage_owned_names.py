"""F1 (T-005c round 1): the public `delete` and `remove_empty_dir` refuse the layer's own top-level folders in
every spelling the data root's file system can resolve to them.

NTFS, APFS and SMB mounts fold case, so `Registry/...` reaches `registry/...` there; a link or junction inside the
data root can point into `registry` or `shards`. Each test asserts that the state file and the shard file still
exist afterwards. The refusal is stricter than needed on a case-sensitive file system (documented).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from curation.storage import Storage, StorageKeyError
from curation.storage.keys import is_owned_key
from storage_helpers import make_dir_link

STATE_KEY = "registry/state/s/x.json"
SHARD_KEY = "shards/abc/s/0123/a.bin"
REFUSED = "belongs to the storage layer"

# Case variants, a Unicode fold (`ſ` casefolds to `s`), and the bare names.
FILE_SPELLINGS = [
    "Registry/state/s/x.json",
    "REGISTRY/state/s/x.json",
    "rEgIsTrY/state/s/x.json",
    "SHARDS/abc/s/0123/a.bin",
    "Shards/abc/s/0123/a.bin",
    "ſhards/abc/s/0123/a.bin",
    "registry",
    "Shards",
]
DIR_SPELLINGS = ["Registry/state/s", "REGISTRY", "SHARDS/abc", "Shards/abc/s", "ſhards"]


def put(store: Storage, key: str, data: bytes = b"1") -> None:
    with store.open_writer(key) as writer:
        writer.write(data)
        writer.commit()


def put_owned(store: Storage, key: str, data: bytes = b"1") -> None:
    """Seed a file below an owned folder the way the layer's own writers do (the public `open_writer` refuses it)."""
    with store.backend.open_writer(key) as writer:
        writer.write(data)
        writer.commit()


def seed(store: Storage) -> None:
    put_owned(store, STATE_KEY)
    put_owned(store, SHARD_KEY)


def still_there(store: Storage) -> None:
    assert store.stat(STATE_KEY) is not None, "the state file was deleted"
    assert store.stat(SHARD_KEY) is not None, "the shard file was deleted"


@pytest.mark.parametrize("key", FILE_SPELLINGS)
def test_delete_refuses_the_owned_folders_in_every_case_spelling(store: Storage, key: str) -> None:
    seed(store)
    with pytest.raises(StorageKeyError, match=REFUSED):
        store.delete(key)
    still_there(store)


@pytest.mark.parametrize("key", DIR_SPELLINGS)
def test_remove_empty_dir_refuses_the_owned_folders_in_every_case_spelling(store: Storage, key: str) -> None:
    seed(store)
    with pytest.raises(StorageKeyError, match=REFUSED):
        store.remove_empty_dir(key)
    still_there(store)


def test_a_name_that_only_starts_like_an_owned_one_is_deletable(store: Storage) -> None:
    for key in ("registry2/a.bin", "shardsX/a.bin", "out/registry/a.bin", "out/Shards/a.bin"):
        put(store, key)
        store.delete(key)
        assert store.stat(key) is None


@pytest.mark.parametrize(
    ("key", "owned"),
    [
        ("registry", True),
        ("Registry/x", True),
        ("SHARDS", True),
        ("sHaRdS/a/b", True),
        ("ſhards/a", True),
        ("registry2", False),
        ("out/registry", False),
        ("shard", False),
        ("", False),
    ],
)
def test_is_owned_key_compares_the_first_component_case_folded(key: str, owned: bool) -> None:
    assert is_owned_key(key) is owned


@pytest.mark.parametrize("target", ["registry", "shards"])
def test_a_link_inside_the_data_root_cannot_alias_an_owned_folder(posix_store: Storage, target: str) -> None:
    seed(posix_store)
    root = posix_store.local_root()
    assert root is not None
    empty = root / target / "empty-dir"
    empty.mkdir()
    make_dir_link(root / "alias", root / target)
    inside = "state/s/x.json" if target == "registry" else "abc/s/0123/a.bin"
    with pytest.raises(StorageKeyError, match=REFUSED):
        posix_store.delete(f"alias/{inside}")
    with pytest.raises(StorageKeyError, match=REFUSED):
        posix_store.remove_empty_dir("alias/empty-dir")
    still_there(posix_store)
    assert empty.is_dir(), "the empty folder behind the link was removed"


def test_a_link_to_a_folder_outside_the_owned_ones_is_still_deletable(posix_store: Storage) -> None:
    put(posix_store, "real/a.bin")
    root = posix_store.local_root()
    assert root is not None
    make_dir_link(root / "view", root / "real")
    posix_store.delete("real/a.bin")
    assert posix_store.stat("real/a.bin") is None


def test_the_refusal_names_the_key_and_the_reason(store: Storage) -> None:
    with pytest.raises(StorageKeyError) as info:
        store.delete("Registry/state/s/x.json")
    text = str(info.value)
    assert "'Registry/state/s/x.json'" in text and "sweep_orphans" in text


def test_the_data_root_stays_untouched_by_a_refused_delete(posix_store: Storage, root: Path) -> None:
    seed(posix_store)
    before = sorted(str(p.relative_to(root)) for p in root.rglob("*"))
    for key in FILE_SPELLINGS:
        with pytest.raises(StorageKeyError):
            posix_store.delete(key)
    assert sorted(str(p.relative_to(root)) for p in root.rglob("*")) == before


# ---- S-N1 (T-007a): the public `open_writer` has the same guard -------------------------------------------------
@pytest.mark.parametrize("key", FILE_SPELLINGS)
def test_open_writer_refuses_the_owned_folders_in_every_case_spelling(store: Storage, key: str) -> None:
    seed(store)
    with pytest.raises(StorageKeyError, match=REFUSED):
        store.open_writer(key)
    still_there(store)
    assert store.backend.read(STATE_KEY) == b"1" and store.backend.read(SHARD_KEY) == b"1"  # not overwritten


@pytest.mark.parametrize("target", ["registry", "shards"])
def test_open_writer_cannot_overwrite_a_file_through_a_link_into_an_owned_folder(
    posix_store: Storage, target: str
) -> None:
    seed(posix_store)
    root = posix_store.local_root()
    assert root is not None
    make_dir_link(root / "alias", root / target)
    inside = "state/s/x.json" if target == "registry" else "abc/s/0123/a.bin"
    with pytest.raises(StorageKeyError, match=REFUSED):
        posix_store.open_writer(f"alias/{inside}")
    assert posix_store.backend.read(STATE_KEY) == b"1" and posix_store.backend.read(SHARD_KEY) == b"1"


def test_open_writer_still_writes_names_that_only_look_like_owned_ones(store: Storage) -> None:
    for key in (
        "registry2/a.bin",
        "shardsX/a.bin",
        "out/registry/a.bin",
        "out/Shards/a.bin",
        "run/table.bin",
    ):
        put(store, key, b"data")
        assert store.backend.read(key) == b"data"


def test_open_writer_refusal_names_the_verb_and_the_way_to_write_a_result(store: Storage) -> None:
    with pytest.raises(StorageKeyError) as info:
        store.open_writer("Registry/state/s/x.json")
    text = str(info.value)
    assert "cannot write 'Registry/state/s/x.json'" in text and "shard_writer" in text


def test_the_layers_own_writers_are_not_affected_by_the_guard(store: Storage) -> None:
    """A shard commit writes below `shards/` and `registry/state/` through the backend, never the public call."""
    with store.shard_writer("s", "0123", "sha256:h", "sha256:d") as writer:
        writer.write_bytes("a.bin", b"payload")
    state = store.read_state("s", "0123")
    assert state is not None and store.read_listed(state, state.files[0].key) == b"payload"
