"""pytest entry of the decode-pass tests: derandomized Hypothesis profile and a short temporary project root."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

from curation.decode import DecodeSettings
from curation.decode.analyse import scoped_process
from curation.decode.opencv_guard import load_opencv, opencv_pixel_limit
from curation.storage import Storage
from stage_helpers import MAX_IMAGE_PIXELS, ConfigureProcess, open_store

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


# TEST-ONLY: OpenCV is loaded once, here, through the pass's own guard with the default test profile's limit, so a test
# that imports `cv2` itself (or runs `configure_process` / `InlinePool` in this process) finds the guard in force whatever
# the test order. Tests that need another limit run a real, spawned worker (a fresh process reads its own limit).
load_opencv(opencv_pixel_limit(MAX_IMAGE_PIXELS), enforce=False)


def pytest_configure(config: pytest.Config) -> None:
    """`ci` (derandomized) is the default; `--hypothesis-profile=<name>` still selects another one (the Hypothesis plugin
    loads it, and this hook leaves it alone)."""
    if not config.getoption("--hypothesis-profile", default=None):
        settings.load_profile("ci")


@pytest.fixture
def configure_process() -> Iterator[ConfigureProcess]:
    """`analyse.configure_process` for an in-process test, undone at the end of the test (`scoped_process`): the
    decode pass's Pillow settings must not outlive the test that applied them (T-PIL)."""
    with ExitStack() as stack:

        def apply(settings: DecodeSettings) -> None:
            stack.enter_context(scoped_process(settings))

        yield apply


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
