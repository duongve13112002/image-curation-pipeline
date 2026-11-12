"""pytest entry of the `curate` command tests: a project root with the shipped configs and schemas, and the profile files the tests
run (the shipped dev smoke profile and a fully valued copy of the dev example). Nothing here needs a GPU, a model or a network."""

from __future__ import annotations

from pathlib import Path

import pytest

from cli_helpers import write_child, write_ready
from profile_helpers import make_root


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    project = make_root(
        tmp_path_factory.mktemp("r") / "p"
    )  # a short path: shard keys must fit the Windows path limit
    (project / "in").mkdir()  # a source root that exists; no stage reads it (the stage functions are doubles)
    return project


@pytest.fixture
def smoke(root: Path) -> Path:
    """The shipped smoke profile with the source root pointed at the test folder."""
    return write_child(root, {})


@pytest.fixture
def ready(root: Path) -> Path:
    return write_ready(root)
