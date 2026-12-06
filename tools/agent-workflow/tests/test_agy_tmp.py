"""T-AGYTMP (decisions 747, 748): the agy test runner's TEMP is a short folder outside the worktree,
`<root>/<agy.test_tmp_dir>/<id8>/t`, the Codex sandbox's only write grant, marked and removed by the host.

TEST DOUBLES (labelled): the `test_agy_build.Build` world (fake agy, recording test-step runner, `codex sandbox`
double, the unsandboxed scratch-cleanup double). No Codex, agy, network or GPU is started.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import tomllib
from pathlib import Path, PureWindowsPath
from typing import Any

import pytest

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TB = _load("t_agy_build_for_tmp", HERE / "test_agy_build.py")
AW, ab, cw, cb = TB.AW, TB.ab, TB.cw, TB.cb
# test-only: the measured production root (41 characters) and the pytest tail of the failing runs (task file)
PROD_ROOT = PureWindowsPath("D:/Project_github/image-curation-pipeline")
PYTEST_TAIL = "pytest-of-ADMIN/pytest-0/popen-gw1/" + "x" * 144
WINDOWS_PATH_LIMIT = 259  # test-only mirror of src/curation/storage/keys.py:26 (that check stays)


def write_rows(argv: list[str]) -> list[str]:
    item = next(a for a in argv if a.startswith("permissions.project-worker.filesystem="))
    table = tomllib.loads("t=" + item.split("=", 1)[1])["t"]
    return [p for p, access in table.items() if access == "write"]


# (a) -----------------------------------------------------------------------------------------------------------
def test_layout_is_short_and_outside_the_worktree() -> None:
    cfg = ab.load_agy_config()
    tmp = ab.test_tmp_path(cfg, PROD_ROOT, "w1")
    ident = hashlib.sha256(b"agy-test-w1").hexdigest()[:8]
    assert tmp == PROD_ROOT.joinpath(*cfg["test_tmp_dir"].split("/"), ident, "t")
    assert not tmp.is_relative_to(PROD_ROOT / ".tmp" / "worktrees")
    assert len(str(tmp)) == 60
    assert len(str(tmp / PYTEST_TAIL)) <= WINDOWS_PATH_LIMIT
    # control: the old layout (`<wt>/<scratch_dir>/agy-test-<name>-<10 hex>/tmp`) is over the limit
    # test-only: the measured `runtime.scratch_dir` of the failing runs (the tracked Codex profile ships it)
    old = PROD_ROOT.joinpath(".tmp/worktrees/at/.tmp/codex-run", "agy-test-w1-0123456789", "tmp")
    assert len(str(old / PYTEST_TAIL)) > WINDOWS_PATH_LIMIT


# (b) -----------------------------------------------------------------------------------------------------------
def test_runner_has_exactly_one_write_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    cx = ab.resolve_test_runner(b.w.cfg, b.root, b.ws, "w1", os.environ)
    tmp = ab.test_tmp_path(b.w.cfg, b.root, "w1")
    assert cx["write"] == [str(tmp.resolve())]
    assert write_rows(ab.sandbox_prefix(cx, b.ws)) == cx["write"]
    # extra_write_paths stay refused: the test tmp is the only grant
    b.cx.write_config(lambda c: c["runtime"].update(extra_write_paths=["data"]))
    with pytest.raises(SystemExit, match="extra_write_paths"):
        ab.resolve_test_runner(b.w.cfg, b.root, b.ws, "w1", os.environ)


def test_runner_refuses_a_base_holding_the_codex_scratch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    cfg = {**b.w.cfg, "test_tmp_dir": ".tmp/worktrees"}  # bypasses the load check on purpose
    with pytest.raises(SystemExit, match="overlaps the Codex scratch root"):
        ab.resolve_test_runner(cfg, b.root, b.ws, "w1", os.environ)


# (c) -----------------------------------------------------------------------------------------------------------
def test_override_is_honoured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = AW.write_config(tmp_path / "good.json", lambda d: d["agy"].update(test_tmp_dir="tt/x"))
    cfg = ab.load_agy_config(path)
    assert cfg["test_tmp_dir"] == "tt/x"
    assert ab.test_tmp_path(cfg, tmp_path, "w1").parent.parent == tmp_path / "tt" / "x"


@pytest.mark.parametrize(
    ("value", "agy", "says"),
    [
        (None, {}, "exactly"),  # missing key
        ("D:/abs" if os.name == "nt" else "/abs", {}, "project-relative"),
        (".tmp/../at", {}, "plain components"),
        (".tmp/Worktrees/x", {}, "inside a worktree"),
        (".tmp/pm-state/at", {}, "overlaps the PM path .tmp/pm-state"),
        (".tmp", {}, "overlaps the PM path .tmp/pm-state"),
        (".tmp/probe/t", {"check_dir": ".tmp/probe"}, "overlaps the PM path .tmp/probe"),
        ("", {}, "project-relative"),
        (7, {}, "project-relative"),
    ],
)
def test_bad_values_are_refused(tmp_path: Path, value: Any, agy: dict[str, Any], says: str) -> None:
    def mutate(d: dict[str, Any]) -> None:
        d["agy"].update(agy)
        if value is None:
            del d["agy"]["test_tmp_dir"]
        else:
            d["agy"]["test_tmp_dir"] = value

    path = AW.write_config(tmp_path / "bad.json", mutate)
    with pytest.raises(SystemExit, match=says):
        ab.load_agy_config(path)


# (d) -----------------------------------------------------------------------------------------------------------
def test_unmarked_or_foreign_folders_are_refused_and_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    tmp = ab.test_tmp_path(b.w.cfg, b.root, "w1")
    job, base = tmp.parent, tmp.parent.parent
    base.mkdir(parents=True)  # unmarked base
    with pytest.raises(SystemExit, match="not created by this host"):
        ab.prepare_test_tmp(b.w.cfg, b.root, b.ws, "w1")
    assert list(base.iterdir()) == []
    (base / ab.TEST_TMP_ROOT_MARKER).write_text(json.dumps({"owner": "root"}), encoding="utf-8")
    job.mkdir()
    (job / ab.TEST_TMP_JOB_MARKER).write_text(
        json.dumps({"owner": "agy-test-other"}), encoding="utf-8"
    )
    (job / "keep.txt").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit, match="not this runner's"):
        ab.prepare_test_tmp(b.w.cfg, b.root, b.ws, "w1")
    left = cw.agy_clean_test_tmp(tmp, "w1", None)
    assert left and "not removed" in left[0]
    assert (job / "keep.txt").is_file() and not tmp.exists()


def test_junctions_are_refused_never_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("x", encoding="utf-8")
    tmp = ab.test_tmp_path(b.w.cfg, b.root, "w1")
    tmp.parent.parent.parent.mkdir(parents=True, exist_ok=True)
    TB.make_junction(tmp.parent.parent, outside)  # the base itself is a link
    with pytest.raises(SystemExit, match="link"):
        ab.prepare_test_tmp(b.w.cfg, b.root, b.ws, "w1")
    assert sorted(p.name for p in outside.iterdir()) == ["keep.txt"]
    assert "not removed" in cw.agy_clean_test_tmp(tmp, "w1", None)[0]
    assert sorted(p.name for p in outside.iterdir()) == ["keep.txt"]


def test_a_relinked_leaf_is_reported_and_not_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    tmp = ab.prepare_test_tmp(b.w.cfg, b.root, b.ws, "w1")
    ident = ab._identity(tmp)
    assert ident is not None and tmp.is_dir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("x", encoding="utf-8")
    # the original leaf is moved aside, not removed: POSIX file systems reuse a freed inode, so a folder made at the
    # same path later could get the old (device, inode) identity back (CI 47669363612, ubuntu); keeping the original
    # alive makes "a different folder" mean a different identity on every platform
    tmp.rename(tmp_path / "original-leaf")
    TB.make_junction(tmp, outside)
    with pytest.raises(SystemExit, match="link"):
        ab.prepare_test_tmp(b.w.cfg, b.root, b.ws, "w1")
    left = cw.agy_clean_test_tmp(tmp, "w1", ident)
    assert left and "relinked or replaced" in left[0]
    assert (outside / "keep.txt").is_file() and os.path.lexists(tmp)
    # a plain folder that replaced the leaf since the run is left too
    cw.remove_link(tmp)
    tmp.mkdir()
    assert "relinked or replaced" in cw.agy_clean_test_tmp(tmp, "w1", ident)[0]
    assert tmp.is_dir()


# (e) -----------------------------------------------------------------------------------------------------------
def test_cycle_uses_the_short_tmp_and_removes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    tmp = ab.test_tmp_path(b.w.cfg, b.root, "w1")
    assert b.turn() == 0, b.problems()
    env = b.runs[0]["env"]
    assert env["TEMP"] == env["TMP"] == env["TMPDIR"] == str(tmp.resolve())
    assert write_rows(b.runs[0]["argv"]) == [str(tmp.resolve())]
    # the sandbox cleanup emptied this folder, the host removed it and its runner folder; the marked base stays
    assert str(tmp.resolve()) in b.scratch_runs[0]
    assert not os.path.lexists(tmp.parent)
    assert (tmp.parent.parent / ab.TEST_TMP_ROOT_MARKER).is_file()


def test_retire_removes_the_runner_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    b = TB.Build(tmp_path, monkeypatch)
    tmp = ab.prepare_test_tmp(b.w.cfg, b.root, b.ws, "w1")
    (tmp / "sub").mkdir()
    (tmp / "sub" / "f.txt").write_text("x", encoding="utf-8")
    assert cw.agy_retire_cleanup({**b.w.entry}, False, "w1") == []
    assert not os.path.lexists(tmp.parent) and tmp.parent.parent.is_dir()


# (f) -----------------------------------------------------------------------------------------------------------
def test_digest_is_one_across_names_and_follows_the_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = TB.Build(tmp_path, monkeypatch)

    def digest(cfg: dict[str, Any], name: str) -> str:
        cx = ab.resolve_test_runner(cfg, b.root, b.ws, name, os.environ)
        launch = ab.launch_form(cfg, b.root, cx, b.ws)
        return str(ab.policy_sha256(cfg, b.root, b.w.entry, cx, launch, os.environ, name))

    first = digest(b.w.cfg, "w1")
    assert first == digest(b.w.cfg, ab.GATE_NAME) == digest(b.w.cfg, "another-worker")
    assert ab.test_tmp_path(b.w.cfg, b.root, "w1") != ab.test_tmp_path(
        b.w.cfg, b.root, "another-worker"
    )
    assert first != digest({**b.w.cfg, "test_tmp_dir": ".tmp/at2"}, "w1")
