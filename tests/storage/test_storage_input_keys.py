"""G1 (T-005c): the read-only input view accepts the names its own backend can hold and keeps containment.

The data root keeps the portable key rules for every write; the relaxed input rule is wired into reads of an input
root only. Object-store cases run against the moto TEST DOUBLE; posix cases that need names Windows cannot hold run
on Linux only (proven by the next CI run) and have a Windows counterpart that checks the refusal and its reason.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.storage import ReadOnlyView, Storage, StorageKeyError
from curation.storage.keys import (
    validate_input_key_object,
    validate_input_key_posix,
    validate_key,
)
from curation.storage.pool import Counters
from curation.storage.posix import PosixBackend
from storage_helpers import make_dir_link, settings_of, storage_values

ON_WINDOWS = os.name == "nt"
# Names the data root refuses (`validate_key`) although a Linux file system and an object store hold them.
ODD_NAMES = [
    "a:b.jpg",
    'q?x*y|z<w>"v.jpg',
    "back\\slash.jpg",
    "trailing.dot.",
    "trailing space ",
    "CON.txt",
    "ctrl\x01char.jpg",
    "dir:odd/inner?.jpg",
]


def object_view(store: Storage, prefix: str = "pics") -> tuple[ReadOnlyView, Any, str]:
    """A view of a fresh bucket on the moto double, the client and the bucket (for putting objects)."""
    bucket = f"inputs-{uuid.uuid4().hex[:10]}"
    client: Any = store.backend.client  # type: ignore[attr-defined]
    client.create_bucket(Bucket=bucket)
    return store.input_view(f"s3://{bucket}/{prefix}"), client, bucket


# ---- the pure rules ---------------------------------------------------------------------------------------------
BAD_ANYWHERE = ["", "/abs.jpg", "a/../b.jpg", "../b.jpg", "./b.jpg", "a/./b.jpg", "a//b.jpg", "a/", "a\x00b"]


@pytest.mark.parametrize("key", BAD_ANYWHERE)
def test_containment_rules_hold_for_every_input_rule(key: str) -> None:
    for check in (
        validate_input_key_object,
        lambda k: validate_input_key_posix(k, windows_rules=False),
        lambda k: validate_input_key_posix(k, windows_rules=True),
    ):
        with pytest.raises(StorageKeyError):
            check(key)


def test_a_name_that_is_not_utf8_text_is_refused_with_the_reason() -> None:
    with pytest.raises(StorageKeyError, match="not valid UTF-8"):
        validate_input_key_posix("dir/\udcff.jpg", windows_rules=False)
    with pytest.raises(StorageKeyError, match="not valid UTF-8"):
        validate_input_key_object("dir/\udcff.jpg")


def test_windows_rules_refuse_what_windows_would_open_as_something_else() -> None:
    for name, reason in (
        ("a:b.jpg", r"\\ : <"),  # an alternate data stream of `a`
        ("trailing.dot.", "dot or a space"),  # opens `trailing.dot`
        ("CON.txt", "device"),
    ):
        with pytest.raises(StorageKeyError, match=reason) as caught:
            validate_input_key_posix(f"d/{name}", windows_rules=True)
        assert "Windows" in str(caught.value)
        assert validate_input_key_posix(f"d/{name}", windows_rules=False) == f"d/{name}"


def test_the_object_rule_has_no_component_limit_but_keeps_the_key_limit() -> None:
    assert validate_input_key_object("x" * 300 + ".jpg")
    with pytest.raises(StorageKeyError, match="longer than 1024"):
        validate_input_key_object("/".join(["x" * 200] * 6))
    with pytest.raises(StorageKeyError, match="longer than 255"):
        validate_key("x" * 256)  # the data root keeps its component limit


@given(st.text(alphabet=st.sampled_from(list("ab./:\\ ?*é\x00")), max_size=24))
def test_every_strict_key_is_an_input_key_and_no_input_key_escapes(key: str) -> None:
    try:
        validate_key(key)
        strict = True
    except StorageKeyError:
        strict = False
    for check in (
        validate_input_key_object,
        lambda k: validate_input_key_posix(k, windows_rules=False),
        lambda k: validate_input_key_posix(k, windows_rules=True),
    ):
        try:
            check(key)
            accepted = True
        except StorageKeyError:
            accepted = False
        if strict:
            assert accepted  # the input rule only relaxes
        if accepted:
            parts = key.split("/")
            assert not key.startswith("/") and "\x00" not in key
            assert all(p not in ("", ".", "..") for p in parts)


# ---- the object view --------------------------------------------------------------------------------------------
def test_the_object_input_view_lists_and_reads_names_the_data_root_refuses(object_store: Storage) -> None:
    view, client, bucket = object_view(object_store)
    names = [*ODD_NAMES, "x" * 300 + ".jpg", "sp ace.png", "pct%20x.jpg", "plus+x.jpg", "é/ü.jpg"]
    for name in names:
        client.put_object(Bucket=bucket, Key=f"pics/{name}", Body=name.encode())
    for name in ODD_NAMES[:4]:
        with pytest.raises(StorageKeyError):
            validate_key(name)  # the data root still refuses them
    listed = [i.key for page in view.list_pages("") for i in page.items]
    assert listed == sorted(names, key=lambda k: k.encode("utf-8"))
    for key in listed:
        assert view.read(key) == key.encode()
        info = view.stat(key)
        assert info is not None and info.size == len(key.encode())
        assert view.read_range(key, 0, 2) == key.encode()[:2]
        with view.open_reader(key) as reader:
            assert reader.read() == key.encode()


def test_an_object_input_prefix_may_hold_odd_names_too(object_store: Storage) -> None:
    view, client, bucket = object_view(object_store, prefix="dir:odd?")
    client.put_object(Bucket=bucket, Key="dir:odd?/a.jpg", Body=b"1")
    assert [i.key for p in view.list_pages("") for i in p.items] == ["a.jpg"]


@pytest.mark.parametrize("key", BAD_ANYWHERE)
def test_the_object_view_refuses_escaping_keys_in_every_call(object_store: Storage, key: str) -> None:
    view, client, bucket = object_view(object_store)
    client.put_object(Bucket=bucket, Key="pics/a/x.jpg", Body=b"image")
    for call in (
        lambda: view.read(key),
        lambda: view.stat(key),
        lambda: view.read_range(key, 0, 1),
        lambda: view.open_reader(key),
    ):
        with pytest.raises(StorageKeyError):
            call()
    if key == "a/":
        assert [item.key for page in view.list_pages(key) for item in page.items] == ["a/x.jpg"]
    elif key:
        with pytest.raises(StorageKeyError):
            list(view.list_pages(key))


def test_the_object_view_overlong_key_is_refused(object_store: Storage) -> None:
    view, _, _ = object_view(object_store)
    with pytest.raises(StorageKeyError, match="longer than"):
        view.read("/".join(["y" * 200] * 6))


def test_the_data_root_still_refuses_odd_names_for_reads_and_writes(object_store: Storage) -> None:
    for call in (
        lambda: object_store.backend.read("a:b.jpg"),
        lambda: object_store.backend.stat("a:b.jpg"),
        lambda: object_store.open_writer("a:b.jpg"),
        lambda: object_store.backend.open_writer("trailing."),
        lambda: object_store.stat("a:b.jpg"),
        lambda: list(object_store.list_pages("a:b")),
    ):
        with pytest.raises(StorageKeyError):
            call()


def test_the_relaxed_rule_never_applies_to_a_write(object_store: Storage, root: Path) -> None:
    from curation.storage.object_store import ObjectBackend

    backend: Any = object_store.backend
    relaxed = ObjectBackend(
        backend.client,
        backend.bucket,
        "",
        backend.settings,
        Counters(),
        backend.scratch,
        key_check=validate_input_key_object,
    )
    assert relaxed.stat("a:b.jpg") is None  # a read is allowed
    for call in (
        lambda: relaxed.open_writer("a:b.jpg"),
        lambda: relaxed.delete("a:b.jpg"),
        lambda: relaxed.copy("a:b.jpg", "ok.jpg"),
        lambda: relaxed.copy("ok.jpg", "a:b.jpg"),
    ):
        with pytest.raises(StorageKeyError):
            call()
    posix_settings = settings_of(storage_values(root)).posix
    assert posix_settings is not None
    posix = PosixBackend(
        root / "inputs",
        posix_settings,
        Counters(),
        key_check=lambda k: validate_input_key_posix(k, windows_rules=False),
    )
    for call in (
        lambda: posix.open_writer("a:b.jpg"),
        lambda: posix.delete("a:b.jpg"),
        lambda: posix.copy("a:b.jpg", "ok.jpg"),
    ):
        with pytest.raises(StorageKeyError):
            call()


# ---- the posix view ---------------------------------------------------------------------------------------------
def test_the_posix_view_refuses_escaping_keys_in_every_call(posix_store: Storage, tmp_path: Path) -> None:
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (tmp_path / "secret.txt").write_bytes(b"outside")
    view = posix_store.input_view(str(inputs))
    for key in BAD_ANYWHERE + ["..\\secret.txt" if ON_WINDOWS else "../secret.txt"]:
        for call in (
            lambda k=key: view.read(k),
            lambda k=key: view.stat(k),
            lambda k=key: view.read_range(k, 0, 1),
            lambda k=key: view.open_reader(k),
        ):
            with pytest.raises(StorageKeyError):
                call()
    with pytest.raises(StorageKeyError):
        list(view.list_pages("../outside"))


def test_the_posix_view_does_not_follow_a_link_out_of_the_root(posix_store: Storage, tmp_path: Path) -> None:
    inputs, outside = tmp_path / "inputs", tmp_path / "outside"
    inputs.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_bytes(b"outside")
    (inputs / "own.jpg").write_bytes(b"own")
    make_dir_link(inputs / "link", outside)
    view = posix_store.input_view(str(inputs))
    with pytest.raises(StorageKeyError, match="outside the storage root"):
        view.read("link/secret.txt")
    assert [i.key for p in view.list_pages("") for i in p.items] == ["own.jpg"]  # links are never listed


@pytest.mark.skipif(ON_WINDOWS, reason="Windows cannot hold these names; the Windows case is the next test")
def test_a_linux_input_root_accepts_every_name_the_system_holds(posix_store: Storage, tmp_path: Path) -> None:
    inputs = tmp_path / "inputs"
    (inputs / "dir:odd").mkdir(parents=True)
    names = [n for n in ODD_NAMES if "ctrl" not in n] + ["x" * 255, "..\\..\\evil.jpg", "C:x.jpg"]
    for name in names:
        (inputs / name).write_bytes(name.encode())
    (tmp_path / "evil.jpg").write_bytes(b"outside")
    view = posix_store.input_view(str(inputs))
    listed = [i.key for p in view.list_pages("") for i in p.items]
    assert listed == sorted(names, key=lambda k: k.encode("utf-8"))
    for key in listed:
        assert view.read(key) == key.encode()
        info = view.stat(key)
        assert info is not None and info.size == len(key.encode())
    assert view.read("..\\..\\evil.jpg") == b"..\\..\\evil.jpg"  # one name below the root, not a path


@pytest.mark.skipif(
    ON_WINDOWS,
    reason="Windows file names are always valid UTF-16 text; Linux-only, proven by the next CI run",
)
def test_a_linux_name_that_is_not_utf8_is_listed_but_read_and_stat_refuse_it_with_the_reason(
    posix_store: Storage, tmp_path: Path
) -> None:
    """Decision 109: such a name reaches the listing (the file system holds it) but cannot be a manifest key, so
    `read`, `read_range`, `stat` and `open_reader` refuse it with `not valid UTF-8`, never with another error."""
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    raw = os.fsencode(str(inputs)) + b"/bad\xff.jpg"
    try:
        with open(raw, "wb") as handle:
            handle.write(b"x")
    except OSError as exc:  # a file system that insists on valid names (none of the CI Linux images)
        pytest.skip(f"this file system refuses a non-UTF-8 name: {exc}")
    (inputs / "good.jpg").write_bytes(b"g")
    view = posix_store.input_view(str(inputs))
    listed = [i.key for p in view.list_pages("") for i in p.items]
    bad = os.fsdecode(b"bad\xff.jpg")  # the name as Python holds it (surrogate escape)
    assert listed == [bad, "good.jpg"]
    for call in (
        lambda: view.read(bad),
        lambda: view.stat(bad),
        lambda: view.read_range(bad, 0, 1),
        lambda: view.open_reader(bad),
    ):
        with pytest.raises(StorageKeyError, match="not valid UTF-8"):
            call()
    assert view.read("good.jpg") == b"g"


@pytest.mark.skipif(not ON_WINDOWS, reason="the Windows rules apply on Windows only")
def test_a_windows_input_root_refuses_odd_names_with_the_reason(posix_store: Storage, tmp_path: Path) -> None:
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "a").write_bytes(b"a")
    view = posix_store.input_view(str(inputs))
    # "input key ... Windows" is the wording of the input rule; the data root's rule says "component of key".
    reason = r"component of input key .*this platform is Windows"
    for key in ("a:b", "a.", "a ", "CON", "dir\\x"):
        with pytest.raises(StorageKeyError, match=reason):
            view.read(key)
        with pytest.raises(StorageKeyError, match=reason):
            view.stat(key)
    assert view.read("a") == b"a"
