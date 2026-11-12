"""T-020a: the registry entries of the Qwen3-VL-Embedding adapters (`max_pixels`, `system_prompt`, the slot sets) and the
adapter module's import and pooling behaviour. Pure validation plus labelled doubles on the CPU; no model file is read."""

from __future__ import annotations

import copy
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from curation.gpu_pass.adapters import ADAPTER_CLASSES
from curation.gpu_pass.errors import ModelContractError
from curation.gpu_pass.settings import GpuPassConfigError, GpuPassSettings, parse_model_entry
from gp_helpers import gp_values

SRC = str(Path(__file__).resolve().parents[2] / "src")

H = "a" * 64


def entry(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "adapter": "qwen3vl_embedding_vision",
        "source": "huggingface",
        "path": None,
        "repository": "Qwen/test",
        "revision": "r" * 40,
        "files": [{"path": "model.safetensors", "size_bytes": 10, "sha256": H}],
        "precision": "bf16",
        "batch_size": 4,
        "vram_gb": 5.0,
        "output_dim": 2048,
        "input": {
            "resize": "none",
            "size": None,
            "resample": "BICUBIC",
            "mean": None,
            "std": None,
            "max_pixels": 300000,
            "system_prompt": "Represent the user's input.",
        },
    }
    base.update(over)
    return base


def with_input(**over: Any) -> dict[str, Any]:
    e = entry()
    e["input"] = {**e["input"], **over}
    return e


def test_a_qwen_entry_loads_and_exposes_its_input_values() -> None:
    spec = parse_model_entry("q", entry())
    assert (spec.input.max_pixels, spec.input.system_prompt) == (300000, "Represent the user's input.")
    assert spec.output_dim == 2048


def test_a_non_default_pixel_budget_and_prompt_change_the_identity() -> None:
    base = parse_model_entry("q", entry()).identity()
    assert parse_model_entry("q", with_input(max_pixels=150000)).identity() != base
    assert parse_model_entry("q", with_input(system_prompt="Another prompt.")).identity() != base


@pytest.mark.parametrize(
    ("over", "key"),
    [
        ({"max_pixels": 0}, "max_pixels"),
        ({"max_pixels": "big"}, "max_pixels"),
        ({"system_prompt": "  "}, "system_prompt"),
        ({"system_prompt": 3}, "system_prompt"),
        ({"resize": "squash", "size": 384}, "resize none"),
        ({"mean": [0.5, 0.5, 0.5]}, "null mean and std"),
        ({"std": [0.5, 0.5, 0.5]}, "null mean and std"),
    ],
)
def test_an_invalid_qwen_input_is_refused_naming_the_key(over: dict[str, Any], key: str) -> None:
    with pytest.raises(GpuPassConfigError, match=key):
        parse_model_entry("q", with_input(**over))


@pytest.mark.parametrize("missing", ["max_pixels", "system_prompt"])
def test_a_missing_qwen_input_key_is_refused(missing: str) -> None:
    e = entry()
    del e["input"][missing]
    with pytest.raises(GpuPassConfigError, match=missing):
        parse_model_entry("q", e)


@pytest.mark.parametrize("key", ["max_pixels", "system_prompt"])
def test_the_other_adapters_refuse_the_qwen_input_keys_and_keep_their_identity(key: str) -> None:
    sig = entry(adapter="siglip2_vision", output_dim=1152)
    sig["input"] = {
        "resize": "squash",
        "size": 384,
        "resample": "BILINEAR",
        "mean": [0.5] * 3,
        "std": [0.5] * 3,
    }
    plain = parse_model_entry("s", sig).identity()
    assert "max_pixels" not in plain["input"] and "system_prompt" not in plain["input"]  # hashes unchanged
    sig["input"][key] = 5 if key == "max_pixels" else "x"
    with pytest.raises(GpuPassConfigError, match=key):
        parse_model_entry("s", sig)


def test_the_main_embedding_slot_takes_the_qwen_vision_adapter_but_not_its_text_twin(tmp_path: Path) -> None:
    values = gp_values(tmp_path)
    base = values["models"]["siglip2-so400m"]
    q = {**copy.deepcopy(entry()), "files": base["files"]}
    values["models"]["qwen-v"] = q
    values["embedding"]["main_model"]["chosen"] = "qwen-v"
    assert GpuPassSettings.from_values(values).slots[0].model.adapter == "qwen3vl_embedding_vision"
    values["models"]["qwen-v"] = {**q, "adapter": "qwen3vl_embedding_text"}
    with pytest.raises(GpuPassConfigError, match="the slot main_embedding needs one of"):
        GpuPassSettings.from_values(values)


def test_the_adapter_modules_import_without_a_gpu_library() -> None:
    code = (
        "import sys, importlib\n"
        "for m in ('qwen3vl_embedding', 'qwen3vl_embedding_text'):\n"
        "    importlib.import_module('curation.gpu_pass.adapters.' + m)\n"
        "bad = [n for n in ('torch', 'transformers', 'torchvision') if n in sys.modules]\n"
        "sys.exit(1 if bad else 0)\n"
    )
    # The package is not installed in CI: only the pytest process gets `src` through pyproject, so the child needs it too.
    done = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", code],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": SRC},
    )
    assert done.returncode == 0, done.stderr
    assert {"qwen3vl_embedding_vision", "qwen3vl_embedding_text"} <= set(ADAPTER_CLASSES)


class FakeProcessor:
    """TEST DOUBLE: the chat template and tokenizer of the checkpoint, reduced to the calls the text adapter makes."""

    def __init__(self, limit_tokens: int) -> None:
        self.tokenizer = self
        self.limit = limit_tokens

    def apply_chat_template(
        self, conversation: list[dict[str, Any]], add_generation_prompt: bool, tokenize: bool
    ) -> str:
        assert add_generation_prompt and not tokenize
        system = conversation[0]["content"][0]["text"]
        user = conversation[1]["content"][0]["text"]
        return f"S:{system}|U:{user}"

    def __call__(
        self,
        texts: list[str],
        padding: bool,
        truncation: bool,
        max_length: int | None = None,
        return_tensors: str | None = None,
    ) -> Any:
        ids = [list(range(len(t))) for t in texts]
        if truncation and max_length is not None:
            ids = [i[:max_length] for i in ids]
        return {"input_ids": ids}


def test_the_text_adapter_normalises_flags_truncation_and_refuses_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from curation.gpu_pass.adapters.qwen3vl_embedding_text import Qwen3VLEmbeddingTextAdapter

    spec = parse_model_entry("qt", entry(adapter="qwen3vl_embedding_text"))
    adapter = Qwen3VLEmbeddingTextAdapter(spec)
    adapter._processor = FakeProcessor(40)
    seen: list[str] = []

    class Cfg:
        max_position_embeddings = 40

    class Model:
        class config:  # noqa: N801 (double mimicking `model.config.text_config`)
            text_config = Cfg

    adapter._model = Model()

    def fake_embed(inputs: Any) -> np.ndarray:
        seen.extend(inputs["input_ids"] and ["ok"])
        return np.tile(np.array([3.0, 4.0] + [0.0] * 2046, dtype=np.float32), (len(inputs["input_ids"]), 1))

    monkeypatch.setattr(adapter, "_embed", fake_embed)
    vectors, truncated = adapter.encode(["short", "x" * 100])
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0) and np.allclose(vectors[0, :2], [0.6, 0.8])
    assert truncated.tolist() == [False, True]
    with pytest.raises(ModelContractError):
        adapter.run([np.zeros((3, 4, 4), np.float32)])


def test_the_last_token_pool_ignores_the_padding_side() -> None:
    torch = pytest.importorskip("torch")
    from curation.gpu_pass.adapters.qwen3vl_embedding import last_token_pool

    hidden = torch.arange(2 * 4 * 3, dtype=torch.float32).reshape(2, 4, 3)
    right = torch.tensor([[1, 1, 1, 0], [1, 1, 0, 0]])
    left = torch.tensor([[0, 1, 1, 1], [0, 0, 1, 1]])
    assert last_token_pool(hidden, right).tolist() == [hidden[0, 2].tolist(), hidden[1, 1].tolist()]
    assert last_token_pool(hidden, left).tolist() == [hidden[0, 3].tolist(), hidden[1, 3].tolist()]
