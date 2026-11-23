"""anchored_fs.py: directory-anchored inspection, reading and removal (T-TOOL-2 round 1, F2 and F4).

Windows paths run here; the POSIX twins (descriptor-relative operations) are "proven by next CI run".
Every test builds its own tree under `tmp_path`.
"""

from __future__ import annotations

import errno
import importlib.util
import os
import sys
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import pytest
from aw_helpers import make_link

TOOLS = Path(__file__).resolve().parents[1]
if "anchored_fs" in sys.modules:
    af = sys.modules["anchored_fs"]
else:
    spec = importlib.util.spec_from_file_location("anchored_fs", TOOLS / "anchored_fs.py")
    assert spec is not None and spec.loader is not None
    af = importlib.util.module_from_spec(spec)
    sys.modules["anchored_fs"] = af
    spec.loader.exec_module(af)

NO_LINK = "link or junction creation is not permitted on this host"
real_lstat, real_stat, real_open = os.lstat, os.stat, os.open


def put(path: Path, text: str = "x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def swap_for_link(path: Path, target: Path) -> bool:
    """Rename `path` aside and put a link to `target` in its place; False when the platform refuses the rename
    (a directory that is held open on Windows)."""
    aside = path.with_name(path.name + "-aside")
    try:
        os.rename(path, aside)
    except OSError:
        return False
    if not make_link(path, target):
        os.rename(aside, path)
        pytest.skip(NO_LINK)
    return True


@pytest.mark.parametrize(
    "name", ["", ".", "..", "a/b", "a\\b", "x\0y", "../up", "C:evil", "stream:ads"]
)
def test_only_single_plain_names_are_accepted(tmp_path: Path, name: str) -> None:
    if ":" in name and os.name != "nt":
        pytest.skip("a colon is an ordinary character on POSIX")
    with ExitStack() as stack:
        root = stack.enter_context(af.open_root(str(tmp_path)))
        with pytest.raises(af.Unsafe):
            root.kind(name)


@pytest.mark.parametrize("code", [errno.ELOOP, errno.EBADF, errno.ENOTDIR, errno.EACCES, errno.EIO])
def test_only_a_true_missing_entry_is_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    put(tmp_path / "f.txt")

    def deny(path: Any, *a: Any, **k: Any) -> Any:
        if os.path.basename(str(path)) == "f.txt":
            raise OSError(code, os.strerror(code), str(path))
        return real_lstat(path, *a, **k)

    def deny_stat(path: Any, *a: Any, **k: Any) -> Any:
        if os.path.basename(str(path)) == "f.txt":
            raise OSError(code, os.strerror(code), str(path))
        return real_stat(path, *a, **k)

    with af.open_root(str(tmp_path)) as root:
        monkeypatch.setattr(os, "lstat", deny)
        monkeypatch.setattr(os, "stat", deny_stat)
        with pytest.raises(af.Unsafe) as raised:
            root.kind("f.txt")
        assert str(tmp_path / "f.txt") in str(raised.value)


def full_sets() -> tuple[set[Any], set[Any], set[Any]]:
    """The three `os.supports_*` collections of a platform that has every operation (built from the functions
    `anchored_fs` bound when it loaded)."""
    return set(af._DIR_FD_OPS), {af._FOLLOW_OP}, {af._FD_OP}


def test_operations_listed_accepts_a_full_platform() -> None:
    assert af.operations_listed(*full_sets()) is True


@pytest.mark.parametrize(
    "missing", ["open", "stat", "unlink", "rmdir", "mkdir", "follow", "listdir"]
)
def test_operations_listed_refuses_when_one_operation_is_absent(missing: str) -> None:
    dir_fd, follow, fd = full_sets()
    if missing == "follow":
        follow.clear()
    elif missing == "listdir":
        fd.clear()
    else:
        dir_fd.discard(getattr(os, missing))
    assert af.operations_listed(dir_fd, follow, fd) is False
    assert af.operations_listed(set(), set(), set()) is False


def test_replacing_os_functions_does_not_change_the_capability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The sets hold the original built-ins; a test double must not flip the decision (CI-5).
    sets = (
        {os.open, os.stat, os.unlink, os.rmdir, os.mkdir},
        {os.stat},
        {os.listdir},
    )
    with monkeypatch.context() as patched:  # undone before pytest itself needs the real functions
        for name in ("open", "stat", "unlink", "rmdir", "mkdir", "listdir"):
            patched.setattr(os, name, lambda *a, **k: None)
        decision = af.operations_listed(*sets)
    assert decision is True


def test_a_platform_without_the_capability_is_refused_and_nothing_is_touched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(tmp_path / "keep.txt")
    before = sorted(p.name for p in tmp_path.iterdir())
    opened: list[object] = []

    def counting_open(path: Any, *a: Any, **k: Any) -> int:
        opened.append(path)
        return real_open(path, *a, **k)

    monkeypatch.setattr(af, "_PLATFORM_READY", False)
    monkeypatch.setattr(os, "open", counting_open)  # the POSIX open
    if af.IS_WINDOWS:  # the Windows open (`CreateFileW`), so the check holds on both OSes
        real_win_open = af._win_open

        def counting_win_open(path: str, follow: bool) -> int:
            opened.append(path)
            return real_win_open(path, follow)

        monkeypatch.setattr(af, "_win_open", counting_win_open)
    with pytest.raises(
        af.Unsafe, match="lacks descriptor-relative file operations; nothing was touched"
    ):
        af.open_root(str(tmp_path))
    with pytest.raises(af.Unsafe, match="lacks descriptor-relative"):
        af.open_chain(ExitStack(), str(tmp_path), ["keep.txt"])
    assert opened == []  # no path-based fallback: not even a directory was opened
    assert sorted(p.name for p in tmp_path.iterdir()) == before


@pytest.mark.skipif(
    os.name == "nt",
    reason="not_run on Windows: `require_platform` accepts the platform before it reads os.supports_*",
)
@pytest.mark.parametrize("lacking", ["supports_dir_fd", "O_NOFOLLOW", "O_DIRECTORY"])
def test_a_missing_capability_makes_a_fresh_load_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lacking: str
) -> None:
    # POSIX only: the capability is established when the module loads, so load a private copy (never registered
    # as `anchored_fs`) with the real `os.supports_dir_fd` emptied, or with one open flag removed.
    put(tmp_path / "keep.txt")
    if lacking == "supports_dir_fd":
        monkeypatch.setattr(os, "supports_dir_fd", set())
    else:
        monkeypatch.delattr(os, lacking)
    spec = importlib.util.spec_from_file_location("anchored_fs_probe", TOOLS / "anchored_fs.py")
    assert spec is not None and spec.loader is not None
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    assert probe._PLATFORM_READY is False
    with pytest.raises(probe.Unsafe, match="lacks descriptor-relative file operations"):
        probe.open_root(str(tmp_path))
    assert (tmp_path / "keep.txt").read_text(encoding="utf-8") == "x"


def test_enoent_alone_is_absent(tmp_path: Path) -> None:
    with af.open_root(str(tmp_path)) as root:
        assert root.kind("nothing-here") == "absent"


def test_kinds_of_files_directories_and_links(tmp_path: Path) -> None:
    put(tmp_path / "f.txt")
    (tmp_path / "d").mkdir()
    (tmp_path / "target").mkdir()
    if not make_link(tmp_path / "l", tmp_path / "target"):
        pytest.skip(NO_LINK)
    with af.open_root(str(tmp_path)) as root:
        assert [root.kind(n) for n in ("f.txt", "d", "l", "nope")] == [
            "file",
            "dir",
            "link",
            "absent",
        ]
        with pytest.raises(af.Unsafe, match="is a link or junction"):
            root.open_dir("l")
        with pytest.raises(af.Unsafe, match="not a directory"):
            root.open_dir("f.txt")
        with pytest.raises(af.NotFound):
            root.open_dir("nope")


def test_chain_refuses_a_link_in_the_middle_and_creates_on_request(tmp_path: Path) -> None:
    (tmp_path / "real" / "leaf").mkdir(parents=True)
    if not make_link(tmp_path / "base", tmp_path / "real"):
        pytest.skip(NO_LINK)
    with ExitStack() as stack, pytest.raises(af.Unsafe, match="is a link or junction"):
        af.open_chain(stack, str(tmp_path), ("base", "leaf"))
    with ExitStack() as stack:
        leaf = af.open_chain(stack, str(tmp_path), ("made", "again"), create=True)
        assert Path(leaf.path) == tmp_path / "made" / "again"
    assert (tmp_path / "made" / "again").is_dir()
    with ExitStack() as stack, pytest.raises(af.NotFound):
        af.open_chain(stack, str(tmp_path), ("absent",))


@pytest.mark.skipif(os.name != "nt", reason="Windows handle semantics; POSIX twin below")
def test_windows_held_chain_cannot_be_renamed_or_replaced(tmp_path: Path) -> None:
    put(tmp_path / "a" / "b" / "c" / "f.txt")
    with ExitStack() as stack:
        af.open_chain(stack, str(tmp_path), ("a", "b", "c"))
        for name in ("a", "a/b", "a/b/c"):
            with pytest.raises(OSError):
                os.rename(tmp_path / name, tmp_path / (name + "-moved"))
        with pytest.raises(OSError):
            os.rmdir(tmp_path / "a" / "b" / "c")
    os.rename(tmp_path / "a" / "b", tmp_path / "a" / "b2")  # released again


def test_stat_of_a_held_directory_names_that_directory(tmp_path: Path) -> None:
    """T-TOOL-4L: one identity source on both platforms (POSIX `fstat` of the descriptor, Windows the pinned path)."""
    put(tmp_path / "d" / "f.txt")
    with af.open_root(str(tmp_path)) as root, root.open_dir("d") as held:
        info = held.stat()
        live = os.lstat(tmp_path / "d")
        assert (info.st_dev, info.st_ino) == (live.st_dev, live.st_ino)
        if held.ident is not None:
            assert (info.st_dev, info.st_ino) == held.ident
    with pytest.raises(OSError):
        held.stat()  # closed: no identity from a released descriptor or handle


@pytest.mark.skipif(os.name == "nt", reason="POSIX descriptor semantics; proven by next CI run")
def test_posix_held_descriptor_keeps_the_original_after_a_swap(tmp_path: Path) -> None:
    put(tmp_path / "d" / "f.txt")
    outside = tmp_path / "outside"
    put(outside / "f.txt", "victim")
    with af.open_root(str(tmp_path)) as root, root.open_dir("d") as held:
        assert swap_for_link(tmp_path / "d", outside)
        removed: list[str] = []
        failed: list[str] = []
        assert held.remove_tree("f.txt", removed, failed)
    assert (outside / "f.txt").read_text(encoding="utf-8") == "victim"
    assert not (tmp_path / "d-aside" / "f.txt").exists()


def test_remove_tree_removes_a_nested_link_and_never_its_target(tmp_path: Path) -> None:
    put(tmp_path / "t" / "sub" / "f.txt")
    outside = tmp_path / "outside"
    put(outside / "victim.txt")
    if not make_link(tmp_path / "t" / "sub" / "escape", outside):
        pytest.skip(NO_LINK)
    removed: list[str] = []
    failed: list[str] = []
    with af.open_root(str(tmp_path)) as root:
        assert root.remove_tree("t", removed, failed)
    assert failed == [] and not (tmp_path / "t").exists()
    assert (outside / "victim.txt").read_text(encoding="utf-8") == "x"


def test_remove_tree_refuses_a_leaf_swapped_for_a_link_before_it_is_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(tmp_path / "t" / "f.txt")
    outside = tmp_path / "outside"
    put(outside / "victim.txt")
    done: list[bool] = []

    def hook(stage: str, path: str) -> None:
        if stage == "open_dir" and path.endswith("t") and not done:
            done.append(swap_for_link(tmp_path / "t", outside))

    monkeypatch.setattr(af, "checkpoint", hook)
    removed: list[str] = []
    failed: list[str] = []
    with af.open_root(str(tmp_path)) as root:
        assert root.remove_tree("t", removed, failed) is False
    assert done == [True] and failed and str(tmp_path / "t") in failed[0]
    assert (outside / "victim.txt").read_text(encoding="utf-8") == "x"


def test_remove_tree_collects_failures_and_keeps_the_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(tmp_path / "t" / "keep.txt")
    put(tmp_path / "t" / "gone.txt")
    real_unlink = os.unlink

    def unlink(path: Any, *a: Any, **k: Any) -> None:
        if os.path.basename(str(path)) == "keep.txt":
            raise PermissionError(13, "in use", str(path))
        real_unlink(path, *a, **k)

    monkeypatch.setattr(os, "unlink", unlink)
    removed: list[str] = []
    failed: list[str] = []
    with af.open_root(str(tmp_path)) as root:
        assert root.remove_tree("t", removed, failed) is False
    assert (tmp_path / "t" / "keep.txt").is_file() and not (tmp_path / "t" / "gone.txt").exists()
    assert len(failed) == 1 and "keep.txt" in failed[0]


def test_count_entries_never_enters_a_link_and_refuses_a_swap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(tmp_path / "t" / "sub" / "f.txt")
    outside = tmp_path / "outside"
    put(outside / "a.txt")
    put(outside / "b.txt")
    if not make_link(tmp_path / "t" / "l", outside):
        pytest.skip(NO_LINK)
    with af.open_root(str(tmp_path)) as root, root.open_dir("t") as t:
        assert t.count_entries() == 3  # sub, sub/f.txt, l (not entered)
    swapped: list[bool] = []

    def hook(stage: str, path: str) -> None:
        if stage == "open_dir" and path.endswith("sub") and not swapped:
            swapped.append(swap_for_link(tmp_path / "t" / "sub", outside))

    monkeypatch.setattr(af, "checkpoint", hook)
    with af.open_root(str(tmp_path)) as root, root.open_dir("t") as t, pytest.raises(af.Unsafe):
        t.count_entries()
    assert swapped == [True]


def test_read_file_refuses_a_link_a_swap_and_an_oversized_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(tmp_path / "f.txt", "hello")
    put(tmp_path / "other.txt", "other")
    (tmp_path / "d").mkdir()
    with af.open_root(str(tmp_path)) as root:
        assert root.read_file("f.txt") == b"hello"
        with pytest.raises(af.Unsafe, match="larger than"):
            root.read_file("f.txt", 3)
        with pytest.raises(af.Unsafe, match="not a plain file"):
            root.read_file("d")
        with pytest.raises(af.NotFound):
            root.read_file("nope.txt")

        def hook(stage: str, path: str) -> None:
            if stage == "read_file":
                os.replace(
                    tmp_path / "other.txt", tmp_path / "f.txt"
                )  # another file under the same name

        monkeypatch.setattr(af, "checkpoint", hook)
        with pytest.raises(af.Unsafe, match="changed while it was being opened"):
            root.read_file("f.txt")


def test_read_file_refuses_a_file_symlink(tmp_path: Path) -> None:
    put(tmp_path / "real.txt")
    try:
        os.symlink(tmp_path / "real.txt", tmp_path / "link.txt")
    except OSError:
        pytest.skip(NO_LINK)
    with af.open_root(str(tmp_path)) as root:
        assert root.kind("link.txt") == "link"
        with pytest.raises(af.Unsafe, match="not a plain file"):
            root.read_file("link.txt")


def test_create_file_is_exclusive_and_never_follows_a_link(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    with af.open_root(str(tmp_path)) as root:
        path = root.create_file("one.json", b"{}\n")
        assert Path(path) == tmp_path / "one.json"
        with pytest.raises(FileExistsError):
            root.create_file("one.json", b"other")
        assert (tmp_path / "one.json").read_bytes() == b"{}\n"
        if not make_link(tmp_path / "two.json", outside):
            pytest.skip(NO_LINK)
        with pytest.raises(FileExistsError):
            root.create_file("two.json", b"x")
    assert list(outside.iterdir()) == []


def test_account_home_does_not_follow_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = af.os_account_home()
    fake = tmp_path / "fake-home"
    fake.mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(fake))
    monkeypatch.setenv("HOMEDRIVE", fake.drive or "X:")
    monkeypatch.setenv("HOMEPATH", "\\fake-home")
    after = af.os_account_home()
    assert after == before
    assert os.path.normcase(after) != os.path.normcase(str(fake))
    assert os.path.isabs(after)
