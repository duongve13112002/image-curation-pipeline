"""fs_links.py: one link/junction test that works on Python 3.11 (no `os.path.isjunction`) and on both systems."""

from __future__ import annotations

import ast
import importlib.util
import os
from pathlib import Path
from types import ModuleType

import pytest
from conftest import make_link

TOOLS = Path(__file__).resolve().parents[1]
JUNCTION_NAMES = {"isjunction", "is_junction"}  # Python 3.12+ only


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


def test_plain_entries_and_absent_paths_are_not_links(fl: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "d").mkdir()
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    assert not fl.is_link(tmp_path / "d") and not fl.is_link(tmp_path / "f.txt")
    assert not fl.is_link(tmp_path / "missing") and not fl.is_link(str(tmp_path / "missing"))
    assert not fl.is_link("bad\0name")


def test_a_directory_link_is_a_link_and_its_target_is_not(fl: ModuleType, tmp_path: Path) -> None:
    """A junction on Windows, a symbolic link on Linux: the same answer, the target is never followed."""
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    if not make_link(link, target):
        pytest.skip("links are not permitted on this host")
    assert fl.is_link(link) and fl.is_link(str(link))
    assert not fl.is_link(target)


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink semantics (dangling and file links)")
def test_dangling_and_file_symlinks_are_links(fl: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "f.txt").write_text("x", encoding="utf-8")
    (tmp_path / "file-link").symlink_to(tmp_path / "f.txt")
    (tmp_path / "dangling").symlink_to(tmp_path / "gone")
    assert fl.is_link(tmp_path / "file-link") and fl.is_link(tmp_path / "dangling")


@pytest.mark.skipif(os.name != "nt", reason="NTFS junction: a reparse point that is no symlink")
def test_a_junction_is_a_link_without_any_3_12_api(fl: ModuleType, tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    junction = tmp_path / "junction"
    import _winapi

    _winapi.CreateJunction(str(target), str(junction))
    assert not junction.is_symlink()  # why `Path.is_symlink` alone is not enough
    assert fl.is_link(junction)


def test_consumers_answer_through_the_shared_helper(fl: ModuleType, tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    if not make_link(link, target):
        pytest.skip("links are not permitted on this host")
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
        pytest.skip("links are not permitted on this host")
    names = [p.name for _mtime, p in usage_snapshot.newest_sessions(walked, 10)]
    assert names == ["rollout-1.jsonl"]  # the file behind the link is never listed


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
