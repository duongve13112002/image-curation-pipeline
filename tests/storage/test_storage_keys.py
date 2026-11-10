"""Key validation, locations, local-path mapping and shard ids (pure functions, no store)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.storage import StorageKeyError, shard_id_for
from curation.storage.keys import (
    MAX_COMPONENT_BYTES,
    MAX_KEY_BYTES,
    WINDOWS_MAX_PATH_CHARS,
    check_case_collisions,
    check_windows_length,
    join_key,
    local_path,
    parse_location,
    validate_component,
    validate_key,
)
from storage_helpers import make_dir_link


@pytest.mark.parametrize(
    "bad",
    [
        "",
        ".",
        "..",
        "a/b",
        "CON",
        "con.txt",
        "Nul",
        "COM1.log",
        "lpt9",
        "a:b",
        "a\\b",
        "a*b",
        "a?b",
        'a"b',
        "a<b",
        "a|b",
        "tail.",
        "tail ",
        "ctrl\x01",
        "del\x7f",
        "x" * (MAX_COMPONENT_BYTES + 1),
    ],
)
def test_a_component_that_is_not_portable_is_refused(bad: str) -> None:
    with pytest.raises(StorageKeyError):
        validate_component(bad)


@pytest.mark.parametrize(
    "good", ["a", "shards", "a.b", "Áo bà ba", "x" * MAX_COMPONENT_BYTES, "CONSOLE", "com10", "aux2"]
)
def test_a_portable_component_is_accepted(good: str) -> None:
    assert validate_component(good) == good


def test_key_rules() -> None:
    assert validate_key("registry/state/s1/abc.json") == "registry/state/s1/abc.json"
    for bad in ["", "/a", "a//b", "a/", "a/../b", "a/./b"]:
        with pytest.raises(StorageKeyError):
            validate_key(bad)
    with pytest.raises(StorageKeyError, match="longer than"):
        validate_key("/".join(["x" * 200] * 6))  # over the key byte limit, each component fine
    assert len(("x" * 200 + "/") * 5) < MAX_KEY_BYTES < len(("x" * 200 + "/") * 6)
    with pytest.raises(StorageKeyError, match="UTF-8"):
        validate_key("a/\ud800")


def test_keys_that_differ_only_by_case_are_refused() -> None:
    check_case_collisions(["a/b", "a/c", "a/b"])  # the same key twice is not a collision
    with pytest.raises(StorageKeyError, match="differ only by case"):
        check_case_collisions(["a/Data.bin", "a/data.bin"])


def test_locations() -> None:
    uri = parse_location("s3://bucket/some/prefix/")
    assert (uri.kind, uri.bucket, uri.prefix) == ("uri", "bucket", "some/prefix")
    assert parse_location("s3://bucket").prefix == ""
    assert parse_location("data/work").kind == "path"
    for bad in ["s3://", "s3:///x", "ftp://bucket/x", "", "  ", "s3://bucket/../x"]:
        with pytest.raises(StorageKeyError):
            parse_location(bad)
    assert parse_location("gs://b/p", schemes=("gs",)).scheme == "gs"


def test_a_key_maps_inside_the_root_and_a_link_out_of_it_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    assert local_path(root, "a/b.bin") == root / "a" / "b.bin"
    make_dir_link(root / "escape", outside)
    with pytest.raises(StorageKeyError, match="outside the storage root"):
        local_path(root, "escape/file.bin")


def test_the_windows_path_limit_is_checked_with_the_reserved_suffix() -> None:
    check_windows_length("C:\\" + "a" * (WINDOWS_MAX_PATH_CHARS - 3), 0, "k")  # exactly at the limit
    with pytest.raises(StorageKeyError, match="Windows limit"):
        check_windows_length("C:\\" + "a" * (WINDOWS_MAX_PATH_CHARS - 3), 1, "k")
    with pytest.raises(StorageKeyError, match="Windows limit"):
        check_windows_length("C:\\" + "a" * WINDOWS_MAX_PATH_CHARS, 0, "k")


@pytest.mark.skipif(os.name != "nt", reason="the path limit is applied on Windows only")
def test_a_too_long_path_is_refused_by_local_path_on_windows(tmp_path: Path) -> None:
    key = "/".join(["d" * 50] * 6)
    with pytest.raises(StorageKeyError, match="Windows limit"):
        local_path(tmp_path, key)


def test_shard_ids_are_deterministic_storable_and_length_prefixed() -> None:
    a = shard_id_for("src", "folder/ảnh 1.jpg", "10")
    assert a == shard_id_for("src", "folder/ảnh 1.jpg", "10")
    assert validate_component(a) == a and len(a) == 32
    assert shard_id_for("a", "bc") != shard_id_for("ab", "c")
    assert shard_id_for("a", "b") != shard_id_for("a", "b", "")


def test_join_key_validates() -> None:
    assert join_key("a", "b") == "a/b"
    with pytest.raises(StorageKeyError):
        join_key("a", "..")


@given(st.lists(st.text(max_size=30), min_size=1, max_size=6))
def test_property_a_key_is_refused_or_maps_inside_the_root(parts: list[str]) -> None:
    root = Path("root-for-property").resolve()
    key = "/".join(parts)
    try:
        validate_key(key)
    except StorageKeyError:
        return  # refused is a valid outcome; any other exception type would fail the test
    path = local_path(root, key)
    assert root in path.resolve(strict=False).parents
    assert ".." not in path.parts
    assert all(c not in key for c in "\\:<>|?*\x00")


@given(st.lists(st.text(max_size=12), max_size=4), st.lists(st.text(max_size=12), max_size=4))
def test_property_shard_ids_separate_different_part_lists(a: list[str], b: list[str]) -> None:
    if a != b:
        assert shard_id_for(*a) != shard_id_for(*b)
    else:
        assert shard_id_for(*a) == shard_id_for(*b)
