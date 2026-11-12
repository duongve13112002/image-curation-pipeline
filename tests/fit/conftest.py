"""pytest entry point of the fit tests: derandomized Hypothesis profile and a short temporary project root."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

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
    shutil.copytree(REPO / "configs", project / "configs")
    shutil.copytree(
        REPO / "contracts" / "schemas", project / "contracts" / "schemas"
    )  # the loader reads the role schema
    if (REPO / "evidence").is_dir():  # the committed evidence an overlay cites must exist beside the profile
        shutil.copytree(REPO / "evidence", project / "evidence")
    return project / "configs"


@pytest.fixture
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary project root with a short path (Windows refuses keys whose full path passes 259 characters)."""
    root = tmp_path_factory.mktemp("f") / "p"
    root.mkdir()
    return root
