"""pytest entry point of the fit tests: derandomized Hypothesis profile and a short temporary project root."""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings
from tracked_copy import copy_tracked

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
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary project root with a short path (Windows refuses keys whose full path passes 259 characters)."""
    root = tmp_path_factory.mktemp("f") / "p"
    root.mkdir()
    return root
