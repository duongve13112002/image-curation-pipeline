"""pytest entry of the GPU-pass tests: derandomized Hypothesis profile, a short temporary project root, and the decode-pass
helpers of `tests/stages` (imported by bare name like every test module of this repository).

Platform note (Linux and Python 3.11, lesson of CI window 10): nothing here depends on the OS or on Python 3.12; paths
are built with `pathlib`, the temporary root is short because Windows refuses keys past 259 characters, and no test
needs a GPU or a GPU library (torch is never imported by this tree except where a test says it skips without it)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "stages")
)  # stage_helpers, the decode-pass test helpers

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
    """`ci` (derandomized) is the default; `--hypothesis-profile=<name>` still selects another one."""
    if not config.getoption("--hypothesis-profile", default=None):
        settings.load_profile("ci")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Heavy tests are opt-in: `real_models` and `gpu_smoke` run only when the `-m` expression names them (a whole-suite
    run, CI included, never loads a model or touches a GPU)."""
    selected = str(config.getoption("-m", default="") or "")
    for item in items:
        for name in ("real_models", "gpu_smoke"):
            if name in item.keywords and name not in selected:
                item.add_marker(
                    pytest.mark.skip(reason=f"opt-in test: run it with -m {name} (see its module docstring)")
                )


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary project root with a short path."""
    project = tmp_path_factory.mktemp("g") / "p"
    project.mkdir()
    return project


@pytest.fixture(autouse=True)
def _fresh_double_counters() -> None:
    """The doubles count `run` calls per process; thread-launched workers share this process, so start each test at 0."""
    from gp_doubles import reset_counters

    reset_counters()
