"""The three experiment-owned pipeline profiles load through the real pipeline loader and `VlmSettings`.

Each example keeps `model.revision: pin_required` (an artifact pin the user supplies), so the test overlays a pin the way
a user's local file would; nothing else is changed."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from curation.profile import load_profile
from curation.vlm.settings import VlmSettings
from experiments.aesthetic.vlm_pipeline import build_score_key, resolved_settings_digest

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
    # P3-5: the experiment profile states the structured token budget the overlay sends (compared at run time)
    example = json.loads((HERE / "profile.example.json").read_text(encoding="utf-8"))["vlm"]
    assert backend.structured_max_tokens == example["structured_max_tokens"]


def test_the_score_key_covers_the_resolved_settings_and_the_prompt_text(tmp_path: Path) -> None:
    """P2-2 and P3-1: two overlays with identical bytes but different `extends` content get different keys, and an
    edit of the prompt text changes the key while its label stays."""
    keys = []
    for name, concurrency in (("one", 1), ("two", 2)):
        folder = tmp_path / name
        folder.mkdir()
        base = Path(os.path.relpath(HERE / "pipeline.local.example.yaml", folder)).as_posix()
        (folder / "base.yaml").write_text(
            f"schema_version: 1\nextends: {base}\nstatus: template\npurpose: smoke\n"
            f"vlm:\n  backends:\n    main:\n      max_concurrency: {concurrency}\n"
            f"      model:\n        revision: {'a' * 40}\n",
            encoding="utf-8",
        )
        (folder / "overlay.yaml").write_text(
            "schema_version: 1\nextends: base.yaml\nstatus: template\npurpose: smoke\n", encoding="utf-8"
        )
        keys.append(load_profile(folder / "overlay.yaml", project_root=REPO))
    assert (tmp_path / "one" / "overlay.yaml").read_bytes() == (
        tmp_path / "two" / "overlay.yaml"
    ).read_bytes()
    assert resolved_settings_digest(keys[0]) != resolved_settings_digest(keys[1])  # the chain, not the file
    assert resolved_settings_digest(keys[0]) == resolved_settings_digest(keys[0])
    role = SimpleNamespace(prompt_id="p0")
    backend = SimpleNamespace(provider="openai_compatible", model_id="m")
    requested = {"choice_letters": ["A", "B"], "prompt": "one", "fallback_prompt": "two"}
    first = build_score_key(requested, backend, role, keys[0], 1024)
    assert first == build_score_key(requested, backend, role, keys[0], 1024)
    for change in ({"prompt": "edited"}, {"fallback_prompt": "edited"}, {"choice_letters": ["A", "B", "C"]}):
        assert build_score_key({**requested, **change}, backend, role, keys[0], 1024) != first
    assert build_score_key(requested, backend, role, keys[1], 1024) != first
