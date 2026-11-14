"""pytest entry point of the fit tests: derandomized Hypothesis profile and a short temporary project root."""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings
from tracked_copy import copy_tracked

from curation.fit.overlay import MARKER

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


REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def live_configs(project: Path) -> Path:
    """A copy of the repository's profiles under the temporary project, the dev fitted file as it stands in the working
    tree (values, evidence pointers and the committed evidence they cite). The generated region is what every real fit
    rewrites and what a running fit rewrites in place, so a test that reads it depends on the state of the tree at that moment
    (T-FLAKE-FIT: six fit tests failed once while a fit wrote the root's overlay and evidence). Only the test of the committed
    file itself takes this fixture; every other test takes `configs`."""
    # Git-listed files only (never an ignored local file); `contracts/schemas`: the loader reads the role schema;
    # `evidence`: the committed evidence an overlay cites must exist beside the profile
    copy_tracked(REPO, project, ("configs", "contracts/schemas", "evidence"))
    return project / "configs"


@pytest.fixture
def configs(live_configs: Path) -> Path:
    """The profiles of the repository with the dev fitted file reduced to its hand-written header: the region below MARKER,
    which the fit mode writes, is removed. A test that extends the file, overrides a value a fit may write, declares a
    `fitted` block or runs the fit owns its region and builds it from this, so it holds with or without real fitted values
    in the repository and while a fit is writing the tree (the copy is a file under the project, never written back)."""
    overlay = live_configs / "curation.dev.fitted.yaml"
    text = overlay.read_text(encoding="utf-8")
    assert MARKER in text, (
        "the dev fitted file has no marker: a writer was active in the tree when it was copied"
    )
    header = text.split(MARKER, 1)[0]
    assert "\nfitted:" not in header, "the hand-written header must not carry a fitted block"
    with open(overlay, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(header.rstrip("\n") + "\n\n" + MARKER + "\n")  # the file as it was before any fit ran
    return live_configs


@pytest.fixture
def unfitted(configs: Path) -> Path:
    """The same directory as `configs` (kept for the tests that say it); a test that builds its own region takes this one."""
    return configs


@pytest.fixture
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A temporary project root with a short path (Windows refuses keys whose full path passes 259 characters)."""
    root = tmp_path_factory.mktemp("f") / "p"
    root.mkdir()
    return root
