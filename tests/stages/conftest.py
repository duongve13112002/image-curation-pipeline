"""pytest entry of the decode-pass tests: derandomized Hypothesis profile and a short temporary project root."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

from curation.storage import Storage
from stage_helpers import open_store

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


def pytest_configure(config: pytest.Config) -> None:
    """`ci` (derandomized) is the default; `--hypothesis-profile=<name>` still selects another one (the Hypothesis plugin
    loads it, and this hook leaves it alone)."""
    if not config.getoption("--hypothesis-profile", default=None):
        settings.load_profile("ci")


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary project root with a short path: Windows refuses keys whose full path passes 259 characters."""
    project = tmp_path_factory.mktemp("r") / "p"
    project.mkdir()
    return project


@pytest.fixture
def inp(root: Path) -> Path:
    path = root / "in"
    path.mkdir()
    return path


@pytest.fixture
def store(root: Path) -> Iterator[Storage]:
    opened = open_store(root)
    try:
        yield opened
    finally:
        opened.close()
