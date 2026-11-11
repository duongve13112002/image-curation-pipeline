"""F2 (T-005c round 1): each argument `Storage.input_view` passes to the backend it builds has a test that fails
when the argument is flipped (the class sweep (b) of the task file).

The arguments: the posix retry switch (off), the key rule (input rule, not the data root's), the read-ahead block
(`storage.read.range_read_mb`) and the shared counters of the object backend. The posix retry test uses a labelled
double of `open` that raises the Windows sharing violation.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest

import curation.storage.posix as posix_module
from curation.storage import Storage, StorageKeyError
from curation.storage.object_store import ObjectBackend
from curation.storage.posix import PosixBackend
from storage_helpers import override, settings_of

MIB = 1024 * 1024


def test_an_input_view_never_retries_a_permission_error(
    posix_store: Storage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "a.jpg").write_bytes(b"x")
    calls: list[int] = []

    def always_denied(
        *args: Any, **kwargs: Any
    ) -> Any:  # TEST DOUBLE of `open`: the sharing violation, every time
        calls.append(1)
        raise PermissionError(13, "sharing violation (test double)")

    view = posix_store.input_view(str(inputs))
    monkeypatch.setattr(posix_module, "open", always_denied, raising=False)
    with pytest.raises(PermissionError):
        view.read("a.jpg")
    with pytest.raises(PermissionError):
        view.read_range("a.jpg", 0, 1)
    assert len(calls) == 2, "an input read was retried: the layer never replaces an input file"
    assert "posix.read.retries" not in posix_store.counters.snapshot()
    assert "posix.read_range.retries" not in posix_store.counters.snapshot()


def test_an_input_view_refuses_with_the_input_rule_not_the_data_root_rule(
    posix_store: Storage, tmp_path: Path
) -> None:
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    view = posix_store.input_view(str(inputs))
    # Only the input rule words a containment refusal "has the relative-path segment"; the data root's rule says
    # "is a relative-path segment". A view built with the data root rule would fail these matches.
    for call in (
        lambda: view.read("a/../b"),
        lambda: view.stat("a/./b"),
        lambda: view.read_range("../b", 0, 1),
    ):
        with pytest.raises(StorageKeyError, match="has the relative-path segment"):
            call()


def fetch_lengths(monkeypatch: pytest.MonkeyPatch, cls: Any, lengths: list[int]) -> None:
    original = cls.read_range

    def spy(self: Any, key: str, offset: int, length: int) -> bytes:
        lengths.append(length)
        out: bytes = original(self, key, offset, length)
        return out

    monkeypatch.setattr(cls, "read_range", spy)


@pytest.mark.parametrize("range_mb", [1, 2])
def test_the_posix_input_view_reads_ahead_by_range_read_mb(
    root: Path, posix_values: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, range_mb: int
) -> None:
    values = override(posix_values, "read.range_read_mb", range_mb)
    store = Storage.open(settings_of(values), root, "run-1", sleep=lambda s: None)
    try:
        inputs = tmp_path / "inputs"
        inputs.mkdir()
        (inputs / "big.bin").write_bytes(b"\x00" * (3 * MIB))
        view = store.input_view(str(inputs))
        lengths: list[int] = []
        fetch_lengths(monkeypatch, PosixBackend, lengths)
        with view.open_reader("big.bin") as reader:
            assert len(reader.read(10)) == 10
        assert lengths == [range_mb * MIB]
    finally:
        store.close()


@pytest.mark.parametrize("range_mb", [1, 2])
def test_the_object_input_view_reads_ahead_by_range_read_mb(
    root: Path, object_values: dict[str, Any], monkeypatch: pytest.MonkeyPatch, range_mb: int
) -> None:
    values = override(object_values, "read.range_read_mb", range_mb)
    store = Storage.open(settings_of(values), root, "run-1", sleep=lambda s: None)
    try:
        bucket = f"inputs-{uuid.uuid4().hex[:10]}"
        client: Any = store.backend.client  # type: ignore[attr-defined]
        client.create_bucket(Bucket=bucket)
        client.put_object(Bucket=bucket, Key="pics/big.bin", Body=b"\x00" * (3 * MIB))
        view = store.input_view(f"s3://{bucket}/pics")
        lengths: list[int] = []
        fetch_lengths(monkeypatch, ObjectBackend, lengths)
        with view.open_reader("big.bin") as reader:
            assert len(reader.read(10)) == 10
        assert lengths == [range_mb * MIB]
    finally:
        store.close()


def test_the_object_input_view_counts_into_the_layers_counters(object_store: Storage) -> None:
    bucket = f"inputs-{uuid.uuid4().hex[:10]}"
    client: Any = object_store.backend.client  # type: ignore[attr-defined]
    client.create_bucket(Bucket=bucket)
    client.put_object(Bucket=bucket, Key="pics/a.jpg", Body=b"1")
    client.put_object(Bucket=bucket, Key="pics/folder/", Body=b"")  # a console-made folder marker
    view = object_store.input_view(f"s3://{bucket}/pics")
    assert [i.key for p in view.list_pages("") for i in p.items] == ["a.jpg"]
    assert object_store.counters.snapshot().get("object.list_folder_markers_skipped") == 1
