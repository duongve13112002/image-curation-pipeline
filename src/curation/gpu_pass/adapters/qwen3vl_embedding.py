"""`qwen3vl_embedding_vision`: the image side of a Qwen3-VL-Embedding checkpoint (T-020a, experiment A4), and the
shared core of its text side (`qwen3vl_embedding_text`).

What the checkpoint is (model card and the files of the pinned revision, docs/note/N152): one `Qwen3VLForConditionalGeneration`
checkpoint with no separate image and text towers. The sentence-transformers modules in `modules.json` are `Transformer`
(structured chat input, `last_hidden_state`), `Pooling` with `pooling_mode: lasttoken` and `Normalize`. Every input,
image or text, is wrapped as a chat: a system turn (the prompt, `models.<id>.input.system_prompt`), a user turn with the
content, and the generation prompt; the embedding is the hidden state of the LAST real token. This adapter does the three
steps natively in `transformers` (no `sentence-transformers`, no `trust_remote_code`): `Qwen3VLModel` (the decoder without
the LM head), the processor of the checkpoint's own files, a gather at the last attention-masked position.

Images arrive as float32 channels-first arrays in [0, 1] at the thumbnail's own size (`input.resize: none`, no mean or
std: the processor normalises); the processor of the checkpoint resizes them dynamically (multiples of 32 pixels) inside
the pixel budget `input.max_pixels` (the lower bound is the checkpoint's own `min_pixels`) with the `input.resample`
filter. The pooled vector is returned raw (float32); S2 normalises it like every other main embedding."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from curation.gpu_pass.errors import ModelContractError, ModelLoadError
from curation.gpu_pass.settings import ModelSpec

from . import _torch


def chat_text(processor: Any, system_prompt: str, content: Mapping[str, str]) -> str:
    """The checkpoint's chat template applied to one system turn and one user turn (text or one image), ending with the
    generation prompt: the form the model card's reference code and `sentence_bert_config.json` prescribe."""
    conversation = [
        {"role": "system", "content": [{"type": "text", "text": system_prompt}]},
        {"role": "user", "content": [dict(content)]},
    ]
    text = processor.apply_chat_template(conversation, add_generation_prompt=True, tokenize=False)
    if not isinstance(text, str):
        raise ModelContractError("the chat template did not return text")
    return text


def last_token_pool(hidden: Any, attention_mask: Any) -> Any:
    """Hidden state of the last attended position of every row (`pooling_mode: lasttoken`). The padding side does not
    matter: the position is looked up in the mask, so left and right padding give the same vector."""
    import torch

    positions = torch.arange(attention_mask.shape[1], device=attention_mask.device)
    last = (attention_mask.to(torch.long) * (positions + 1)).argmax(dim=1)  # highest attended index per row
    return hidden[torch.arange(hidden.shape[0], device=hidden.device), last]


class Qwen3VLEmbeddingCore:
    """Loading, device and pooling shared by the image and the text adapter."""

    labels: tuple[str, ...] | None = None

    def __init__(self, spec: ModelSpec) -> None:
        if spec.input.max_pixels is None or spec.input.system_prompt is None:
            raise ModelLoadError(f"models.{spec.model_id}.input needs max_pixels and system_prompt")
        self._spec = spec
        self._model: Any = None
        self._processor: Any = None
        self._device = "cpu"
        self._dtype: Any = None

    def load(self, files: Mapping[str, Path], device: str) -> None:
        from transformers import AutoProcessor, Qwen3VLModel

        directory = _torch.model_directory(files)
        self._dtype = _torch.torch_dtype(self._spec.precision)
        auto_processor: Any = (
            AutoProcessor  # typed as Any: its `from_pretrained` is untyped where transformers is installed
        )
        processor = auto_processor.from_pretrained(directory, local_files_only=True, trust_remote_code=False)
        model = _torch.from_pretrained_checked(Qwen3VLModel, directory, self._spec.model_id, self._dtype)
        width = int(model.config.text_config.hidden_size)
        if self._spec.output_dim is not None and width != self._spec.output_dim:
            raise ModelLoadError(
                f"models.{self._spec.model_id}.output_dim is {self._spec.output_dim}, the checkpoint's width is {width}"
            )
        self._processor = processor
        self._model = _torch.to_device(model, device, self._dtype)
        self._device = device

    def _embed(self, inputs: Mapping[str, Any]) -> np.ndarray:
        """Forward one processed batch and pool the last token; float32 `(n, width)`, not normalised."""
        import torch

        target = torch.device(self._device)
        moved: dict[str, Any] = {}
        for key in ("input_ids", "attention_mask", "image_grid_thw", "mm_token_type_ids"):
            if key in inputs:
                moved[key] = inputs[key].to(target)
        if "pixel_values" in inputs:
            moved["pixel_values"] = inputs["pixel_values"].to(device=target, dtype=self._dtype)
        with torch.inference_mode():
            hidden = self._model(**moved, use_cache=False).last_hidden_state
            pooled = last_token_pool(hidden, moved["attention_mask"])
        return np.asarray(pooled.float().cpu().numpy(), dtype=np.float32)

    def peak_vram_mb(self) -> float | None:
        return _torch.peak_reserved_mb(self._device)

    def unload(self) -> None:
        self._model = None
        self._processor = None
        _torch.release(self._device)


class Qwen3VLEmbeddingVisionAdapter(Qwen3VLEmbeddingCore):
    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        import torch

        spec = self._spec
        assert spec.input.max_pixels is not None and spec.input.system_prompt is not None
        assert spec.input.resample is not None
        from PIL import Image

        processor = self._processor
        prompt = chat_text(processor, spec.input.system_prompt, {"type": "image"})
        images = [torch.from_numpy(np.ascontiguousarray(a, dtype=np.float32)) for a in batch]
        min_pixels = int(processor.image_processor.size["shortest_edge"])  # the checkpoint's own lower bound
        inputs = processor(
            text=[prompt] * len(images),
            images=images,
            padding=True,
            return_tensors="pt",
            images_kwargs={
                "do_rescale": False,  # the arrays are already in [0, 1]
                "size": {"shortest_edge": min_pixels, "longest_edge": spec.input.max_pixels},
                "resample": int(Image.Resampling[spec.input.resample]),
            },
        )
        return self._embed(inputs)
