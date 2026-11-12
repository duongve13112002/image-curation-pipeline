"""tools/agent-workflow/ruff.toml (T-TOOL-4 C5): `known-first-party` names exactly the tool tree's top-level modules."""

from __future__ import annotations

import tomllib
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]


def listed() -> set[str]:
    data = tomllib.loads((TOOLS / "ruff.toml").read_text(encoding="utf-8"))
    return set(data["lint"]["isort"]["known-first-party"])


def test_known_first_party_equals_the_top_level_modules() -> None:
    """A new top-level tool module must be listed (else import order depends on where ruff is run from), and a
    removed one must be dropped."""
    assert listed() == {p.stem for p in TOOLS.glob("*.py")}


def test_no_hook_or_test_module_is_listed() -> None:
    """Hook and test modules were never first-party under discovery: listing one would reorder their imports."""
    hooks = {p.stem for p in (TOOLS / "hooks").glob("*.py")}
    tests = {p.stem for p in (TOOLS / "tests").glob("*.py")}
    assert not (listed() & (hooks | tests))
