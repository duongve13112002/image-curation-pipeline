"""pytest entry of the S4 tests: the derandomized Hypothesis `ci` profile (reviewers hunt with `explore`) and the
helpers of the GPU-pass and decode-pass tests (imported by bare name like every test module of this repository).

Platform note (lesson of CI window 10): nothing here depends on the OS or on Python 3.12; paths are built with
`pathlib`, the temporary root is short, and no test needs a GPU, torch or faiss (the tests that do skip with a reason)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

_TESTS = Path(__file__).resolve().parents[1]
for sub in ("stages", "gpu_pass"):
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


from curation.decode.opencv_guard import load_opencv, opencv_pixel_limit  # noqa: E402
from stage_helpers import MAX_IMAGE_PIXELS  # noqa: E402

# TEST-ONLY: the decode pass of the integration fixtures loads OpenCV through its own guard, once, as the decode tests do.
load_opencv(opencv_pixel_limit(MAX_IMAGE_PIXELS), enforce=False)


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary project root with a short path."""
    project = tmp_path_factory.mktemp("d") / "p"
    project.mkdir()
    return project


@pytest.fixture(autouse=True)
def _fresh_double_counters() -> None:
    """The GPU-pass doubles count `run` calls per process; start each test at 0."""
    from gp_doubles import reset_counters

    reset_counters()


def pytest_configure(config: pytest.Config) -> None:
    """`ci` (derandomized) is the default; `--hypothesis-profile=<name>` still selects another one."""
    if not config.getoption("--hypothesis-profile", default=None):
        settings.load_profile("ci")
