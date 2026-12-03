"""G2 and G5 (T-005c): one listing order on every backend, shallow and per-prefix listing, public stat and delete.

The order is the UTF-8 bytes of the full key, which is what an object store returns. The object backend runs
against the moto TEST DOUBLE (it orders like the real service for the cases here; that is a double, not live
evidence).
"""

from __future__ import annotations

import inspect
import os
import sys
from typing import Any

import pytest

from curation.storage import ReadOnlyError, Storage, StorageKeyError
from curation.storage.base import Page

# A dot, a dash, a space and `_` sort before and after `/` (0x2F): a per-directory name sort gets this wrong.
TREE = [
    "Z",
    "a b",
    "a-b",
    "a.txt",
    "a/Bb",
    "a/b/c",
    "a/x",
    "a0",
    "a_",
    "é",
    "dir/é/x.bin",
    "dir/e/y.bin",
]


def utf8(key: str) -> bytes:
    return key.encode("utf-8")


def put(store: Storage, key: str, data: bytes = b"1") -> None:
    with store.open_writer(key) as writer:
        writer.write(data)
        writer.commit()


def build_tree(store: Storage, base: str, names: list[str] = TREE) -> list[str]:
    store.map_writes(lambda name: put(store, f"{base}/{name}"), names)
    return [f"{base}/{n}" for n in sorted(names, key=utf8)]


def keys_of(pages: Any) -> list[str]:
    return [i.key for p in pages for i in p.items]


# ---- G2: one order ----------------------------------------------------------------------------------------------
def test_posix_and_object_list_the_same_tree_in_the_same_order(
    posix_store: Storage, object_store: Storage
) -> None:
    expected = [f"tree/{n}" for n in sorted(TREE, key=utf8)]
    build_tree(posix_store, "tree")
    build_tree(object_store, "tree")
    from_posix = keys_of(posix_store.list_pages("tree"))
    from_object = keys_of(object_store.list_pages("tree"))
    assert from_posix == from_object == expected


def test_a_dot_sorts_before_a_slash_in_a_listing(store: Storage) -> None:
    build_tree(store, "t", ["a/x", "a.txt", "a-b"])
    assert keys_of(store.list_pages("t")) == ["t/a-b", "t/a.txt", "t/a/x"]


def test_the_whole_root_lists_in_key_order_with_the_layers_names(store: Storage) -> None:
    build_tree(store, "zz", ["b", "a"])
    keys = keys_of(store.list_pages())
    assert keys == sorted(keys, key=utf8) and keys[-2:] == ["zz/a", "zz/b"]
    assert any(k.startswith("registry/") for k in keys)


def test_a_listing_page_holds_at_most_one_thousand_entries(posix_store: Storage) -> None:
    base = posix_store.local_root()
    assert base is not None
    (base / "wide").mkdir()
    for i in range(1003):
        (base / "wide" / f"f{i:04d}").write_bytes(b"1")
    pages = list(posix_store.list_pages("wide"))
    assert (
        [len(p.items) for p in pages] == [1000, 3] and pages[0].token is not None and pages[1].token is None
    )
    assert keys_of(pages) == [f"wide/f{i:04d}" for i in range(1003)]


# ---- G2: shallow and per-prefix listing --------------------------------------------------------------------------
def test_a_shallow_listing_gives_one_folder_level(store: Storage) -> None:
    build_tree(store, "tree")
    pages = list(store.list_pages("tree", shallow=True))
    items = [i.key for p in pages for i in p.items]
    prefixes = [x for p in pages for x in p.prefixes]
    assert items == [f"tree/{n}" for n in ("Z", "a b", "a-b", "a.txt", "a0", "a_", "é")]
    assert prefixes == ["tree/a/", "tree/dir/"]
    inner = list(store.list_pages("tree/a", shallow=True))
    assert [i.key for p in inner for i in p.items] == ["tree/a/Bb", "tree/a/x"]
    assert [x for p in inner for x in p.prefixes] == ["tree/a/b/"]


def test_returned_prefixes_round_trip_for_store_and_input_view(store: Storage) -> None:
    build_tree(store, "tree", ["nested/leaf"])
    root = store.settings.data_root
    view = store.input_view(root)
    with pytest.raises(ReadOnlyError):
        view._backend.delete("tree/nested/leaf")
    for reader in (store, view):
        prefixes = [prefix for page in reader.list_pages("tree/", shallow=True) for prefix in page.prefixes]
        assert prefixes == ["tree/nested/"]
        assert keys_of(reader.list_pages(prefixes[0])) == ["tree/nested/leaf"]
        for invalid in ("/", "tree//", "../", "tree/../"):
            with pytest.raises(StorageKeyError):
                list(reader.list_pages(invalid))


def test_a_listing_split_by_prefix_reassembles_the_full_order(store: Storage) -> None:
    expected = build_tree(store, "tree")
    pages = list(store.list_pages("tree", shallow=True))
    entries = sorted(
        [i.key for p in pages for i in p.items] + [x for p in pages for x in p.prefixes], key=utf8
    )
    rebuilt: list[str] = []
    for entry in entries:
        if entry.endswith("/"):
            rebuilt += keys_of(store.list_pages(entry.rstrip("/")))
        else:
            rebuilt.append(entry)
    assert rebuilt == expected


def test_a_shallow_listing_of_a_wide_folder_is_the_same_on_both_backends(
    posix_store: Storage, object_store: Storage
) -> None:
    names = [f"f{i:04d}" for i in range(1002)] + ["sub1/x", "sub2/y"]
    results = []
    for store in (posix_store, object_store):

        def write(name: str, target: Storage = store) -> None:
            put(target, f"wide/{name}")

        store.map_writes(write, names)
        pages = list(store.list_pages("wide", shallow=True))
        results.append(([i.key for p in pages for i in p.items], [x for p in pages for x in p.prefixes]))
    assert results[0] == results[1]
    assert len(results[0][0]) == 1002 and results[0][1] == ["wide/sub1/", "wide/sub2/"]


def test_an_object_listing_drops_folder_markers_and_counts_them(object_store: Storage) -> None:
    backend: Any = object_store.backend
    base = backend.prefix
    for key in ("m/", "m/sub/", "m/a.bin"):
        backend.client.put_object(Bucket=backend.bucket, Key=f"{base}/{key}", Body=b"")
    assert keys_of(object_store.list_pages("m")) == ["m/a.bin"]
    shallow = list(object_store.list_pages("m", shallow=True))
    assert keys_of(shallow) == ["m/a.bin"] and [x for p in shallow for x in p.prefixes] == ["m/sub/"]
    assert object_store.counters.snapshot()["object.list_folder_markers_skipped"] == 3


# ---- G2: a listing that changes while it is read ----------------------------------------------------------------
def test_a_listing_that_changes_between_pages_stays_ordered_without_repeats(posix_store: Storage) -> None:
    base = posix_store.local_root()
    assert base is not None
    (base / "c").mkdir()
    names = [f"f{i:04d}" for i in range(2500)]
    for name in names:
        (base / "c" / name).write_bytes(b"1")
    seen: list[str] = []
    for n, page in enumerate(posix_store.list_pages("c")):
        seen += [i.key for i in page.items]
        if n == 0:  # between page one and page two: delete ahead of the cursor, create behind and ahead of it
            for name in names[1500:1800]:
                (base / "c" / name).unlink()
            (base / "c" / "f0000a").write_bytes(b"1")
            (base / "c" / "f9999").write_bytes(b"1")
    assert seen == sorted(seen, key=utf8) and len(seen) == len(set(seen))
    kept = {f"c/{n}" for n in names[:1500] + names[1800:]}
    assert kept <= set(seen)  # nothing that stayed was skipped
    if (
        os.name != "nt"
    ):  # Windows answers `stat` from the directory scan, so a just-removed file may still appear
        assert not {f"c/{n}" for n in names[1500:1800]} & set(seen)  # a removed file is skipped
    assert "c/f9999" not in seen  # an entry created after its folder was read is missed (not a snapshot)


def test_a_deep_tree_does_not_exhaust_the_recursion_limit(posix_store: Storage) -> None:
    """The walk is iterative: the frames it needs do not grow with the depth of the tree.

    No interpreter-specific frame count is assumed (the fixed margin of an earlier version failed on Python 3.11,
    whose `pathlib` call chain is deeper). The test measures: the smallest recursion limit at which a tree one
    level deep lists is the baseline of this interpreter, and the deep tree must then list at that limit plus a
    margin well below its depth. A recursive walk needs at least one more frame per level, so it cannot."""
    base = posix_store.local_root()
    assert base is not None
    depth, margin = 30, 8
    assert margin * 3 < depth
    shallow = base / "shallow"
    shallow.mkdir()
    (shallow / "leaf.bin").write_bytes(b"1")
    deep = base / "deep" / "/".join(["d"] * depth)
    if len(str(deep)) > 200:
        pytest.skip("the path would pass the Windows path limit")
    deep.mkdir(parents=True)
    (deep / "leaf.bin").write_bytes(b"1")
    old = sys.getrecursionlimit()

    def lists_at(limit: int, prefix: str, expected: str) -> bool:
        """True when `prefix` lists as [expected] under this recursion limit; the same call site for every use."""
        try:
            sys.setrecursionlimit(limit)
        except RecursionError:  # the limit is below the frames in use now
            return False
        try:
            return keys_of(posix_store.list_pages(prefix)) == [expected]
        except RecursionError:
            return False
        finally:
            sys.setrecursionlimit(old)

    start = len(inspect.stack())
    baseline = next(
        (n for n in range(start, start + 400) if lists_at(n, "shallow", "shallow/leaf.bin")), None
    )
    assert baseline is not None, "a one-level tree did not list within 400 frames of headroom"
    expected = "deep/" + "/".join(["d"] * depth) + "/leaf.bin"
    assert lists_at(baseline + margin, "deep", expected), (
        f"a tree {depth} levels deep needed more than {margin} frames above the {baseline} of a one-level tree"
    )


# ---- G5: public stat, delete, remove_empty_dir, local_root ---------------------------------------------------------
def test_public_list_stat_delete_and_the_layers_own_names(store: Storage) -> None:
    put(store, "out/x/a.bin", b"abc")
    info = store.stat("out/x/a.bin")
    assert info is not None and info.size == 3
    assert store.stat("out/x/missing.bin") is None
    store.delete("out/x/a.bin")
    store.delete("out/x/a.bin")  # a missing key is not an error
    assert store.stat("out/x/a.bin") is None
    store.remove_empty_dir("out/x")  # posix removes the folder, an object store has none
    root = store.local_root()
    if root is None:
        assert store.settings.backend == "object"
    else:
        assert not (root / "out" / "x").exists() and (root / "out").exists()
    for key in ("registry/state/s/x.json", "shards/abc/s/0123/a.bin", "registry"):
        with pytest.raises(StorageKeyError, match="belongs to the storage layer"):
            store.delete(key)
    with pytest.raises(StorageKeyError, match="belongs to the storage layer"):
        store.remove_empty_dir("registry/probes")
    for bad in ("a:b", "../x", "a//b", ""):
        with pytest.raises(StorageKeyError):
            store.stat(bad)
        with pytest.raises(StorageKeyError):
            store.delete(bad)


def test_remove_empty_dir_never_removes_a_folder_that_holds_a_file(posix_store: Storage) -> None:
    put(posix_store, "out/y/b.bin")
    posix_store.remove_empty_dir("out/y")
    assert posix_store.stat("out/y/b.bin") is not None


def test_local_root_is_the_data_root_on_posix_and_none_on_an_object_store(
    posix_store: Storage, object_store: Storage
) -> None:
    assert posix_store.local_root() == posix_store.backend.root  # type: ignore[attr-defined]
    assert object_store.local_root() is None


def test_the_posix_listing_of_a_missing_prefix_is_empty(posix_store: Storage) -> None:
    assert keys_of(posix_store.list_pages("nothing/here")) == []


def test_a_listing_prefix_follows_the_data_root_key_rules(store: Storage) -> None:
    with pytest.raises(StorageKeyError):
        list(store.list_pages("a:b"))
    assert isinstance(next(iter(store.list_pages(""))), Page)
