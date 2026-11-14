"""T-FITREC-TESTS: a fit test owns the fitted region it writes or declares; it never builds on the live dev fitted file.

The live `configs/curation.dev.fitted.yaml` changes with every real fit (values, evidence, now `fitted.records`). The
`configs` fixture is a copy of it, kept for the few tests that read the committed file on purpose; a test that runs the fit,
writes the overlay or declares its own `fitted` block takes the `unfitted` fixture, whose region is empty. The same lesson
broke the fit tests three times (2026-11-13), each time after a real fit; this check turns the next one into a failure at the
test that breaks the rule, not in a distant suite.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from test_fit_profile import local, put

from curation.fit.overlay import MARKER

# what makes a test a writer of the overlay or an author of a fitted block (helpers of the fit tests included)
WRITES = re.compile(
    r"write_overlay\(|run_fit\(|main\(args|fitted:\s*\{|fitted_profile\(|_first_run\(|populate\(|agent_run\(|local_profile\("
)


def offenders(directory: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(directory.glob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.FunctionDef) or not node.name.startswith("test_"):
                continue
            if "configs" not in [a.arg for a in node.args.args]:
                continue
            segment = ast.get_source_segment(source, node) or ""
            direct_write = any(
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr in {"write_text", "write_bytes"}
                and any(
                    isinstance(part, ast.Constant) and part.value == "curation.dev.fitted.yaml"
                    for part in ast.walk(call.func.value)
                )
                for call in ast.walk(node)
            )
            if WRITES.search(segment) or direct_write:
                found.append(f"{path.name}::{node.name}")
    return found


def test_no_fit_test_writes_or_declares_a_fitted_region_on_the_live_copy() -> None:
    assert offenders(Path(__file__).parent) == []


def test_a_child_block_is_refused_on_a_parent_that_holds_a_fitted_region(unfitted: Path) -> None:
    body = "fitted: {origin: dev, evidence: [evidence/fit/r1/fit_evidence.md], keys: [filters.min_side.flag_below]}\n"
    local(unfitted, body)  # control: the region is empty, the helper writes the profile
    overlay = unfitted / "curation.dev.fitted.yaml"
    overlay.write_text(
        overlay.read_text(encoding="utf-8") + "filters:\n  min_side: {flag_below: 256}\n", encoding="utf-8"
    )
    assert MARKER in overlay.read_text(encoding="utf-8")
    with pytest.raises(AssertionError, match="must use the `unfitted` fixture"):
        local(unfitted, body)
    local(unfitted, "status: ready\n")  # a child with no block of its own may extend any state of the file


def test_put_refuses_block_style_fitted_on_a_populated_overlay(unfitted: Path) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    overlay.write_text(overlay.read_text(encoding="utf-8") + "filters: {}\n", encoding="utf-8")
    with pytest.raises(AssertionError, match="must use the `unfitted` fixture"):
        put(unfitted, "child.yaml", "fitted:\n  origin: dev\n")


def test_the_check_finds_a_direct_overlay_write(tmp_path: Path) -> None:
    (tmp_path / "test_x.py").write_text(
        "def test_a(configs):\n    (configs / 'curation.dev.fitted.yaml').write_text('changed')\n",
        encoding="utf-8",
    )
    assert offenders(tmp_path) == ["test_x.py::test_a"]


@pytest.mark.parametrize(
    "call",
    [
        "write_overlay(o, project, [], [])",
        "run_fit(store, config, settings, ids, project_root=project, run_id='r', overlay=o)",
        "main(args(project, 'configs/p.yaml'))",
        "local(configs, 'fitted: {origin: dev}')",
        "fitted_profile(configs)",
        "_first_run(project, configs, monkeypatch)",
        "populate(project, configs)",
        "agent_run(project, configs, monkeypatch, False, 'r')",
        "local_profile(configs, 'dev.yaml')",
    ],
)
def test_the_check_finds_a_test_that_would_break_after_the_next_real_fit(tmp_path: Path, call: str) -> None:
    (tmp_path / "test_x.py").write_text(
        f"def test_a(project, configs):\n    {call}\n\n"
        f"def test_c(project, unfitted):\n    {call}\n\n"
        "def test_d(project, configs):\n    assert load(project, 'configs/curation.dev.fitted.yaml')\n",
        encoding="utf-8",
    )
    assert offenders(tmp_path) == [
        "test_x.py::test_a"
    ]  # the `unfitted` test and the reader of the live file are fine
