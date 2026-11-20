"""Session cleanup of the short project roots that `tiny_corpus.short_project_root` creates (TEST-ONLY), and the
Hypothesis profiles of the property tests (`ci`: derandomized, the default; `explore`: for reviewers' hunting)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from hypothesis import HealthCheck, settings

from experiments.e2elarge import tiny_corpus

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
    """`ci` is the default; `--hypothesis-profile=<name>` still selects another one."""
    if not config.getoption("--hypothesis-profile", default=None):
        settings.load_profile("ci")


@pytest.fixture(scope="session", autouse=True)
def _remove_short_roots() -> Iterator[None]:
    yield
    tiny_corpus.remove_short_roots()
