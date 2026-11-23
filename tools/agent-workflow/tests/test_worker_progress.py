"""worker_progress.py (WP-14): the PreCompact progress block in a worker's task file."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import guard_config as gc
import pytest
import worker_progress as wp
from aw_helpers import git

CFG = gc.load()
HEADING = CFG["worker_progress"]["heading"]


def with_progress(**values: Any) -> dict[str, Any]:
    cfg = json.loads(json.dumps(CFG))
    cfg["worker_progress"].update(values)
    return gc.validate(cfg)


def transcript(path: Path, edits: list[str], text: str) -> Path:
    records: list[dict[str, Any]] = [{"type": "user", "message": {"role": "user", "content": "go"}}]
    for name in edits:
        block = {"type": "tool_use", "name": "Edit", "input": {"file_path": name}}
        records.append({"message": {"role": "assistant", "content": [block]}})
    records.append({"message": {"role": "assistant", "content": [{"type": "text", "text": text}]}})
    path.write_text("\n".join(json.dumps(r) for r in records) + "\nnot json\n", encoding="utf-8")
    return path


def test_replace_section_is_idempotent_and_keeps_other_sections() -> None:
    text = (
        f"# Task\r\n\r\n## Steps\r\n- a\r\n\r\n{HEADING} old\r\n- stale\r\n\r\n## Notes\r\nkeep\r\n"
    )
    once = wp.replace_section(text, HEADING, HEADING + " new\n- fresh\n")
    twice = wp.replace_section(once, HEADING, HEADING + " new\n- fresh\n")
    assert once == twice
    assert once.count(HEADING) == 1 and "stale" not in once
    assert "## Steps\n- a" in once and "## Notes\nkeep" in once
    assert once.endswith(HEADING + " new\n- fresh\n")
    assert wp.replace_section("", HEADING, "B\n") == "B\n"


def named(name: str, text: str) -> str:
    """A named worker's block as the hook writes it (heading with `[name]`, then one body line)."""
    return f"{HEADING} [{name}] 2026-11-13T10:00:00+00:00 (PreCompact, trigger=auto)\n{text}\n"


def test_two_named_workers_keep_one_block_each() -> None:
    """C8: a reviewer's PreCompact in the developer's task file leaves the developer's block alone."""
    task = "# T\n\n## Steps\n- a\n"
    dev1 = wp.replace_section(task, HEADING, named("dev", "- dev facts"), "dev")
    both = wp.replace_section(dev1, HEADING, named("rev", "- reviewer facts"), "rev")
    assert "- dev facts" in both and "- reviewer facts" in both
    assert both.count(f"{HEADING} [dev]") == 1 and both.count(f"{HEADING} [rev]") == 1
    again = wp.replace_section(both, HEADING, named("rev", "- newer reviewer facts"), "rev")
    assert (
        "- dev facts" in again
        and "- newer reviewer facts" in again
        and "- reviewer facts\n" not in again
    )
    assert again.count(f"{HEADING} [rev]") == 1 and again.startswith("# T\n\n## Steps\n- a\n")


def test_the_same_name_replaces_its_own_block_and_nothing_else() -> None:
    text = f"# T\n\n{named('dev', '- old')}\n## Notes\nkeep\n"
    out = wp.replace_section(text, HEADING, named("dev", "- new"), "dev")
    assert "- old" not in out and "- new" in out and "## Notes\nkeep" in out


def test_a_named_worker_never_removes_the_legacy_unnamed_block_and_the_reverse() -> None:
    legacy = (
        f"# T\n\n{HEADING} 2026-11-12T09:00:00+00:00 (PreCompact, trigger=auto)\n- legacy facts\n"
    )
    with_named = wp.replace_section(legacy, HEADING, named("dev", "- dev facts"), "dev")
    assert "- legacy facts" in with_named and "- dev facts" in with_named
    unnamed = wp.replace_section(with_named, HEADING, HEADING + " new\n- fresh legacy\n")
    assert (
        "- dev facts" in unnamed and "- fresh legacy" in unnamed and "- legacy facts" not in unnamed
    )


def test_a_worker_name_cannot_break_the_heading() -> None:
    label = wp.worker_label("dev]\n## X")
    assert label == "dev_____X" and "\n" not in label and "]" not in label
    block = wp.build_block({"cwd": "."}, CFG, "a b]")
    assert block.splitlines()[0].startswith(f"{HEADING} [a_b_] ")


def test_main_with_a_worker_name_writes_a_named_block(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    task = gc.ROOT / ".tmp" / "r3-guard-hooks-test" / f"T-named-{os.getpid()}.md"
    task.parent.mkdir(parents=True, exist_ok=True)
    task.write_text("# T\n", encoding="utf-8")
    monkeypatch.setattr(
        wp.pg, "read_event", lambda: json.dumps({"cwd": str(tmp_path), "trigger": "auto"})
    )
    monkeypatch.setenv(wp.WORKER_ENV_FLAG, "1")
    try:
        assert wp.main(["--task-file", str(task), "--worker", "dev-1"]) == 0
        assert wp.main(["--task-file", str(task), "--worker", "rev-1"]) == 0
        assert wp.main(["--task-file", str(task), "--worker", "dev-1"]) == 0
        body = task.read_text(encoding="utf-8")
        assert body.count(f"{HEADING} [dev-1] ") == 1 and body.count(f"{HEADING} [rev-1] ") == 1
    finally:
        task.unlink(missing_ok=True)


def test_build_block_from_transcript(tmp_path: Path) -> None:
    edits = ["src/a.py", "src/b.py", "src/a.py", "src/c.py"]
    path = transcript(tmp_path / "t.jsonl", edits, "Done `x`\n  next: y")
    event = {"cwd": str(tmp_path / "not-a-repo"), "transcript_path": str(path), "trigger": "auto"}
    block = wp.build_block(event, with_progress(max_files=2, max_excerpt_chars=8))
    lines = block.splitlines()
    assert lines[0].startswith(HEADING) and "trigger=auto" in lines[0]
    # Newest first, unique, capped.
    assert "- last changed files: `src/c.py`; `src/a.py`" in block
    # One line, backticks neutralised, truncated.
    assert "- last assistant text: Done 'x' ..." in block
    assert "git status failed" in block or "git status unavailable" in block


def test_block_names_no_absolute_root_path(tmp_path: Path) -> None:
    root = tmp_path / "work tree"
    root.mkdir()
    outside = tmp_path / "elsewhere" / "deep" / "o.py"
    inside = root / "src" / "a.py"
    dotted = os.path.join(str(root), "src", "..", "src", "b.py")
    text = f"edited {inside} and {str(inside).replace(os.sep, '/')} and {outside} sibling {root}-x"
    path = transcript(tmp_path / "t.jsonl", [str(inside), str(outside), dotted, "rel/c.py"], text)
    event = {"cwd": str(root), "transcript_path": str(path)}
    unrelated = tmp_path / "unrelated"  # the default project root may contain tmp_path
    block = wp.build_block(
        event, with_progress(max_files=9, max_excerpt_chars=900), project_root=unrelated
    )
    assert "- git status (.):" in block
    assert "`rel/c.py`; `src/b.py`; `<outside-root>/o.py`; `src/a.py`" in block
    excerpt = block.split("- last assistant text: ", 1)[1]
    assert excerpt.replace("\\", "/").startswith("edited ./src/a.py and ./src/a.py and ")
    assert str(outside) in excerpt  # any other absolute path is left alone
    assert f"sibling {root}-x" in excerpt  # a sibling of the root is not the root
    assert str(root) not in block.replace(f"{root}-x", "")


def test_excerpt_marks_the_project_root_from_a_worktree(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    worktree = project / ".tmp" / "worktrees" / "w1"
    worktree.mkdir(parents=True)
    canonical = project / ".venv" / "Scripts" / "python.exe"
    text = f"ran {canonical} in {worktree}{os.sep}src sibling {project}-x"
    path = transcript(tmp_path / "t.jsonl", [], text)
    event = {"cwd": str(worktree), "transcript_path": str(path)}
    block = wp.build_block(event, with_progress(max_excerpt_chars=900), project_root=project)
    excerpt = block.split("- last assistant text: ", 1)[1].replace("\\", "/")
    assert excerpt.startswith("ran <project-root>/.venv/Scripts/python.exe in ./src sibling ")
    assert f"{project.as_posix()}-x" in excerpt
    # A cwd equal to the project root: the worker rule wins.
    same = wp.relativize_root(f"at {project}{os.sep}x", project, project)
    assert same == f"at .{os.sep}x"


def test_display_path_outside_cases(tmp_path: Path) -> None:
    root = tmp_path / "r"
    assert wp.display_path("../r2/x.py", root) == "<outside-root>/x.py"
    assert wp.display_path("..", root) == "<outside-root>/.."
    assert wp.display_path(str(root / "a" / "b.py"), root) == "a/b.py"
    if os.name == "nt":
        assert wp.display_path(str(root).upper() + "\\A\\b.py", root) == "A/b.py"
        assert wp.display_path("Z:\\other\\drive.py", root) == "<outside-root>/drive.py"
        flipped = str(root).replace("\\", "/")
        assert wp.relativize_root(f"see {flipped.swapcase()}/x", root) == "see ./x"


def test_build_block_git_status_and_limits(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for name in ("a.txt", "b.txt", "c.txt"):
        (repo / name).write_text("x", encoding="utf-8")
    block = wp.build_block({"cwd": str(repo)}, with_progress(git_status_lines=2))
    assert "  - `## No commits yet on main`" in block and "  - `?? a.txt`" in block
    assert "  - `... 2 more lines`" in block and "b.txt" not in block
    assert "- last changed files: none recorded" in block
    assert "- last assistant text: none recorded" in block
    other = wp.build_block({"cwd": str(repo)}, with_progress(heading="## Progress (auto)"))
    assert other.startswith("## Progress (auto) ")


def test_transcript_tail_limit(tmp_path: Path) -> None:
    path = transcript(tmp_path / "t.jsonl", ["src/old.py"], "x" * 50)
    files, text = wp.transcript_facts(path, with_progress(transcript_tail_bytes=30))
    # The cut first line is dropped, so a tiny tail sees no record.
    assert files == [] and text == ""
    assert wp.transcript_facts(path, CFG)[0] == ["src/old.py"]
    assert wp.transcript_facts(tmp_path / "missing.jsonl", CFG) == ([], "")


def test_task_path_refusals(tmp_path: Path) -> None:
    root = tmp_path / "root"
    (root / "tasks").mkdir(parents=True)
    task = root / "tasks" / "T.md"
    assert wp.task_path(str(task), root) == Path(os.path.realpath(task))
    for bad in (root / "tasks" / "T.txt", tmp_path / "T.md", root / ".." / "T.md"):
        with pytest.raises(ValueError, match="inside the project root"):
            wp.task_path(str(bad), root)


def test_main_only_in_workers_and_never_blocks(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    task = gc.ROOT / ".tmp" / "r3-guard-hooks-test" / f"T-{os.getpid()}.md"
    task.parent.mkdir(parents=True, exist_ok=True)
    task.write_text("# T\n\n## Steps\n- a\n", encoding="utf-8")
    event = json.dumps({"cwd": str(gc.ROOT), "trigger": "manual"})
    monkeypatch.setattr(wp.pg, "read_event", lambda: event)
    try:
        monkeypatch.delenv(wp.WORKER_ENV_FLAG, raising=False)
        assert wp.main(["--task-file", str(task)]) == 0
        assert HEADING not in task.read_text(encoding="utf-8")  # the PM session: no block
        monkeypatch.setenv(wp.WORKER_ENV_FLAG, "1")
        assert wp.main(["--task-file", str(task)]) == 0
        assert wp.main(["--task-file", str(task)]) == 0
        body = task.read_text(encoding="utf-8")
        assert body.count(HEADING) == 1 and "trigger=manual" in body
        assert body.startswith("# T\n\n## Steps\n- a\n")
        assert wp.main(["--task-file", str(gc.ROOT.parent / "T.md")]) == 0
        assert "cannot write the progress block" in capsys.readouterr().err
        assert wp.main(["--task-file", str(task), "--config", "README.md"]) == 0
        assert "cannot write the progress block" in capsys.readouterr().err
    finally:
        task.unlink(missing_ok=True)
