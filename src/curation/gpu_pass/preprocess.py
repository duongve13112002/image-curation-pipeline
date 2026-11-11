"""Thumbnail to model input: decode, resize or pad, normalise. Torch-free (Pillow and numpy), driven only by the
registry's `input` block, so a model's preprocessing is a profile value, never a default in code.

`pad` keeps the aspect ratio: the longer side becomes `size`, the image is centred on a `size` square filled with
the mean colour (black when the model has no mean), so the padding is zero after normalisation. `short_side` scales
the shorter side to `size` (the output shape then varies per image). `none` keeps the thumbnail's own size."""

from __future__ import annotations

import io
from typing import Any

import numpy as np
from PIL import Image

from .settings import InputSpec

BYTES_PER_CHANNEL_MAX = 255.0  # protocol-bound: 8-bit channels (the thumbnails are 8-bit JPEG)


def decode_thumbnail(data: bytes) -> Image.Image:
    """The thumbnail JPEG as an RGB image; `OSError` or `ValueError` when the bytes are not a decodable image."""
    with Image.open(io.BytesIO(data)) as img:
        img.load()
        return img.convert("RGB")


def prepare(img: Image.Image, spec: InputSpec) -> np.ndarray:
    """One model input: float32, channels first, normalised by the registry's mean and std (when given)."""
    resample = Image.Resampling[spec.resample]
    if spec.resize == "squash":
        assert spec.size is not None
        img = img.resize((spec.size, spec.size), resample)
    elif spec.resize == "short_side":
        assert spec.size is not None
        w, h = img.size
        scale = spec.size / min(w, h)
        img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), resample)
    elif spec.resize == "pad":
        assert spec.size is not None
        w, h = img.size
        scale = spec.size / max(w, h)
        inner = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), resample)
        fill = (
            tuple(round(m * BYTES_PER_CHANNEL_MAX) for m in spec.mean) if spec.mean is not None else (0, 0, 0)
        )
        canvas = Image.new("RGB", (spec.size, spec.size), fill)
        canvas.paste(inner, ((spec.size - inner.width) // 2, (spec.size - inner.height) // 2))
        img = canvas
    arr: np.ndarray[Any, Any] = np.asarray(img, dtype=np.float32) / BYTES_PER_CHANNEL_MAX
    if spec.mean is not None:
        arr = arr - np.asarray(spec.mean, dtype=np.float32)
    if spec.std is not None:
        arr = arr / np.asarray(spec.std, dtype=np.float32)
    return np.ascontiguousarray(arr.transpose(2, 0, 1))
