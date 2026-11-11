"""Containment checks while other processes create the directories (QA round 2, N1).

On Windows `ntpath.realpath` keeps or removes the extended-length prefix `\\\\?\\` depending on what the file system
looks like at two moments inside one call. A legal key whose parent another process creates at that moment used
to be refused as "outside the storage root". These tests prove the shared resolver (`curation.fspath`) with a
deterministic schedule and with real separate processes; a real link out of the root is still refused (the tests
in test_storage_keys.py stay).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from curation import fspath
from curation.storage import StorageConfigError, StorageKeyError
from curation.storage.keys import local_path
from storage_helpers import Children, make_dir_link

WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="the extended-length prefix is a Windows form")


@pytest.mark.parametrize(
    ("text", "plain"),
    [
        ("\\\\?\\D:\\data\\x", "D:\\data\\x"),
        ("\\\\?\\UNC\\server\\share\\x", "\\\\server\\share\\x"),
        ("D:\\data\\x", "D:\\data\\x"),
        ("\\\\server\\share\\x", "\\\\server\\share\\x"),
        ("/srv/data/x", "/srv/data/x"),
        (
            "\\\\?\\Volume{0f8d}\\x",
            "\\\\?\\Volume{0f8d}\\x",
        ),  # a form that is not a drive path stays as it is
    ],
)
def test_the_extended_length_prefix_is_removed_only_from_drive_and_unc_forms(text: str, plain: str) -> None:
    assert fspath.strip_extended_prefix(text) == plain


@WINDOWS_ONLY
def test_the_two_forms_of_one_windows_path_are_the_same_location(tmp_path: Path) -> None:
    root = tmp_path / "r"
    root.mkdir()
    prefixed = Path("\\\\?\\" + str(root / "a" / "b"))
    assert fspath.is_under(prefixed, root) and fspath.is_under(root / "a", Path("\\\\?\\" + str(root)))
    assert not fspath.is_under(Path("\\\\?\\" + str(tmp_path / "other")), root)


@WINDOWS_ONLY
def test_a_key_whose_parent_is_created_during_the_resolution_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reviewer's schedule: the first failing lookup inside `ntpath.realpath` also creates the parent."""
    import ntpath

    root = tmp_path / "root"
    root.mkdir()
    parent = root / "registry" / "storage" / "run-x"
    real = ntpath._getfinalpathname  # type: ignore[attr-defined]
    fired: list[int] = []

    def racing(path: Any) -> Any:
        try:
            return real(path)
        except OSError:
            if not fired:
                fired.append(1)
                parent.mkdir(parents=True)  # a sibling process creates the shared parent right now
            raise

    monkeypatch.setattr(ntpath, "_getfinalpathname", racing)
    path = local_path(root, "registry/storage/run-x/" + "a" * 32 + ".json")
    assert fired, "the schedule did not run: the key's parent existed already"
    assert path == parent / ("a" * 32 + ".json")


@WINDOWS_ONLY
def test_a_data_root_created_during_the_resolution_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same race at the other site: a relative `data_root` that another process creates while it resolves."""
    import ntpath

    from curation.storage.layer import _resolve_dir

    project = tmp_path / "project"
    project.mkdir()
    real = ntpath._getfinalpathname  # type: ignore[attr-defined]
    fired: list[int] = []

    def racing(path: Any) -> Any:
        try:
            return real(path)
        except OSError:
            if not fired:
                fired.append(1)
                (project / "data" / "deep").mkdir(parents=True)
            raise

    monkeypatch.setattr(ntpath, "_getfinalpathname", racing)
    assert (
        _resolve_dir(project, "data/deep/x", "storage.data_root") == project.resolve() / "data" / "deep" / "x"
    )
    assert fired


def test_a_real_link_out_of_the_root_is_still_refused(tmp_path: Path) -> None:
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    make_dir_link(root / "escape", outside)
    with pytest.raises(StorageKeyError, match="outside the storage root"):
        local_path(root, "escape/file.bin")


def test_a_relative_data_root_through_a_link_out_of_the_project_is_still_refused(tmp_path: Path) -> None:
    from curation.storage.layer import _resolve_dir

    project, outside = tmp_path / "project", tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    make_dir_link(project / "escape", outside)
    with pytest.raises(StorageConfigError, match="outside the project root"):
        _resolve_dir(project, "escape/data", "storage.data_root")


def test_many_processes_resolving_keys_under_directories_they_create_together_are_never_refused(
    tmp_path: Path,
) -> None:
    root, start = tmp_path / "root", tmp_path / "start"
    root.mkdir()
    child = Path(__file__).with_name("resolve_child.py")
    with Children() as children:
        for _ in range(6):
            children.start(child, root, 250, start)
        start.write_text("go")
        results = children.finish(timeout=120)
    refused = [out.strip() for out, _ in results]
    assert refused == ["0"] * 6, (refused, [err[-300:] for _, err in results])
