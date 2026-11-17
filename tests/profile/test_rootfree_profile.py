"""T-ROOTFREE (decision 307): `input.folder_mode.root_level_images` is retired. The example profile loads without it; a
profile that still holds it, with the old value or any other, is refused at that key with a message that names decision
307 and says to delete the line (no switch is left: root files are always free-style)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from profile_helpers import load_data, problems_of, set_path

KEY = "input.folder_mode.root_level_images"


def test_the_example_loads_without_the_key(root: Path, ready: dict[str, Any]) -> None:
    assert "root_level_images" not in ready["input"]["folder_mode"]
    load_data(root, ready)


@pytest.mark.parametrize("value", ["root_folder_concept", "free_style"])
def test_the_retired_key_is_refused_with_decision_307(root: Path, ready: dict[str, Any], value: str) -> None:
    set_path(ready, KEY, value)
    (problem,) = [p for p in problems_of(root, ready) if p.path == KEY]
    assert problem.code == "unknown_key"
    assert "removed: decision 307" in problem.message and "delete this line" in problem.message
