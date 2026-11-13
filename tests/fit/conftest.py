"""pytest entry point of the fit tests: derandomized Hypothesis profile and a short temporary project root."""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings
from tracked_copy import copy_tracked

from curation.fit.overlay import MARKER

settings.register_profile(
    "ci",
    derandomize=True,
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
settings.register_profile(
    "explore",
    derandomize=False,
    max_examples=500,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
settings.load_profile("ci")


REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def configs(project: Path) -> Path:
    """A copy of the repository's profiles under the temporary project (the real files are never written)."""
    # Git-listed files only (never an ignored local file); `contracts/schemas`: the loader reads the role schema;
    # `evidence`: the committed evidence an overlay cites must exist beside the profile
    copy_tracked(REPO, project, ("configs", "contracts/schemas", "evidence"))
    return project / "configs"


@pytest.fixture
def unfitted(configs: Path) -> Path:
    """`configs` with the copied dev-fitted file reduced to its hand-written header (the region below MARKER, which the fit
    mode writes, is removed). A test about the `fitted` block or about the case where no fit has run builds its own block
    from this, so it holds with or without real fitted values in the repository (the live file is never written)."""
    overlay = configs / "curation.dev.fitted.yaml"
    header = overlay.read_text(encoding="utf-8").split(MARKER, 1)[0]
    assert "\nfitted:" not in header, "the hand-written header must not carry a fitted block"
    with open(overlay, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(header.rstrip("\n") + "\n\n" + MARKER + "\n")  # the file as it was before any fit ran
    return configs


@pytest.fixture
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary project root with a short path (Windows refuses keys whose full path passes 259 characters)."""
    root = tmp_path_factory.mktemp("f") / "p"
    root.mkdir()
    return root
