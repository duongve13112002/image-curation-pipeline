"""decisions_applied.py: the `applied:` marker lint, and (C11) that a named file is tracked by Git."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType

import pytest
from aw_helpers import git

TOOLS = Path(__file__).resolve().parents[1]


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "decisions_applied_t", TOOLS / "decisions_applied.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


da = load()
DATE = "2026-11-13"


def index(*rows: tuple[int, str]) -> str:
    return "\n".join(f"| {n} | {DATE} | text. {marker} |" for n, marker in rows) + "\n"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A fixture repository: `tracked.py` committed, `staged.py` only in the index, `ignored.md` ignored but on
    disk, `loose.txt` untracked, `docs/` a tracked directory."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    (root / ".gitignore").write_text("ignored.md\n.tmp/\n", encoding="utf-8")
    (root / "tracked.py").write_text("x = 1\n", encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "a.md").write_text("a\n", encoding="utf-8")
    git(root, "add", ".gitignore", "tracked.py", "docs")
    git(root, "commit", "-q", "-m", "init")
    (root / "staged.py").write_text("y = 1\n", encoding="utf-8")
    git(root, "add", "staged.py")
    (root / "ignored.md").write_text("i\n", encoding="utf-8")
    (root / "loose.txt").write_text("l\n", encoding="utf-8")
    return root


def states(root: Path, *paths: str) -> list[str]:
    text = index(*[(n, f"applied: {p}") for n, p in enumerate(paths, start=1)])
    tracked = da.tracked_files(root)
    return [row.state for row in da.scan(text, 1, root, tracked)]


def test_a_tracked_file_passes_and_an_ignored_one_does_not(repo: Path) -> None:
    assert states(repo, "tracked.py", "ignored.md") == ["applied", "unresolved"]


def test_an_untracked_file_is_not_applied(repo: Path) -> None:
    assert states(repo, "loose.txt") == ["unresolved"]


def test_a_file_only_in_the_index_passes(repo: Path) -> None:
    """The commit being checked may add the file: the index holds it before the commit exists."""
    assert states(repo, "staged.py") == ["applied"]


def test_a_directory_passes_through_a_tracked_file_below_it(repo: Path) -> None:
    (repo / "empty").mkdir()
    assert states(repo, "docs/", "docs/a.md", "empty/") == ["applied", "applied", "unresolved"]


def test_a_tracked_file_missing_from_disk_is_unresolved(repo: Path) -> None:
    (repo / "tracked.py").unlink()
    assert states(repo, "tracked.py") == ["unresolved"]


def test_one_untracked_file_among_several_makes_the_row_unresolved(repo: Path) -> None:
    text = index((1, "applied: tracked.py, ignored.md"))
    assert [r.state for r in da.scan(text, 1, repo, da.tracked_files(repo))] == ["unresolved"]


def test_a_dot_slash_spelling_is_the_same_file(repo: Path) -> None:
    assert states(repo, "./tracked.py") == ["applied"]


def test_a_root_without_git_keeps_the_existence_test(tmp_path: Path) -> None:
    (tmp_path / "f.py").write_text("x\n", encoding="utf-8")
    assert da.tracked_files(tmp_path) is None
    assert [r.state for r in da.scan(index((1, "applied: f.py")), 1, tmp_path)] == ["applied"]


def test_scan_without_tracked_keeps_the_existence_only_reading(repo: Path) -> None:
    """The session-start hook calls `scan(text, n, root)` and must not need `git`."""
    assert [r.state for r in da.scan(index((1, "applied: ignored.md")), 1, repo)] == ["applied"]


def test_check_exits_one_for_an_ignored_file_and_zero_for_a_tracked_one(
    repo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "bad.md").write_text(index((1, "applied: ignored.md")), encoding="utf-8")
    (tmp_path / "good.md").write_text(index((1, "applied: tracked.py")), encoding="utf-8")
    assert da.main(["check", "--index", str(tmp_path / "bad.md"), "--root", str(repo)]) == 1
    assert "unresolved" in capsys.readouterr().out
    assert da.main(["check", "--index", str(tmp_path / "good.md"), "--root", str(repo)]) == 0


def test_git_failing_inside_a_work_tree_is_exit_two_never_a_pass(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "i.md").write_text(index((1, "applied: tracked.py")), encoding="utf-8")

    def broken(*args: object, **kwargs: object) -> object:
        raise FileNotFoundError("git")  # labelled double: no git binary

    monkeypatch.setattr(da.subprocess, "run", broken)
    assert da.main(["check", "--index", str(tmp_path / "i.md"), "--root", str(repo)]) == 2
    assert "cannot read the tracked files" in capsys.readouterr().err


def test_a_nonzero_git_exit_is_exit_two(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "i.md").write_text(index((1, "applied: tracked.py")), encoding="utf-8")

    def failing(*args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(args, 128, b"", b"fatal")  # labelled double

    monkeypatch.setattr(da.subprocess, "run", failing)
    assert da.main(["check", "--index", str(tmp_path / "i.md"), "--root", str(repo)]) == 2


def test_the_shipped_index_resolves_in_this_checkout() -> None:
    """The check CI runs: every marker of the real index names a tracked file of this checkout."""
    root = TOOLS.parents[1]
    index_file = root / "tasks" / "DECISIONS_INDEX.md"
    if not index_file.is_file() or not (root / ".git").exists():
        pytest.skip("not a Git checkout with a decision index")
    assert da.main(["check", "--index", str(index_file), "--root", str(root)]) == 0
