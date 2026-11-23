"""fs_links.py: one link/junction test that works on Python 3.11 (no `os.path.isjunction`) and on both systems.

Meaning (the two calls it replaces, `Path.is_symlink() or os.path.isjunction()`): a symbolic link from the mode, a
junction from the reparse tag, never a reparse point of another kind; a missing entry is "not a link", any other
inspection error propagates. `codex_hooks.py` (trust-pinned) holds a copy that must stay equal.
"""

from __future__ import annotations

import ast
import errno
import importlib.util
import os
import stat
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from aw_helpers import make_link

TOOLS = Path(__file__).resolve().parents[1]
JUNCTION_NAMES = {"isjunction", "is_junction"}  # Python 3.12+ only
NO_SYMLINK = "symbolic link creation is not permitted on this host (Windows needs Developer Mode or a privilege)"
REPARSE = stat.FILE_ATTRIBUTE_REPARSE_POINT
TAG_MOUNT_POINT = 0xA0000003  # junction
TAG_SYMLINK = 0xA000000C
TAG_CLOUD = 0x9000001A  # a cloud-sync placeholder: a reparse point that is no link
real_lstat = os.lstat


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def fl(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    # Python 3.11 has neither API: remove them so the helper is proven not to need them on any version.
    monkeypatch.delattr(os.path, "isjunction", raising=False)
    monkeypatch.delattr(Path, "is_junction", raising=False)
    return load("fs_links")


@pytest.fixture(params=["fs_links", "codex_hooks"])
def impl(request: pytest.FixtureRequest, fl: ModuleType) -> ModuleType:
    """The shared helper and the trust-pinned copy answer alike."""
    return fl if request.param == "fs_links" else load("codex_hooks")


def info(mode: int, attrs: int | None = None, tag: int | None = None) -> Any:
    """A synthetic `lstat` result: POSIX has no `st_file_attributes`, an old Windows build no `st_reparse_tag`."""
    fields: dict[str, int] = {"st_mode": mode}
    if attrs is not None:
        fields["st_file_attributes"] = attrs
    if tag is not None:
        fields["st_reparse_tag"] = tag
    return SimpleNamespace(**fields)


LINK_KIND_CASES = [
    ("posix symlink", info(stat.S_IFLNK | 0o777), "symlink"),
    ("windows directory symlink", info(stat.S_IFLNK, 0x410, TAG_SYMLINK), "symlink"),
    ("windows file symlink", info(stat.S_IFLNK, 0x420, TAG_SYMLINK), "symlink"),
    ("junction", info(stat.S_IFDIR, 0x410, TAG_MOUNT_POINT), "junction"),
    (
        "reparse point, cloud placeholder (file)",
        info(stat.S_IFREG, 0x420 | REPARSE, TAG_CLOUD),
        None,
    ),
    ("reparse point, cloud placeholder (dir)", info(stat.S_IFDIR, 0x10 | REPARSE, TAG_CLOUD), None),
    ("reparse attribute, tag not reported", info(stat.S_IFREG, 0x20 | REPARSE), "junction"),
    ("regular file (Windows)", info(stat.S_IFREG, 0x20, 0), None),
    ("directory (Windows)", info(stat.S_IFDIR, 0x10, 0), None),
    ("regular file (POSIX, no attributes)", info(stat.S_IFREG | 0o644), None),
    ("directory (POSIX, no attributes)", info(stat.S_IFDIR | 0o755), None),
]


@pytest.mark.parametrize(
    ("case", "result", "kind"), LINK_KIND_CASES, ids=[c[0] for c in LINK_KIND_CASES]
)
def test_link_kind_of_synthetic_lstat_results(
    impl: ModuleType, case: str, result: Any, kind: str | None
) -> None:
    """Symbolic link from the mode bit, junction from the tag; a reparse point of another tag is no link."""
    del case
    assert impl.link_kind(result) == kind


def lstat_failing(monkeypatch: pytest.MonkeyPatch, failing: Path, error: OSError) -> None:
    def lstat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(path) == failing:
            raise error
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", lstat)


@pytest.mark.parametrize("code", [errno.ENOENT, errno.ENOTDIR, errno.EBADF, errno.ELOOP])
def test_a_missing_entry_is_not_a_link(
    impl: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    lstat_failing(monkeypatch, tmp_path / "x", OSError(code, "missing"))
    assert impl.is_link(tmp_path / "x") is False


@pytest.mark.parametrize("winerror", [21, 123, 1921])
def test_the_windows_missing_family_is_not_a_link(
    impl: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, winerror: int
) -> None:
    error = OSError(errno.EINVAL, "windows missing")
    error.winerror = winerror  # type: ignore[attr-defined]  # settable on every system
    lstat_failing(monkeypatch, tmp_path / "x", error)
    assert impl.is_link(tmp_path / "x") is False


@pytest.mark.parametrize("code", [errno.EACCES, errno.EPERM, errno.EIO])
def test_a_permission_or_io_error_propagates(
    impl: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    """`Path.is_symlink` re-raised these; reading them as "not a link" would pass a path nobody could inspect."""
    lstat_failing(monkeypatch, tmp_path / "x", OSError(code, "denied"))
    with pytest.raises(OSError, match="denied"):
        impl.is_link(tmp_path / "x")


def test_a_nul_in_the_path_is_not_a_link(impl: ModuleType) -> None:
    assert impl.is_link("bad\0name") is False


def test_plain_entries_and_absent_paths_are_not_links(impl: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "d").mkdir()
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    assert not impl.is_link(tmp_path / "d") and not impl.is_link(tmp_path / "f.txt")
    assert not impl.is_link(tmp_path / "missing") and not impl.is_link(str(tmp_path / "missing"))
    assert not impl.is_link(tmp_path / "f.txt" / "below")  # ENOTDIR on POSIX, ENOENT on Windows


def test_no_links_refuses_an_uninspectable_leaf_and_an_uninspectable_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A PermissionError at the leaf or at any parent is a refusal (ValueError), never a pass."""
    host = load("codex_hooks")
    leaf = tmp_path / "a" / "b" / "policy.json"
    leaf.parent.mkdir(parents=True)
    leaf.write_text("{}", encoding="utf-8")
    host.no_links(leaf)  # control: nothing is linked
    for denied in (leaf, leaf.parent, tmp_path / "a"):
        with monkeypatch.context() as scoped:
            lstat_failing(scoped, denied, PermissionError(errno.EACCES, "denied"))
            with pytest.raises(ValueError, match="cannot be inspected"):
                host.no_links(leaf)


def test_no_links_refuses_a_linked_leaf_and_a_linked_parent(tmp_path: Path) -> None:
    host = load("codex_hooks")
    target = tmp_path / "target"
    (target / "sub").mkdir(parents=True)
    (target / "sub" / "policy.json").write_text("{}", encoding="utf-8")
    link = tmp_path / "link"
    if not make_link(link, target):
        pytest.skip(NO_SYMLINK)
    with pytest.raises(ValueError, match="linked host policy"):
        host.no_links(link)  # the leaf
    with pytest.raises(ValueError, match="linked host policy"):
        host.no_links(link / "sub" / "policy.json")  # a parent


def body(path: Path, name: str) -> str:
    """The code of one function or constant without its docstring, for a comparison of the two copies."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            if ast.get_docstring(node) is not None:
                node.body = node.body[1:]
            return ast.dump(node)
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == name:
            return ast.dump(node.value)
    raise AssertionError(f"{name} not found in {path.name}")


@pytest.mark.parametrize(
    "name", ["link_kind", "is_link", "MISSING_ERRNOS", "MISSING_WINERRORS", "MOUNT_POINT_TAG"]
)
def test_the_pinned_copy_is_the_same_code(name: str) -> None:
    assert body(TOOLS / "fs_links.py", name) == body(TOOLS / "codex_hooks.py", name)


def test_a_directory_link_is_a_link_and_its_target_is_not(fl: ModuleType, tmp_path: Path) -> None:
    """A junction on Windows, a symbolic link on Linux: the same answer, the target is never followed."""
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    if not make_link(link, target):
        pytest.skip(NO_SYMLINK)
    assert fl.is_link(link) and fl.is_link(str(link))
    assert not fl.is_link(target)


def symlink(link: Path, target: Path, directory: bool = False) -> None:
    try:
        os.symlink(target, link, target_is_directory=directory)
    except (OSError, NotImplementedError):
        pytest.skip(NO_SYMLINK)


def test_file_dangling_and_directory_symlinks_are_links_on_every_system(
    fl: ModuleType, tmp_path: Path
) -> None:
    """Windows has file and directory symlinks too; skipped only when the host refuses to create one."""
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    (tmp_path / "d").mkdir()
    symlink(tmp_path / "file-link", tmp_path / "f.txt")
    symlink(tmp_path / "dir-link", tmp_path / "d", directory=True)
    symlink(tmp_path / "dangling", tmp_path / "gone")
    symlink(tmp_path / "dangling-dir", tmp_path / "gone-dir", directory=True)
    for name in ("file-link", "dir-link", "dangling", "dangling-dir"):
        assert fl.is_link(tmp_path / name), name
    assert not fl.is_link(tmp_path / "f.txt") and not fl.is_link(tmp_path / "d")


@pytest.mark.skipif(
    os.name != "nt", reason="NTFS junction: a reparse point that is no symbolic link"
)
def test_a_junction_is_a_link_without_any_3_12_api(fl: ModuleType, tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    junction = tmp_path / "junction"
    import _winapi

    _winapi.CreateJunction(str(target), str(junction))
    assert not junction.is_symlink()  # why `Path.is_symlink` alone is not enough
    assert fl.is_link(junction)
    assert fl.link_kind(os.lstat(junction)) == "junction"


def test_remove_link_removes_the_entry_never_its_target(fl: ModuleType, tmp_path: Path) -> None:
    """Junction or directory link: the link goes, the target and its content stay."""
    target = tmp_path / "target"
    target.mkdir()
    (target / "keep.txt").write_text("x", encoding="utf-8")
    link = tmp_path / "link"
    if not make_link(link, target):
        pytest.skip(NO_SYMLINK)
    fl.remove_link(link)
    assert not os.path.lexists(link) and (target / "keep.txt").is_file()


def no_rmdir(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(_path: Any) -> None:
        raise AssertionError("rmdir called on a non-directory entry")

    monkeypatch.setattr(os, "rmdir", refuse)


@pytest.mark.parametrize(
    ("case", "result", "call"),
    [
        (case, result, "rmdir" if stat.S_ISDIR(result.st_mode) else "unlink")
        for case, result, kind in LINK_KIND_CASES
        if kind is not None
        or not stat.S_ISDIR(result.st_mode)  # a plain directory is never passed in
    ],
)
def test_remove_link_picks_the_call_from_the_lstat_mode(
    fl: ModuleType, monkeypatch: pytest.MonkeyPatch, case: str, result: Any, call: str
) -> None:
    """Junction: rmdir. Directory or file symlink, reparse file, regular file: unlink (never rmdir a non-directory)."""
    calls: list[str] = []
    monkeypatch.setattr(os, "lstat", lambda _path: result)
    monkeypatch.setattr(os, "rmdir", lambda _path: calls.append("rmdir"))
    monkeypatch.setattr(os, "unlink", lambda _path: calls.append("unlink"))
    fl.remove_link("entry")
    assert calls == [call], case


def test_remove_link_never_rmdirs_a_regular_file(
    fl: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`rmdir` on a non-directory entry always fails (the cloud-placeholder file the reviewer named)."""
    (tmp_path / "placeholder.dat").write_text("x", encoding="utf-8")
    no_rmdir(monkeypatch)
    fl.remove_link(tmp_path / "placeholder.dat")
    assert not os.path.lexists(tmp_path / "placeholder.dat")


def test_remove_link_unlinks_file_and_dangling_symlinks(
    fl: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    symlink(tmp_path / "file-link", tmp_path / "f.txt")
    symlink(tmp_path / "dangling", tmp_path / "gone")
    no_rmdir(monkeypatch)
    for name in ("file-link", "dangling"):
        fl.remove_link(tmp_path / name)
        assert not os.path.lexists(tmp_path / name)
    assert (tmp_path / "f.txt").is_file()


def test_a_tree_removal_unlinks_a_file_that_is_read_as_a_link(tmp_path: Path) -> None:
    """The stricter fallback (reparse attribute, tag not reported) may call a regular file a link: it is unlinked."""
    cw = load("cli_worker")
    tree = tmp_path / "tree"
    (tree / "sub").mkdir(parents=True)
    (tree / "placeholder.dat").write_text("x", encoding="utf-8")
    (tree / "sub" / "plain.txt").write_text("x", encoding="utf-8")
    cw.is_link = lambda path: Path(path).name == "placeholder.dat"
    removed: list[Path] = []
    failed: list[str] = []
    assert cw.remove_tree_no_follow(tree, removed, failed) is True and failed == []
    assert not tree.exists()


def test_a_tree_removal_drops_a_directory_link_and_keeps_its_target(tmp_path: Path) -> None:
    cw = load("cli_worker")
    target = tmp_path / "target"
    target.mkdir()
    (target / "keep.txt").write_text("x", encoding="utf-8")
    tree = tmp_path / "tree"
    tree.mkdir()
    if not make_link(tree / "link", target):
        pytest.skip(NO_SYMLINK)
    failed: list[str] = []
    assert cw.remove_tree_no_follow(tree, [], failed) is True and failed == []
    assert not tree.exists() and (target / "keep.txt").is_file()


def test_consumers_answer_through_the_shared_helper(fl: ModuleType, tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    if not make_link(link, target):
        pytest.skip(NO_SYMLINK)
    cli_worker, codex_backend, usage_snapshot = (
        load("cli_worker"),
        load("codex_backend"),
        load("usage_snapshot"),
    )
    assert cli_worker.is_link(link) and not cli_worker.is_link(target)
    assert codex_backend.is_link(link) and not codex_backend.is_link(target)
    (target / "rollout-x.jsonl").write_text("{}", encoding="utf-8")
    walked = tmp_path / "sessions"
    walked.mkdir()
    (walked / "inside").mkdir()
    (walked / "inside" / "rollout-1.jsonl").write_text("{}", encoding="utf-8")
    if not make_link(walked / "out", target):
        pytest.skip(NO_SYMLINK)
    names = [p.name for _mtime, p in usage_snapshot.newest_sessions(walked, 10)]
    assert names == ["rollout-1.jsonl"]  # the file behind the link is never listed


def test_the_snapshot_walk_prunes_a_directory_it_cannot_inspect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The replaced `isjunction` read an error as "not a link" and the walk skipped the directory; same outcome."""
    snapshot = load("usage_snapshot")
    (tmp_path / "denied").mkdir()
    (tmp_path / "denied" / "rollout-9.jsonl").write_text("{}", encoding="utf-8")
    (tmp_path / "rollout-1.jsonl").write_text("{}", encoding="utf-8")
    lstat_failing(monkeypatch, tmp_path / "denied", PermissionError(errno.EACCES, "denied"))
    names = [p.name for _mtime, p in snapshot.newest_sessions(tmp_path, 10)]
    assert names == ["rollout-1.jsonl"]


def test_the_snapshot_walk_reports_a_directory_it_cannot_list(tmp_path: Path, deny_os: Any) -> None:
    """`os.walk` without `onerror` dropped the listing error: the snapshot looked complete and was not."""
    snapshot = load("usage_snapshot")
    sessions = tmp_path / "sessions"
    (sessions / "denied").mkdir(parents=True)
    (sessions / "denied" / "rollout-9.jsonl").write_text("{}", encoding="utf-8")
    (sessions / "rollout-1.jsonl").write_text("{}", encoding="utf-8")
    denied = sessions / "denied"
    deny_os("scandir", denied)  # metadata stays readable: only the listing is denied
    skipped: list[str] = []
    names = [p.name for _mtime, p in snapshot.newest_sessions(sessions, 10, skipped)]
    assert names == ["rollout-1.jsonl"]
    assert len(skipped) == 1 and skipped[0].startswith(f"{denied}: PermissionError")
    # The snapshot carries the paths it could not read instead of looking complete.
    result = snapshot.codex_snapshot(tmp_path, 0.0, 60, 8)
    assert result["status"] == "unknown" and len(result["unreadable"]) == 1
    assert result["unreadable"][0].startswith(f"{denied}: PermissionError")


def test_no_tool_calls_a_python_3_12_only_junction_api() -> None:
    """The supported floor is Python 3.11: `os.path.isjunction` and `Path.is_junction` raise AttributeError there."""
    offenders = []
    for path in [
        *TOOLS.glob("*.py"),
        *(TOOLS / "hooks").glob("*.py"),
        *(TOOLS / "tests").glob("*.py"),
    ]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            used = isinstance(node, ast.Attribute) and node.attr in JUNCTION_NAMES
            used = used or (isinstance(node, ast.Constant) and node.value in JUNCTION_NAMES)
            if used and path.name != Path(__file__).name:
                offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []
