"""pytest entry of the S3 tests: derandomized Hypothesis profile, a short temporary project root, and the helper modules of
`tests/stages` (decode pass) and `tests/gpu_pass` (S2 doubles), imported by bare name like every test module here.

Platform note (Linux and Python 3.11): nothing here needs a GPU or a GPU library (torch is imported only by the tests that
say `importorskip`), paths are built with `pathlib`, the project root is short (Windows refuses keys past 259 characters),
and the workers are threads (`c_helpers.ThreadLauncher`) except in `test_s3_spawn.py`, which uses real processes on the CPU."""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, settings

for sibling in ("stages", "gpu_pass", "vlm"):  # `vlm`: the loopback HTTP double of the concept-tree tests
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / sibling))

from curation.decode.opencv_guard import load_opencv, opencv_pixel_limit  # noqa: E402
from stage_helpers import MAX_IMAGE_PIXELS  # noqa: E402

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

# TEST-ONLY: the decode pass of the fixtures loads OpenCV through its own guard, once, as the decode tests do.
load_opencv(opencv_pixel_limit(MAX_IMAGE_PIXELS), enforce=False)


def pytest_configure(config: pytest.Config) -> None:
    if not config.getoption("--hypothesis-profile", default=None):
        settings.load_profile("ci")


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    project = tmp_path_factory.mktemp("c") / "p"
    project.mkdir()
    return project


@pytest.fixture
def temp_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """T-012e: run the test with an empty temporary directory as the working directory. The settings-only tests build
    their values for the relative root `Path(".")`, and `gp_values` writes tiny model files below that root: without this
    fixture it is the checkout itself (`checkout_guard` refuses that write)."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def make_double() -> Iterator[Callable[..., Any]]:
    """Factory of started loopback doubles of an OpenAI-compatible backend (`tests/vlm/doubles.py`, a labelled TEST
    DOUBLE); every one is stopped after the test inside ONE budget and its thread must be gone. Only this test's own
    doubles are checked, each leak names its double, and no thread of another test is ever looked at (same as
    `tests/vlm/conftest.py`)."""
    import doubles
    from doubles import Double

    made: list[Double] = []

    def factory(default: Callable[..., Any] | None = None) -> Double:
        d = Double(default).start()
        made.append(d)
        return d

    yield factory
    leaked = doubles.stop_all(made, doubles.STOP_WAIT_S)
    assert not leaked, leaked
