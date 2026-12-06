"""pytest entry of the review hand-off tests: the helper directories shared with the S8 tests (`s8_helpers`, the storage
fixtures of `tests/stages`) and a short temporary project root. Nothing here needs a GPU or a network."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

_TESTS = Path(__file__).resolve().parents[1]
for sub in ("stages", "decision"):
    sys.path.insert(0, str(_TESTS / sub))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # `cli_double`, `schema_helpers`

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
    """`ci` (derandomized) is the default; `--hypothesis-profile=<name>` still selects another one."""
    if not config.getoption("--hypothesis-profile", default=None):
        settings.load_profile("ci")


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary project root with a short path."""
    project = tmp_path_factory.mktemp("r") / "p"
    project.mkdir()
    return project


@pytest.fixture(autouse=True)
def synthetic_thumbnail_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    """Route closure-based thumbnail doubles in-process. Lifecycle tests select the actual pool."""
    from reader_double import ReaderPoolDouble

    from curation.review import export

    monkeypatch.setattr(export, "_reader_pool", ReaderPoolDouble)
