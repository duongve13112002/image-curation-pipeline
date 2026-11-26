"""pytest entry of the T-032 probe tests: the derandomized Hypothesis `ci` profile (reviewers hunt with `explore`), a short
project root (Windows refuses keys past 259 characters) and the helper directories of the S2, S3, S6 and S8 tests (imported
by bare name like every test module of this repository). Nothing here needs a GPU, a network or `.secrets/`."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

_TESTS = Path(__file__).resolve().parents[1]
for sub in ("stages", "gpu_pass", "concepts", "flags", "router", "decision", "probe"):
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
    project = tmp_path_factory.mktemp("q") / "p"
    project.mkdir()
    return project


def pytest_configure(config: pytest.Config) -> None:
    """`ci` (derandomized) is the default; `--hypothesis-profile=<name>` still selects another one."""
    if not config.getoption("--hypothesis-profile", default=None):
        settings.load_profile("ci")
