"""T-FITHDR: the hand-written header of a fitted file holds no key under a section a fit writes.

The generated region sits in the same file, and a YAML mapping cannot hold one top-level key twice, so a header with
`router: {precision_target: ...}` blocks every router value the fit adopts. The set of sections is derived from the main
example's `fit_from_gt` and `fit_from_audit` sentinels, never listed, so a new fitted key adds its section by itself.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from test_fit_merge import ROUTER, _fit, _subset
from test_fit_run import fitted_results

from curation.fit import FitError
from curation.fit.overlay import MARKER, check_overlay, fit_written_sections

PARENT = "curation.dev.siglip.example.yaml"


def test_the_sections_come_from_the_sentinels_and_cover_every_family_a_fit_writes(
    project: Path, unfitted: Path
) -> None:
    sections = fit_written_sections(unfitted / "curation.dev.fitted.yaml", project)
    assert {"router", "dedup", "filters", "concepts", "decision", "vlm"} <= sections
    assert "fit" not in sections and "ground_truth" not in sections  # the header's own sections stay free
    # every key a fit result carries here lies in a derived section (a new fitted family would fail this first)
    written = {k for r in [*fitted_results(project), ROUTER] for k in r.values}
    assert {k.split(".")[0] for k in written} <= sections


def test_every_committed_fitted_file_has_a_header_outside_those_sections(
    project: Path, configs: Path
) -> None:
    # the copy under `project` (header only): the check never reads a tree a fit may be rewriting
    files = [p for p in sorted(configs.glob("*.yaml")) if MARKER in p.read_text(encoding="utf-8")]
    assert files, "the dev fitted file carries the marker"
    for path in files:
        header = yaml.safe_load(path.read_text(encoding="utf-8").split(MARKER, 1)[0]) or {}
        assert not set(header) & fit_written_sections(path, project), (
            f"{path.name}: move the key to its parent"
        )


def test_production_fit_example_allows_an_empty_fit(project: Path, configs: Path) -> None:
    overlay = configs / "curation.production.fitted.example.yaml"
    check_overlay(overlay, project, [], [], origin="production")


def test_a_header_key_under_any_written_section_is_refused_naming_the_key_and_the_parent(
    project: Path, unfitted: Path
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    original = overlay.read_text(encoding="utf-8")
    head, tail = original.split(MARKER, 1)
    for section in sorted(fit_written_sections(overlay, project)):
        overlay.write_text(f"{head}\n{section}:\n  probe_key: 1\n\n{MARKER}{tail}", encoding="utf-8")
        with pytest.raises(FitError) as info:
            check_overlay(overlay, project, _subset(fitted_results(project), "technical"), ["evidence/x.md"])
        text = str(info.value)
        assert f"{section}.probe_key" in text and PARENT in text, text  # whatever this run adopts


def test_the_router_fit_is_refused_before_any_write_by_a_header_that_has_router(
    project: Path, unfitted: Path
) -> None:
    overlay = unfitted / "curation.dev.fitted.yaml"
    head, tail = overlay.read_text(encoding="utf-8").split(MARKER, 1)
    overlay.write_text(f"{head}\nrouter:\n  precision_target: 0.99\n\n{MARKER}{tail}", encoding="utf-8")
    before = overlay.read_bytes()
    with pytest.raises(FitError, match=r"router\.precision_target"):
        _fit(overlay, project, "r-3", [ROUTER], ["sc-c"])
    assert overlay.read_bytes() == before
    assert not (project / "evidence" / "fit" / "r-3").exists()  # the record is not even written
