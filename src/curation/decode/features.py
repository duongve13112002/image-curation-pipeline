"""S1 features on the decoded image: colour conversion, pHash 144, sharpness, brightness, entropy, JPEG quality
estimate, metadata marks. Every number is computed in integer arithmetic where possible so the same decoded pixels
give the same value on Windows and Linux (docs/note/N124); the few float steps are IEEE basic operations."""

from __future__ import annotations

import io
import math
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from functools import lru_cache
from typing import Any

import numpy as np
from PIL import Image

from curation.profile.enums import AI_MARKS

from . import formats
from .settings import ThumbColor

_PNG_TEXT_MARKS = {"parameters": "png_parameters", "prompt": "png_prompt", "workflow": "png_workflow"}  # N053
EXIF_SOFTWARE = 0x0131
EXIF_ORIENTATION = 0x0112
HIGH_DEPTH_MODES = ("I;16", "I;16L", "I;16B", "I;16N", "I", "F")
_COS_SCALE = 1 << 16  # integer cosine table scale: keeps every product inside int64 for grids up to 64x64
_PI = Decimal("3.14159265358979323846264338327950288419716939937510582097494459")
# IJG standard luminance quantisation table (JPEG Annex K), natural order: the base `jpeg_q_est` is measured from.
_STD_LUMA = (
    16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55,
    14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51, 87, 80, 62,
    18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
    49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99,
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class FeatureValues:
    phash: bytes
    blur_lap: float | None
    tenengrad: float | None
    brightness_mean: float
    brightness_std: float
    entropy: float
    zero_variance: bool
    jpeg_q_est: float | None
    aspect: float
    ai_meta_source: tuple[str, ...]


# ---- colour conversion -----------------------------------------------------------------------------------------
def high_depth_to_l(im: Image.Image) -> Image.Image:
    """16-bit grey scales 0..65535 to 0..255 with rounding. Pillow's own `convert('L')` CLIPS these modes (a 16-bit
    value of 256 or more becomes 255: docs/note/N121). `I` and `F` have no fixed full scale, so they are normalised
    to the image's own minimum and maximum (a flat image becomes 0)."""
    a = np.asarray(im)
    if im.mode.startswith("I;16"):
        out = ((a.astype(np.int64) * 255 + 32767) // 65535).astype(np.uint8)
    else:
        lo, hi = a.min(), a.max()
        if hi == lo:
            out = np.zeros(a.shape, np.uint8)
        else:
            span = hi.astype(np.float64) - float(lo)
            out = np.floor((a.astype(np.float64) - float(lo)) * (255.0 / span) + 0.5).astype(np.uint8)
    return Image.fromarray(out, "L")


def has_alpha(im: Image.Image) -> bool:
    return "A" in im.getbands() or "transparency" in im.info


def to_rgb(im: Image.Image, color: ThumbColor) -> tuple[Image.Image, str | None]:
    """The 8-bit RGB working image and a note (None, or `icc_unusable` when `icc: to_srgb` was asked and the embedded
    profile could not be applied: the plain conversion is used and the note travels in `files.problem`)."""
    note = None
    if im.mode in HIGH_DEPTH_MODES:
        profile = im.info.get("icc_profile")
        im = high_depth_to_l(im)
        if profile:
            im.info["icc_profile"] = profile
    if color.icc == "to_srgb" and im.info.get("icc_profile"):
        try:
            from PIL import ImageCms

            src = ImageCms.ImageCmsProfile(io.BytesIO(im.info["icc_profile"]))
            dst = ImageCms.createProfile("sRGB")
            alpha = im.getchannel("A") if im.mode == "LA" else None
            if alpha is not None:
                base = im.getchannel("L")
            elif has_alpha(im):
                base = im.convert("RGBA")
            elif im.mode in ("RGB", "CMYK", "L"):
                base = im
            else:
                base = im.convert("L" if im.mode == "1" else "RGB")
            if base.mode == "L" and src.profile.xcolor_space.strip() == "RGB":
                base = base.convert("RGB")
            mode = "RGBA" if base.mode == "RGBA" else "RGB"
            converted = ImageCms.profileToProfile(base, src, dst, outputMode=mode)
            if converted is not None:
                if alpha is not None:
                    converted.putalpha(alpha)
                im = converted
        except Exception:  # noqa: BLE001  a damaged embedded profile must not lose the image (R-001)
            note = "icc_unusable"
    if has_alpha(im):
        rgba = im.convert("RGBA")
        if color.alpha == "composite":
            background = Image.new("RGBA", rgba.size, (*color.background_rgb, 255))
            return Image.alpha_composite(background, rgba).convert("RGB"), note
        return rgba.convert("RGB"), note
    return im.convert("RGB"), note


def long_side_size(width: int, height: int, target: int, *, upscale: bool) -> tuple[int, int]:
    """Size with the long side `target` and the aspect kept, by integer rounding; unchanged when the long side
    is already <= target and `upscale` is False."""
    long, short = max(width, height), min(width, height)
    if long == target or (long < target and not upscale):
        return width, height
    other = max(1, (short * target + long // 2) // long)
    return (target, other) if width >= height else (other, target)


def resized(im: Image.Image, target: int, *, upscale: bool, resample: Image.Resampling) -> Image.Image:
    size = long_side_size(im.width, im.height, target, upscale=upscale)
    return im if size == im.size else im.resize(size, resample)


# ---- pHash -------------------------------------------------------------------------------------------------------
@lru_cache(maxsize=8)
def cosine_table(grid: int, size: int) -> np.ndarray[Any, np.dtype[np.int64]]:
    """round(cos(pi * (2x + 1) * u / (2 * size)) * 2**16) for u < grid, x < size, computed with decimal arithmetic so
    no platform `libm` is involved."""
    table = np.zeros((grid, size), np.int64)
    with localcontext() as ctx:
        ctx.prec = 60
        for u in range(grid):
            for x in range(size):
                angle = _PI * (2 * x + 1) * u / (2 * size)
                table[u, x] = int((_cos(angle) * _COS_SCALE).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))
    table.setflags(write=False)
    return table


def _cos(x: Decimal) -> Decimal:
    term, total, n = Decimal(1), Decimal(1), 0
    x2 = x * x
    while abs(term) > Decimal("1e-50"):
        n += 2
        term = -term * x2 / (n * (n - 1))
        total += term
    return total


def phash(image: Image.Image, bits: int) -> bytes:
    """`bits`-bit perceptual hash: grey image box-resized to (4g x 4g), type-II DCT (unnormalised, integer), the
    g x g lowest-frequency block (g = sqrt(bits)), bit = coefficient > median of the block's AC coefficients,
    row-major, most significant bit first. N001 names 144 bits (12 x 12)."""
    grid = math.isqrt(bits)
    size = 4 * grid
    gray = image.convert("L").resize((size, size), Image.Resampling.BOX)
    pixels = np.asarray(gray, dtype=np.int64)
    c = cosine_table(grid, size)
    coef = (c @ pixels) @ c.T  # exact integer products: no BLAS, no summation-order effects
    flat = [int(v) for v in coef.reshape(-1)]
    ac = sorted(flat[1:])
    median = ac[len(ac) // 2]
    value = 0
    for v in flat:
        value = (value << 1) | (1 if v > median else 0)
    nbytes = (bits + 7) // 8
    return (value << (nbytes * 8 - bits)).to_bytes(nbytes, "big")


# ---- sharpness and tone ------------------------------------------------------------------------------------------
def _variance(total: int, total_sq: int, n: int) -> float:
    return (n * total_sq - total * total) / (n * n)


def laplacian_variance(gray: np.ndarray[Any, Any]) -> float | None:
    """Variance of the 4-neighbour Laplacian over the interior (None under 3 pixels in a side)."""
    a = np.asarray(gray, dtype=np.int64)
    if a.shape[0] < 3 or a.shape[1] < 3:
        return None
    lap = a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:] - 4 * a[1:-1, 1:-1]
    return _variance(int(lap.sum()), int((lap * lap).sum()), lap.size)


def tenengrad(gray: np.ndarray[Any, Any]) -> float | None:
    """Mean squared Sobel gradient magnitude over the interior (None under 3 pixels in a side)."""
    a = np.asarray(gray, dtype=np.int64)
    if a.shape[0] < 3 or a.shape[1] < 3:
        return None
    gx = (a[:-2, 2:] + 2 * a[1:-1, 2:] + a[2:, 2:]) - (a[:-2, :-2] + 2 * a[1:-1, :-2] + a[2:, :-2])
    gy = (a[2:, :-2] + 2 * a[2:, 1:-1] + a[2:, 2:]) - (a[:-2, :-2] + 2 * a[:-2, 1:-1] + a[:-2, 2:])
    return int((gx * gx + gy * gy).sum()) / gx.size


def tone(gray: np.ndarray[Any, Any]) -> tuple[float, float, float]:
    """Mean, standard deviation (population) and Shannon entropy in bits of the 8-bit grey values."""
    a = np.asarray(gray, dtype=np.int64)
    n = a.size
    total, total_sq = int(a.sum()), int((a * a).sum())
    hist = np.bincount(a.reshape(-1), minlength=256)
    entropy = 0.0
    for count in hist.tolist():
        if count:
            p = count / n
            entropy -= p * math.log2(p)
    return total / n, math.sqrt(max(0.0, _variance(total, total_sq, n))), entropy


def is_zero_variance(im: Image.Image) -> bool:
    """Every pixel of every band identical, measured on the decoded image in its OWN mode: alpha is a band, and the
    raw values of 16-bit, 32-bit integer and float images count (a hard fact must not depend on `paths.thumb_color`
    or on the 8-bit scaling of the working image). Extrema are computed in C on the whole image."""
    extrema: Any = im.getextrema()
    bands = extrema if isinstance(extrema[0], tuple) else (extrema,)
    return all(lo == hi for lo, hi in bands)


def jpeg_quality_estimate(tables: dict[int, Any] | None) -> float | None:
    """IJG quality that would produce the first (luminance) table, by the scale that fits its sum to the standard
    table's. An estimate: tables written by other encoders are not IJG scalings of the standard one."""
    if not tables:
        return None
    first = tables[min(tables)]
    if len(first) != 64:
        return None
    scale = 100.0 * float(sum(first)) / sum(_STD_LUMA)
    quality = (200.0 - scale) / 2.0 if scale <= 100.0 else 5000.0 / scale
    return round(max(1.0, min(100.0, quality)), 1)


def ai_marks(im: Image.Image, data: bytes, *, metadata_errors: list[bool] | None = None) -> tuple[str, ...]:
    """Metadata marks present, in the fixed order of `AI_MARKS`. Presence only: nothing is judged here (N053)."""
    present: set[str] = set()
    text = getattr(im, "text", None) or {}
    for key, mark in _PNG_TEXT_MARKS.items():
        if im.format == "PNG" and key in text:
            present.add(mark)
    try:
        software = im.getexif().get(EXIF_SOFTWARE)
    except Exception:  # noqa: BLE001  a malformed EXIF block is "no mark", not a failed image
        software = None
        if metadata_errors is not None:
            metadata_errors.append(True)
    if software:
        present.add("exif_software")
    xmp = im.info.get("xmp") or im.info.get("XML:com.adobe.xmp")
    if isinstance(xmp, str):
        xmp = xmp.encode("utf-8", errors="replace")
    if isinstance(xmp, bytes) and b"DigitalSourceType" in xmp:
        present.add("xmp_digital_source_type")
    if (im.format == "PNG" and formats.png_has_chunk(data, "caBX")) or (
        im.format in ("JPEG", "MPO") and formats.jpeg_app11_c2pa(data)
    ):
        present.add("c2pa")
    return tuple(m for m in AI_MARKS if m in present)


def compute_features(
    rgb: Image.Image,
    *,
    bits: int,
    working_long_side: int,
    quantization: dict[int, Any] | None,
    marks: tuple[str, ...],
    zero_variance: bool,
    resample: Image.Resampling,
) -> FeatureValues:
    """Features of the oriented 8-bit RGB image. Sharpness and tone run on the grey image at the working size.
    `zero_variance` is a fact about the decoded image, measured by the caller before any conversion."""
    work = resized(rgb, working_long_side, upscale=True, resample=resample).convert("L")
    gray = np.asarray(work, dtype=np.int64)
    mean, std, entropy = tone(gray)
    return FeatureValues(
        phash=phash(rgb, bits),
        blur_lap=laplacian_variance(gray),
        tenengrad=tenengrad(gray),
        brightness_mean=mean,
        brightness_std=std,
        entropy=entropy,
        zero_variance=zero_variance,
        jpeg_q_est=jpeg_quality_estimate(quantization),
        aspect=rgb.width / rgb.height,
        ai_meta_source=marks,
    )
