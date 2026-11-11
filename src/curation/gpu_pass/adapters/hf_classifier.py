"""`hf_image_classifier`: a `transformers` image classifier (`AutoModelForImageClassification`) answering with softmax
probabilities over its own labels.

`labels` are read from the checkpoint's `config.id2label` in index order (for a timm-wrapped checkpoint such as the
Freepik NSFW detector, `transformers` fills `id2label` from `label_names`; read in the installed 5.22.2 source and run
on the real files). Nothing about the labels is typed in this repository: `gpu_pass.heads.watermark_p.positive_label` is
checked against them by the pass. Loading is from the verified local directory only (`local_files_only=True`,
`trust_remote_code=False`): a checkpoint whose config needs remote code fails to load and is refused."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from curation.gpu_pass.errors import ModelLoadError
from curation.gpu_pass.settings import ModelSpec

from . import _torch


class HfImageClassifierAdapter:
    def __init__(self, spec: ModelSpec) -> None:
        self._spec = spec
        self.labels: tuple[str, ...] | None = None
        self._model: Any = None
        self._device = "cpu"
        self._dtype: Any = None

    def load(self, files: Mapping[str, Path], device: str) -> None:
        from transformers import AutoModelForImageClassification

        directory = _torch.model_directory(files)
        self._dtype = _torch.torch_dtype(self._spec.precision)
        model = AutoModelForImageClassification.from_pretrained(
            directory, local_files_only=True, trust_remote_code=False, dtype=self._dtype
        )
        id2label = model.config.id2label
        count = int(model.config.num_labels)
        if sorted(id2label) != list(range(count)):
            raise ModelLoadError(
                f"models.{self._spec.model_id}: id2label keys {sorted(id2label)} are not 0..{count - 1}"
            )
        self.labels = tuple(str(id2label[i]) for i in range(count))
        self._model = _torch.to_device(model, device, self._dtype)
        self._device = device

    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        import torch

        pixels = _torch.batch_tensor(batch, self._device, self._dtype)
        with torch.inference_mode():
            logits = self._model(pixel_values=pixels).logits
        return np.asarray(torch.softmax(logits.float(), dim=-1).cpu().numpy(), dtype=np.float32)

    def peak_vram_mb(self) -> float | None:
        return _torch.peak_reserved_mb(self._device)

    def unload(self) -> None:
        self._model = None
        _torch.release(self._device)
