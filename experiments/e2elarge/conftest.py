"""Session cleanup of the short project roots that `tiny_corpus.short_project_root` creates (TEST-ONLY)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from experiments.e2elarge import tiny_corpus


@pytest.fixture(scope="session", autouse=True)
def _remove_short_roots() -> Iterator[None]:
    yield
    tiny_corpus.remove_short_roots()
