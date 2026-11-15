"""Tests for purge_tmp.py (PM disk cleanup): containment, archive-before-delete, manifest and secrets protection."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from types import ModuleType
from unittest import mock

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

SCRIPT = Path(__file__).resolve().parents[1] / "purge_tmp.py"


@pytest.fixture
def pt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("purge_tmp", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    project = (tmp_path / "proj").resolve()
    (project / ".tmp" / "worktrees").mkdir(parents=True)
    monkeypatch.setattr(module, "PROJECT", project)
    monkeypatch.setattr(module, "ARCHIVE", project / ".tmp" / "pm-archive")
    return module


def make_worktree(project: Path, name: str = "wt1") -> Path:
    wt = project / ".tmp" / "worktrees" / name
    (wt / ".tmp" / "pytest-1").mkdir(parents=True)
    (wt / ".tmp" / "report.md").write_text("report", encoding="utf-8")
    (wt / ".tmp" / "big.bin").write_bytes(b"x" * 10)
    (wt / ".tmp" / "pytest-1" / "log.txt").write_text("basetemp", encoding="utf-8")
    (wt / ".secrets").mkdir()  # the tracked placeholder only, as in every checkout
    (wt / ".secrets" / "README.md").write_text("placeholder", encoding="utf-8")
    return wt


def write_registry(project: Path, workers: object) -> Path:
    path = project / ".tmp" / "pm-state" / "cli-workers.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(workers if isinstance(workers, str) else json.dumps(workers), encoding="utf-8")
    return path


def busy_worker(cwd: Path) -> dict:
    return {"w": {"status": "busy", "cwd": str(cwd)}}


def test_project_scripts_dir_is_two_levels_below_the_root_in_the_tracked_location() -> None:
    assert (
        SCRIPT.parents[2] == Path(__file__).resolve().parents[3]
    )  # tools/agent-workflow -> project root


def test_archive_remove_keeps_small_reports_and_deletes_the_tree(pt: ModuleType) -> None:
    wt = make_worktree(pt.PROJECT)
    pt.archive_remove([str(wt)])
    assert not wt.exists()
    archived = pt.ARCHIVE / "wt1"
    assert (archived / "report.md").read_text(encoding="utf-8") == "report"
    assert not (archived / "big.bin").exists()  # not a report suffix
    assert not (archived / "pytest-1").exists()  # basetemp trees are skipped
    assert not (archived / ".secrets").exists()  # .secrets is never archived


@pytest.mark.parametrize("relative", ["..", "../outside", "."])
def test_paths_outside_the_project_tmp_are_refused(pt: ModuleType, relative: str) -> None:
    for target in (pt.PROJECT / relative, pt.PROJECT, pt.PROJECT / "src"):
        with pytest.raises(SystemExit, match="refusing"):
            pt.archive_remove([str(target)])


def test_a_sibling_directory_outside_tmp_is_refused_even_inside_the_project(
    pt: ModuleType,
) -> None:
    (pt.PROJECT / "models").mkdir()
    (pt.PROJECT / "models" / "w.bin").write_bytes(b"1")
    with pytest.raises(SystemExit, match=r"outside \.tmp"):
        pt.purge_older(str(pt.PROJECT / "models"), 0)
    assert (pt.PROJECT / "models" / "w.bin").exists()


def test_purge_children_removes_matching_dirs_only_and_never_secrets(pt: ModuleType) -> None:
    tmp = pt.PROJECT / ".tmp"
    for name in ("pytest-a", "pytest-b", "keep-me", ".secrets"):
        (tmp / name).mkdir()
        (tmp / name / "f.txt").write_text("x", encoding="utf-8")
    pt.purge_children(str(tmp), ["pytest-*", ".secrets"])
    assert not (tmp / "pytest-a").exists() and not (tmp / "pytest-b").exists()
    assert (tmp / "keep-me" / "f.txt").exists() and (tmp / ".secrets" / "f.txt").exists()


def test_a_tree_holding_a_manifest_bound_file_is_kept(pt: ModuleType) -> None:
    tmp = pt.PROJECT / ".tmp"
    (tmp / "review").mkdir()
    (tmp / "pytest-evidence").mkdir()
    (tmp / "pytest-evidence" / "bound.json").write_text("{}", encoding="utf-8")
    (tmp / "pytest-other").mkdir()
    (tmp / "review" / "candidate-manifest.json").write_text(
        json.dumps({"files": [{"path": ".tmp/pytest-evidence/bound.json"}]}), encoding="utf-8"
    )
    pt.purge_children(str(tmp), ["pytest-*"])
    assert (tmp / "pytest-evidence" / "bound.json").exists() and not (tmp / "pytest-other").exists()


def test_purge_older_deletes_by_age_and_skips_secrets_and_bound_files(pt: ModuleType) -> None:
    parent = pt.PROJECT / ".tmp" / "scratch"
    parent.mkdir()
    old, recent = parent / "old-dir", parent / "recent-dir"
    for d in (old, recent, parent / ".secrets"):
        d.mkdir()
        (d / "f").write_text("x", encoding="utf-8")
    (parent / "old.txt").write_text("x", encoding="utf-8")
    past = time.time() - 48 * 3600
    for p in (old, parent / "old.txt", parent / ".secrets"):
        os.utime(p, (past, past))
    pt.purge_older(str(parent), 24)
    assert not old.exists() and not (parent / "old.txt").exists()
    assert recent.exists() and (parent / ".secrets" / "f").exists()


@pytest.mark.skipif(os.name != "nt", reason="NTFS junctions")
def test_a_junction_inside_a_purged_tree_is_not_followed(pt: ModuleType) -> None:
    tmp = pt.PROJECT / ".tmp"
    target = tmp / "precious"
    target.mkdir()
    (target / "keep.txt").write_text("keep", encoding="utf-8")
    victim = tmp / "pytest-victim"
    victim.mkdir()
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(victim / "link"), str(target)],
        check=True,
        capture_output=True,
    )
    pt.purge_children(str(tmp), ["pytest-*"])
    assert (target / "keep.txt").read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize(
    "argv", [[], ["nonsense"], ["archive-remove"], ["purge-children", "d"], ["purge-older", "d"]]
)
def test_bad_command_lines_exit_with_usage_not_a_traceback(pt: ModuleType, argv: list[str]) -> None:
    with pytest.raises(SystemExit) as info:
        pt.main(argv)
    assert "purge_tmp.py" in str(info.value) or "unknown" in str(info.value)


def test_purge_older_rejects_a_non_numeric_age(pt: ModuleType) -> None:
    with pytest.raises(SystemExit, match="hours must be a number"):
        pt.main(["purge-older", str(pt.PROJECT / ".tmp"), "soon"])


def junction(link: Path, target: Path) -> None:
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True
    )


def test_archive_remove_refuses_a_tree_holding_real_credentials(pt: ModuleType) -> None:
    wt = make_worktree(pt.PROJECT)
    (wt / ".secrets" / "key.txt").write_text("dummy", encoding="utf-8")
    assert pt.archive_remove([str(wt)]) == 1
    assert (wt / ".secrets" / "key.txt").exists() and (wt / ".tmp" / "report.md").exists()
    assert not pt.ARCHIVE.exists()  # refused before anything is archived


@pytest.mark.parametrize(
    "name", ["pm-state", "pm-archive", "models", ".venv", "runs", ".secrets", "cli-jobs"]
)
def test_every_entry_point_refuses_a_protected_name_at_depth(pt: ModuleType, name: str) -> None:
    wt = make_worktree(pt.PROJECT)
    deep = wt / ".tmp" / "scratch" / "deeper" / name
    deep.mkdir(parents=True)
    (deep / "evidence.txt").write_text("keep", encoding="utf-8")
    assert pt.archive_remove([str(wt)]) == 1
    assert pt.purge_children(str(wt / ".tmp"), ["scratch"]) == 1
    old = time.time() - 48 * 3600
    os.utime(wt / ".tmp" / "scratch", (old, old))
    assert pt.purge_older(str(wt / ".tmp"), 24) >= 1
    assert (deep / "evidence.txt").exists()


def test_gemini_results_are_protected_but_other_agy_work_is_not(pt: ModuleType) -> None:
    tmp = pt.PROJECT / ".tmp"
    (tmp / "agy-work" / "_results").mkdir(parents=True)
    (tmp / "agy-work" / "_results" / "g1.md").write_text("result", encoding="utf-8")
    (tmp / "agy-work" / "scratch-1").mkdir()
    assert pt.purge_children(str(tmp), ["agy-work"]) == 1
    assert (tmp / "agy-work" / "_results" / "g1.md").exists()
    assert pt.purge_children(str(tmp / "agy-work"), ["scratch-*"]) == 0
    assert not (tmp / "agy-work" / "scratch-1").exists()


def test_pinned_tools_under_tmp_are_protected_but_a_nested_tools_dir_is_not(pt: ModuleType) -> None:
    tmp = pt.PROJECT / ".tmp"
    pinned = tmp / "tools" / "gitleaks" / "8.30.1" / "bin"
    pinned.mkdir(parents=True)
    (pinned / "gitleaks.exe").write_bytes(b"pinned")
    (tmp / "scratch" / "tools").mkdir(parents=True)
    assert pt.purge_children(str(tmp), ["tools"]) == 1
    assert (pinned / "gitleaks.exe").exists()
    assert pt.purge_children(str(tmp / "scratch"), ["tools"]) == 0
    assert not (tmp / "scratch" / "tools").exists()


@pytest.mark.parametrize("name", ["pm-state", "pm-archive", "cli-jobs", "runs"])
def test_a_protected_name_given_as_the_target_is_refused(pt: ModuleType, name: str) -> None:
    target = pt.PROJECT / ".tmp" / name
    target.mkdir()
    (target / "ledger.json").write_text("{}", encoding="utf-8")
    assert pt.archive_remove([str(target)]) == 1
    assert pt.purge_children(str(pt.PROJECT / ".tmp"), [name]) == 1
    assert (target / "ledger.json").exists()


def test_a_nested_models_placeholder_is_removable_but_real_weights_are_not(
    pt: ModuleType,
) -> None:
    wt = make_worktree(pt.PROJECT)
    (wt / "models").mkdir()
    (wt / "models" / "README.md").write_text("placeholder", encoding="utf-8")
    assert pt.archive_remove([str(wt)]) == 0 and not wt.exists()
    wt = make_worktree(pt.PROJECT, "wt2")
    (wt / "models").mkdir()
    (wt / "models" / "w.safetensors").write_bytes(b"1")
    assert pt.archive_remove([str(wt)]) == 1 and (wt / "models" / "w.safetensors").exists()


def test_a_placeholder_directory_holding_a_subdirectory_is_not_a_placeholder(
    pt: ModuleType,
) -> None:
    wt = make_worktree(pt.PROJECT)
    (wt / ".secrets" / "keys").mkdir()
    assert pt.archive_remove([str(wt)]) == 1 and (wt / ".secrets" / "keys").is_dir()


@pytest.mark.parametrize("where", ["equal", "inside", "contains"])
def test_a_busy_worker_cwd_blocks_every_entry_point(pt: ModuleType, where: str) -> None:
    tmp = pt.PROJECT / ".tmp"
    wt = make_worktree(pt.PROJECT)
    (wt / "sub").mkdir()
    cwd = {"equal": wt, "inside": wt / "sub", "contains": tmp / "worktrees"}[where]
    write_registry(pt.PROJECT, busy_worker(cwd))
    assert pt.archive_remove([str(wt)]) == 1
    assert pt.purge_children(str(tmp / "worktrees"), ["wt*"]) == 1
    old = time.time() - 48 * 3600
    os.utime(wt, (old, old))
    assert pt.purge_older(str(tmp / "worktrees"), 24) == 1
    assert (wt / ".tmp" / "report.md").exists()


def test_an_idle_worker_or_another_cwd_does_not_block(pt: ModuleType) -> None:
    wt, other = make_worktree(pt.PROJECT), make_worktree(pt.PROJECT, "wt2")
    write_registry(
        pt.PROJECT,
        {"workers": {"a": {"status": "idle", "cwd": str(wt)}, "b": busy_worker(other)["w"]}},
    )
    assert pt.archive_remove([str(wt)]) == 0 and not wt.exists()
    assert pt.archive_remove([str(other)]) == 1 and other.exists()


@pytest.mark.parametrize(
    "content",
    [
        "{broken",
        "[]",
        '{"workers": []}',
        '{"w": {"status": "busy"}}',
        '{"w": {"status": "busy", "cwd": 5}}',
    ],
)
def test_an_unreadable_or_unusable_registry_refuses_everything(
    pt: ModuleType, content: str
) -> None:
    wt = make_worktree(pt.PROJECT)
    write_registry(pt.PROJECT, content)
    with pytest.raises(SystemExit, match="refusing"):
        pt.archive_remove([str(wt)])
    with pytest.raises(SystemExit, match="refusing"):
        pt.purge_children(str(pt.PROJECT / ".tmp"), ["worktrees"])
    with pytest.raises(SystemExit, match="refusing"):
        pt.purge_older(str(pt.PROJECT / ".tmp"), 0)
    assert (wt / ".tmp" / "report.md").exists()


def test_a_registry_that_is_a_directory_refuses(pt: ModuleType) -> None:
    (pt.PROJECT / ".tmp" / "pm-state" / "cli-workers.json").mkdir(parents=True)
    with pytest.raises(SystemExit, match="refusing"):
        pt.archive_remove([str(make_worktree(pt.PROJECT))])


def test_main_returns_one_when_archive_remove_refuses(pt: ModuleType) -> None:
    wt = make_worktree(pt.PROJECT)
    write_registry(pt.PROJECT, busy_worker(wt))
    assert pt.main(["archive-remove", str(wt)]) == 1
    write_registry(pt.PROJECT, {})
    assert pt.main(["archive-remove", str(wt)]) == 0


def test_refusals_are_reported(pt: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    wt = make_worktree(pt.PROJECT)
    write_registry(pt.PROJECT, busy_worker(wt))
    pt.archive_remove([str(wt)])
    pt.purge_children(str(pt.PROJECT / ".tmp" / "worktrees"), ["wt1"])
    out = capsys.readouterr().out
    assert out.count("busy worker cwd") == 2 and "refused" in out


@pytest.mark.skipif(os.name != "nt", reason="NTFS junctions")
def test_a_junction_child_is_removed_as_a_link_and_counted_truthfully(
    pt: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    tmp = pt.PROJECT / ".tmp"
    target = tmp / "precious"
    target.mkdir()
    (target / "keep.txt").write_text("keep", encoding="utf-8")
    junction(tmp / "pytest-link", target)
    assert pt.purge_children(str(tmp), ["pytest-*"]) == 0
    assert not os.path.lexists(tmp / "pytest-link") and (target / "keep.txt").exists()
    assert "(link only)" in capsys.readouterr().out
    (tmp / "scratch").mkdir()
    junction(tmp / "scratch" / "old-link", target)
    assert pt.purge_older(str(tmp / "scratch"), -1) == 0  # a negative age makes every entry old
    assert not os.path.lexists(tmp / "scratch" / "old-link") and (target / "keep.txt").exists()
    assert "removed 1 entries" in capsys.readouterr().out


def test_a_link_that_cannot_be_removed_is_reported_as_kept(
    pt: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    tmp = pt.PROJECT / ".tmp"
    (tmp / "pytest-x").mkdir()
    with (
        mock.patch.object(pt, "_is_link", lambda path: Path(path).name == "pytest-x"),
        mock.patch.object(pt, "_remove_link", lambda path: False),
    ):
        assert pt.purge_children(str(tmp), ["pytest-*"]) == 1
    assert "kept pytest-x (link)" in capsys.readouterr().out


@pytest.mark.skipif(os.name != "nt", reason="NTFS junctions")
def test_a_protected_name_behind_a_junction_is_neither_followed_nor_refused(
    pt: ModuleType,
) -> None:
    tmp = pt.PROJECT / ".tmp"
    ledgers = tmp / "ledgers"
    (ledgers / "runs").mkdir(parents=True)
    (ledgers / "runs" / "e.json").write_text("{}", encoding="utf-8")
    victim = tmp / "pytest-victim"
    victim.mkdir()
    junction(victim / "to-ledgers", ledgers)
    assert pt.purge_children(str(tmp), ["pytest-*"]) == 0
    assert not victim.exists() and (ledgers / "runs" / "e.json").exists()


NAMES = st.sampled_from(
    ["a", "b", "c", "pm-state", "models", ".secrets", "runs", "cli-jobs", "keep"]
)


@settings(
    max_examples=40,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    paths=st.lists(st.lists(NAMES, min_size=1, max_size=3), min_size=1, max_size=5),
    busy_index=st.integers(min_value=-1, max_value=4),
)
def test_property_no_target_set_deletes_a_protected_or_busy_path(
    pt: ModuleType,
    tmp_path_factory: pytest.TempPathFactory,
    paths: list[list[str]],
    busy_index: int,
) -> None:
    """Invariant: after every entry point ran, each file under a protected name (real content) or inside a busy
    cwd still exists."""
    project = tmp_path_factory.mktemp("prop").resolve()
    wt = project / ".tmp" / "worktrees" / "wt"
    wt.mkdir(parents=True)
    files: list[Path] = []
    for parts in paths:
        directory = wt.joinpath(*parts)
        directory.mkdir(parents=True, exist_ok=True)
        marker = directory / "f.txt"
        marker.write_text("x", encoding="utf-8")
        files.append(marker)
    busy_dir = wt.joinpath(*paths[busy_index]) if 0 <= busy_index < len(paths) else None
    write_registry(project, busy_worker(busy_dir) if busy_dir else {})
    protected_files = [
        f
        for f in files
        if any(part in pt.PROTECTED_NAMES for part in f.relative_to(wt).parts[:-1])
        or (busy_dir is not None and busy_dir in f.parents)
    ]
    old = time.time() - 48 * 3600

    def age(directory: Path) -> None:
        for child in directory.iterdir():
            os.utime(child, (old, old))

    with (
        mock.patch.object(pt, "PROJECT", project),
        mock.patch.object(pt, "ARCHIVE", project / ".tmp" / "pm-archive"),
    ):
        pt.archive_remove([str(wt)])
        for parent in (wt, project / ".tmp" / "worktrees"):
            if parent.exists():
                age(parent)
                pt.purge_older(str(parent), 24)
        for parent in (wt, project / ".tmp" / "worktrees"):
            if parent.exists():
                pt.purge_children(str(parent), ["*"])
    assert all(f.exists() for f in protected_files)


def test_remove_link_reports_success_only_when_the_entry_is_really_gone(
    pt: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A real link, as the function's contract says: a junction on Windows, a symlink elsewhere. (An empty plain
    # directory stood in for it before; only Windows `rmdir` removes one, `unlink` cannot on Linux.)
    stuck = pt.PROJECT / ".tmp" / "stuck"
    target = pt.PROJECT / ".tmp" / "stuck-target"
    target.mkdir()
    if os.name == "nt":
        junction(stuck, target)
    else:
        stuck.symlink_to(target, target_is_directory=True)

    def refuse(_path: str) -> None:
        raise PermissionError("held open")

    monkeypatch.setattr(pt.os, "unlink", refuse)
    monkeypatch.setattr(pt.os, "rmdir", refuse)
    assert pt._remove_link(str(stuck)) is False and os.path.lexists(stuck)
    monkeypatch.undo()
    assert pt._remove_link(str(stuck)) is True and not os.path.lexists(stuck)
    assert target.is_dir()  # the link is removed, never its target


@pytest.mark.parametrize(
    "name", ["pm-state", "pm-archive", "cli-jobs", "runs", "PM-State", ".Secrets"]
)
def test_purging_inside_a_protected_tree_is_refused(pt: ModuleType, name: str) -> None:
    # Re-review NF-01/NF-03: the parent itself, any ancestor and case variants are protected.
    tree = pt.PROJECT / ".tmp" / name
    (tree / "sub").mkdir(parents=True)
    (tree / "ledger.json").write_text("{}", encoding="utf-8")
    (tree / "sub" / "state.json").write_text("{}", encoding="utf-8")
    old = time.time() - 48 * 3600
    for path in (tree / "ledger.json", tree / "sub"):
        os.utime(path, (old, old))
    with pytest.raises(SystemExit, match="protected tree"):
        pt.purge_older(str(tree), 0)
    with pytest.raises(SystemExit, match="protected tree"):
        pt.purge_children(str(tree), ["*"])
    with pytest.raises(SystemExit, match="protected tree"):
        pt.purge_children(str(tree / "sub"), ["*"])
    assert pt.archive_remove([str(tree / "sub")]) == 1
    assert (tree / "ledger.json").exists() and (tree / "sub" / "state.json").exists()


@pytest.mark.parametrize("name", ["Models", "RUNS", "Pm-Archive"])
def test_a_case_variant_of_a_protected_name_at_depth_is_refused(pt: ModuleType, name: str) -> None:
    wt = make_worktree(pt.PROJECT)
    deep = wt / ".tmp" / "scratch" / name
    deep.mkdir(parents=True)
    (deep / "evidence.txt").write_text("keep", encoding="utf-8")
    assert pt.archive_remove([str(wt)]) == 1
    assert pt.purge_children(str(wt / ".tmp"), ["scratch"]) == 1
    assert (deep / "evidence.txt").exists()


@pytest.mark.skipif(os.name != "nt", reason="NTFS junctions")
def test_archive_remove_removes_a_junction_worktree_as_a_link_only(pt: ModuleType) -> None:
    # Re-review NF-02: archive-remove uses the same link-safe removal as the purge commands.
    target = pt.PROJECT / ".tmp" / "real-tree"
    (target / ".tmp").mkdir(parents=True)
    (target / ".tmp" / "report.md").write_text("report", encoding="utf-8")
    link = pt.PROJECT / ".tmp" / "worktrees" / "wt-link"
    junction(link, target)
    assert pt.archive_remove([str(link)]) == 0
    assert not os.path.lexists(link)
    assert (target / ".tmp" / "report.md").exists()  # never followed
    assert not (pt.ARCHIVE / "wt-link").exists()  # nothing archived through the link


def test_archive_remove_counts_a_tree_left_partially(pt: ModuleType) -> None:
    wt = make_worktree(pt.PROJECT)
    with mock.patch.object(pt, "_remove", return_value=False):
        assert pt.archive_remove([str(wt)]) == 1


@pytest.mark.skipif(os.name != "nt", reason="NTFS junctions")
def test_a_link_inside_a_protected_tree_is_refused(pt: ModuleType) -> None:
    target = pt.PROJECT / ".tmp" / "elsewhere"
    target.mkdir()
    state = pt.PROJECT / ".tmp" / "pm-state"
    state.mkdir()
    junction(state / "wt-link", target)
    assert pt.archive_remove([str(state / "wt-link")]) == 1
    assert os.path.lexists(state / "wt-link")


# ---- T-TOOL-3: a listing or inspection error is reported with its path and never stops the independent work --------


def make_children(tmp: Path, *names: str) -> None:
    for name in names:
        (tmp / name).mkdir()
        (tmp / name / "f.txt").write_text("x", encoding="utf-8")


def test_purge_children_keeps_an_uninspectable_child_reports_it_and_purges_the_others(
    pt: ModuleType, deny_os: object, capsys: pytest.CaptureFixture[str]
) -> None:
    # `box` is not a direct child of `.tmp`'s manifest scan level for its own children: only its candidates fail.
    box = pt.PROJECT / ".tmp" / "box"
    box.mkdir()
    make_children(box, "pytest-a", "pytest-b", "pytest-c")
    deny_os("stat", box / "pytest-b")  # type: ignore[operator]  # `child.is_dir()` raised: a traceback, exit 0
    assert pt.main(["purge-children", str(box), "pytest-*"]) == 1
    out = capsys.readouterr().out
    assert os.path.lexists(box / "pytest-b") and not (box / "pytest-a").exists()  # `stat` is denied
    assert not (box / "pytest-c").exists()  # the sibling after the failure is still purged
    assert f"{box / 'pytest-b'}: PermissionError" in out


def test_purge_children_reports_an_unlistable_directory_and_exits_non_zero(
    pt: ModuleType, deny_os: object, capsys: pytest.CaptureFixture[str]
) -> None:
    inner = pt.PROJECT / ".tmp" / "box" / "inner"
    inner.mkdir(parents=True)
    make_children(inner, "pytest-a")
    deny_os("scandir", inner)  # type: ignore[operator]  # two levels below `.tmp`: not a manifest directory
    assert pt.main(["purge-children", str(inner), "pytest-*"]) == 1
    assert f"{inner}: PermissionError" in capsys.readouterr().out
    assert (inner / "pytest-a").exists()


def test_an_unlistable_tmp_root_refuses_the_purge_naming_the_path(
    pt: ModuleType, deny_os: object
) -> None:
    box = pt.PROJECT / ".tmp" / "box"
    box.mkdir()
    make_children(box, "pytest-a")
    deny_os("scandir", pt.PROJECT / ".tmp")  # type: ignore[operator]  # `Path.glob` hid it and nothing was protected
    with pytest.raises(SystemExit, match=r"refusing: cannot list .*PermissionError"):
        pt.purge_children(str(box), ["pytest-*"])
    assert (box / "pytest-a").exists()


def bind_evidence(pt: ModuleType) -> tuple[Path, Path]:
    """`.tmp/review/candidate-manifest.json` binds `.tmp/pytest-evidence/bound.json`, a sibling tree to purge."""
    tmp = pt.PROJECT / ".tmp"
    (tmp / "review").mkdir()
    make_children(tmp, "pytest-evidence", "pytest-other")
    bound = tmp / "pytest-evidence" / "bound.json"
    bound.write_text("{}", encoding="utf-8")
    manifest = tmp / "review" / "candidate-manifest.json"
    manifest.write_text(
        json.dumps({"files": [{"path": ".tmp/pytest-evidence/bound.json"}]}), encoding="utf-8"
    )
    return bound, manifest


@pytest.mark.parametrize(
    "command", [["purge-children", "{}", "pytest-*"], ["purge-older", "{}/worktrees", "0"]]
)
def test_a_manifest_directory_that_cannot_be_listed_refuses_the_whole_purge(
    pt: ModuleType, deny_os: object, command: list[str]
) -> None:
    """R1: the warning-and-go-on version deleted the file the hidden manifest binds (probe, exit 1)."""
    bound, _manifest = bind_evidence(pt)
    tmp = pt.PROJECT / ".tmp"
    deny_os("scandir", tmp / "review")  # type: ignore[operator]  # only the listing: the manifest stays readable
    with pytest.raises(SystemExit) as refused:
        pt.main([part.replace("{}", str(tmp)) for part in command])
    assert isinstance(refused.value.code, str)  # a message: the process exits 1
    assert refused.value.code.startswith("refusing: cannot list ")
    assert f"{tmp / 'review'}: PermissionError" in refused.value.code
    assert (
        bound.exists() and (tmp / "pytest-other" / "f.txt").exists()
    )  # nothing at all was removed


def test_a_manifest_directory_that_cannot_be_inspected_refuses_the_whole_purge(
    pt: ModuleType, deny_os: object
) -> None:
    bind_evidence(pt)
    tmp = pt.PROJECT / ".tmp"
    deny_os("stat", tmp / "review")  # type: ignore[operator]  # `is_dir()` of the manifest directory raises
    with pytest.raises(SystemExit, match=r"refusing: cannot list .*review: PermissionError"):
        pt.purge_children(str(tmp), ["pytest-*"])
    assert (tmp / "pytest-other" / "f.txt").exists() and (tmp / "pytest-evidence").exists()


def test_a_manifest_that_is_not_json_refuses_the_purge(pt: ModuleType) -> None:
    """A manifest that cannot be parsed binds files we cannot see: it used to be skipped."""
    _bound, manifest = bind_evidence(pt)
    manifest.write_text("{not json", encoding="utf-8")
    with pytest.raises(SystemExit, match=r"refusing: cannot parse .*candidate-manifest\.json"):
        pt.purge_children(str(pt.PROJECT / ".tmp"), ["pytest-*"])
    assert (pt.PROJECT / ".tmp" / "pytest-other" / "f.txt").exists()


@pytest.mark.parametrize("command", ["purge-children", "purge-older"])
def test_a_refusal_for_a_nested_directory_that_cannot_be_listed_exits_non_zero(
    pt: ModuleType, deny_os: object, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    """R2: the tree was kept (right) but the command exited 0 although the README promises 1."""
    box = pt.PROJECT / ".tmp" / "box"
    box.mkdir()
    make_children(box, "pytest-a", "pytest-z")
    (box / "pytest-a" / "inner").mkdir()
    for name in ("pytest-a", "pytest-z"):
        os.utime(box / name, (1, 1))
    deny_os("scandir", box / "pytest-a" / "inner")  # type: ignore[operator]
    argument = "pytest-*" if command == "purge-children" else "24"
    assert pt.main([command, str(box), argument]) == 1
    out = capsys.readouterr().out
    assert f"cannot list {box / 'pytest-a' / 'inner'}: PermissionError" in out
    assert (box / "pytest-a").exists() and not (box / "pytest-z").exists()  # the sibling is purged


def test_a_refusal_for_a_protected_tree_alone_keeps_exit_zero(pt: ModuleType) -> None:
    box = pt.PROJECT / ".tmp" / "box"
    box.mkdir()
    make_children(box, "pytest-a")
    (
        box / "pytest-a" / "pm-state"
    ).mkdir()  # a protected name at depth: a policy refusal, not an error
    assert pt.main(["purge-children", str(box), "pytest-*"]) == 0
    assert (box / "pytest-a").exists()


def test_a_check_that_cannot_run_is_a_refusal_naming_the_path_and_the_rest_goes_on(
    pt: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """R4: `_holds_protected` already resolved the child once; the second `resolve` (the busy-cwd check inside
    `_refusal`) is the one that fails, so only the per-target boundary of `_refusal` can catch it."""
    box = pt.PROJECT / ".tmp" / "box"
    box.mkdir()
    make_children(box, "a-old", "b-old")
    for name in ("a-old", "b-old"):
        os.utime(box / name, (1, 1))
    target = box / "a-old"
    real = Path.resolve
    calls: list[int] = []

    def resolve(self: Path, *args: object, **kwargs: object) -> Path:
        if self == target:
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError(f"Symlink loop from {str(target)!r}")
        return real(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "resolve", resolve)
    assert pt.main(["purge-older", str(box), "24"]) == 1
    out = capsys.readouterr().out
    assert f"refused a-old: cannot inspect {target}: RuntimeError" in out
    assert target.exists() and not (box / "b-old").exists()


def test_a_tree_with_a_nested_directory_that_cannot_be_listed_is_refused_not_deleted(
    pt: ModuleType, deny_os: object, capsys: pytest.CaptureFixture[str]
) -> None:
    """`os.walk` dropped the error, so a protected directory behind it was never seen and the tree was deleted."""
    wt = make_worktree(pt.PROJECT)
    (wt / "inner").mkdir()
    deny_os("scandir", wt / "inner")  # type: ignore[operator]
    assert pt.archive_remove([str(wt)]) == 1
    assert wt.exists()
    assert f"cannot list {wt / 'inner'}: PermissionError" in capsys.readouterr().out


def test_a_report_that_cannot_be_inspected_stops_the_removal_of_its_tree(
    pt: ModuleType, deny_os: object, capsys: pytest.CaptureFixture[str]
) -> None:
    """It used to be skipped silently, so the tree was deleted together with a report that was never archived."""
    wt = make_worktree(pt.PROJECT)
    other = make_worktree(pt.PROJECT, "wt2")
    deny_os("stat", wt / ".tmp" / "report.md")  # type: ignore[operator]
    assert pt.archive_remove([str(wt), str(other)]) == 1
    out = capsys.readouterr().out
    assert wt.exists() and not other.exists()  # the healthy second target is still removed
    assert f"reports not archived: {wt / '.tmp' / 'report.md'}: PermissionError" in out


def test_purge_older_keeps_a_child_whose_age_cannot_be_read_and_purges_the_others(
    pt: ModuleType, deny_os: object, capsys: pytest.CaptureFixture[str]
) -> None:
    tmp = pt.PROJECT / ".tmp" / "scratch"
    tmp.mkdir()
    make_children(tmp, "a-old", "b-old", "c-old")
    for name in ("a-old", "b-old", "c-old"):
        os.utime(tmp / name, (1, 1))
    deny_os("lstat", tmp / "b-old")  # type: ignore[operator]  # the age `stat` was skipped silently
    assert pt.main(["purge-older", str(tmp), "24"]) == 1
    out = capsys.readouterr().out
    assert (
        (tmp / "b-old").exists() and not (tmp / "a-old").exists() and not (tmp / "c-old").exists()
    )
    assert f"{tmp / 'b-old'}: PermissionError" in out


# ---- T-TOOL-4 P4: a malformed candidate manifest refuses (D5); archive-remove honours manifests (class sweep) -------


def box_with_manifest(pt: ModuleType, content: str) -> tuple[Path, Path]:
    """`.tmp/box/{a,b,c}` to purge and `.tmp/review/candidate-manifest.json` holding `content` verbatim."""
    box = pt.PROJECT / ".tmp" / "box"
    box.mkdir()
    make_children(box, "a", "b", "c")
    old = time.time() - 48 * 3600
    for name in ("a", "b", "c"):
        os.utime(box / name, (old, old))
    manifest = pt.PROJECT / ".tmp" / "review" / "candidate-manifest.json"
    manifest.parent.mkdir()
    manifest.write_text(content, encoding="utf-8")
    return box, manifest


MALFORMED = {
    "files null": {"files": None},
    "files number": {"files": 3},
    "files string": {"files": "x"},
    "files object": {"files": {}},
    "files true": {"files": True},
    "files missing": {"other": []},
    "top-level list": [],
    "path not text": {"files": [{"path": 5}]},
    "entry not object": {"files": ["x"]},
}
COMMANDS = {
    "purge-children": lambda box: ["purge-children", str(box), "*"],
    "purge-older": lambda box: ["purge-older", str(box), "0"],
    "archive-remove": lambda box: ["archive-remove", str(box / "a")],
}


@pytest.mark.parametrize("command", sorted(COMMANDS))
@pytest.mark.parametrize("shape", sorted(MALFORMED))
def test_a_malformed_manifest_refuses_every_command_naming_the_file(
    pt: ModuleType, shape: str, command: str
) -> None:
    box, manifest = box_with_manifest(pt, json.dumps(MALFORMED[shape]))
    with pytest.raises(SystemExit) as refused:
        pt.main(COMMANDS[command](box))
    assert isinstance(refused.value.code, str)  # a message, exit 1, never a traceback
    assert refused.value.code.startswith(f"refusing: malformed candidate manifest {manifest}: ")
    # refused before any removal
    assert all((box / name / "f.txt").exists() for name in ("a", "b", "c"))


@pytest.mark.parametrize("command", sorted(COMMANDS))
def test_a_half_written_manifest_still_refuses(pt: ModuleType, command: str) -> None:
    box, manifest = box_with_manifest(pt, '{"files": [{"path": ".tmp/box/b')
    with pytest.raises(SystemExit, match=r"refusing: cannot parse .*candidate-manifest\.json"):
        pt.main(COMMANDS[command](box))
    assert all((box / name / "f.txt").exists() for name in ("a", "b", "c"))


def test_an_empty_files_list_binds_nothing_and_does_not_refuse(pt: ModuleType) -> None:
    box, _manifest = box_with_manifest(pt, json.dumps({"files": []}))
    assert pt.main(["purge-children", str(box), "*"]) == 0
    assert not any((box / name).exists() for name in ("a", "b", "c"))


def test_archive_remove_keeps_a_worktree_holding_a_manifest_bound_file(
    pt: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    wt = make_worktree(pt.PROJECT)
    review = pt.PROJECT / ".tmp" / "review"
    review.mkdir()
    (review / "candidate-manifest.json").write_text(
        json.dumps({"files": [{"path": ".tmp/worktrees/wt1/.tmp/report.md"}]}), encoding="utf-8"
    )
    assert pt.main(["archive-remove", str(wt)]) == 1
    assert (wt / ".tmp" / "report.md").exists()
    assert "wt1: refused, holds a manifest-bound file" in capsys.readouterr().out


JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=4),
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=4), inner, max_size=3)
    ),
    max_leaves=8,
)
FILES = st.lists(st.one_of(JSON, st.fixed_dictionaries({"path": st.text(max_size=6)})), max_size=4)


@settings(max_examples=150, derandomize=True, deadline=None)
@given(data=st.one_of(JSON, st.fixed_dictionaries({"files": st.one_of(JSON, FILES)})))
def test_property_bound_paths_return_every_path_or_refuse(data: object) -> None:
    """Invariant: a manifest either yields exactly its entries' paths, or refuses with the manifest named; it is
    never read as binding nothing, and nothing else is raised."""
    module = pure_module()
    manifest = Path("m.json")
    valid = (
        isinstance(data, dict)
        and isinstance(data.get("files"), list)
        and all(isinstance(e, dict) and isinstance(e.get("path"), str) for e in data["files"])
    )
    if valid:
        assert isinstance(data, dict)
        assert module._bound_paths(manifest, data) == [e["path"] for e in data["files"]]
    else:
        with pytest.raises(SystemExit, match=r"^refusing: malformed candidate manifest m\.json: "):
            module._bound_paths(manifest, data)


_PURE: list[ModuleType] = []


def pure_module() -> ModuleType:
    """One unpatched copy of the script for pure functions (the `pt` fixture is function-scoped)."""
    if not _PURE:
        spec = importlib.util.spec_from_file_location("purge_tmp_pure", SCRIPT)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _PURE.append(module)
    return _PURE[0]


# ---- T-TOOL-4 P5: base temps (D4): marker, ledger, adoption, links, long paths -----------------------------------------

FIXTURE_NAMES = (".secrets", "models", "pm-state", "runs", ".venv", "cli-jobs", "pm-archive")


def fill_fixtures(tree: Path) -> list[Path]:
    """Folders named like protected trees, as tests create them inside a pytest base temp (`<tree>/bt/...`)."""
    files = []
    for name in FIXTURE_NAMES:
        folder = tree / "bt" / "test_x0" / "proj" / name
        folder.mkdir(parents=True)
        (folder / "f.txt").write_text("fixture", encoding="utf-8")
        files.append(folder / "f.txt")
    return files


def new_base_temp(pt: ModuleType, relative: str = "bt-a") -> Path:
    target = pt.PROJECT / ".tmp" / relative
    assert pt.base_temp_create(str(target), "pytest -q --basetemp <dir>/bt") == 0
    fill_fixtures(target)
    return target


def ledger_lines(pt: ModuleType) -> list[dict]:
    path = pt._ledger_path()
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def age(path: Path) -> None:
    old = time.time() - 48 * 3600
    os.utime(path, (old, old))


def make_link(link: Path, target: Path) -> None:
    if os.name == "nt":
        junction(link, target)
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("command", ["purge-children", "purge-older", "archive-remove"])
def test_a_created_base_temp_with_protected_fixture_names_is_removed(
    pt: ModuleType, command: str
) -> None:
    box = pt.PROJECT / ".tmp" / "box"
    box.mkdir()
    target = new_base_temp(pt, "box/bt-a")
    assert pt._base_temp_problem(target, pt._LedgerCache()) is None
    record = ledger_lines(pt)[0]
    assert record["event"] == "create" and record["creator"].startswith("pytest")
    assert len(record["nonce"]) == 2 * pt.NONCE_BYTES and record["path"] == str(target)
    age(target)
    argv = {
        "purge-children": ["purge-children", str(box), "bt-*"],
        "purge-older": ["purge-older", str(box), "24"],
        "archive-remove": ["archive-remove", str(target)],
    }[command]
    assert pt.main(argv) == 0
    assert not target.exists()
    assert pt._ledger_path().exists()  # the ledger lives in pm-state and stays


@pytest.mark.parametrize(
    "relative",
    ["exists", "pm-state/x", "models", "worktrees/../pm-archive/x", "a*b", "../outside", ""],
)
def test_create_refuses_an_existing_protected_or_outside_path_and_writes_nothing(
    pt: ModuleType, relative: str
) -> None:
    (pt.PROJECT / ".tmp" / "exists").mkdir()
    raw = str(pt.PROJECT / ".tmp" / relative) if relative else str(pt.PROJECT / ".tmp")
    with pytest.raises(SystemExit, match="refusing"):
        pt.base_temp_create(raw, "pytest")
    assert ledger_lines(pt) == []
    assert not (pt.PROJECT / ".tmp" / "exists" / pt.MARKER_NAME).exists()


def test_create_refuses_a_link_and_an_empty_creator(pt: ModuleType) -> None:
    elsewhere = pt.PROJECT / ".tmp" / "elsewhere"
    elsewhere.mkdir()
    make_link(pt.PROJECT / ".tmp" / "link", elsewhere)
    with pytest.raises(SystemExit, match="link or junction"):
        pt.base_temp_create(str(pt.PROJECT / ".tmp" / "link"), "pytest")
    with pytest.raises(SystemExit, match="--creator"):
        pt.base_temp_create(str(pt.PROJECT / ".tmp" / "new"), "  ")
    assert ledger_lines(pt) == [] and not (pt.PROJECT / ".tmp" / "new").exists()
    assert not (elsewhere / pt.MARKER_NAME).exists()


def forge(pt: ModuleType, how: str) -> Path:
    """A tree with protected fixture names whose marker must NOT verify."""
    tmp = pt.PROJECT / ".tmp"
    if how == "copied":
        source = new_base_temp(pt)
        tree = tmp / "copy"
        tree.mkdir()
        (tree / pt.MARKER_NAME).write_bytes((source / pt.MARKER_NAME).read_bytes())
    elif how == "moved":
        source = new_base_temp(pt)
        tree = tmp / "moved"
        source.rename(tree)
        return tree
    elif how == "no ledger line":
        tree = new_base_temp(pt)
        pt._ledger_path().write_text("", encoding="utf-8")
        return tree
    elif how == "recreated":
        tree = new_base_temp(pt)
        marker = (tree / pt.MARKER_NAME).read_bytes()
        assert pt._remove(str(tree))
        tree.mkdir()
        (tree / pt.MARKER_NAME).write_bytes(marker)
    elif how == "hand-written":
        tree = tmp / "hand"
        tree.mkdir()
        info = os.lstat(tree)
        record = {
            "schema": pt.MARKER_SCHEMA,
            "event": "create",
            "path": str(tree),
            "identity": [info.st_dev, info.st_ino],
            "nonce": "0" * 32,
        }
        (tree / pt.MARKER_NAME).write_text(json.dumps(record), encoding="utf-8")
    elif how == "marker is a directory":
        tree = new_base_temp(pt)
        (tree / pt.MARKER_NAME).unlink()
        (tree / pt.MARKER_NAME).mkdir()
        return tree
    elif how == "marker is a link":
        tree = new_base_temp(pt)
        real = tmp / "real-marker"
        real.mkdir()
        (tree / pt.MARKER_NAME).unlink()
        make_link(tree / pt.MARKER_NAME, real)
        return tree
    else:
        raise AssertionError(how)
    fill_fixtures(tree)
    return tree


FORGERIES = [
    "copied",
    "moved",
    "no ledger line",
    "recreated",
    "hand-written",
    "marker is a directory",
    "marker is a link",
]


@pytest.mark.parametrize("how", FORGERIES)
def test_a_forged_copied_or_stale_marker_never_verifies(pt: ModuleType, how: str) -> None:
    tree = forge(pt, how)
    reason = pt._base_temp_problem(tree, pt._LedgerCache())
    assert reason, how  # a reason, never None (verified) and never "" (no marker)
    kept = list((tree / "bt").rglob("f.txt"))
    assert kept
    assert pt.purge_children(str(pt.PROJECT / ".tmp"), [tree.name]) == 1  # refused as today
    assert all(f.exists() for f in kept)


def test_links_inside_a_base_temp_are_removed_never_followed(pt: ModuleType) -> None:
    outside = pt.PROJECT / ".tmp" / "outside"
    (outside / "inner").mkdir(parents=True)
    sentinel = outside / "inner" / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    target = new_base_temp(pt)
    make_link(target / "bt" / ".secrets", outside)
    make_link(target / "bt" / "test_x0" / "link", outside / "inner")
    assert pt.purge_children(str(pt.PROJECT / ".tmp"), ["bt-*"]) == 0
    assert not os.path.lexists(target)
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_a_marked_tree_inside_a_protected_tree_or_named_like_one_is_still_refused(
    pt: ModuleType,
) -> None:
    inside = pt.PROJECT / ".tmp" / "pm-state" / "x"
    inside.mkdir(parents=True)
    pt._mark(inside, "create", {"creator": "test"})  # bypasses `create`'s own refusal on purpose
    assert pt._base_temp_problem(inside, pt._LedgerCache()) is None
    assert pt.archive_remove([str(inside)]) == 1
    with pytest.raises(SystemExit, match="protected tree"):
        pt.purge_children(str(inside.parent), ["*"])
    wt = make_worktree(pt.PROJECT)
    named = wt / ".tmp" / "models"
    named.mkdir()
    (named / "w.bin").write_bytes(b"1")
    pt._mark(named, "create", {"creator": "test"})
    assert pt.archive_remove([str(wt)]) == 1
    assert (inside / pt.MARKER_NAME).exists() and (named / "w.bin").exists()


def test_a_busy_cwd_or_a_manifest_bound_file_inside_a_base_temp_keeps_it(pt: ModuleType) -> None:
    target = new_base_temp(pt)
    write_registry(pt.PROJECT, busy_worker(target / "bt"))
    assert pt.purge_children(str(pt.PROJECT / ".tmp"), ["bt-*"]) == 1
    assert target.exists()
    write_registry(pt.PROJECT, {})
    review = pt.PROJECT / ".tmp" / "review"
    review.mkdir()
    (review / "candidate-manifest.json").write_text(
        json.dumps({"files": [{"path": ".tmp/bt-a/bt/test_x0/proj/runs/f.txt"}]}),
        encoding="utf-8",
    )
    assert pt.purge_children(str(pt.PROJECT / ".tmp"), ["bt-*"]) == 1
    assert (target / "bt" / "test_x0" / "proj" / "runs" / "f.txt").exists()


def test_only_the_marked_subtree_is_skipped_by_the_protected_name_walk(pt: ModuleType) -> None:
    wt = make_worktree(pt.PROJECT)
    base = wt / ".tmp" / "T-1" / "bt-dev"
    base.parent.mkdir()
    assert pt.base_temp_create(str(base), "pytest") == 0
    fill_fixtures(base)
    real = wt / ".tmp" / "scratch" / "models"
    real.mkdir(parents=True)
    (real / "w.safetensors").write_bytes(b"1")
    assert pt.archive_remove([str(wt)]) == 1  # refused for the unmarked sibling
    assert (real / "w.safetensors").exists() and base.exists()
    assert pt._remove(str(wt / ".tmp" / "scratch"))
    assert pt.archive_remove([str(wt)]) == 0 and not wt.exists()
    assert not (pt.ARCHIVE / "wt1" / "T-1").exists()  # a base temp is not archived as reports


def worker_forgery(pt: ModuleType, tree: Path) -> None:
    """What a worker can write without the PM: a marker and a ledger line in its own worktree (any nonce)."""
    record = {
        "schema": pt.MARKER_SCHEMA,
        "event": "create",
        "path": str(tree),
        "identity": pt._identity(os.lstat(tree)),
        "nonce": "f" * 32,
    }
    wt = pt.PROJECT / ".tmp" / "worktrees" / "wt1"
    ledger = wt / ".tmp" / "pm-state" / "base-temps.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with open(ledger, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record) + "\n")
    (tree / pt.MARKER_NAME).write_text(json.dumps(record), encoding="utf-8")


@pytest.mark.parametrize("where", ["a tree in the worktree", "the worktree's .tmp"])
def test_a_worktree_ledger_never_blesses_a_tree(pt: ModuleType, where: str) -> None:
    """Round 1 finding 1 (P2): only the ledger of the checkout where the purge runs is trusted. A worker's own
    marker plus ledger line (`<worktree>/.tmp/pm-state`) must not let protected data go."""
    wt = make_worktree(pt.PROJECT)
    (wt / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
    jobs = wt / ".tmp" / "cli-jobs" / "result.txt"
    jobs.parent.mkdir(parents=True)
    jobs.write_text("evidence", encoding="utf-8")
    tree = wt / ".tmp" if where == "the worktree's .tmp" else wt / ".tmp" / "data"
    if where == "a tree in the worktree":
        victim = tree / "models" / "weights.bin"
        victim.parent.mkdir(parents=True)
        victim.write_bytes(b"real")
    else:
        victim = jobs
    worker_forgery(pt, tree)
    assert pt._base_temp_problem(tree, pt._LedgerCache())  # a reason: never verified
    assert pt.archive_remove([str(wt)]) == 1
    assert pt.purge_children(str(tree.parent), [tree.name]) == 1
    assert victim.exists() and jobs.exists()


@pytest.mark.parametrize(
    "where", ["checkout .tmp", "checkout", "holds .tmp/pm-state ledger", "holds pm-state ledger"]
)
def test_a_checkout_its_tmp_or_a_ledger_holder_never_verifies_even_in_the_pm_ledger(
    pt: ModuleType, where: str
) -> None:
    """Round 1 finding 1: even a PM ledger record never makes these a base temp (their content is state)."""
    wt = make_worktree(pt.PROJECT)
    (wt / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
    if where == "checkout .tmp":
        tree = wt / ".tmp"
    elif where == "checkout":
        tree = wt
    else:
        tree = pt.PROJECT / ".tmp" / "holder"
        inner = ("pm-state",) if where == "holds pm-state ledger" else (".tmp", "pm-state")
        ledger = tree.joinpath(*inner, "base-temps.jsonl")
        ledger.parent.mkdir(parents=True)
        ledger.write_text("", encoding="utf-8")
    jobs = wt / ".tmp" / "cli-jobs" / "result.txt"  # state a blessed tree would take with it
    jobs.parent.mkdir(parents=True)
    jobs.write_text("evidence", encoding="utf-8")
    pt._mark(tree, "create", {"creator": "test"})  # a PM-ledger record, written directly
    assert pt._base_temp_problem(tree, pt._LedgerCache())
    assert pt.archive_remove([str(tree)]) == 1
    assert tree.is_dir() and jobs.exists()


def deep_tree(top: Path, depth: int = 14) -> Path:
    """A tree whose deepest path is longer than 300 characters (created through the long form on Windows)."""
    path = os.path.join(top, *[f"segment-{i:02d}-" + "y" * 18 for i in range(depth)])
    long = "\\\\?\\" + os.path.abspath(path) if os.name == "nt" else path
    os.makedirs(long)
    with open(os.path.join(long, "f.txt"), "w", encoding="utf-8") as stream:
        stream.write("x")
    assert len(os.path.abspath(path)) > 300
    return Path(path)


def test_trees_deeper_than_the_windows_path_limit_are_removed_fully(pt: ModuleType) -> None:
    marked = new_base_temp(pt)
    deep_tree(marked / "bt")
    assert pt.purge_children(str(pt.PROJECT / ".tmp"), ["bt-*"]) == 0
    assert not os.path.lexists(pt._long(str(marked)))
    # The removal itself (also used for unmarked trees) takes the long form; the protected-name walk of an
    # unmarked tree does not, so it fails closed past the limit where the system's long-path setting is off.
    plain = pt.PROJECT / ".tmp" / "plain"
    plain.mkdir()
    deep_tree(plain)
    assert pt._remove(str(plain)) and not os.path.lexists(pt._long(str(plain)))


@pytest.mark.skipif(os.name != "nt", reason="the extended-length prefix is Windows only")
def test_an_extended_length_spelling_does_not_escape_containment(
    pt: ModuleType, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    raw = "\\\\?\\" + str(outside)
    with pytest.raises(SystemExit, match="refusing path outside project"):
        pt.archive_remove([raw])
    with pytest.raises(SystemExit, match="refusing path outside project"):
        pt.purge_children(raw, ["*"])
    with pytest.raises(SystemExit, match="refusing"):
        pt.base_temp_create("\\\\?\\" + str(tmp_path / "new"), "pytest")
    assert (outside / "keep.txt").exists() and not (tmp_path / "new").exists()


def listed_digest(pt: ModuleType, tree: Path, capsys: pytest.CaptureFixture[str]) -> str:
    assert pt.main(["base-temp", "list", str(tree)]) == 0
    out = capsys.readouterr().out
    return out.rsplit("listing sha256 ", 1)[1].strip()


def old_tree(pt: ModuleType, name: str = "pm-bt") -> Path:
    tree = pt.PROJECT / ".tmp" / name
    tree.mkdir()
    fill_fixtures(tree)
    (tree / "bt" / "test_x0" / "proj" / ".secrets" / "secret-name.txt").write_text(
        "dummy", encoding="utf-8"
    )
    return tree


def test_adopt_after_listing_marks_the_tree_logs_it_once_and_lets_it_go(
    pt: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    tree = old_tree(pt)
    assert pt.purge_children(str(pt.PROJECT / ".tmp"), ["pm-bt"]) == 1  # unmarked: refused as today
    capsys.readouterr()
    assert pt.main(["base-temp", "list", str(tree)]) == 0
    out = capsys.readouterr().out
    assert "secret-name" not in out  # names below a `.secrets` folder are never printed
    assert "protected names (fixtures once adopted): 7" in out
    digest = out.rsplit("listing sha256 ", 1)[1].strip()
    argv = ["base-temp", "adopt", str(tree), "--listing-sha", digest, "--by", "decision 999"]
    assert pt.main(argv) == 0
    adopted = [r for r in ledger_lines(pt) if r["event"] == "adopt"]
    assert len(adopted) == 1 and adopted[0]["by"] == "decision 999"
    assert adopted[0]["listing_sha256"] == digest
    with pytest.raises(SystemExit, match="already holds"):
        pt.main(argv)
    assert len([r for r in ledger_lines(pt) if r["event"] == "adopt"]) == 1
    assert pt.purge_children(str(pt.PROJECT / ".tmp"), ["pm-bt"]) == 0 and not tree.exists()


def test_the_listing_names_checkouts_nested_inside_the_tree(
    pt: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-FUP-A, re-review P3 c: a `.git` below the root is shown before the PM adopts the tree."""
    tree = old_tree(pt)
    (tree / "bt" / "test_x1" / "repo" / ".git").mkdir(parents=True)  # a test repository
    (tree / "bt" / "test_x2" / "wt").mkdir(parents=True)
    (tree / "bt" / "test_x2" / "wt" / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
    assert pt.main(["base-temp", "list", str(tree)]) == 0
    out = capsys.readouterr().out
    assert "nested checkouts (not protected once adopted): 2" in out
    assert "bt/test_x1/repo/.git" in out and "bt/test_x2/wt/.git" in out
    assert "has .git" not in out  # the root itself is no checkout


@pytest.mark.parametrize("command", ["purge-children", "purge-older", "archive-remove"])
def test_a_removed_line_that_cannot_be_written_is_reported_and_the_rest_goes_on(
    pt: ModuleType,
    command: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T-FUP-A, re-review P3 e: a failed `removed` append after a removal is a reported problem (exit 1), never a
    traceback that stops the other targets."""
    box = pt.PROJECT / ".tmp" / "box"
    box.mkdir()
    first, second = new_base_temp(pt, "box/bt-a"), new_base_temp(pt, "box/bt-b")
    age(first)
    age(second)
    real = pt._append_ledger

    def failing(record: dict) -> None:
        if record.get("event") == "removed" and record.get("path") == str(first):
            raise PermissionError(13, "denied by test")
        real(record)

    monkeypatch.setattr(pt, "_append_ledger", failing)
    argv = {
        "purge-children": ["purge-children", str(box), "bt-*"],
        "purge-older": ["purge-older", str(box), "24"],
        "archive-remove": ["archive-remove", str(first), str(second)],
    }[command]
    assert pt.main(argv) == 1
    assert not first.exists() and not second.exists()  # the second target was still handled
    out = capsys.readouterr().out
    assert f"removed {first} but its `removed` line was not written" in out
    removed = [r["path"] for r in ledger_lines(pt) if r["event"] == "removed"]
    assert removed == [str(second)]


def test_a_listing_line_that_cannot_be_written_refuses_and_prints_no_digest(
    pt: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tree = old_tree(pt)

    def failing(record: dict) -> None:
        raise PermissionError(13, "denied by test")

    monkeypatch.setattr(pt, "_append_ledger", failing)
    with pytest.raises(SystemExit, match="refusing: the listing line was not written"):
        pt.main(["base-temp", "list", str(tree)])
    assert "listing sha256" not in capsys.readouterr().out


def test_reports_inside_a_base_temp_the_worker_marked_are_not_archived(
    pt: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-FUP-A, re-review P3 d: archive only. A worker's own mark skips the tree's reports; it still never lets the
    tree be deleted (`test_a_worktree_ledger_never_blesses_a_tree`)."""
    wt = make_worktree(pt.PROJECT)
    base = wt / ".tmp" / "T-1" / "bt"
    base.parent.mkdir()
    project = pt.PROJECT
    # the worker's own `base-temp create`, in its worktree ledger
    monkeypatch.setattr(pt, "PROJECT", wt)
    assert pt.base_temp_create(str(base), "pytest") == 0
    monkeypatch.setattr(pt, "PROJECT", project)
    (base / "test_x0").mkdir()
    (base / "test_x0" / "out.json").write_text("{}", encoding="utf-8")
    (wt / ".tmp" / "T-1" / "report.md").write_text("kept", encoding="utf-8")
    assert pt._base_temp_problem(base, pt._LedgerCache())  # not verified for a deletion
    assert pt._archive_reports(wt) >= 2
    archived = pt.ARCHIVE / "wt1" / "T-1"
    assert (archived / "report.md").read_text(encoding="utf-8") == "kept"
    assert not (archived / "bt").exists()


def marks(pt: ModuleType) -> list[dict]:
    return [r for r in ledger_lines(pt) if r["event"] in ("create", "adopt")]


@pytest.mark.parametrize(
    "change",
    ["added", "removed", "resized", "rewritten, same size", "touched", "replaced, same layout"],
)
def test_adopt_refuses_a_tree_that_changed_after_its_listing(
    pt: ModuleType, capsys: pytest.CaptureFixture[str], change: str
) -> None:
    """Round 1 finding 2: the digest binds each entry's identity and modification time, not only kind, path and
    size (a same-size rewrite and a replaced tree of the same layout passed on a3be4c5)."""
    tree = old_tree(pt)
    digest = listed_digest(pt, tree, capsys)
    some = tree / "bt" / "test_x0" / "proj" / "runs" / "f.txt"
    if change == "added":
        (tree / "new.txt").write_text("x", encoding="utf-8")
    elif change == "removed":
        some.unlink()
    elif change == "resized":
        some.write_text("fixture plus", encoding="utf-8")
    elif change == "rewritten, same size":
        info = os.stat(some)
        some.write_text("FIXTURE", encoding="utf-8")
        assert os.stat(some).st_size == info.st_size
        os.utime(some, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))
    elif change == "touched":
        os.utime(some, ns=(1_000_000_000, 2_000_000_000))
    else:
        tree.rename(tree.with_name("pm-bt-reviewed"))
        old_tree(pt)  # same names and sizes, other files
    with pytest.raises(SystemExit, match="not the tree that was listed"):
        pt.main(["base-temp", "adopt", str(tree), "--listing-sha", digest, "--by", "d"])
    assert not (tree / pt.MARKER_NAME).exists() and marks(pt) == []


def test_adopt_refuses_a_digest_of_another_path_one_not_listed_or_an_older_listing(
    pt: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    """Round 1 finding 2: only the latest `base-temp list` digest of this very path is accepted."""
    reviewed, other = old_tree(pt, "pm-bt2"), old_tree(pt, "pm-bt3")
    reviewed_digest = listed_digest(pt, reviewed, capsys)
    with pytest.raises(SystemExit, match="not the latest"):  # the digest of another path
        pt.main(["base-temp", "adopt", str(other), "--listing-sha", reviewed_digest, "--by", "d"])
    unlisted = pt._listing_digest(other, pt._inventory(other))  # right value, but nobody listed it
    with pytest.raises(SystemExit, match="not the latest"):
        pt.main(["base-temp", "adopt", str(other), "--listing-sha", unlisted, "--by", "d"])
    (reviewed / "late.txt").write_text("x", encoding="utf-8")
    newer = listed_digest(pt, reviewed, capsys)
    assert newer != reviewed_digest
    older = ["--listing-sha", reviewed_digest, "--by", "d"]
    with pytest.raises(SystemExit, match="not the latest"):  # an older listing of the same path
        pt.main(["base-temp", "adopt", str(reviewed), *older])
    with pytest.raises(SystemExit, match="not the latest"):
        pt.main(["base-temp", "adopt", str(reviewed), "--listing-sha", "0" * 64, "--by", "d"])
    assert marks(pt) == []
    assert pt.main(["base-temp", "adopt", str(reviewed), "--listing-sha", newer, "--by", "d"]) == 0


def test_adopt_takes_one_listed_path_never_a_glob_two_paths_or_a_checkout(
    pt: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    first, second = old_tree(pt, "pm-bt2"), old_tree(pt, "pm-bt3")
    digest = listed_digest(pt, first, capsys)
    tail = ["--listing-sha", digest, "--by", "d"]
    with pytest.raises(SystemExit):  # argparse: unrecognised extra path
        pt.main(["base-temp", "adopt", str(first), str(second), *tail])
    with pytest.raises(SystemExit, match="looks like a glob"):
        pt.main(["base-temp", "adopt", str(pt.PROJECT / ".tmp" / "pm-bt*"), *tail])
    with pytest.raises(SystemExit, match="--by"):
        pt.main(["base-temp", "adopt", str(first), "--listing-sha", digest, "--by", " "])
    wt = make_worktree(pt.PROJECT)
    (wt / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
    wt_digest = listed_digest(pt, wt, capsys)
    with pytest.raises(SystemExit, match="checkout"):
        pt.main(["base-temp", "adopt", str(wt), "--listing-sha", wt_digest, "--by", "d"])
    assert marks(pt) == []
    assert not any((p / pt.MARKER_NAME).exists() for p in (first, second, wt))


def test_a_removal_that_leaves_something_is_reported_never_as_removed(
    pt: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Labelled double: `anchored_fs.Dir.unlink` refuses one file, as a file held open by another process would."""
    target = new_base_temp(pt)
    (target / "bt" / "stuck.txt").write_text("x", encoding="utf-8")
    real_unlink = pt.anchored.Dir.unlink

    def unlink(self: object, name: str) -> None:
        if name == "stuck.txt":
            raise PermissionError(13, "held open by test", name)
        real_unlink(self, name)

    monkeypatch.setattr(pt.anchored.Dir, "unlink", unlink)
    assert pt.archive_remove([str(target)]) == 1
    out = capsys.readouterr().out
    assert "left partially" in out and "could not remove" in out and "stuck.txt" in out
    assert (target / "bt" / "stuck.txt").exists()


# ---- T-TOOL-4 round 1: removal race, nested checkout manifests, aliases, NUL, replayed markers ------------------------


@pytest.mark.parametrize("command", ["archive-remove", "purge-children", "purge-older"])
def test_a_tree_replaced_between_the_checks_and_the_removal_is_kept(
    pt: ModuleType, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    """Round 1 finding 3: the checks passed for the marked original; a replacement swapped in just before the removal
    (here at the very start of `_remove`) must be kept, as must the original."""
    box = pt.PROJECT / ".tmp" / "box"
    box.mkdir()
    tree = new_base_temp(pt, "box/created")
    age(tree)
    original_remove = pt._remove
    replacement: list[Path] = []

    def swap_then_remove(raw: str, *args: object) -> bool:
        tree.rename(tree.with_name("marked-original"))
        replacement.append(models_file(tree))
        return original_remove(raw, *args)

    monkeypatch.setattr(pt, "_remove", swap_then_remove)
    argv = {
        "archive-remove": ["archive-remove", str(tree)],
        "purge-children": ["purge-children", str(box), "created"],
        "purge-older": ["purge-older", str(box), "24"],
    }[command]
    pt.main(argv)
    assert replacement and replacement[0].exists()
    assert (tree.with_name("marked-original") / pt.MARKER_NAME).exists()


def models_file(tree: Path) -> Path:
    path = tree / "models" / "weights.bin"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"NEW")
    return path


def test_the_removal_refuses_an_identity_other_than_the_checked_one(pt: ModuleType) -> None:
    """Round 1 finding 3, inside `_remove_tree`: the identity is compared under the held handle."""
    tree = pt.PROJECT / ".tmp" / "t"
    tree.mkdir()
    (tree / "f.txt").write_text("x", encoding="utf-8")
    stale = pt._checked_identity(tree)
    stale = [stale[0], stale[1] + 1]
    assert pt._remove_tree(tree, stale) is False and (tree / "f.txt").exists()
    assert pt._remove_tree(tree, pt._checked_identity(tree)) is True and not tree.exists()


@pytest.mark.parametrize("content", ['{"files": null}', '{"files": [{"path": 5}]}', "{not json"])
@pytest.mark.parametrize("command", ["archive-remove", "purge-children"])
def test_a_malformed_manifest_of_a_checkout_inside_the_target_refuses_it(
    pt: ModuleType, capsys: pytest.CaptureFixture[str], content: str, command: str
) -> None:
    """Round 1 finding 4: a checkout inside the target (the worktree itself) has its own candidate manifests;
    one that is malformed refuses the target and the command exits 1 (it was skipped on a3be4c5)."""
    wt = make_worktree(pt.PROJECT)
    (wt / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
    manifest = wt / ".tmp" / "review" / "candidate-manifest.json"
    manifest.parent.mkdir()
    manifest.write_text(content, encoding="utf-8")
    argv = (
        ["archive-remove", str(wt)]
        if command == "archive-remove"
        else ["purge-children", str(wt.parent), "wt1"]
    )
    assert pt.main(argv) == 1
    assert wt.is_dir() and str(manifest) in capsys.readouterr().out


def test_a_file_bound_by_a_checkout_inside_the_target_keeps_it(pt: ModuleType) -> None:
    """Round 1 (Codex probe): the target worktree's own valid manifest binding was ignored on a3be4c5."""
    wt = make_worktree(pt.PROJECT)
    (wt / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
    manifest = wt / ".tmp" / "review" / "candidate-manifest.json"
    manifest.parent.mkdir()
    manifest.write_text(json.dumps({"files": [{"path": ".tmp/report.md"}]}), encoding="utf-8")
    assert pt.archive_remove([str(wt)]) == 1
    assert pt.purge_children(str(wt.parent), ["wt1"]) == 1
    assert (wt / ".tmp" / "report.md").exists()


ALIAS_COMMANDS = ["archive-remove", "purge-children", "purge-older", "base-temp"]


@pytest.mark.parametrize("command", ALIAS_COMMANDS)
def test_a_path_through_a_linked_ancestor_is_refused(pt: ModuleType, command: str) -> None:
    """Round 1 finding 5: `alias` is a junction (symlink on POSIX) to `actual`; a path through it names a tree other
    than the one spelled, so it is refused (on a3be4c5 `archive-remove alias/unapproved` deleted `actual/unapproved`)."""
    actual = pt.PROJECT / ".tmp" / "actual"
    tree = actual / "unapproved"
    tree.mkdir(parents=True)
    (tree / "sentinel.bin").write_bytes(b"keep")
    age(tree)
    alias = pt.PROJECT / ".tmp" / "alias"
    make_link(alias, actual)
    argv = {
        "archive-remove": ["archive-remove", str(alias / "unapproved")],
        "purge-children": ["purge-children", str(alias), "*"],
        "purge-older": ["purge-older", str(alias), "24"],
        "base-temp": ["base-temp", "list", str(alias / "unapproved")],
    }[command]
    with pytest.raises(SystemExit, match="goes through a link"):
        pt.main(argv)
    assert (tree / "sentinel.bin").exists()


def test_a_nul_in_a_manifest_path_is_a_refusal_line_not_a_traceback(pt: ModuleType) -> None:
    """Round 1 finding 6: `ValueError: embedded null character` escaped as a traceback."""
    box, manifest = box_with_manifest(pt, json.dumps({"files": [{"path": ".tmp/box/a\u0000x"}]}))
    with pytest.raises(SystemExit) as refused:
        pt.main(["purge-children", str(box), "*"])
    assert isinstance(refused.value.code, str)
    assert refused.value.code.startswith(f"refusing: cannot resolve {manifest}: ValueError")
    assert all((box / name / "f.txt").exists() for name in ("a", "b", "c"))


def test_a_replayed_marker_of_a_removed_tree_never_verifies_again(
    pt: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 1 finding 7. Labelled double: `_identity` and `_ctime_ns` return constants, as when ext4 or tmpfs gives
    a re-created directory and marker the inode numbers of the removed ones within one timestamp granule. The PM
    ledger's `removed` line consumes the nonce. T-TOOL-4L: the removal compares identities through `_identity` on
    every platform, so the double holds on POSIX too (CI window 24 refused the first removal)."""
    monkeypatch.setattr(pt, "_identity", lambda info: [1, 2])
    monkeypatch.setattr(pt, "_ctime_ns", lambda info: 3)
    target = new_base_temp(pt)
    saved = (target / pt.MARKER_NAME).read_bytes()
    assert pt.purge_children(str(pt.PROJECT / ".tmp"), ["bt-*"]) == 0 and not target.exists()
    removed = [r for r in ledger_lines(pt) if r["event"] == "removed"]
    assert len(removed) == 1 and removed[0]["nonce"] == json.loads(saved)["nonce"]
    target.mkdir()  # the same path again; with the double, the same "inode"
    (target / pt.MARKER_NAME).write_bytes(saved)
    fill_fixtures(target)
    assert pt._base_temp_problem(target, pt._LedgerCache()) == (
        "marker belongs to a tree that was already removed"
    )
    assert pt.purge_children(str(pt.PROJECT / ".tmp"), ["bt-*"]) == 1
    assert target.exists()


# ---- T-TOOL-4L: identity is not unique over time on POSIX (CI window 24) ----------------------------------------------


def opened_stat(path: Path) -> os.stat_result:
    """Handle-based status, as the code reads the marker (an NTFS by-name stat may report another creation time)."""
    with open(path, "rb") as stream:
        return os.fstat(stream.fileno())


def test_a_recreated_tree_with_a_reused_identity_never_verifies(
    pt: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Labelled double: `_identity` returns one constant on every platform, as when ext4 or tmpfs hands the removed
    directory's and marker's inode numbers to their re-created namesakes. The tree is removed outside the purge (no
    `removed` line), as `rm -rf` or a worker's cleanup would. The copy keeps the original's modification time
    (`shutil.copy2`, then `os.utime` to the bound value), so only the change time, which no owner can set, tells the
    copy from the original: a binding of `st_mtime_ns` would verify it (review mutant, T-TOOL-4L)."""
    monkeypatch.setattr(pt, "_identity", lambda info: [1, 2])
    tree = new_base_temp(pt)
    aside = pt.PROJECT / ".tmp" / "aside.json"
    shutil.copy2(tree / pt.MARKER_NAME, aside)
    bound_mtime = opened_stat(tree / pt.MARKER_NAME).st_mtime_ns
    assert pt._remove(str(tree)) and not tree.exists()
    tree.mkdir()
    marker = tree / pt.MARKER_NAME
    shutil.copy2(aside, marker)
    os.utime(marker, ns=(bound_mtime, bound_mtime))
    assert opened_stat(marker).st_mtime_ns == bound_mtime  # a modification-time binding would match
    fill_fixtures(tree)
    assert pt._base_temp_problem(tree, pt._LedgerCache()) == (
        "the marker file was replaced or changed after it was marked"
    )
    assert pt.purge_children(str(pt.PROJECT / ".tmp"), ["bt-*"]) == 1
    assert all(f.exists() for f in (tree / "bt").rglob("f.txt"))


def test_a_mark_returns_only_after_the_file_system_clock_passed_the_marker(pt: ModuleType) -> None:
    """Any file written after `create` returns, a re-created marker included, gets a later change time than the one
    bound in the ledger, even on a file system with a coarse timestamp granule."""
    tree = new_base_temp(pt)
    record = ledger_lines(pt)[0]
    marker = opened_stat(tree / pt.MARKER_NAME)
    assert record["marker"] == [int(marker.st_dev), int(marker.st_ino), int(marker.st_ctime_ns)]
    later = tree / "later.txt"
    later.write_bytes(b"x")
    assert opened_stat(later).st_ctime_ns > record["marker"][2]
    assert not list(tree.glob(f"{pt.CLOCK_PROBE_NAME}*"))  # the probes are gone


@pytest.mark.parametrize("failure", ["clock never passes", "ledger append fails"])
def test_a_failed_mark_leaves_no_marker_and_no_ledger_line(
    pt: ModuleType, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """Labelled doubles: the file-system clock stands still (`_fs_clock_ns` returns 0), or the ledger cannot be
    written. Either way the create refuses and the new directory stays unmarked."""
    target = pt.PROJECT / ".tmp" / "bt-a"
    if failure == "clock never passes":
        monkeypatch.setattr(pt, "_fs_clock_ns", lambda directory: 0)
        monkeypatch.setattr(pt, "CLOCK_WAIT_SECONDS", 0.05)
        with pytest.raises(SystemExit, match="file-system clock .* did not pass"):
            pt.base_temp_create(str(target), "pytest")
    else:

        def broken(record: dict) -> None:
            raise OSError("disk full (double)")

        monkeypatch.setattr(pt, "_append_ledger", broken)
        with pytest.raises(OSError, match="double"):
            pt.base_temp_create(str(target), "pytest")
    assert target.is_dir() and not os.path.lexists(target / pt.MARKER_NAME)
    assert ledger_lines(pt) == []
    assert not list(target.glob(f"{pt.CLOCK_PROBE_NAME}*"))


def test_a_mark_waits_through_a_clock_reading_equal_to_the_marker_change_time(
    pt: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Labelled double on `_fs_clock_ns`: the first reading equals the marker's change time (one coarse granule),
    the second is one nanosecond later. An equal reading is not "passed": the mark must read the clock again."""
    readings: list[int] = []

    def clock(directory: Path) -> int:
        bound = opened_stat(Path(directory) / pt.MARKER_NAME).st_ctime_ns
        readings.append(bound if not readings else bound + 1)
        return readings[-1]

    monkeypatch.setattr(pt, "_fs_clock_ns", clock)
    target = pt.PROJECT / ".tmp" / "bt-a"
    assert pt.base_temp_create(str(target), "pytest") == 0
    assert len(readings) == 2 and readings[1] == readings[0] + 1
    assert ledger_lines(pt)[0]["marker"][2] == readings[0]


def test_a_marker_whose_open_file_is_not_the_inspected_entry_is_refused(
    pt: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Labelled double on the module's `open`: the marker path opens another file with the same bytes, as when the
    entry is swapped between its `lstat` and the open. The lstat and fstat identities differ, so the check refuses
    before trusting what it read."""
    tree = new_base_temp(pt)
    marker = tree / pt.MARKER_NAME
    decoy = pt.PROJECT / ".tmp" / "decoy.json"
    decoy.write_bytes(marker.read_bytes())
    real_open = open

    def swapped(path: object, *args: object, **kwargs: object) -> object:
        target = decoy if os.path.basename(str(path)) == pt.MARKER_NAME else path
        return real_open(target, *args, **kwargs)  # type: ignore[call-overload]

    with monkeypatch.context() as scoped:  # scoped: the fixture's own `PROJECT` patch must stay
        scoped.setattr(pt, "open", swapped, raising=False)
        reason = pt._base_temp_problem(tree, pt._LedgerCache())
    assert reason == "marker was replaced while it was read"
    # the control: the real marker verifies
    assert pt._base_temp_problem(tree, pt._LedgerCache()) is None


def test_a_marker_of_the_previous_schema_no_longer_verifies(pt: ModuleType) -> None:
    """`base-temp/1` bound only the directory identity; such markers are refused with a clear reason."""
    tree = new_base_temp(pt)
    marker = tree / pt.MARKER_NAME
    record = json.loads(marker.read_text(encoding="utf-8"))
    marker.unlink()
    marker.write_text(json.dumps({**record, "schema": "base-temp/1"}), encoding="utf-8")
    assert pt._base_temp_problem(tree, pt._LedgerCache()) == "marker does not match base-temp/2"


@pytest.mark.parametrize("live", [[1, 2], [3, 4]])
def test_the_held_identity_comes_from_identity_on_every_platform(
    pt: ModuleType, monkeypatch: pytest.MonkeyPatch, live: list[int]
) -> None:
    """Labelled double on `_identity`: the held-handle comparison in `_remove_tree` uses the same identity source as
    `_checked_identity` on POSIX and Windows (round 1 compared the raw descriptor identity on POSIX only)."""
    tree = pt.PROJECT / ".tmp" / "t"
    tree.mkdir()
    (tree / "f.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(pt, "_identity", lambda info: live)
    assert pt._remove_tree(tree, [1, 2]) is (live == [1, 2])
    assert tree.exists() is (live != [1, 2])
