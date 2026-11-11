"""pytest entry point of the ground-truth tests: derandomized Hypothesis profile and a temporary project."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from gt_helpers import make_gold, open_store
from gt_world import World, build_world
from hypothesis import HealthCheck, settings

from curation.storage import Storage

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
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary project root (short path: Windows refuses keys whose full path passes 259 characters) holding
    the synthetic gold tree at `gold/`."""
    root = tmp_path_factory.mktemp("g") / "p"
    root.mkdir()
    make_gold(root)
    return root


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    """Every scenario built once (default test values) from the synthetic gold tree."""
    root = tmp_path_factory.mktemp("w") / "p"
    root.mkdir()
    make_gold(root)
    built = build_world(root)
    try:
        yield built
    finally:
        built.store.close()


@pytest.fixture
def store(project: Path) -> Iterator[Storage]:
    s = open_store(project)
    try:
        yield s
    finally:
        s.close()
