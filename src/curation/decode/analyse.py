"""One decode of one file's bytes: S0 facts, S1 features and the thumbnail. Runs inside a worker process.

The bytes are decoded at most once on the success path: `decode_pixels` is the single decoder entry (the test of the
done check counts calls to it). A failing file may be opened again to tell truncation from corruption, and a file no
Pillow plugin identifies goes to the configured fallbacks, one call each.
"""

from __future__ import annotations

import io
import warnings
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageFile, ImageOps, UnidentifiedImageError

from . import features, formats, thumbs
from .settings import DecodeSettings

# `files.status` values the analysis can decide (contracts/README.md); `unprocessed` is added by the pass itself.
OK, NON_IMAGE, CORRUPT, TRUNCATED, ANIMATED, TOO_LARGE = (
    "ok",
    "non_image",
    "corrupt",
    "truncated",
    "animated",
    "too_large",
)
FLAG_TOO_LARGE, FLAG_MULTI_FRAME = "too_large", "multi_frame"  # fixed order in `files.flags`: protocol-bound


@dataclass(frozen=True, slots=True)
class FileFacts:
    status: str
    problem: str | None
    decoder: str | None
    format: str | None
    width: int | None
    height: int | None
    mode: str | None
    n_frames: int | None
    exif_orientation: int | None
    flags: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Analysis:
    facts: FileFacts
    features: features.FeatureValues | None
    thumbnail: bytes | None
    decode_calls: int  # decoder entries used for this file (evidence for "decoded at most once")


def unknown_facts(status: str, problem: str | None) -> FileFacts:
    return FileFacts(status, problem, None, None, None, None, None, None, None, ())


def configure_process(settings: DecodeSettings) -> None:
    """Per-process library settings, applied inside every worker (never left at a library default)."""
    Image.MAX_IMAGE_PIXELS = settings.max_image_pixels
    ImageFile.LOAD_TRUNCATED_IMAGES = False
    warnings.simplefilter("ignore", Image.DecompressionBombWarning)
    import pillow_heif

    pillow_heif.register_heif_opener()
    if "opencv" in settings.decode_fallbacks:
        import os

        # OpenCV's own pixel guard, set from the same profile value before the module is imported.
        os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"] = str(settings.max_image_pixels * 2)
        import cv2

        cv2.setNumThreads(1)  # the pool already uses one process per core


def decode_pixels(im: Image.Image) -> Image.Image:
    """The single decoder entry of the success path: decode all pixels of the first frame of an opened image."""
    im.load()
    return im


def _open_only(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


def _header_size(data: bytes) -> tuple[str | None, int | None, int | None]:
    """Format and size of a file whose pixel count is over the hard limit: the header is read with the limit lifted
    and the pixels are never decoded, so the limit still guards every `load`."""
    limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = None
    try:
        with Image.open(io.BytesIO(data)) as im:
            return im.format, im.width, im.height
    except Exception:  # noqa: BLE001
        return None, None, None
    finally:
        Image.MAX_IMAGE_PIXELS = limit


def _retry_truncated(data: bytes) -> bool:
    """True when the file decodes under truncation tolerance: its data stream ends early (or is damaged late) but
    the header is sound. Structural test, no error-message matching."""
    ImageFile.LOAD_TRUNCATED_IMAGES = True
    try:
        decode_pixels(_open_only(data))
        return True
    except Exception:  # noqa: BLE001
        return False
    finally:
        ImageFile.LOAD_TRUNCATED_IMAGES = False


def analyse(data: bytes, settings: DecodeSettings) -> Analysis:
    calls = 0
    try:
        im = _open_only(data)
    except UnidentifiedImageError:
        return _fallbacks(data, settings, calls)
    except Image.DecompressionBombError:
        fmt, w, h = _header_size(data)
        return Analysis(
            FileFacts(TOO_LARGE, None, "pillow", fmt, w, h, None, None, None, ()), None, None, calls
        )
    except (OSError, ValueError, SyntaxError, EOFError):
        return Analysis(unknown_facts(CORRUPT, "open_failed"), None, None, calls)
    except MemoryError:
        return Analysis(unknown_facts("unprocessed", "decoder_exception"), None, None, calls)
    except Exception:  # noqa: BLE001  an unexpected plugin error is "could not decide", never a verdict on the file
        return Analysis(unknown_facts("unprocessed", "decoder_exception"), None, None, calls)

    fmt = im.format
    width, height, mode = im.width, im.height, im.mode
    n_frames = int(getattr(im, "n_frames", 1) or 1)
    flags: list[str] = []
    animated_name = _animated_name(fmt, data) if n_frames > 1 else None
    if n_frames > 1:
        if animated_name in settings.animated_formats or settings.other_multi_frame == "animated":
            return Analysis(
                FileFacts(ANIMATED, None, "pillow", fmt, width, height, mode, n_frames, None, ()),
                None,
                None,
                calls,
            )
        if settings.other_multi_frame == "first_frame_and_flag":
            flags.append(FLAG_MULTI_FRAME)
    if width * height > settings.max_image_pixels:
        flags.insert(
            0, FLAG_TOO_LARGE
        )  # decodable (under twice the limit) but over it: routed to review later
    calls += 1
    try:
        im = decode_pixels(im)
    except MemoryError:
        return Analysis(unknown_facts("unprocessed", "decoder_exception"), None, None, calls)
    except Image.DecompressionBombError:
        return Analysis(
            FileFacts(TOO_LARGE, None, "pillow", fmt, width, height, mode, n_frames, None, ()),
            None,
            None,
            calls,
        )
    except (OSError, ValueError, SyntaxError, EOFError):
        calls += 1
        status, problem = (TRUNCATED, None) if _retry_truncated(data) else (CORRUPT, "load_failed")
        return Analysis(
            FileFacts(status, problem, "pillow", fmt, width, height, mode, n_frames, None, tuple(flags)),
            None,
            None,
            calls,
        )
    except Exception:  # noqa: BLE001
        return Analysis(unknown_facts("unprocessed", "decoder_exception"), None, None, calls)
    return _features(im, data, settings, decoder="pillow", n_frames=n_frames, flags=tuple(flags), calls=calls)


def _animated_name(fmt: str | None, data: bytes) -> str | None:
    """`gif`, `apng` (a PNG whose `acTL` chunk the walker confirms), `webp`, else the lower-case format name."""
    if fmt == "PNG":
        return "apng" if formats.png_is_animated(data) else "png"
    return fmt.lower() if fmt else None


def _features(
    im: Image.Image,
    data: bytes,
    settings: DecodeSettings,
    *,
    decoder: str,
    n_frames: int,
    flags: tuple[str, ...],
    calls: int,
) -> Analysis:
    fmt, mode = im.format, im.mode
    width, height = im.size
    orientation: int | None = None
    try:
        raw = im.getexif().get(features.EXIF_ORIENTATION)
        orientation = int(raw) if isinstance(raw, int) and 1 <= raw <= 8 else None
    except Exception:  # noqa: BLE001
        orientation = None
    quant = getattr(im, "quantization", None)
    marks = features.ai_marks(im, data)
    oriented = ImageOps.exif_transpose(im) if orientation not in (None, 1) else im
    rgb, note = features.to_rgb(oriented, settings.thumb_color)
    values = features.compute_features(
        rgb,
        bits=settings.phash_bits,
        working_long_side=settings.working_size_long_side,
        quantization=quant,
        marks=marks,
    )
    thumb = thumbs.encode_thumbnail(rgb, settings.thumb_long_side, settings.thumb_jpeg_quality)
    facts = FileFacts(OK, note, decoder, fmt, width, height, mode, n_frames, orientation, flags)
    return Analysis(facts, values, thumb, calls)


def _fallbacks(data: bytes, settings: DecodeSettings, calls: int) -> Analysis:
    """No Pillow plugin identified the bytes. Each configured fallback gets one try; none overrules a verdict
    Pillow reached on an identified format (a decoder that tolerates truncation must not turn damage into `ok`)."""
    for name in settings.decode_fallbacks:
        if name == "opencv":
            calls += 1
            image = _opencv_decode(data)
            if isinstance(image, Image.Image):
                return _features(image, data, settings, decoder="opencv", n_frames=1, flags=(), calls=calls)
            if image == "unsupported":
                return Analysis(unknown_facts("unprocessed", "decoder_exception"), None, None, calls)
    return Analysis(unknown_facts(NON_IMAGE, None), None, None, calls)


def _opencv_decode(data: bytes) -> Image.Image | str | None:
    """A Pillow image from OpenCV's decode, None when OpenCV cannot decode, "unsupported" for a pixel type this
    pass does not convert (never a guess)."""
    import cv2
    import numpy as np

    if not data:
        return None
    try:
        arr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    except cv2.error:
        return None
    if arr is None:
        return None
    return _array_to_image(arr)


def _array_to_image(arr: Any) -> Image.Image | str:
    import cv2
    import numpy as np

    if arr.dtype == np.uint16:
        arr = ((arr.astype(np.uint32) * 255 + 32767) // 65535).astype(np.uint8)
    if arr.dtype != np.uint8:
        return "unsupported"
    if arr.ndim == 2:
        return Image.fromarray(arr, "L")
    channels = arr.shape[2]
    if channels == 3:
        return Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGR2RGB), "RGB")
    if channels == 4:
        return Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGRA2RGBA), "RGBA")
    if channels == 1:
        return Image.fromarray(arr[:, :, 0], "L")
    return "unsupported"
