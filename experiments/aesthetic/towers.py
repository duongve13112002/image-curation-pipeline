"""Image-tower wiring for already-loaded local Transformers models."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import torch
import torch.nn.functional as functional
from PIL import Image


def enforce_vram_budget(device: str, budget_bytes: int) -> None:
    """Set PyTorch's process allocation limit on the selected CUDA device."""
    if type(budget_bytes) is not int or budget_bytes <= 0:
        raise ValueError("VRAM budget must be positive")
    if device.startswith("cuda"):
        total = torch.cuda.get_device_properties(device).total_memory
        torch.cuda.set_per_process_memory_fraction(min(budget_bytes / total, 1.0), device)


def image_features(
    model: Any, processor: Any, images: Sequence[Image.Image], *, kind: str, device: str
) -> Any:
    """Return CLIP projected normalized features or SigLIP pooled features."""
    if kind not in {"clip", "siglip"} or not device or not images:
        raise ValueError("tower kind, device and images are required")
    dtype = next(model.parameters()).dtype
    pixels = processor(images=list(images), return_tensors="pt")["pixel_values"].to(
        device=device, dtype=dtype
    )
    with torch.inference_mode():
        if kind == "clip":
            features = model.get_image_features(pixel_values=pixels).pooler_output
            features = functional.normalize(features.float(), p=2, dim=-1)
        else:
            features = model(pixel_values=pixels).pooler_output
        if features.ndim != 2 or features.shape[0] != len(images) or not bool(torch.isfinite(features).all()):
            raise ValueError("invalid image tower features")
        return features
