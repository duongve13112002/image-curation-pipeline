"""Native tests of `curation.storage.anchored` (T-ANCHORWRITE): real junctions on Windows, real symbolic links
on Linux, synthetic trees under the test's temporary directory only. No doubles stand in for the filesystem."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, cast

import pytest

from curation.storage import anchored
from curation.storage.anchored import AnchorRefused
from curation.storage.errors import StorageError

WINDOWS = sys.platform == "win32"
EXAMPLE_FILESYSTEMS = ("ntfs", "ext4", "tmpfs", "xfs", "btrfs")  # test-only: the example profiles' list


def pin_example(
    root: Path,
    parts: Sequence[str] = (),
    *,
    create: bool = False,
    filesystems: Sequence[str] = EXAMPLE_FILESYSTEMS,
) -> anchored.AnchoredDir:
    return anchored.pin(root, parts, create=create, filesystems=filesystems)


def make_dir_link(link: Path, target: Path) -> None:
    """A directory link the platform lets an unprivileged user make: a junction on Windows, a symlink on Linux."""
    if WINDOWS:
        import _winapi

        cast(Any, _winapi).CreateJunction(str(target), str(link))  # Windows-only API
    else:
        os.symlink(target, link, target_is_directory=True)


def remove_dir_link(link: Path) -> None:
    """Remove the link itself, never its target (no recursion through it)."""
    if WINDOWS:
        os.rmdir(link)
    else:
        os.unlink(link)


def snapshot(top: Path) -> dict[str, bytes | str]:
    """Every entry below `top` (no link is followed): file bytes, or '<dir>'."""
    found: dict[str, bytes | str] = {}
    for dirpath, dirnames, filenames in os.walk(top, followlinks=False):
        for d in dirnames:
            found[os.path.relpath(os.path.join(dirpath, d), top)] = "<dir>"
        for f in filenames:
            found[os.path.relpath(os.path.join(dirpath, f), top)] = Path(dirpath, f).read_bytes()
    return found


@pytest.fixture
def tree(tmp_path: Path) -> Iterator[tuple[Path, Path, list[Path]]]:
    """(root, outside, links to remove at teardown)."""
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "sentinel").write_bytes(b"outside")
    links: list[Path] = []
    yield root, outside, links
    for link in links:
        if os.path.lexists(link):
            remove_dir_link(link)


def test_file_lifecycle_in_pinned_directory(tree: tuple[Path, Path, list[Path]]) -> None:
    root, _, _ = tree
    with pin_example(root, ["a", "b"], create=True) as d:
        with d.create_file("t1") as f:
            f.write(b"one")
        with pytest.raises(FileExistsError):
            d.create_file("t1")  # exclusive
        d.rename("t1", d, "final", replace=False)
        assert d.kind("t1") is None and d.kind("final") == "file"
        with d.create_file("t2") as f:
            f.write(b"two")
        with pytest.raises(FileExistsError):
            d.rename("t2", d, "final", replace=False)  # no-replace publication keeps both
        assert (root / "a" / "b" / "final").read_bytes() == b"one"
        assert (root / "a" / "b" / "t2").read_bytes() == b"two"
        d.rename("t2", d, "final", replace=True)
        assert (root / "a" / "b" / "final").read_bytes() == b"two"
        assert d.kind("t2") is None
        d.unlink("final")
        d.unlink("final", missing_ok=True)
        with pytest.raises(FileNotFoundError):
            d.unlink("final")
        d.fsync()
    with pin_example(root, ["a"]) as a:
        assert a.kind("b") == "dir"
        with pytest.raises(OSError):
            a.unlink("b")  # never a directory
        a.rmdir("b")
        assert a.kind("b") is None
    with pytest.raises(FileNotFoundError):
        pin_example(root, ["missing"])


def test_rmdir_refuses_non_empty(tree: tuple[Path, Path, list[Path]]) -> None:
    root, _, _ = tree
    (root / "full").mkdir()
    (root / "full" / "x").write_bytes(b"x")
    with pin_example(root) as d, pytest.raises(OSError):
        d.rmdir("full")
    assert (root / "full" / "x").read_bytes() == b"x"


def test_rename_between_independent_anchors(tree: tuple[Path, Path, list[Path]]) -> None:
    root, _, _ = tree
    with pin_example(root, ["src"], create=True) as s, pin_example(root, ["dst"], create=True) as t:
        with s.create_file("x") as f:
            f.write(b"x")
        s.rename("x", t, "y", replace=False)
    assert not (root / "src" / "x").exists()
    assert (root / "dst" / "y").read_bytes() == b"x"


def test_link_on_route_is_refused(tree: tuple[Path, Path, list[Path]]) -> None:
    root, outside, links = tree
    link = root / "link"
    make_dir_link(link, outside)
    links.append(link)
    before = snapshot(outside)
    for create in (False, True):
        with pytest.raises(AnchorRefused, match="link"):
            pin_example(root, ["link"], create=create)
        with pytest.raises(AnchorRefused, match="link"):
            pin_example(root, ["link", "deeper"], create=create)
    assert snapshot(outside) == before


def test_root_or_ancestor_link_is_refused(tree: tuple[Path, Path, list[Path]]) -> None:
    root, outside, links = tree
    linked_root = root / "linked"
    make_dir_link(linked_root, outside)
    links.append(linked_root)
    before = snapshot(outside)
    with pytest.raises(AnchorRefused, match="link"):
        pin_example(linked_root, create=True)
    with pytest.raises(AnchorRefused, match="link"):
        pin_example(linked_root / "below", ["x"], create=True)
    assert snapshot(outside) == before


def test_leaf_link_is_never_followed(tree: tuple[Path, Path, list[Path]]) -> None:
    root, outside, links = tree
    link = root / "leaf"
    make_dir_link(link, outside)
    links.append(link)
    before = snapshot(outside)
    with pin_example(root) as d:
        assert d.kind("leaf") == "link"
        # Linux: EEXIST. Windows: an existing directory-type entry (the junction) fails before the name collision
        # is reported, as access denied; refused either way.
        with pytest.raises(PermissionError if WINDOWS else FileExistsError):
            d.create_file("leaf")
        with pytest.raises(AnchorRefused if not WINDOWS else (AnchorRefused, OSError)):
            d.rmdir("leaf")
    assert snapshot(outside) == before


def test_names_must_be_single_components(tree: tuple[Path, Path, list[Path]]) -> None:
    root, _, _ = tree
    for bad in ("", ".", "..", "a/b", "a\\b", "a:b"):
        with pytest.raises(AnchorRefused):
            pin_example(root, [bad], create=True)
    with pin_example(root) as d:
        for bad in ("..", "a/b", "a\\b", "a:b"):
            with pytest.raises(AnchorRefused):
                d.create_file(bad)
    assert sorted(os.listdir(root)) == []


def test_closed_anchor_refuses_use(tree: tuple[Path, Path, list[Path]]) -> None:
    root, _, _ = tree
    d = pin_example(root)
    d.close()
    d.close()  # idempotent
    with pytest.raises(StorageError, match="closed"):
        d.create_file("x")
    with pytest.raises(StorageError, match="closed"):
        d.fsync()


def test_pinned_parent_swap_cannot_redirect_a_write(tree: tuple[Path, Path, list[Path]]) -> None:
    """The act-after-pin race: the parent is renamed away and replaced by a link to `outside` while pinned.
    Windows: the pin blocks the rename (sharing violation). Linux: the rename succeeds, and the write lands in the
    moved directory (inside the root), never outside."""
    root, outside, links = tree
    before = snapshot(outside)
    with pin_example(root, ["parent"], create=True) as d:
        swapped = False
        try:
            (root / "parent").rename(root / "parked")
            swapped = True
        except PermissionError:
            pass
        if swapped:
            make_dir_link(root / "parent", outside)
            links.append(root / "parent")
        assert swapped is not WINDOWS
        with d.create_file("sentinel") as f:
            f.write(b"inside")
    assert snapshot(outside) == before
    landed = root / ("parked" if swapped else "parent") / "sentinel"
    assert landed.read_bytes() == b"inside"


@pytest.mark.skipif(not WINDOWS, reason="Windows sharing modes; Linux has no handle-held rename lock")
def test_prior_delete_handle_refuses_the_pin(tree: tuple[Path, Path, list[Path]]) -> None:
    """A handle with delete access opened before the pin could rename the directory later: the pin refuses to
    start (sharing violation) instead of trusting it."""
    import ctypes

    root, _, _ = tree
    (root / "parent").mkdir()
    kernel = cast(Any, ctypes).WinDLL("kernel32", use_last_error=True)  # Windows-only API
    kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
    kernel.CreateFileW.argtypes += [ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
    kernel.CreateFileW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    # DELETE access, share all, backup semantics (a directory) and no reparse processing.
    prior = kernel.CreateFileW(str(root / "parent"), 0x10000, 7, None, 3, 0x02200000, None)
    assert prior not in (None, ctypes.c_void_p(-1).value), cast(
        Any, ctypes
    ).get_last_error()  # Windows-only API
    try:
        with pytest.raises(PermissionError) as caught:
            pin_example(root, ["parent"])
        assert cast(Any, caught.value).winerror == 32  # `winerror` exists on Windows only
    finally:
        assert kernel.CloseHandle(prior)
    pin_example(root, ["parent"]).close()


@pytest.mark.skipif(not WINDOWS, reason="Windows-only root forms and volume checks")
def test_windows_unproven_roots_are_refused(
    tree: tuple[Path, Path, list[Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, _ = tree
    with pytest.raises(AnchorRefused, match="drive letter"):
        pin_example(Path("\\\\server\\share\\data"), create=True)
    with pin_example(Path("\\\\?\\" + str(root))) as d:  # the extended form of a drive path is the same root
        assert d.kind("nothing") is None


@pytest.mark.skipif(not WINDOWS, reason="the dev machine's test root is local NTFS")
def test_a_profile_without_ntfs_refuses_an_ntfs_root(tree: tuple[Path, Path, list[Path]]) -> None:
    """Non-default `storage.posix.filesystems` (decision 713): the listed names decide, not a source constant."""
    root, _, _ = tree
    with pytest.raises(AnchorRefused, match="'NTFS' volume; storage.posix.filesystems accepts ext4, nfs"):
        pin_example(root, ["x"], create=True, filesystems=["ext4", "nfs"])
    assert not (root / "x").exists()
    pin_example(root, filesystems=["ntfs"]).close()


@pytest.mark.skipif(WINDOWS, reason="Linux statfs filesystem check; Windows uses the volume name")
def test_linux_filesystem_not_listed_is_refused_and_listed_is_accepted(
    tree: tuple[Path, Path, list[Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, _ = tree
    with pytest.raises(AnchorRefused, match="storage.posix.filesystems accepts ntfs"):
        pin_example(root, filesystems=["ntfs"])  # the CI root is ext4 or tmpfs, never NTFS by statfs
    monkeypatch.setattr(anchored, "_filesystem_type", lambda fd, where: 0x6969)  # NFS_SUPER_MAGIC
    with pytest.raises(AnchorRefused, match="0x6969"):
        pin_example(root, ["x"], create=True)  # nfs is not in the example list
    assert not (root / "x").exists()  # checked before any directory is created
    with pin_example(root, ["x"], create=True, filesystems=["nfs"]) as d:  # listed on purpose: accepted
        assert d.kind("nothing") is None


@pytest.mark.parametrize("bad", [[], ["zfs"], ["ntfs", "NTFS"]])
def test_unknown_or_empty_filesystem_names_are_refused(
    tree: tuple[Path, Path, list[Path]], bad: list[str]
) -> None:
    root, _, _ = tree
    with pytest.raises(AnchorRefused, match="accepted filesystems"):
        pin_example(root, ["x"], create=True, filesystems=bad)
    assert not (root / "x").exists()


def test_every_profile_filesystem_name_has_a_native_identity() -> None:
    from curation.profile.enums import POSIX_FILESYSTEMS

    mapped = set(anchored.WINDOWS_VOLUME_NAMES) | set(anchored.LINUX_STATFS_MAGICS)
    assert mapped == set(POSIX_FILESYSTEMS)
    magics = [m for values in anchored.LINUX_STATFS_MAGICS.values() for m in values]
    assert len(magics) == len(set(magics))  # one name per magic


def test_a_failing_writer_wrap_closes_the_new_file(
    tree: tuple[Path, Path, list[Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review item 3: if wrapping the descriptor fails, the descriptor (and the Windows handle, opened without
    delete sharing) is closed, so the entry can be removed at once."""
    root, _, _ = tree

    def failing_open(*args: object, **kwargs: object) -> None:
        raise MemoryError("wrap failed")

    with pin_example(root) as d:
        monkeypatch.setattr(anchored, "open", failing_open, raising=False)
        with pytest.raises(MemoryError):
            d.create_file("x")
        monkeypatch.undo()
        d.unlink("x")  # a leaked handle without delete sharing makes this a sharing violation on Windows
        assert d.kind("x") is None


@pytest.mark.skipif(WINDOWS, reason="Linux errno of O_NOFOLLOW|O_DIRECTORY on a symlink")
def test_enotdir_on_a_symlink_is_reported_as_a_link(
    tree: tuple[Path, Path, list[Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review item 2: a kernel may answer ENOTDIR instead of ELOOP for a trailing symlink opened with
    O_DIRECTORY|O_NOFOLLOW; the pin must still refuse it as a link. Labelled double: `os.open` reports ENOTDIR."""
    import errno

    root, outside, links = tree
    link = root / "link"
    make_dir_link(link, outside)
    links.append(link)
    real_open = os.open

    def enotdir_open(path: str, flags: int, *args: object, **kwargs: object) -> int:
        if path == "link":  # only the pin's O_DIRECTORY|O_NOFOLLOW open names the link alone
            raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), path)
        return real_open(path, flags, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "open", enotdir_open)
    for create in (False, True):
        with pytest.raises(AnchorRefused, match="symbolic link"):
            pin_example(root, ["link"], create=create)
    (root / "plain").write_bytes(b"x")  # ENOTDIR on a plain file stays an OSError, not a link refusal
    with pytest.raises(NotADirectoryError):
        pin_example(root, ["plain"])


@pytest.mark.skipif(
    WINDOWS, reason="Linux dir_fd capability check; Windows has no dir_fd (os.supports_dir_fd empty)"
)
def test_linux_missing_dir_fd_is_refused(
    tree: tuple[Path, Path, list[Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _, _ = tree
    monkeypatch.setattr(os, "supports_dir_fd", set())
    with pytest.raises(AnchorRefused, match="dir_fd"):
        pin_example(root)
