"""The three experiment-owned pipeline profiles load through the real pipeline loader and `VlmSettings`.

Each example keeps `model.revision: pin_required` (an artifact pin the user supplies), so the test overlays a pin the way
a user's local file would; nothing else is changed."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from curation.profile import load_profile
from curation.vlm.settings import VlmSettings

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
EXAMPLES = {
    "pipeline.local.example.yaml": ("openai_compatible", "score_first_token"),
    # the role asks for a first token; a provider without logprobs falls back to the structured answer at run time
    "pipeline.claude.example.yaml": ("anthropic", "score_first_token"),
    "pipeline.gemini.example.yaml": ("gemini", "score_first_token"),
}


@pytest.mark.parametrize("name", sorted(EXAMPLES))
def test_example_overlay_loads_and_builds_the_scorer_role(tmp_path: Path, name: str) -> None:
    provider, mode = EXAMPLES[name]
    overlay = tmp_path / "overlay.yaml"
    overlay.write_text(
        f"schema_version: 1\nextends: {Path(os.path.relpath(HERE / name, tmp_path)).as_posix()}\n"
        "status: template\npurpose: smoke\n"
        + (
            "vlm:\n  backends:\n    main:\n      model:\n        revision: " + "a" * 40 + "\n"
            if "local" in name
            else ""
        ),
        encoding="utf-8",
    )
    config = load_profile(overlay, project_root=REPO)
    settings = VlmSettings.from_config(config, REPO, ["scorer"])
    role = settings.roles["scorer"]
    backend = settings.backends[role.backend]
    assert (backend.provider, role.mode, role.prompt_id) == (provider, mode, "aesthetic_abcd_v0")
    assert backend.budget in {500, 5}  # a dedicated budget, never the shared dev budget
    assert "aesthetic" in str(settings.ledger_folder)  # a dedicated ledger folder (decision 341, Q5)
    assert role.reasoning.get("mode") == "off"  # R-006: thinking off
