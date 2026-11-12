"""Image preparation by `vlm.image_max_side` (decision 89): one value for every provider, role and request form.

`None` sends the original bytes untouched. A positive N sends the original bytes when the longest side is at most N,
otherwise a copy downscaled with the aspect ratio kept so the longest side is N; an image is never upscaled and the
original file is never modified (the copy lives in memory). The copy is encoded as the role says (`image.format`,
`image.jpeg_quality`); a JPEG cannot hold transparency, so an image with an alpha channel is encoded as PNG instead
and the call carries `IMAGE_FORMAT_CHANGED`, never a background colour chosen in code.

A decodable image whose own format has no media type the providers accept (HEIF, TIFF, BMP, AVIF ...) is never refused:
it is re-encoded in the role's format at its own size (or downscaled, when it is above the cap) and the call carries
`IMAGE_FORMAT_CHANGED`. An MPO file (the multi-picture JPEG that many cameras and phones write) starts as a JPEG and
is sent unchanged as `image/jpeg`; providers read its first picture."""

from __future__ import annotations

import hashlib
import io
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from PIL import Image, ImageOps

from .errors import ImageError
from .types import IMAGE_FORMAT_CHANGED, ClientWarning

# protocol-bound: the media type of each format the role may name, and of the formats Pillow reports
MIME_BY_FORMAT = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
    "GIF": "image/gif",
    "MPO": "image/jpeg",  # Pillow's name for a multi-picture JPEG: the file is a JPEG with an extra index segment
}
ROLE_FORMAT_TO_PIL = {"jpeg": "JPEG", "png": "PNG", "webp": "WEBP"}


@dataclass(frozen=True, slots=True)
class PreparedImage:
    data: bytes
    mime: str
    width: int
    height: int
    source_width: int
    source_height: int
    resized: bool  # True: a re-encoded copy; False: the original bytes
    sha256: str
    warnings: tuple[ClientWarning, ...] = ()


# Pillow reads its pixel limit from a process global. Image preparation threads share one process, so the limit is set
# only while one call opens and loads its image, and that whole span holds this lock (it serialises the decode of
# concurrent preparations in one process; the HTTP request stays outside).
_LIMIT_LOCK = threading.RLock()


@contextmanager
def _pixel_limit(limit: int) -> Iterator[None]:
    """`Image.MAX_IMAGE_PIXELS` is `limit` inside the block and what it was before after it, also on an error."""
    with _LIMIT_LOCK:
        previous = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = limit
        try:
            yield
        finally:
            Image.MAX_IMAGE_PIXELS = previous


def prepare_image(
    data: bytes, *, max_side: int | None, resample: str, max_image_pixels: int, fmt: str, jpeg_quality: int
) -> PreparedImage:
    """See the module text. `resample` is the name of a `PIL.Image.Resampling` member, `fmt` a role image format,
    `max_image_pixels` the profile's `integrity.max_image_pixels` (Pillow's decompression-bomb rule for this call)."""
    if max_side is not None and (isinstance(max_side, bool) or max_side < 1):
        raise ImageError(f"image_max_side must be null or a positive integer, got {max_side!r}")
    if isinstance(max_image_pixels, bool) or not isinstance(max_image_pixels, int) or max_image_pixels < 1:
        raise ImageError(f"max_image_pixels must be a positive integer, got {max_image_pixels!r}")
    try:
        with _pixel_limit(max_image_pixels), Image.open(io.BytesIO(data)) as probe:
            source_format = probe.format
            width, height = probe.size
            probe.verify()
    except (OSError, ValueError, Image.DecompressionBombError, SyntaxError) as exc:
        raise ImageError(f"the image cannot be read ({type(exc).__name__})") from None
    if width < 1 or height < 1:
        raise ImageError("the image has no pixels")
    mime = MIME_BY_FORMAT.get(source_format or "", "")
    within = max_side is None or max(width, height) <= max_side
    if within and mime:
        return PreparedImage(data, mime, width, height, width, height, False, _sha(data))
    notes: tuple[ClientWarning, ...] = ()
    if not mime:  # decodable, but no provider takes its format: a copy in the role's format, with a warning
        notes = (
            ClientWarning(
                IMAGE_FORMAT_CHANGED,
                "image.format",
                f"the {source_format} image has no media type the providers accept: the copy is {fmt}",
            ),
        )
    try:
        with _pixel_limit(max_image_pixels), Image.open(io.BytesIO(data)) as img:
            img.load()
            oriented = ImageOps.exif_transpose(img)  # the copy has no EXIF: bake the orientation in
            if within or max_side is None:
                small = oriented
            else:
                scale = max_side / max(oriented.size)
                new_w = max(1, round(oriented.width * scale))
                new_h = max(1, round(oriented.height * scale))
                if max(new_w, new_h) > max_side:  # rounding must never exceed the cap
                    new_w, new_h = min(new_w, max_side), min(new_h, max_side)
                small = oriented.resize((new_w, new_h), Image.Resampling[resample])
            return _encode(small, fmt, jpeg_quality, (width, height), notes)
    except ImageError:
        raise
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ImageError(f"the image cannot be resized ({type(exc).__name__})") from None


def _encode(
    img: Image.Image, fmt: str, quality: int, source: tuple[int, int], notes: tuple[ClientWarning, ...] = ()
) -> PreparedImage:
    pil_format = ROLE_FORMAT_TO_PIL.get(fmt)
    if pil_format is None:
        raise ImageError(f"image format {fmt!r} is not jpeg, png or webp")
    warnings: tuple[ClientWarning, ...] = notes
    has_alpha = img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)
    if pil_format == "JPEG" and has_alpha:
        pil_format = "PNG"
        warnings = (
            *notes,
            ClientWarning(
                IMAGE_FORMAT_CHANGED,
                "image.format",
                "the image has transparency, which JPEG cannot hold: the copy is PNG",
            ),
        )
    if img.mode == "P":
        img = img.convert("RGBA" if has_alpha else "RGB")
    elif img.mode in ("LA", "PA"):
        img = img.convert("RGBA")
    elif img.mode not in ("RGB", "RGBA", "L"):
        img = img.convert("RGB")
    if pil_format == "JPEG" and img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    out = io.BytesIO()
    options: dict[str, int] = {"quality": quality} if pil_format in ("JPEG", "WEBP") else {}
    img.save(out, format=pil_format, **options)
    blob = out.getvalue()
    return PreparedImage(
        blob,
        MIME_BY_FORMAT[pil_format],
        img.width,
        img.height,
        source[0],
        source[1],
        True,
        _sha(blob),
        warnings,
    )


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
