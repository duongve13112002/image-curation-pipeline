"""T-FUP3 item 1: `Storage.input_view` is the one place an input root becomes a path (R-040, R-011, R-013).

A relative root is read against the project root, never the working directory (S3 used to resolve it against the
working directory and silently found no concept text file); an absolute root and an `s3://` root are not changed; a posix
root that is not an existing directory is refused with the profile key in the message."""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any

import pytest

from curation import fspath
from curation.storage import Storage, StorageConfigError
from storage_helpers import settings_of


def _other_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    return elsewhere


def test_a_relative_root_is_read_against_the_project_root_not_the_working_directory(
    posix_store: Storage, root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (root / "in" / "cat").mkdir(parents=True)
    (root / "in" / "cat" / "concept.txt").write_bytes(b"project")
    elsewhere = _other_cwd(tmp_path, monkeypatch)
    (elsewhere / "in" / "cat").mkdir(
        parents=True
    )  # a decoy folder of the same name under the working directory
    (elsewhere / "in" / "cat" / "concept.txt").write_bytes(b"cwd")
    view = posix_store.input_view("in", what="input.sources[crawl].root")
    assert view.read("cat/concept.txt") == b"project"


def test_a_relative_root_resolves_to_the_same_view_from_every_working_directory(
    posix_store: Storage, root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (root / "in").mkdir()
    (root / "in" / "a.jpg").write_bytes(b"x")
    monkeypatch.chdir(root)
    here = posix_store.input_view("in")._backend.root  # type: ignore[attr-defined]
    _other_cwd(tmp_path, monkeypatch)
    there = posix_store.input_view("in")._backend.root  # type: ignore[attr-defined]
    assert here == there == fspath.resolve(root / "in")


def test_an_absolute_root_is_used_exactly_as_before(
    posix_store: Storage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside-the-project"
    outside.mkdir()
    (outside / "a.jpg").write_bytes(b"abs")
    _other_cwd(tmp_path, monkeypatch)
    view = posix_store.input_view(str(outside))
    assert view._backend.root == fspath.resolve(outside)  # type: ignore[attr-defined]
    assert view.read("a.jpg") == b"abs"


def test_an_s3_root_is_not_touched_by_the_resolution(object_store: Storage) -> None:
    client: Any = object_store.backend.client  # type: ignore[attr-defined]
    bucket = f"inputs-{uuid.uuid4().hex[:10]}"
    client.create_bucket(Bucket=bucket)
    client.put_object(Bucket=bucket, Key="pics/a.jpg", Body=b"obj")
    view = object_store.input_view(f"s3://{bucket}/pics")
    backend: Any = view._backend
    assert (backend.bucket, backend.prefix) == (bucket, "pics")
    assert view.read("a.jpg") == b"obj"


def test_an_s3_root_on_the_posix_backend_keeps_its_refusal(posix_store: Storage) -> None:
    with pytest.raises(
        StorageConfigError, match=r"input\.sources\[crawl\]\.root 's3://b/p' must be a filesystem path"
    ):
        posix_store.input_view("s3://b/p", what="input.sources[crawl].root")


def test_a_missing_root_is_refused_naming_the_profile_key(posix_store: Storage, root: Path) -> None:
    with pytest.raises(
        StorageConfigError, match=r"input\.sources\[crawl\]\.root 'no-such' is not an existing directory"
    ):
        posix_store.input_view("no-such", what="input.sources[crawl].root")
    (root / "a-file").write_bytes(b"x")
    with pytest.raises(StorageConfigError, match="is not an existing directory"):
        posix_store.input_view("a-file", what="input.sources[crawl].root")


def test_a_relative_root_that_exists_only_under_the_working_directory_is_refused(
    posix_store: Storage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    elsewhere = _other_cwd(tmp_path, monkeypatch)
    (elsewhere / "only-here").mkdir()
    with pytest.raises(StorageConfigError, match="not an existing directory"):
        posix_store.input_view("only-here")


@pytest.mark.parametrize("text", ["C:folder", "\\rooted-without-drive", "/posix-rooted-on-windows-only"])
def test_a_drive_relative_or_foreign_rooted_root_is_never_read_against_a_working_directory(
    posix_store: Storage, text: str
) -> None:
    if text.startswith("/") and Path(text).is_absolute():
        pytest.skip("a POSIX absolute path is a native absolute path here")
    with pytest.raises(StorageConfigError):
        posix_store.input_view(text)


def test_a_relative_project_root_is_resolved_once_when_the_storage_is_opened(
    root: Path, posix_values: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review P3-2: `Storage.project_root` is absolute, so a later change of the working directory cannot move
    where `input_view` joins a relative input root."""
    (root / "in").mkdir()
    (root / "in" / "a.jpg").write_bytes(b"x")
    monkeypatch.chdir(root.parent)
    store = Storage.open(settings_of(posix_values), Path(root.name), "run-rel", sleep=lambda s: None)
    try:
        assert store.project_root.is_absolute() and store.project_root == fspath.resolve(root)
        _other_cwd(tmp_path, monkeypatch)  # the library caller moves on
        assert store.input_view("in").read("a.jpg") == b"x"
        with pytest.raises(StorageConfigError, match="not an existing directory"):
            store.input_view("nope")
    finally:
        store.close()


def test_a_directly_built_storage_also_holds_an_absolute_project_root(posix_store: Storage) -> None:
    rel = Storage(
        posix_store.settings,
        posix_store.backend,
        posix_store.scratch,
        posix_store.counters,
        posix_store.capabilities,
        Path("some") / "relative",
    )
    try:
        assert rel.project_root.is_absolute()
    finally:
        rel.read_pool.close()  # this object owns only its two pools; the backend belongs to the fixture
        rel.write_pool.close()


def test_a_symlinked_project_root_reads_the_same_folder(
    root: Path, posix_values: dict[str, Any], tmp_path: Path
) -> None:
    (root / "in").mkdir()
    (root / "in" / "a.jpg").write_bytes(b"x")
    link = tmp_path / "link-to-project"
    try:
        os.symlink(root, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this account cannot create symbolic links")
    store = Storage.open(settings_of(posix_values), link, "run-link", sleep=lambda s: None)
    try:
        view = store.input_view("in")
        assert view.read("a.jpg") == b"x"
        assert view._backend.root == fspath.resolve(root / "in")  # type: ignore[attr-defined]
    finally:
        store.close()
