"""`siglip2_vision`: the vision tower of a SigLIP 2 checkpoint and its pooled image embedding.

The fixed-resolution SigLIP 2 checkpoints (for example `google/siglip2-so400m-patch14-384`) declare `model_type: siglip`
in their `config.json`, so `transformers` loads them with `SiglipVisionModel` (read in the installed 5.22.2 source;
the NaFlex variants are another model type and are not served by this adapter). The embedding is `pooler_output`, the
attention-pooling head over the patch tokens (width = `vision_config.hidden_size`); the text tower in the same file is
not loaded. Loading is from the verified local directory only: `local_files_only=True`, `trust_remote_code=False`."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from curation.gpu_pass.settings import ModelSpec

from . import _torch


class Siglip2VisionAdapter:
    labels: tuple[str, ...] | None = None

    def __init__(self, spec: ModelSpec) -> None:
        self._spec = spec
        self._model: Any = None
        self._device = "cpu"
        self._dtype: Any = None

    def load(self, files: Mapping[str, Path], device: str) -> None:
        from transformers import SiglipVisionModel

        directory = _torch.model_directory(files)
        self._dtype = _torch.torch_dtype(self._spec.precision)
        model = SiglipVisionModel.from_pretrained(
            directory, local_files_only=True, trust_remote_code=False, dtype=self._dtype
        )
        self._model = _torch.to_device(model, device, self._dtype)
        self._device = device

    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        import torch

        pixels = _torch.batch_tensor(batch, self._device, self._dtype)
        with torch.inference_mode():
            pooled = self._model(pixel_values=pixels).pooler_output
        return np.asarray(pooled.float().cpu().numpy(), dtype=np.float32)

    def peak_vram_mb(self) -> float | None:
        return _torch.peak_reserved_mb(self._device)

    def unload(self) -> None:
        self._model = None
        _torch.release(self._device)
