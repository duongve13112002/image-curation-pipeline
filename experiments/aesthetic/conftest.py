"""Session fixture for the experiment tests: leave no protected-name directory in this session's base temp.

Tests here build fake project roots with an owned dummy `.secrets` folder, which `tools/agent-workflow/purge_tmp.py`
refuses to remove (AGENTS.md section 6). Like `tests/conftest.py` since T-PURGEMODELS, the end of the session sweeps
those names from the session's own base temp through `tests/protected_names.py`, which refuses (deleting nothing)
unless the base temp is a plain path below the project's `.tmp/`.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

_TESTS = Path(__file__).resolve().parents[2] / "tests"
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))

import protected_names  # noqa: E402  (needs the path entry above)


@pytest.fixture(scope="session", autouse=True)
def _base_temp_holds_no_protected_name(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    base = tmp_path_factory.getbasetemp()
    yield
    protected_names.sweep_protected(base, protected_names.REPO)
