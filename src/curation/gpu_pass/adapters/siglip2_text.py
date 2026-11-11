"""`siglip2_text`: the text tower of a SigLIP 2 checkpoint and its pooled, L2-normalised text embedding (S3).

Read in the installed `transformers` 5.22.2 source (`models/siglip/modeling_siglip.py`): `SiglipTextModel` pools the LAST
position of the sequence (`last_hidden_state[:, -1, :]`) through a linear head; there is no attention pooling on the text
side. The model was trained with `padding="max_length"`, so the last position is a pad token at the model's own maximum
length: the tokenizer call pads to `max_position_embeddings` of the loaded text config (never a typed number) and
truncates at it. `SiglipModel.forward` L2-normalises the text embedding; this adapter does the same in float32, so the
vectors share the space of the vision adapter's L2-normalised vectors (S2). Loading is from the verified local
directory only (`local_files_only`, no remote code); the image tower of the same checkpoint is not loaded."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from curation.gpu_pass.errors import ModelContractError, ModelLoadError
from curation.gpu_pass.settings import ModelSpec

from . import _torch


class Siglip2TextAdapter:
    labels: tuple[str, ...] | None = None

    def __init__(self, spec: ModelSpec) -> None:
        self._spec = spec
        self._model: Any = None
        self._tokenizer: Any = None
        self._device = "cpu"
        self._dtype: Any = None
        self._max_length = 0

    @property
    def max_length(self) -> int:
        """The token limit of the loaded text config (what `encode` pads and truncates to)."""
        return self._max_length

    def load(self, files: Mapping[str, Path], device: str) -> None:
        from transformers import AutoTokenizer, SiglipTextModel

        directory = _torch.model_directory(files)
        self._dtype = _torch.torch_dtype(self._spec.precision)
        tokenizer = AutoTokenizer.from_pretrained(directory, local_files_only=True, trust_remote_code=False)
        model = _torch.from_pretrained_checked(SiglipTextModel, directory, self._spec.model_id, self._dtype)
        width = int(model.config.projection_size)
        if self._spec.output_dim is not None and width != self._spec.output_dim:
            raise ModelLoadError(
                f"models.{self._spec.model_id}.output_dim is {self._spec.output_dim}, the checkpoint's text width is {width}"
            )
        self._max_length = int(model.config.max_position_embeddings)
        self._tokenizer = tokenizer
        self._model = _torch.to_device(model, device, self._dtype)
        self._device = device

    def run(
        self, batch: Sequence[np.ndarray]
    ) -> np.ndarray:  # the pass protocol; the text tower is driven by `encode`
        raise ModelContractError("siglip2_text encodes texts; call encode(), not run()")

    def encode(self, texts: Sequence[str]) -> tuple[np.ndarray, np.ndarray]:
        """(unit vectors float32 `(n, dim)`, truncated flags bool `(n,)`): `truncated` is true when the text needed more
        tokens than the model's limit (the tail is lost, never silently: the caller stores the flag)."""
        import torch

        if not texts:
            return np.zeros((0, int(self._spec.output_dim or 0)), np.float32), np.zeros(0, bool)
        full = self._tokenizer(list(texts), padding=False, truncation=False)["input_ids"]
        truncated = np.asarray([len(ids) > self._max_length for ids in full], dtype=bool)
        enc = self._tokenizer(
            list(texts),
            padding="max_length",
            truncation=True,
            max_length=self._max_length,
            return_tensors="np",
        )
        ids = torch.from_numpy(np.asarray(enc["input_ids"], dtype=np.int64)).to(torch.device(self._device))
        with torch.inference_mode():
            pooled = self._model(input_ids=ids).pooler_output
        vectors = np.asarray(pooled.float().cpu().numpy(), dtype=np.float32)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if not np.all(np.isfinite(vectors)) or np.any(norms == 0):
            raise ModelContractError("the text tower answered with a non-finite or zero vector")
        return vectors / norms, truncated

    def peak_vram_mb(self) -> float | None:
        return _torch.peak_reserved_mb(self._device)

    def unload(self) -> None:
        self._model = None
        self._tokenizer = None
        _torch.release(self._device)
