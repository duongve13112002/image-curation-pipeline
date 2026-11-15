"""Image transforms for near-duplicate copies: `resize`, `reencode`, `crop` (Pillow).

Determinism: the same input bytes, parameters and seed give the same output bytes on one platform and one Pillow
version (the bundled libjpeg and libwebp are part of the wheel); across platforms or versions the bytes may differ,
so every transform step records the library, its version and the encoder parameters (`steps` of
`ground_truth_scenarios`). Facts about Pillow 13.0.0 (docs/note/N113): a plain `save` drops EXIF (every format) and
the ICC profile (JPEG, WebP), so EXIF and ICC are passed explicitly from the source (a real crawl carries them and
provenance marks are data, PM default 2); a mode the target format cannot hold raises `OSError`, in which case the
image is converted to RGB (recorded in the step).

`resize`, `crop`, `blur` and `watermark` write a lossless PNG, because the profile gives them no quality value and a
lossy re-save would need a hidden encoder default. `reencode` writes the configured format and quality.

`blur` and `watermark` (T-SYNTH, decision 221) are the defect ops of the `defect_positives` scenario. Their strength
parameters are all profile values; the builder records them with the seed as the label's provenance.
"""

from __future__ import annotations

import io
import math
from collections.abc import Mapping
from typing import Any

import numpy as np
import PIL
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

from .errors import BuildError
from .rng import Stream

# protocol-bound: the working modes the blur and watermark ops keep (8 bits per band); any other mode is converted
WORKING_MODES = ("L", "LA", "RGB", "RGBA")

PNG_COMPRESS_LEVEL = (
    6  # protocol-bound: zlib level of the lossless PNG; changes bytes, never pixels (recorded in steps)
)


class TransformSkip(Exception):
    """This source cannot be transformed (animated or undecodable); the builder picks another image."""


def library_record() -> dict[str, str]:
    return {"library": "Pillow", "version": PIL.__version__}


def _formats() -> dict[str, str]:
    Image.init()
    return {name.upper(): name for name in Image.SAVE}


def format_extension(fmt: str) -> str:
    """The file extension for a format: the registered one that equals the format name when there is one, else
    the first registered extension in sorted order."""
    name = fmt.upper()
    exts = sorted(e for e, f in Image.registered_extensions().items() if f == name)
    if not exts:
        raise BuildError(f"no file extension is registered for image format {fmt!r}")
    for ext in exts:
        if ext[1:].upper() == name:
            return ext
    return exts[0]


def validate_format(fmt: str) -> str:
    """The library's name for a writable format, or `BuildError` (the profile holds the format as free text)."""
    known = _formats()
    if fmt.upper() not in known:
        raise BuildError(
            f"reencode format {fmt!r} cannot be written by the image library; writable: {sorted(known)}"
        )
    format_extension(fmt)
    return known[fmt.upper()]


def validate_resample(name: str) -> Image.Resampling:
    """The library's resampling filter of that name, or `BuildError` naming the filters the library offers."""
    offered = {member.name: member for member in Image.Resampling}
    if name not in offered:
        raise BuildError(
            f"resize resample {name!r} is not a filter of the image library; offered: {sorted(offered)}"
        )
    return offered[name]


def _open(data: bytes) -> Image.Image:
    try:
        im = Image.open(io.BytesIO(data))
        if getattr(im, "n_frames", 1) > 1:
            raise TransformSkip("animated or multi-frame source")
        im.load()
    except TransformSkip:
        raise
    except Exception as exc:  # any decode failure: this source is skipped, not fatal
        raise TransformSkip(f"cannot decode: {type(exc).__name__}") from None
    return im


def _save(im: Image.Image, fmt: str, params: dict[str, Any]) -> tuple[bytes, str | None, list[str]]:
    """Encode; on a mode the format cannot hold, convert to RGB and retry. Returns (bytes, converted_to, metadata
    keys passed)."""
    keep = {k: im.info[k] for k in ("exif", "icc_profile") if k in im.info}
    for attempt, image in enumerate((im, None)):
        if image is None:
            image = im.convert("RGB")
        out = io.BytesIO()
        try:
            image.save(out, format=fmt, **params, **keep)
        except OSError:
            if attempt == 1:
                raise
            continue
        return out.getvalue(), ("RGB" if attempt == 1 else None), sorted(keep)
    raise BuildError("unreachable")  # pragma: no cover


def validate_watermark_font() -> None:
    """The text watermark uses the library's bundled default font at a profile-set size, which needs FreeType."""
    if not features.check("freetype2"):
        raise BuildError(
            "watermark text needs Pillow built with FreeType (features.check('freetype2') is false)"
        )


def _working(im: Image.Image) -> Image.Image:
    """The image in an 8-bit mode the defect ops handle; metadata (EXIF, ICC) travels with it."""
    if im.mode in WORKING_MODES:
        return im
    alpha = "A" in im.getbands() or "transparency" in im.info
    out = im.convert("RGBA" if alpha else "RGB")
    out.info.update(im.info)
    return out


def motion_blur(im: Image.Image, length_px: int, angle_degrees: float) -> Image.Image:
    """Linear motion blur: the mean of `length_px` copies of the image shifted along a line.

    Construction (pinned by `test_gt_motion_blur_kernel`): sample t = 0..L-1 sits at s = t - (L - 1) / 2 along the
    line through the pixel at `angle_degrees` (counter-clockwise from +x, image y pointing down); its integer
    offset is (floor(s cos a + 0.5), floor(-s sin a + 0.5)). Edges replicate. Pillow's `ImageFilter.Kernel` holds
    3x3 or 5x5 only (docs/note/N183), so longer lines cannot be a Pillow kernel; numpy shifts are exact and
    deterministic. The weights sum to one, so a flat image is unchanged.
    """
    arr = np.asarray(im, dtype=np.float32)
    height, width = arr.shape[:2]
    pad = length_px
    padded = np.pad(arr, ((pad, pad), (pad, pad)) + ((0, 0),) * (arr.ndim - 2), mode="edge")
    theta = math.radians(angle_degrees)
    total = np.zeros_like(arr)
    for t in range(length_px):
        s = t - (length_px - 1) / 2
        dx = math.floor(s * math.cos(theta) + 0.5)
        dy = math.floor(-s * math.sin(theta) + 0.5)
        total += padded[pad + dy : pad + dy + height, pad + dx : pad + dx + width]
    out = Image.fromarray(np.clip(np.floor(total / length_px + 0.5), 0, 255).astype(np.uint8), im.mode)
    out.info.update(im.info)
    return out


def _blur(im: Image.Image, params: Mapping[str, Any]) -> Image.Image:
    kind = params["kind"]
    if kind == "gaussian":
        out = im.filter(ImageFilter.GaussianBlur(params["radius"]))
        out.info.update(im.info)
        return out
    if kind == "motion":
        return motion_blur(im, params["length_px"], params["angle_degrees"])
    raise BuildError(f"unknown blur kind {kind!r}")


def _watermark(
    im: Image.Image, params: Mapping[str, Any], stream: Stream
) -> tuple[Image.Image, dict[str, Any]]:
    """Alpha-composite one text, drawn in the bundled default font, onto the image. The text and, for `random`, the
    box come from the seeded stream (text first, then position)."""
    if params["kind"] != "text":
        raise BuildError(f"unknown watermark kind {params['kind']!r}")
    width, height = im.size
    size_px = max(1, round(params["font_size_fraction"] * min(width, height)))
    font = ImageFont.load_default(size=size_px)
    text = stream.choice(params["texts"])
    left, top, right, bottom = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), text, font=font)
    layer = Image.new(
        "RGBA", (max(1, math.ceil(right - left)), max(1, math.ceil(bottom - top))), (0, 0, 0, 0)
    )
    ImageDraw.Draw(layer).text((-left, -top), text, font=font, fill=(*params["color"], 255))
    if params["rotation_degrees"]:
        layer = layer.rotate(params["rotation_degrees"], expand=True, resample=Image.Resampling.BICUBIC)
    opacity = params["opacity"]
    layer.putalpha(layer.getchannel("A").point([round(a * opacity) for a in range(256)]))
    box_w, box_h = layer.size
    if box_w > width or box_h > height:
        raise TransformSkip("watermark text does not fit the image")
    position = params["position"]
    if position == "random":
        x, y = stream.below(width - box_w + 1), stream.below(height - box_h + 1)
    else:
        x = {"top_left": 0, "bottom_left": 0, "center": (width - box_w) // 2}.get(position, width - box_w)
        y = {"top_left": 0, "top_right": 0, "center": (height - box_h) // 2}.get(position, height - box_h)
    base = im.convert("RGBA")
    base.alpha_composite(layer, dest=(x, y))
    out = base.convert(im.mode)
    out.info.update(im.info)
    return out, {"text": text, "font_size_px": size_px, "box": [x, y, x + box_w, y + box_h]}


def apply_transform(
    op: str, params: Mapping[str, Any], data: bytes, stream: Stream
) -> tuple[bytes, str, dict[str, Any]]:
    """Apply one configured transform. Returns (bytes, extension, record for `steps`)."""
    im = _open(data)
    width, height = im.size
    record: dict[str, Any] = {
        "op": op,
        **library_record(),
        "source_size": [width, height],
        "source_mode": im.mode,
    }
    if op == "resize":
        new = (max(1, round(width * params["scale"])), max(1, round(height * params["scale"])))
        im = im.resize(new, validate_resample(params["resample"]))
        enc: dict[str, Any] = {"compress_level": PNG_COMPRESS_LEVEL, "optimize": False}
        fmt, ext = "PNG", ".png"
        record.update(scale=params["scale"], resample=params["resample"], new_size=list(new))
    elif op == "crop":
        w2 = max(1, round(width * params["keep_fraction"]))
        h2 = max(1, round(height * params["keep_fraction"]))
        x0, y0 = stream.below(width - w2 + 1), stream.below(height - h2 + 1)
        box = (x0, y0, x0 + w2, y0 + h2)
        im = im.crop(box)
        enc = {"compress_level": PNG_COMPRESS_LEVEL, "optimize": False}
        fmt, ext = "PNG", ".png"
        record.update(keep_fraction=params["keep_fraction"], box=list(box))
    elif op == "reencode":
        fmt = validate_format(params["format"])
        ext = format_extension(fmt)
        enc = {"quality": params["quality"]}
        if fmt == "JPEG":
            enc.update(optimize=False, progressive=False)
        record.update(format=fmt, quality=params["quality"])
    elif op in ("blur", "watermark"):
        im = _working(im)
        record["working_mode"] = im.mode
        enc = {"compress_level": PNG_COMPRESS_LEVEL, "optimize": False}
        fmt, ext = "PNG", ".png"
        if op == "blur":
            im = _blur(im, params)
            record.update(params)
        else:
            im, drawn = _watermark(im, params, stream)
            record.update(params)  # list values (texts, color) are lists already: the record goes into JSON
            record.update(drawn)
    else:
        raise BuildError(f"unknown transform op {op!r}")
    out, converted, passed = _save(im, fmt, enc)
    record.update(encoder=enc, output_format=fmt, converted_to=converted, metadata_passed=passed)
    return out, ext, record
