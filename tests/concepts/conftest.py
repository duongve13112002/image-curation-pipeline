"""pytest entry of the S3 tests: derandomized Hypothesis profile, a short temporary project root, and the helper modules of
`tests/stages` (decode pass) and `tests/gpu_pass` (S2 doubles), imported by bare name like every test module here.

Platform note (Linux and Python 3.11): nothing here needs a GPU or a GPU library (torch is imported only by the tests that
say `importorskip`), paths are built with `pathlib`, the project root is short (Windows refuses keys past 259 characters),
and the workers are threads (`c_helpers.ThreadLauncher`) except in `test_spawn.py`, which uses real processes on the CPU."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

for sibling in ("stages", "gpu_pass"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / sibling))

from curation.decode.opencv_guard import load_opencv, opencv_pixel_limit  # noqa: E402
from stage_helpers import MAX_IMAGE_PIXELS  # noqa: E402

# two empty leftovers of a rename (their names collide with modules of other test trees); never collected
collect_ignore = ["test_spawn.py", "test_settings.py"]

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
