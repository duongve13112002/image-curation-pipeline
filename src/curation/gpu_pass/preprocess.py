"""Thumbnail to model input: decode, resize or pad, normalise. Torch-free (Pillow and numpy), driven only by the
registry's `input` block, so a model's preprocessing is a profile value, never a default in code.

`pad` keeps the aspect ratio: the longer side becomes `size`, the image is centred on a `size` square filled with
the mean colour (black when the model has no mean), so the padding is zero after normalisation. `short_side` scales
the shorter side to `size` (the output shape then varies per image). `none` keeps the thumbnail's own size.
`multiple_of` (the DB text detector, T-008b) never pads: the image is scaled by the `limit_type` rule and each side is
rounded to a multiple of `multiple_of`, so the aspect ratio is kept up to that rounding (`multiple_of_size`). The
channel order (`channel_order`) is applied before the normalisation, as the detector's own pipeline reads BGR."""

from __future__ import annotations

import io
from typing import Any

import numpy as np
from PIL import Image

from .settings import InputSpec

BYTES_PER_CHANNEL_MAX = 255.0  # protocol-bound: 8-bit channels (the thumbnails are 8-bit JPEG)


def decode_thumbnail(data: bytes | Image.Image) -> Image.Image:
    """The thumbnail JPEG as an RGB image; `OSError` or `ValueError` when the bytes are not a decodable image."""
    with Image.open(io.BytesIO(data)) if isinstance(data, bytes) else data as img:
        img.load()
        return img.convert("RGB")


def multiple_of_size(width: int, height: int, spec: InputSpec) -> tuple[int, int]:
    """The (width, height) `resize: multiple_of` gives an image: the DB detector's `DetResizeForTest` rule (PaddleX
    v3.7.2 `text_detection/processors.py` `resize_image_type0`; research table of the T-008b task file): scale by `limit_type` against
    `limit_side_len` (`max`: shrink a long side above it; `min`: grow a short side below it; `resize_long`: the long side
    becomes it), truncate to integers, shrink to `max_side_limit` when the long side exceeds it, then round each side to
    the nearest multiple (Python rounding: ties to even), at least one multiple."""
    assert (
        spec.multiple_of is not None and spec.limit_side_len is not None and spec.max_side_limit is not None
    )
    side = spec.limit_side_len
    if spec.limit_type == "max":
        ratio = side / max(width, height) if max(width, height) > side else 1.0
    elif spec.limit_type == "min":
        ratio = side / min(width, height) if min(width, height) < side else 1.0
    else:  # resize_long: the registry admits no other value
        ratio = side / max(width, height)
    new_w, new_h = int(width * ratio), int(height * ratio)
    if max(new_w, new_h) > spec.max_side_limit:
        cap = spec.max_side_limit / max(new_w, new_h)
        new_w, new_h = int(new_w * cap), int(new_h * cap)
    m = spec.multiple_of
    return max(round(new_w / m) * m, m), max(round(new_h / m) * m, m)


def prepare(img: Image.Image, spec: InputSpec) -> np.ndarray:
    """One model input: float32, channels first, normalised by the registry's mean and std (when given)."""
    resample = Image.Resampling[spec.resample] if spec.resize != "none" and spec.resample else None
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
    elif spec.resize == "multiple_of":
        size = multiple_of_size(img.width, img.height, spec)
        if size != img.size:
            img = img.resize(size, resample)
    arr: np.ndarray[Any, Any] = np.asarray(img, dtype=np.float32) / BYTES_PER_CHANNEL_MAX
    if spec.channel_order == "bgr":  # the thumbnail is RGB; the model was trained on BGR
        arr = arr[:, :, ::-1]
    if spec.mean is not None:
        arr = arr - np.asarray(spec.mean, dtype=np.float32)
    if spec.std is not None:
        arr = arr / np.asarray(spec.std, dtype=np.float32)
    return np.ascontiguousarray(arr.transpose(2, 0, 1))
