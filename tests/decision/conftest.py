"""pytest entry of the S8 and review tests: the derandomized Hypothesis `ci` profile (reviewers hunt with `explore`) and the
helper directories of the storage fixtures. Nothing here needs a GPU, torch, faiss or a network."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

_TESTS = Path(__file__).resolve().parents[1]
for sub in (
    "stages",
    "gpu_pass",
    "concepts",
    "flags",
    "decision",
    "router",
):  # router: T-POPCHECK2 population helpers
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


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary project root with a short path."""
    project = tmp_path_factory.mktemp("d") / "p"
    project.mkdir()
    return project


def pytest_configure(config: pytest.Config) -> None:
    """`ci` (derandomized) is the default; `--hypothesis-profile=<name>` still selects another one."""
    if not config.getoption("--hypothesis-profile", default=None):
        settings.load_profile("ci")
