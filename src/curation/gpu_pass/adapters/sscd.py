"""`torchscript_descriptor`: the authors' TorchScript SSCD model (a descriptor per image).

`torch.jit.load` of the single verified file (SHA-256 checked by the host before this call; the file is the identity
of the model, upstream has no revision). The model answers with a 512-d descriptor per image (measured on the real
file: shape (n, 512), rows already of unit norm); the pass L2-normalises again in float32, so this adapter returns the
raw output. Preprocessing is the profile's `models.<id>.input`, not decided here."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from curation.gpu_pass.errors import ModelLoadError
from curation.gpu_pass.settings import ModelSpec

from . import _torch


class SscdAdapter:
    labels: tuple[str, ...] | None = None

    def __init__(self, spec: ModelSpec) -> None:
        self._spec = spec
        self._model: Any = None
        self._device = "cpu"
        self._dtype: Any = None

    def load(self, files: Mapping[str, Path], device: str) -> None:
        import torch

        if len(files) != 1:
            raise ModelLoadError(
                f"models.{self._spec.model_id}: a TorchScript model is one file, got {len(files)}"
            )
        (path,) = files.values()
        self._dtype = _torch.torch_dtype(self._spec.precision)
        jit_load: Any = (
            torch.jit.load
        )  # typed as Any: torch's stubs and a machine without torch must both pass mypy
        model = jit_load(str(path), map_location="cpu")
        self._model = _torch.to_device(model, device, self._dtype)
        self._device = device

    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        import torch

        pixels = _torch.batch_tensor(batch, self._device, self._dtype)
        with torch.inference_mode():
            out = self._model(pixels)
        return np.asarray(out.float().cpu().numpy(), dtype=np.float32)

    def peak_vram_mb(self) -> float | None:
        return _torch.peak_reserved_mb(self._device)

    def unload(self) -> None:
        self._model = None
        _torch.release(self._device)
