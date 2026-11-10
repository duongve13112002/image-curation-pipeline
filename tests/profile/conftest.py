"""Fixtures for the profile tests: derandomized Hypothesis profile and a fresh project root per test."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, settings

from profile_helpers import make_root, ready_data

# The `ci` profile is derandomized (AGENTS.md section 7); reviewers hunt with `explore` (HYPOTHESIS_PROFILE).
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
def root(tmp_path: Path) -> Path:
    return make_root(tmp_path / "project")


@pytest.fixture
def ready(root: Path) -> dict[str, Any]:
    return ready_data(root)
