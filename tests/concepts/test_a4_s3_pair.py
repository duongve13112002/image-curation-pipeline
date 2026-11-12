"""T-020a: S3 accepts the Qwen text tower only as the twin of a Qwen main model, and `embedding.query_instruction`
(null or a text) replaces the text tower's system prompt, refused for a tower without an instruction channel."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from c_helpers import s3_values
from curation.concepts.errors import ConceptsConfigError
from curation.concepts.settings import ConceptsSettings
from curation.gpu_pass.settings import GpuPassConfigError

ROOT = Path(".")  # the working directory: a temporary one (`temp_cwd`), never the checkout (T-012e)
pytestmark = pytest.mark.usefixtures("temp_cwd")
DEFAULT_PROMPT = "Represent the user's input."  # test value (the model card's default prompt)


def qwen_values(**overrides: Any) -> dict[str, Any]:
    values = s3_values(ROOT)
    main = values["models"]["siglip2-so400m"]
    entry = {
        **copy.deepcopy(main),
        "repository": "Qwen/test",
        "revision": "r" * 40,
        "output_dim": 2048,
        "precision": "bf16",
        "input": {
            "resize": "none",
            "size": None,
            "resample": "BICUBIC",
            "mean": None,
            "std": None,
            "max_pixels": 300000,
            "system_prompt": DEFAULT_PROMPT,
        },
    }
    values["models"]["qwen-v"] = {**entry, "adapter": "qwen3vl_embedding_vision"}
    values["models"]["qwen-t"] = {**entry, "adapter": "qwen3vl_embedding_text", "path": "models/qwen-v"}
    values["embedding"]["main_model"]["chosen"] = "qwen-v"
    values["concepts"]["text_model"] = "qwen-t"
    for dotted, value in overrides.items():
        cur: Any = values
        *parents, last = dotted.split(".")
        for part in parents:
            cur = cur[part]
        cur[last] = value
    return values


def test_the_qwen_pair_loads_and_a_null_instruction_keeps_the_default_prompt() -> None:
    s = ConceptsSettings.from_values(qwen_values())
    assert (s.main.adapter, s.text.adapter) == ("qwen3vl_embedding_vision", "qwen3vl_embedding_text")
    assert s.text.input.system_prompt == DEFAULT_PROMPT and s.main.input.max_pixels == 300000


def test_a_set_instruction_replaces_the_text_prompt_and_changes_the_hashed_view() -> None:
    base = ConceptsSettings.from_values(qwen_values())
    s = ConceptsSettings.from_values(
        qwen_values(**{"embedding.query_instruction": "Retrieve images for the query."})
    )
    assert s.text.input.system_prompt == "Retrieve images for the query."
    assert s.main.input.system_prompt == DEFAULT_PROMPT  # the image side never takes it
    assert s.concepts_view() != base.concepts_view()


@pytest.mark.parametrize("bad", ["", "   ", 5, ["x"]])
def test_an_invalid_instruction_is_refused_with_its_key(bad: Any) -> None:
    with pytest.raises(ConceptsConfigError, match=r"embedding\.query_instruction"):
        ConceptsSettings.from_values(qwen_values(**{"embedding.query_instruction": bad}))


def test_the_instruction_key_is_required() -> None:
    values = qwen_values()
    del values["embedding"]["query_instruction"]
    with pytest.raises(ConceptsConfigError, match=r"embedding\.query_instruction is missing"):
        ConceptsSettings.from_values(values)


def test_an_instruction_for_a_tower_without_an_instruction_channel_is_refused() -> None:
    with pytest.raises(ConceptsConfigError, match="no instruction channel"):
        ConceptsSettings.from_values(s3_values(ROOT, **{"embedding.query_instruction": "x"}))


def test_the_text_twin_must_match_the_main_adapter() -> None:
    with pytest.raises(ConceptsConfigError, match="text twin"):
        ConceptsSettings.from_values(qwen_values(**{"concepts.text_model": "siglip2-so400m-text"}))


def test_a_qwen_entry_without_its_input_keys_is_refused() -> None:
    values = qwen_values()
    del values["models"]["qwen-v"]["input"]["max_pixels"]
    with pytest.raises(GpuPassConfigError, match="max_pixels"):
        ConceptsSettings.from_values(values)
