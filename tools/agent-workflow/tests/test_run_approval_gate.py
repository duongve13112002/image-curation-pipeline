"""Tests for run_approval_gate.py: flatten/diff/approval logic, the CLI, and a fixture project with its own binding."""

from __future__ import annotations

import importlib
import importlib.util
import json
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from aw_helpers import load_scratch_dirs, make_link
from hypothesis import given
from hypothesis import strategies as st

TOOLS = Path(__file__).resolve().parents[1]
REPO = TOOLS.parents[1]


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "run_approval_gate_t", TOOLS / "run_approval_gate.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_approval_gate_t"] = module
    spec.loader.exec_module(module)
    return module


gate = load()
BASE: dict[str, Any] = {
    "vlm": {"route": "a", "n": 3, "models": ["x", "y"]},
    "device": "cuda:0",
    "e": {},
}


@pytest.fixture
def area() -> Iterator[Path]:
    """A scratch directory inside the project root (the gate refuses manifests outside it)."""
    parent = REPO / ".tmp" / "approval-gate-tests"
    parent.mkdir(parents=True, exist_ok=True)
    path = load_scratch_dirs().make_scratch_dir(parent, project_root=REPO)
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def values(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The 'resolved profile' the CLI sees; tests change it between record and check."""
    current = {"v": gate.flatten(BASE)}
    monkeypatch.setattr(gate, "resolve_values", lambda root, profile, worktree=None: current["v"])
    return current


def cli(area: Path, *args: str) -> int:
    return gate.main(["--project-root", str(REPO), "--approvals-dir", str(area), *args])


def record(area: Path, run: str = "r1") -> int:
    return cli(
        area, "record", "--run", run, "--profile", "p.yaml", "--approved-by", "2026-10-29 ok"
    )


def test_flatten_uses_escaped_json_pointers_and_keeps_lists_whole() -> None:
    flat = gate.flatten({"a/b": {"c~d": 1}, "l": [1, {"x": 2}], "e": {}, "n": None})
    assert flat == {"/a~1b/c~0d": 1, "/l": [1, {"x": 2}], "/e": {}, "/n": None}
    assert gate.flatten(5) == {"/": 5}


def test_unchanged_profile_passes(area: Path, values, capsys) -> None:
    assert record(area) == 0
    assert cli(area, "check", "--run", "r1", "--profile", "p.yaml") == 0
    assert "0 difference(s)" in capsys.readouterr().out


def test_an_unlisted_change_is_refused_and_named(area: Path, values, capsys) -> None:
    record(area)
    values["v"] = {**values["v"], "/vlm/n": 4}
    assert cli(area, "check", "--run", "r1", "--profile", "p.yaml") == 1
    out = capsys.readouterr().out
    assert "REFUSED changed /vlm/n: approved 3, now 4" in out


def test_added_and_removed_keys_are_refused(area: Path, values, capsys) -> None:
    record(area)
    changed = dict(values["v"])
    del changed["/device"]
    changed["/new"] = True
    values["v"] = changed
    assert cli(area, "check", "--run", "r1", "--profile", "p.yaml") == 1
    out = capsys.readouterr().out
    assert "REFUSED removed /device" in out and "REFUSED added /new" in out


def test_listing_the_exact_change_passes_and_a_different_value_does_not(area: Path, values) -> None:
    record(area)
    values["v"] = {**values["v"], "/vlm/n": 4}
    ok = ("approve", "--run", "r1", "--key", "/vlm/n", "--source", "2026-10-29 user: n=4")
    assert cli(area, *ok, "--to", "4") == 0
    assert cli(area, "check", "--run", "r1", "--profile", "p.yaml") == 0
    assert cli(area, *ok, "--to", "5") == 0  # replaces the entry: approved 5, profile says 4
    assert cli(area, "check", "--run", "r1", "--profile", "p.yaml") == 1


def test_removal_needs_a_removal_approval(area: Path, values) -> None:
    record(area)
    values["v"] = {k: v for k, v in values["v"].items() if k != "/device"}
    assert (
        cli(area, "approve", "--run", "r1", "--key", "/device", "--to", "null", "--source", "s")
        == 0
    )
    assert cli(area, "check", "--run", "r1", "--profile", "p.yaml") == 1
    assert (
        cli(area, "approve", "--run", "r1", "--key", "/device", "--removed", "--source", "s") == 0
    )
    assert cli(area, "check", "--run", "r1", "--profile", "p.yaml") == 0


def test_an_approval_without_a_source_is_not_an_approval(area: Path, values) -> None:
    record(area)
    values["v"] = {**values["v"], "/vlm/n": 4}
    path = area / "r1.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["approved_changes"] = [{"key": "/vlm/n", "to": 4, "source": "  "}]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert cli(area, "check", "--run", "r1", "--profile", "p.yaml") == 1
    assert cli(area, "approve", "--run", "r1", "--key", "/vlm/n", "--to", "4", "--source", " ") == 2


def test_missing_wrong_or_broken_manifests_refuse(area: Path, values, capsys) -> None:
    assert cli(area, "check", "--run", "none", "--profile", "p.yaml") == 1
    assert "no approval manifest" in capsys.readouterr().err
    record(area)
    assert cli(area, "check", "--run", "r1", "--profile", "other.yaml") == 1
    (area / "r1.json").write_text("{not json", encoding="utf-8")
    assert cli(area, "check", "--run", "r1", "--profile", "p.yaml") == 1
    (area / "r1.json").write_text(json.dumps({"schema": "x"}), encoding="utf-8")
    assert cli(area, "check", "--run", "r1", "--profile", "p.yaml") == 1


SPELLED = "configs/evaluation/x.yaml"


def test_every_spelling_of_the_profile_path_is_one_profile(area: Path, values) -> None:
    """A2 (review rev-mem-1): `/` versus `\\` (PowerShell tab completion) must not refuse a recorded profile."""
    assert cli(area, "record", "--run", "r1", "--profile", SPELLED, "--approved-by", "ok") == 0
    assert json.loads((area / "r1.json").read_text(encoding="utf-8"))["profile"] == SPELLED
    absolute = REPO / "configs" / "evaluation" / "x.yaml"
    for spelling in (
        "configs\\evaluation\\x.yaml",
        "./configs/evaluation/x.yaml",
        "configs//evaluation/x.yaml",
        "configs/evaluation/../evaluation/x.yaml",
        " configs/evaluation/x.yaml ",
        str(absolute),
        absolute.as_posix(),
    ):
        assert cli(area, "check", "--run", "r1", "--profile", spelling) == 0, spelling
    assert cli(area, "check", "--run", "r1", "--profile", "configs/evaluation/y.yaml") == 1


def test_a_backslash_spelling_recorded_by_the_old_gate_still_matches() -> None:
    manifest = {"profile": "configs\\evaluation\\x.yaml", "values": {}, "approved_changes": []}
    assert gate.check(manifest, SPELLED, {})[0] == 0
    assert gate.check({**manifest, "profile": SPELLED}, "configs\\evaluation\\x.yaml", {})[0] == 0
    assert gate.check({**manifest, "profile": 5}, SPELLED, {})[0] == 1
    assert gate.check({**manifest, "profile": None}, SPELLED, {})[0] == 1


def test_a_profile_outside_the_project_root_is_a_gate_error(area: Path, values) -> None:
    elsewhere = Path(REPO.anchor) / "elsewhere" / "x.yaml"
    for profile in ("../x.yaml", "configs/../../x.yaml", str(elsewhere), elsewhere.as_posix(), " "):
        code = cli(area, "record", "--run", "o", "--profile", profile, "--approved-by", "ok")
        assert code == 2, profile


def test_record_does_not_overwrite_without_replace(area: Path, values) -> None:
    assert record(area) == 0
    assert record(area) == 2
    assert (
        cli(area, "record", "--run", "r1", "--profile", "p.yaml", "--approved-by", "x", "--replace")
        == 0
    )


def test_bad_arguments_and_paths_are_gate_errors_not_tracebacks(
    area: Path, values, tmp_path: Path
) -> None:
    assert record(area, run="../x") == 2
    assert cli(area, "record", "--run", "r", "--profile", "p", "--approved-by", " ") == 2
    outside = ["--project-root", str(REPO), "--approvals-dir", str(tmp_path / "out")]
    if not tmp_path.resolve().is_relative_to(REPO.resolve()):
        assert gate.main([*outside, "check", "--run", "r", "--profile", "p"]) == 2
    record(area)
    assert cli(area, "approve", "--run", "r1", "--key", "/a", "--to", "{bad", "--source", "s") == 2


# ---- binding-dependent behaviour (T-TOOL-4 C6): every test builds its own project root and runtime module ----
# Nothing below reads the live `.agents/project.json`, the live profile or `src/curation`: the binding, the loader
# and the profile belong to a temporary project, and the loaders are labelled test doubles.
PROJECT_JSON = {
    "schema_version": 1,
    "project": {"name": "gate-fixture", "summary": "fixture project of the approval gate tests"},
    "python": {
        "min_version": "3.11",
        "venv_dir": ".venv",
        "src_dir": "src",
        "package": "fixture_pkg",
        "runtime_config_module": "fixture_runtime",
        "runtime_config_loader": "load_runtime_settings",
    },
    "git": {"default_branch": "main", "integration_branch": "main"},
    "agents": {
        "claude": {"enabled": True, "cli": "claude"},
        "codex": {"enabled": True, "cli": "codex"},
        "antigravity": {"enabled": False, "cli": "agy"},
    },
    "foreign_bindings": [],
    "foreign_scan_exclude": [],
}
GOOD_LOADER = '''
class _Settings:
    def __init__(self, values):
        self._values = values

    def model_dump(self, mode="json"):
        return dict(self._values)


class _Resolved:
    def __init__(self, values):
        self.settings = _Settings(values)


STATE = {"n": 3}


def load_runtime_settings(profile, root):
    """Labelled double of a project's profile loader: the interface the gate calls."""
    if str(profile).endswith("broken.yaml"):
        raise ValueError("labelled double: the profile does not load")
    return _Resolved({"vlm": {"n": STATE["n"], "models": ["a", "b"]}, "device": "cuda:0"})
'''
# The shape of the project's real `curation.profile.load_profile`: `project_root` by keyword only, a result
# without `.settings` (the D7 mismatch). A labelled double, never the project's code.
MISFIT_LOADER = """
class _Config:
    values = {"vlm": {"n": 3}}


def load_runtime_settings(path, *, project_root, mode=None):
    return _Config()
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A temporary project root with its own binding and runtime module; the gate imports from its `src`."""
    root = tmp_path / "proj"
    (root / ".agents").mkdir(parents=True)
    (root / "src").mkdir()
    (root / "configs").mkdir()
    (root / "configs" / "p.yaml").write_text("x: 1\n", encoding="utf-8")
    (root / "configs" / "broken.yaml").write_text("x: 1\n", encoding="utf-8")
    (root / "src" / "fixture_runtime.py").write_text(GOOD_LOADER, encoding="utf-8")
    bind(root)
    monkeypatch.setattr(sys, "path", list(sys.path))  # the gate puts the project's src on sys.path
    sys.modules.pop("fixture_runtime", None)
    yield root
    sys.modules.pop("fixture_runtime", None)


def bind(
    root: Path, module: str | None = "fixture_runtime", loader: str = "load_runtime_settings"
) -> None:
    data = json.loads(json.dumps(PROJECT_JSON))
    data["python"]["runtime_config_module"] = module
    data["python"]["runtime_config_loader"] = loader
    (root / ".agents" / "project.json").write_text(json.dumps(data), encoding="utf-8")


def gate_cli(root: Path, *args: str) -> int:
    return gate.main(
        ["--project-root", str(root), "--approvals-dir", str(root / "approvals"), *args]
    )


def gate_record(root: Path, run: str = "r", profile: str = "configs/p.yaml") -> int:
    return gate_cli(root, "record", "--run", run, "--profile", profile, "--approved-by", "t")


def test_the_gate_reads_only_the_binding_of_the_root_it_is_given(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C6: these tests never depend on this checkout's `.agents/project.json`: every binding read names the
    temporary project's root."""
    roots: list[Path | None] = []
    real = gate.project_config.load

    def spy(root: Path | None = None) -> Any:
        roots.append(root)
        return real(root)

    monkeypatch.setattr(gate.project_config, "load", spy)
    assert gate_record(project) == 0
    assert roots and all(r is not None and Path(r).resolve() == project.resolve() for r in roots)


def test_a_bound_loader_records_and_checks_clean(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert gate_record(project) == 0
    assert gate_cli(project, "check", "--run", "r", "--profile", "configs/p.yaml") == 0
    data = json.loads((project / "approvals" / "r.json").read_text(encoding="utf-8"))
    assert data["values"] == {"/device": "cuda:0", "/vlm/models": ["a", "b"], "/vlm/n": 3}
    # a hand-edit of one stored value (as if the profile had been changed) is refused and named
    data["values"]["/vlm/n"] = 4
    (project / "approvals" / "r.json").write_text(json.dumps(data), encoding="utf-8")
    assert gate_cli(project, "check", "--run", "r", "--profile", "configs/p.yaml") == 1
    assert "/vlm/n" in capsys.readouterr().out


def test_a_changed_profile_value_is_refused_until_it_is_approved(project: Path) -> None:
    assert gate_record(project) == 0
    module = importlib.import_module("fixture_runtime")
    module.STATE["n"] = 9  # the profile changed after the approval
    assert gate_cli(project, "check", "--run", "r", "--profile", "configs/p.yaml") == 1
    assert (
        gate_cli(
            project,
            "approve",
            "--run",
            "r",
            "--key",
            "/vlm/n",
            "--to",
            "9",
            "--source",
            "user said so",
        )
        == 0
    )
    assert gate_cli(project, "check", "--run", "r", "--profile", "configs/p.yaml") == 0


def test_an_unbound_runtime_module_is_a_clear_setup_error(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Before the project has code the binding names no runtime module: refuse with a setup message, write nothing."""
    bind(project, module=None)
    assert gate_record(project) == 2
    assert "python.runtime_config_module" in capsys.readouterr().err
    assert not (project / "approvals" / "r.json").exists()


def test_a_malformed_binding_is_a_gate_error_not_a_traceback(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / ".agents" / "project.json").write_text("{not json", encoding="utf-8")
    assert gate_record(project) == 2
    assert "project binding" in capsys.readouterr().err


def test_an_unloadable_profile_is_exit_2(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gate_record(project, profile="configs/broken.yaml") == 2
    assert "does not load" in capsys.readouterr().err
    assert not (project / "approvals" / "r.json").exists()


def test_a_loader_that_is_not_importable_is_exit_2(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bind(project, loader="no_such_loader")
    assert gate_record(project) == 2
    assert "is not importable" in capsys.readouterr().err


def test_a_loader_of_the_wrong_signature_stays_refused(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """D7: a loader that takes `project_root` by keyword and returns no `.settings` (the project's real
    `load_profile` shape) must never make `record` pass: exit 2, nothing written."""
    (project / "src" / "fixture_runtime.py").write_text(MISFIT_LOADER, encoding="utf-8")
    assert gate_record(project) == 2
    assert "does not load" in capsys.readouterr().err
    assert not (project / "approvals" / "r.json").exists()


# ---- branch worktrees (T-GATEFIX, decision 540): `--worktree` imports the branch's source in a child ----
# A strict loader double refuses a profile key its source does not know, like the project's schema; the root
# source knows `x`, the branch source also knows `new_key`. `TREE` names the source a value came from.
STRICT_LOADER_BODY = '''
from pathlib import Path


class _Settings:
    def __init__(self, values):
        self._values = values

    def model_dump(self, mode="json"):
        return dict(self._values)


class _Resolved:
    def __init__(self, values):
        self.settings = _Settings(values)


def load_runtime_settings(profile, root):
    """Labelled double of a strict profile loader; it also chatters on stdout."""
    print("labelled double: chatter on stdout")
    values = {}
    for line in (Path(root) / profile).read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition(":")
        if key.strip() not in KNOWN:
            raise ValueError(f"labelled double: unknown key {key.strip()}")
        values[key.strip()] = int(value)
    return _Resolved({"tree": TREE, **values})
'''
WT = ".tmp/worktrees/b"
BRANCH_PROFILE = f"{WT}/configs/new.yaml"


def strict_loader(tree: str, known: list[str]) -> str:
    return f"KNOWN = {known!r}\nTREE = {tree!r}\n" + STRICT_LOADER_BODY


def make_tree(path: Path, source: str | None) -> Path:
    (path / "configs").mkdir(parents=True)
    if source is not None:
        (path / "src").mkdir()
        (path / "src" / "fixture_runtime.py").write_text(source, encoding="utf-8")
    return path


@pytest.fixture
def branch(project: Path) -> Path:
    """The fixture project with a strict root loader and a branch worktree under `.tmp/worktrees/b`."""
    (project / "src" / "fixture_runtime.py").write_text(
        strict_loader("root", ["x"]), encoding="utf-8"
    )
    tree = make_tree(project / WT, strict_loader("branch", ["x", "new_key"]))
    (tree / "configs" / "new.yaml").write_text("x: 1\nnew_key: 2\n", encoding="utf-8")
    return project


def wt_record(root: Path, worktree: str, profile: str = BRANCH_PROFILE) -> int:
    return gate_cli(
        root,
        "--worktree",
        worktree,
        "record",
        "--run",
        "b",
        "--profile",
        profile,
        "--approved-by",
        "t",
    )


def manifest_values(root: Path, run: str = "b") -> dict[str, Any]:
    data = json.loads((root / "approvals" / f"{run}.json").read_text(encoding="utf-8"))
    values: dict[str, Any] = data["values"]
    return values


def test_a_branch_only_key_does_not_load_from_the_root_source(
    branch: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The 26/11 T-032 failure: without `--worktree` the root source refuses the branch profile."""
    assert gate_record(branch, run="b", profile=BRANCH_PROFILE) == 2
    assert "unknown key new_key" in capsys.readouterr().err


def test_the_worktree_option_records_and_checks_with_the_branch_source(
    branch: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert wt_record(branch, WT) == 0
    assert manifest_values(branch) == {"/tree": "branch", "/x": 1, "/new_key": 2}
    check = ("check", "--run", "b", "--profile", BRANCH_PROFILE)
    assert gate_cli(branch, "--worktree", WT, *check) == 0
    assert gate_cli(branch, "--worktree", str(branch / WT), *check) == 0  # absolute spelling
    # the same refusal rules: a changed branch value is refused until approved
    (branch / WT / "configs" / "new.yaml").write_text("x: 1\nnew_key: 3\n", encoding="utf-8")
    capsys.readouterr()
    assert gate_cli(branch, "--worktree", WT, *check) == 1
    assert "REFUSED changed /new_key: approved 2, now 3" in capsys.readouterr().out
    # without the option the root source is asked, and it still refuses the branch-only key
    assert gate_cli(branch, *check) == 2


def test_a_root_module_already_imported_does_not_leak_into_the_branch_check(branch: Path) -> None:
    sys.path.insert(0, str(branch / "src"))  # sys.path is the fixture's copy
    module = importlib.import_module("fixture_runtime")
    assert module.TREE == "root"
    assert wt_record(branch, WT) == 0
    assert manifest_values(branch)["/tree"] == "branch"
    assert sys.modules["fixture_runtime"] is module  # the caller's process is untouched


def test_load_flat_refuses_a_module_imported_from_another_tree(branch: Path) -> None:
    sys.path.insert(0, str(branch / "src"))
    importlib.import_module("fixture_runtime")
    with pytest.raises(gate.GateError, match="not from"):
        gate.load_flat(branch, "configs/p.yaml", branch / WT / "src")


def test_a_worktree_outside_the_project_root_is_refused(
    branch: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    make_tree(tmp_path / "other", strict_loader("other", ["x", "new_key"]))
    for text in (str(tmp_path / "other"), "../other", (tmp_path / "other").as_posix()):
        assert wt_record(branch, text, profile="configs/p.yaml") == 2, text
        assert "outside the project root" in capsys.readouterr().err
    link = branch / ".tmp" / "worktrees" / "link"
    try:
        link.symlink_to(tmp_path / "other", target_is_directory=True)
    except OSError:
        pass  # no symlink privilege (Windows without developer mode): the spellings above still ran
    else:
        assert wt_record(branch, ".tmp/worktrees/link", profile="configs/p.yaml") == 2
        assert "outside the project root" in capsys.readouterr().err
    assert not (branch / "approvals" / "b.json").exists()


def test_a_worktree_outside_the_root_is_refused_even_when_its_src_links_back_inside(
    branch: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The worktree itself must be inside the root, not only its resolved `src` (mutant m1 of turn 2)."""
    outside = tmp_path / "outside-tree"
    outside.mkdir()
    if not make_link(outside / "src", branch / "src"):
        pytest.skip("the platform refused a junction or symlink")
    assert wt_record(branch, str(outside), profile="configs/p.yaml") == 2
    assert "outside the project root" in capsys.readouterr().err
    assert not (branch / "approvals" / "b.json").exists()


def test_a_src_that_links_back_to_the_root_source_is_refused(
    branch: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A worktree inside the root whose `src` is a link to `<root>/src` would load the root code (review 2, P1)."""
    tree = branch / ".tmp" / "worktrees" / "linked"
    (tree / "configs").mkdir(parents=True)
    if not make_link(tree / "src", branch / "src"):
        pytest.skip("the platform refused a junction or symlink")
    assert wt_record(branch, ".tmp/worktrees/linked", profile="configs/p.yaml") == 2
    assert "source tree" in capsys.readouterr().err
    assert not (branch / "approvals" / "b.json").exists()


@pytest.mark.parametrize("spelling", ["", "  ", ".", "./", "src/..", "BRANCH_ROOT"])
def test_an_empty_or_root_worktree_is_refused(
    branch: Path, capsys: pytest.CaptureFixture[str], spelling: str
) -> None:
    """These all resolve to the project root: the root source is the default without the option."""
    text = str(branch) if spelling == "BRANCH_ROOT" else spelling
    assert wt_record(branch, text, profile="configs/p.yaml") == 2
    assert "not a checkout inside the project root" in capsys.readouterr().err
    assert not (branch / "approvals" / "b.json").exists()


@pytest.mark.parametrize(
    ("name", "source", "words"),
    [
        ("none", "missing", "does not exist"),
        ("nosrc", None, "has no src"),
        ("empty", "", "is not importable"),
        ("bad", "def broken(:\n", "is not importable"),
        ("file.txt", "file", "is not a directory"),
    ],
)
def test_a_missing_or_broken_tree_is_refused_without_falling_back(
    branch: Path, capsys: pytest.CaptureFixture[str], name: str, source: str | None, words: str
) -> None:
    """`configs/p.yaml` loads from the root source: exit 2 proves the gate never retried the root."""
    path = branch / ".tmp" / "worktrees" / name
    if source == "file":
        path.write_text("x", encoding="utf-8")
    elif source != "missing":
        make_tree(path, source)
        if source == "":
            (path / "src" / "fixture_runtime.py").unlink()
    assert gate_record(branch, run="root-ok", profile="configs/p.yaml") == 0  # the root would pass
    capsys.readouterr()
    assert wt_record(branch, f".tmp/worktrees/{name}", profile="configs/p.yaml") == 2
    err = capsys.readouterr().err
    assert words in err and name in err, err
    assert not (branch / "approvals" / "b.json").exists()


# ---- property tests (decision 130) ----
SEGMENT = st.text("abcXYZ09._-", min_size=1, max_size=6).filter(lambda s: s not in {".", ".."})


@given(st.lists(SEGMENT, min_size=1, max_size=5))
def test_property_slash_spelling_never_changes_the_canonical_profile(parts: list[str]) -> None:
    forward, backward = "/".join(parts), "\\".join(parts)
    assert gate.canonical_text(forward) == gate.canonical_text(backward)
    assert gate.canonical_text(gate.canonical_text(forward)) == gate.canonical_text(forward)
    assert gate.canonical_text("./" + forward) == gate.canonical_text(forward)


@given(st.lists(SEGMENT, min_size=1, max_size=5), st.lists(SEGMENT, min_size=1, max_size=5))
def test_property_different_profiles_stay_different(a: list[str], b: list[str]) -> None:
    same = [s.lower() for s in a] == [s.lower() for s in b]
    if gate.canonical_text("/".join(a)) == gate.canonical_text("/".join(b)):
        assert a == b or (same and sys.platform == "win32")


KEY = st.text(st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=6)
LEAF = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(-5, 5),
    st.text(max_size=4),
    st.lists(st.integers(), max_size=3),
)
TREE = st.recursive(LEAF, lambda kids: st.dictionaries(KEY, kids, max_size=4), max_leaves=12)


@given(TREE)
def test_property_flatten_is_deterministic_and_diff_with_itself_is_empty(tree: Any) -> None:
    flat = gate.flatten(tree)
    assert flat == gate.flatten(json.loads(json.dumps(tree)))
    assert gate.diff(flat, flat) == []


@given(TREE, TREE)
def test_property_listing_exactly_the_diff_approves_it_and_nothing_less_does(
    a: Any, b: Any
) -> None:
    old, new = gate.flatten(a), gate.flatten(b)
    rows = gate.diff(old, new)
    changes = [
        {"key": r.key, "to": gate.REMOVED if r.kind == "removed" else r.current, "source": "s"}
        for r in rows
    ]
    assert gate.unapproved(rows, changes) == []
    assert gate.unapproved(rows, []) == rows
    for index, row in enumerate(rows):
        partial = changes[:index] + changes[index + 1 :]
        assert gate.unapproved(rows, partial) == [row]


@given(TREE, TREE)
def test_property_diff_counts_are_symmetric(a: Any, b: Any) -> None:
    old, new = gate.flatten(a), gate.flatten(b)
    forward, backward = gate.diff(old, new), gate.diff(new, old)
    assert len(forward) == len(backward)
    assert {r.key for r in forward} == {r.key for r in backward}
    assert {r.key for r in forward if r.kind == "added"} == {
        r.key for r in backward if r.kind == "removed"
    }


@given(TREE, st.integers(-5, 5))
def test_property_an_approval_for_the_wrong_value_never_passes(a: Any, delta: int) -> None:
    old = gate.flatten(a)
    new = {**old, "/__probe__": 7}  # generated keys have at most 6 characters: no collision
    rows = gate.diff(old, new)
    wrong = [{"key": "/__probe__", "to": 7 + delta, "source": "s"}]
    assert (gate.unapproved(rows, wrong) == []) == (delta == 0)
