"""`tests/tracked_copy.py` (T-DISK class sweep): a fixture copies the files Git lists, never an ignored one.

Platform note (Linux and Python 3.11): the scratch repository is created with `git init` and `git add` only (no commit,
so no identity is needed); no test needs a symbolic link."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from tracked_copy import copy_tracked, listed_paths


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, timeout=60)


def _scratch_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "configs" / "sub").mkdir(parents=True)
    (repo / ".gitignore").write_text("*.local.yaml\nsecret/\n", encoding="utf-8")
    (repo / "configs" / "a.yaml").write_text("a: 1\n", encoding="utf-8")
    (repo / "configs" / "sub" / "gone.yaml").write_text("g: 1\n", encoding="utf-8")
    (repo / "elsewhere.txt").write_text("outside the prefixes\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", ".gitignore", "configs/a.yaml", "configs/sub/gone.yaml", "elsewhere.txt")
    (repo / "configs" / "sub" / "gone.yaml").unlink()  # tracked, deleted from the working tree
    (repo / "configs" / "b.local.yaml").write_text("ignored: 1\n", encoding="utf-8")  # ignored by pattern
    (repo / "configs" / "secret").mkdir()
    (repo / "configs" / "secret" / "key.yaml").write_text(
        "ignored: 2\n", encoding="utf-8"
    )  # ignored directory
    (repo / "configs" / "new.yaml").write_text("n: 1\n", encoding="utf-8")  # untracked, not ignored
    return repo


def test_only_the_files_git_lists_are_copied_and_an_ignored_file_never_is(tmp_path: Path) -> None:
    repo = _scratch_repo(tmp_path)
    target = tmp_path / "target"
    target.mkdir()
    copied = copy_tracked(repo, target, ("configs",))
    assert copied == ["configs/a.yaml", "configs/new.yaml"]  # not the ignored two, not the deleted one
    on_disk = sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file())
    assert on_disk == copied
    assert (target / "configs" / "a.yaml").read_text(encoding="utf-8") == "a: 1\n"


def test_a_prefix_limits_what_is_copied(tmp_path: Path) -> None:
    repo = _scratch_repo(tmp_path)
    assert listed_paths(repo, ("elsewhere.txt",)) == ["elsewhere.txt"]
    assert listed_paths(repo, ("configs/sub",)) == [
        "configs/sub/gone.yaml"
    ]  # listed; copy_tracked skips it (deleted)
    assert listed_paths(repo, ("nothing",)) == []


def test_git_failing_fails_the_test_instead_of_copying_everything(tmp_path: Path) -> None:
    with pytest.raises(pytest.fail.Exception, match="git ls-files failed"):
        copy_tracked(tmp_path / "no-such-repository", tmp_path / "target", ("configs",))


def test_the_shared_fixtures_use_it_for_the_shipped_trees(tmp_path: Path) -> None:
    from profile_helpers import REPO, make_root

    root = make_root(tmp_path / "root")
    copied = sorted(p.relative_to(root).as_posix() for p in (root / "configs").rglob("*") if p.is_file())
    assert copied == [p for p in listed_paths(REPO, ("configs",)) if (REPO / p).is_file()]
