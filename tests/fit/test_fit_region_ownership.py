"""T-FITREC-TESTS and T-FLAKE-FIT: a fit test never builds on the live generated region of the dev fitted file.

The live `configs/curation.dev.fitted.yaml` changes with every real fit (values, evidence, `fitted.records`) and is rewritten
in place while a fit runs. Reading it makes a test depend on the state of the working tree at that moment: after each real
fit the tests that extended it broke (2026-11-13, three times), and once six of them failed while a fit wrote the root's
overlay and evidence. So the `configs` fixture hands out a copy with the region removed, and the one test that must read the
region of the committed file takes `live_configs`. This module pins that: only that test takes `live_configs`, and no test
that takes it writes an overlay or declares a block.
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
# the tests that may read the live generated region: the committed file itself
LIVE_READERS = {
    "test_fit_profile.py::test_the_committed_dev_fitted_file_loads_and_cites_evidence_that_exists"
}


def writes_overlay_directly(node: ast.FunctionDef) -> bool:
    """A `.write_text`/`.write_bytes` call on a path built from the dev fitted file name (T-P3-BATCH)."""
    return any(
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr in {"write_text", "write_bytes"}
        and any(
            isinstance(part, ast.Constant) and part.value == "curation.dev.fitted.yaml"
            for part in ast.walk(call.func.value)
        )
        for call in ast.walk(node)
    )


def takers(directory: Path, fixture: str) -> list[tuple[str, str, bool]]:
    """(`file::test`, source, writes the overlay directly) of every test function that takes `fixture`."""
    found: list[tuple[str, str, bool]] = []
    for path in sorted(directory.glob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                if fixture in [a.arg for a in node.args.args]:
                    segment = ast.get_source_segment(source, node) or ""
                    found.append((f"{path.name}::{node.name}", segment, writes_overlay_directly(node)))
    return found


def offenders(directory: Path) -> list[str]:
    """Tests that take `live_configs` without being the committed-file test, or that write through it."""
    return [
        name
        for name, source, direct in takers(directory, "live_configs")
        if name not in LIVE_READERS or WRITES.search(source) or direct
    ]


def test_only_the_committed_file_test_reads_the_live_generated_region() -> None:
    here = Path(__file__).parent
    assert offenders(here) == []
    assert {name for name, _, _ in takers(here, "live_configs")} == LIVE_READERS  # and it still exists


def test_the_configs_fixture_carries_no_generated_region(configs: Path) -> None:
    text = (configs / "curation.dev.fitted.yaml").read_text(encoding="utf-8")
    assert MARKER in text and not text.split(MARKER, 1)[1].strip()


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


@pytest.mark.parametrize("write", [True, False])
def test_the_check_finds_a_direct_overlay_write_even_in_the_allowed_reader(
    tmp_path: Path, write: bool
) -> None:
    (name,) = LIVE_READERS
    file, test = name.split("::")
    body = "(live_configs / 'curation.dev.fitted.yaml').write_text('changed')" if write else "pass"
    (tmp_path / file).write_text(f"def {test}(live_configs):\n    {body}\n", encoding="utf-8")
    # the allowed reader is reported only when it writes the live overlay directly (control: it does not)
    assert offenders(tmp_path) == ([name] if write else [])


@pytest.mark.parametrize(
    "call",
    [
        "write_overlay(o, project, [], [])",
        "run_fit(store, config, settings, ids, project_root=project, run_id='r', overlay=o)",
        "main(args(project, 'configs/p.yaml'))",
        "local(live_configs, 'fitted: {origin: dev}')",
        "fitted_profile(live_configs)",
        "_first_run(project, live_configs, monkeypatch)",
        "populate(project, live_configs)",
        "agent_run(project, live_configs, monkeypatch, False, 'r')",
        "local_profile(live_configs, 'dev.yaml')",
    ],
)
def test_the_check_finds_a_test_that_would_break_after_the_next_real_fit(tmp_path: Path, call: str) -> None:
    (tmp_path / "test_x.py").write_text(
        f"def test_a(project, live_configs):\n    {call}\n\n"
        f"def test_c(project, configs):\n    {call}\n\n"
        "def test_d(project, live_configs):\n    assert load(project, 'configs/curation.dev.fitted.yaml')\n",
        encoding="utf-8",
    )
    # a reader of the live copy that is not the committed-file test is refused too; a `configs` test is never reported
    assert offenders(tmp_path) == ["test_x.py::test_a", "test_x.py::test_d"]
