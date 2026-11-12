"""pytest entry of the review hand-off tests: the helper directories shared with the S8 tests (`s8_helpers`, the storage
fixtures of `tests/stages`) and a short temporary project root. Nothing here needs a GPU or a network."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_TESTS = Path(__file__).resolve().parents[1]
for sub in ("stages", "decision"):
    sys.path.insert(0, str(_TESTS / sub))


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary project root with a short path."""
    project = tmp_path_factory.mktemp("r") / "p"
    project.mkdir()
    return project
