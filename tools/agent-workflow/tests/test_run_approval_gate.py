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
from aw_helpers import load_scratch_dirs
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
    monkeypatch.setattr(gate, "resolve_values", lambda root, profile: current["v"])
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
