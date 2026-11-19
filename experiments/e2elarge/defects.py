"""Technical-defect generators (R-003: the only hard reasons): each makes bytes that the S1 integrity pass must refuse.

The expected reason code is the one the decision policy gives for the `files.status` or the fact: `TRUNCATED`,
`NON_IMAGE`, `ANIMATED`, `TOO_SMALL`, `ZERO_VARIANCE` (src/curation/decision/policy.py). `TOO_SMALL` holds only while
the run profile's `integrity.min_side_px` is above the generated side; the scorer reports tiny files apart for that
reason, and the label table keeps the generated side.
"""

from __future__ import annotations

import io
from collections.abc import Mapping
from typing import Any

from PIL import Image, ImageEnhance

from curation.ground_truth.rng import Stream
from curation.ground_truth.transforms import format_extension

# defect -> (expected hard reason, expected outcome in the answer-key vocabulary of contracts/README.md Enums)
EXPECTED: dict[str, tuple[str, str]] = {
    "truncated": ("TRUNCATED", "invalid"),
    "zero_byte": ("NON_IMAGE", "non_image"),
    "not_image": ("NON_IMAGE", "non_image"),
    "animated": ("ANIMATED", "invalid"),
    "tiny": ("TOO_SMALL", "invalid"),
    "zero_variance": ("ZERO_VARIANCE", "invalid"),
}


def _decode(data: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(data))
    im.load()
    return im.convert("RGB")


def _save(im: Image.Image, fmt: str, **kw: Any) -> bytes:
    out = io.BytesIO()
    im.save(out, format=fmt, **kw)
    return out.getvalue()


def make_defect(
    kind: str, data: bytes, ext: str, cfg: Mapping[str, Any], stream: Stream
) -> tuple[bytes, str, dict[str, Any]]:
    """Defective bytes derived from the source image `data` (extension `ext`): (bytes, extension, record)."""
    if kind == "zero_byte":
        return b"", ext.lower(), {"defect": kind}
    if kind == "not_image":
        n = cfg["not_image_bytes"]
        size = n[0] + stream.below(n[1] - n[0] + 1)
        raw = b"".join(stream.u64().to_bytes(8, "big") for _ in range(size // 8 + 1))[:size]
        return raw, ext.lower(), {"defect": kind, "bytes": size}
    im = _decode(data)
    if kind == "truncated":
        full = _save(im, "JPEG", quality=cfg["jpeg_quality"])
        lo, hi = cfg["truncate_keep"]
        keep = lo + (hi - lo) * (stream.below(1_000_001) / 1_000_000)
        cut = max(2, min(len(full) - 1, int(len(full) * keep)))
        return (
            full[:cut],
            format_extension("JPEG"),
            {"defect": kind, "keep_fraction": round(keep, 3), "bytes": cut, "of": len(full)},
        )
    if kind == "zero_variance":
        lo, hi = cfg["solid_size"]
        w, h = lo + stream.below(hi - lo + 1), lo + stream.below(hi - lo + 1)
        color = tuple(stream.below(256) for _ in range(3))
        return (
            _save(Image.new("RGB", (w, h), color), "PNG"),
            ".png",
            {"defect": kind, "size": [w, h], "color": list(color)},
        )
    if kind == "tiny":
        lo, hi = cfg["tiny_min_side_px"], cfg["tiny_max_side_px"]
        side = lo + stream.below(hi - lo + 1)
        scale = side / max(im.size)
        small = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))))
        return _save(small, "PNG"), ".png", {"defect": kind, "size": list(small.size)}
    if kind == "animated":
        fmt = stream.choice(cfg["animated_formats"])
        lo, hi = cfg["animated_frames"]
        n = lo + stream.below(hi - lo + 1)
        base = im.copy()
        base.thumbnail((256, 256))
        frames = [ImageEnhance.Brightness(base).enhance(1.0 - 0.6 * i / max(1, n - 1)) for i in range(n)]
        raw = _save(frames[0], fmt, save_all=True, append_images=frames[1:], duration=100, loop=0)
        return raw, format_extension(fmt), {"defect": kind, "format": fmt, "frames": n}
    raise ValueError(f"unknown defect {kind!r}")
