"""Image transforms for near-duplicate copies: `resize`, `reencode`, `crop` (Pillow).

Determinism: the same input bytes, parameters and seed give the same output bytes on one platform and one Pillow
version (the bundled libjpeg and libwebp are part of the wheel); across platforms or versions the bytes may differ,
so every transform step records the library, its version and the encoder parameters (`steps` of
`ground_truth_scenarios`). Facts about Pillow 13.0.0 (docs/note/N113): a plain `save` drops EXIF (every format) and
the ICC profile (JPEG, WebP), so EXIF and ICC are passed explicitly from the source (a real crawl carries them and
provenance marks are data, PM default 2); a mode the target format cannot hold raises `OSError`, in which case the
image is converted to RGB (recorded in the step).

`resize` and `crop` write a lossless PNG, because the profile gives them no quality value and a lossy re-save would
need a hidden encoder default. `reencode` writes the configured format and quality.
"""

from __future__ import annotations

import io
from collections.abc import Mapping
from typing import Any

import PIL
from PIL import Image

from .errors import BuildError
from .rng import Stream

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
    else:
        raise BuildError(f"unknown transform op {op!r}")
    out, converted, passed = _save(im, fmt, enc)
    record.update(encoder=enc, output_format=fmt, converted_to=converted, metadata_passed=passed)
    return out, ext, record
