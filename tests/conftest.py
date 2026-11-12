"""Entry shared by every test tree: the checkout guard (T-012e). `tests/` goes on `sys.path` by pytest itself (rootdir
conftest, no package), so the helpers of every tree import `checkout_guard` by bare name like their own helpers.

Platform note (Linux and Python 3.11): nothing here depends on the OS."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

import checkout_guard


@pytest.fixture(scope="session", autouse=True)
def _checkout_is_left_untouched() -> Iterator[None]:
    """Fail the session when a test added, removed or changed a file under `models/`, `.cache/` or `data/` of the
    checkout. Under `-n`, every worker checks its own run; a download another session makes into the same checkout while
    the tests run is reported too (run the suite where nothing else writes to those trees)."""
    before = checkout_guard.snapshot()
    yield
    checkout_guard.assert_unchanged(before)
