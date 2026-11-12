"""pytest entry of the S6 tests: the derandomized Hypothesis `ci` profile (reviewers hunt with `explore`), a short project root
(Windows refuses keys past 259 characters), and the helper modules of the decode pass, the GPU pass and S3 (imported by bare
name like every test module of this repository). Nothing here needs a GPU, a network or `.secrets/`."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

_TESTS = Path(__file__).resolve().parents[1]
for sub in ("stages", "gpu_pass", "concepts", "router", "flags"):
    sys.path.insert(0, str(_TESTS / sub))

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


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary project root with a short path."""
    project = tmp_path_factory.mktemp("r") / "p"
    project.mkdir()
    return project
