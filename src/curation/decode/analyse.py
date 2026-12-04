"""One decode of one file's bytes: S0 facts, S1 features and the thumbnail. Runs inside a worker process.

The bytes are decoded at most once on the success path: `decode_pixels` is the single decoder entry (the test of the
done check counts calls to it). A failing file may be opened again to tell truncation from corruption, and a file no
Pillow plugin identifies goes to the configured fallbacks, one call each.
"""

from __future__ import annotations

import io
import sys
import threading
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageFile, ImageOps, UnidentifiedImageError

from . import features, formats, thumbs
from .opencv_guard import load_opencv, opencv_pixel_limit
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
# `files.problem` of a `corrupt` row whose open failed: no fallback was configured, or one was consulted and declined
PROBLEM_OPEN_FAILED, PROBLEM_OPEN_DECLINED = "open_failed", "open_failed_fallback_declined"
# What `_opencv_decode` answers besides an image or None (internal markers of this module: protocol-bound)
CV_TOO_LARGE, CV_UNSUPPORTED = "too_large", "unsupported"
# artifact-bound: how OpenCV's pixel-count refusal names itself in the pinned build (opencv-python-headless 5.0.0.93,
# imgcodecs/src/loadsave.cpp:79, error code -215). The function raises for three different checks (width above zero,
# width cap, pixel count), so BOTH fields must match. The function name is compared WITHOUT its `cv::` qualifier: the
# qualifier is the compiler's (`__FUNCTION__` on MSVC prints it, `__func__` on gcc/clang is assumed not to), so it is not
# part of OpenCV's identity. Measured spelling on Windows: `cv::validateInputImageSize`; the Linux spelling is an
# assumption until CI (docs/note/N125). Anything else is not a size refusal: the caller answers `unprocessed`.
# Pinned by tests/stages/test_facts.py against the installed OpenCV in a fresh process.
CV_SIZE_REFUSAL_FUNC = "validateInputImageSize"
CV_SIZE_REFUSAL_EXPR = "pixels <= CV_IO_MAX_IMAGE_PIXELS"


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
    """Per-process library settings, applied inside every worker (never left at a library default).

    A spawned worker owns its process, so nothing is restored there. A caller that shares its process with other code
    (the `InlinePool` double, a test) uses `scoped_process`, which puts every restorable setting back."""
    _apply(settings)


def _apply(settings: DecodeSettings) -> int | None:
    """`configure_process` body; returns OpenCV's thread count before it was set to 1 (None: OpenCV not in use)."""
    Image.MAX_IMAGE_PIXELS = settings.max_image_pixels
    ImageFile.LOAD_TRUNCATED_IMAGES = False
    warnings.simplefilter("ignore", Image.DecompressionBombWarning)
    import pillow_heif

    pillow_heif.register_heif_opener()
    if "opencv" in settings.decode_fallbacks:
        # OpenCV's own pixel guard, from the same profile value, is read only when `cv2` is first imported: the guard
        # module sets it before that import and REFUSES (`OpenCVLimitError`) when `cv2` was loaded earlier without it
        # (docs/note/N125), never running unguarded.
        cv2 = load_opencv(opencv_pixel_limit(settings.max_image_pixels), enforce=True)
        before: int = cv2.getNumThreads()
        cv2.setNumThreads(1)  # the pool already uses one process per core
        return before
    return None


# artifact-bound: the format name `pillow_heif.register_heif_opener` registers in Pillow's tables
# (pillow_heif/as_plugin.py: `HeifImageFile.format`)
_HEIF = "HEIF"
_HeifEntries = tuple[bool, bool, bool, bool, bool, frozenset[str]]


def _heif_entries() -> _HeifEntries:
    """Which of Pillow's registry tables hold the HEIF opener (id list, open, mime, save, save-all) and its extensions."""
    return (
        _HEIF in Image.ID,
        _HEIF in Image.OPEN,
        _HEIF in Image.MIME,
        _HEIF in Image.SAVE,
        _HEIF in Image.SAVE_ALL,
        frozenset(ext for ext, name in Image.EXTENSION.items() if name == _HEIF),
    )


def _forget_heif(before: _HeifEntries) -> None:
    """Remove only the HEIF entries that were absent in `before`. Never a whole-table restore: Pillow's lazy `init()`
    adds other plugins to the same tables and marks itself done, so a rewound table would stop them opening."""
    was_id, was_open, was_mime, was_save, was_save_all, was_ext = before
    if not was_id and _HEIF in Image.ID:
        Image.ID.remove(_HEIF)
    for table, was in (
        (Image.OPEN, was_open),
        (Image.MIME, was_mime),
        (Image.SAVE, was_save),
        (Image.SAVE_ALL, was_save_all),
    ):
        if not was:
            table.pop(_HEIF, None)
    for ext in [e for e, name in Image.EXTENSION.items() if name == _HEIF and e not in was_ext]:
        del Image.EXTENSION[ext]


@dataclass(slots=True)
class _Baseline:
    """What the process held before the first open scope applied the decode settings."""

    limit: int | None
    truncated: bool
    heif: _HeifEntries
    warnings_scope: warnings.catch_warnings
    threads: int | None = None  # OpenCV's thread count before it was first set to 1


# Scopes are shared, not stacked: threads or tests may open and close them in any order (two `InlinePool`s alive at once),
# so the baseline is taken by the first scope to open and put back by the last one to close.
_SCOPE_LOCK = threading.Lock()
_scope_depth = 0
_baseline: _Baseline | None = None


def _open_scope(settings: DecodeSettings) -> None:
    global _scope_depth, _baseline
    with _SCOPE_LOCK:
        if _scope_depth == 0:
            cm = warnings.catch_warnings()  # puts the filter list back when the last scope closes
            cm.__enter__()
            _baseline = _Baseline(
                Image.MAX_IMAGE_PIXELS, ImageFile.LOAD_TRUNCATED_IMAGES, _heif_entries(), cm
            )
        _scope_depth += 1
        try:
            threads = _apply(settings)
        except BaseException:
            _close_scope_locked()
            raise
        if _baseline is not None and _baseline.threads is None:
            _baseline.threads = threads


def _close_scope() -> None:
    with _SCOPE_LOCK:
        _close_scope_locked()


def _close_scope_locked() -> None:
    global _scope_depth, _baseline
    _scope_depth -= 1
    if _scope_depth > 0 or _baseline is None:
        return
    base, _baseline = _baseline, None
    try:
        if base.threads is not None and "cv2" in sys.modules:
            sys.modules["cv2"].setNumThreads(base.threads)
        _forget_heif(base.heif)
        Image.MAX_IMAGE_PIXELS, ImageFile.LOAD_TRUNCATED_IMAGES = base.limit, base.truncated
    finally:
        base.warnings_scope.__exit__(None, None, None)


@contextmanager
def scoped_process(settings: DecodeSettings) -> Iterator[None]:
    """`configure_process` for a caller that shares its process: when the last open scope closes, Pillow's pixel limit,
    its truncation switch, the warning filters, the HEIF opener (when a scope added it) and OpenCV's thread count are
    what they were before the first one opened. Scopes may close in any order; while several are open, the settings of
    the latest one to open apply.

    Not restorable, and left alone on purpose: the `cv2` import and `OPENCV_IO_MAX_IMAGE_PIXELS` (OpenCV reads it once
    at import and an import cannot be undone, docs/note/N125; `opencv_guard` refuses a mismatched limit instead)."""
    _open_scope(settings)
    try:
        yield
    finally:
        _close_scope()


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
        # Pillow raises these classes both for a damaged header and for a layout it does not implement, so one
        # decoder's refusal is not yet a verdict: the configured fallbacks get the file too (R-001, R-003).
        return _fallbacks(data, settings, calls, open_failed=True)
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
    raw_flat: bool | None = None,
) -> Analysis:
    """`raw_flat` is the flatness of the decoder's own pixel array when `im` is already a narrowed copy of it."""
    fmt, mode = im.format, im.mode
    width, height = im.size
    orientation: int | None = None
    try:
        raw = im.getexif().get(features.EXIF_ORIENTATION)
        orientation = int(raw) if isinstance(raw, int) and 1 <= raw <= 8 else None
    except Exception:  # noqa: BLE001
        orientation = None
        flags = (*flags, "metadata_invalid")
    quant = getattr(im, "quantization", None)
    metadata_errors: list[bool] = []
    marks = features.ai_marks(im, data, metadata_errors=metadata_errors)
    if metadata_errors and "metadata_invalid" not in flags:
        flags = (*flags, "metadata_invalid")
    try:
        oriented = ImageOps.exif_transpose(im) if orientation not in (None, 1) else im
    except Exception:  # noqa: BLE001 - metadata must not discard successfully decoded pixels
        if "metadata_invalid" not in flags:
            flags = (*flags, "metadata_invalid")
        methods = {
            2: Image.Transpose.FLIP_LEFT_RIGHT,
            3: Image.Transpose.ROTATE_180,
            4: Image.Transpose.FLIP_TOP_BOTTOM,
            5: Image.Transpose.TRANSPOSE,
            6: Image.Transpose.ROTATE_270,
            7: Image.Transpose.TRANSVERSE,
            8: Image.Transpose.ROTATE_90,
        }
        oriented = im.transpose(methods[orientation]) if orientation in methods else im
    # a hard fact: measured on the decoded image, before any conversion
    flat = features.is_zero_variance(oriented) if raw_flat is None else raw_flat
    rgb, note = features.to_rgb(oriented, settings.thumb_color)
    resample = Image.Resampling[
        settings.thumb_resample
    ]  # the one key of both resizes: working size and thumbnail
    values = features.compute_features(
        rgb,
        bits=settings.phash_bits,
        working_long_side=settings.working_size_long_side,
        quantization=quant,
        marks=marks,
        zero_variance=flat,
        resample=resample,
    )
    thumb = thumbs.encode_thumbnail(
        rgb,
        settings.thumb_long_side,
        settings.thumb_jpeg_quality,
        resample=resample,
        subsampling=settings.thumb_jpeg_subsampling,
    )
    facts = FileFacts(OK, note, decoder, fmt, width, height, mode, n_frames, orientation, flags)
    return Analysis(facts, values, thumb, calls)


def _fallbacks(data: bytes, settings: DecodeSettings, calls: int, *, open_failed: bool = False) -> Analysis:
    """Pillow could not open the bytes: no plugin identified them (`open_failed` False) or the identified format's
    header raised (`open_failed` True). Each configured fallback gets one try. No fallback overrules a verdict Pillow
    reached on a file it opened (a decoder that tolerates truncation must not turn damage into `ok`); here Pillow
    reached none. When no decoder accepts the file the hard status stays, and for an open error the `problem` code
    records whether a second decoder was consulted."""
    consulted = False
    for name in settings.decode_fallbacks:
        if name == "opencv":
            consulted = True
            calls += 1
            image = _opencv_decode(data)
            if isinstance(image, tuple):
                picture, raw_flat = image
                # the same pixel-count comparison as the Pillow path: decodable but above the limit is flagged
                flags = (
                    (FLAG_TOO_LARGE,) if picture.width * picture.height > settings.max_image_pixels else ()
                )
                return _features(
                    picture,
                    data,
                    settings,
                    decoder="opencv",
                    n_frames=1,
                    flags=flags,
                    calls=calls,
                    raw_flat=raw_flat,
                )
            if image == CV_TOO_LARGE:
                # The same status the Pillow path gives an image above twice the limit (`analyse`, the bomb branch). OpenCV
                # refuses before it reports a size and Pillow cannot read the header of a format it does not know, so
                # `format`, `width` and `height` stay empty, as when `_header_size` finds no header (docs/note/N125).
                return Analysis(
                    FileFacts(TOO_LARGE, None, "opencv", None, None, None, None, None, None, ()),
                    None,
                    None,
                    calls,
                )
            if image == CV_UNSUPPORTED:
                return Analysis(unknown_facts("unprocessed", "decoder_exception"), None, None, calls)
    if open_failed:
        problem = PROBLEM_OPEN_DECLINED if consulted else PROBLEM_OPEN_FAILED
        return Analysis(unknown_facts(CORRUPT, problem), None, None, calls)
    return Analysis(unknown_facts(NON_IMAGE, None), None, None, calls)


def _opencv_decode(data: bytes) -> tuple[Image.Image, bool] | str | None:
    """A Pillow image from OpenCV's decode plus the flatness of OpenCV's own array (a 16-bit image is narrowed to 8
    bits for the Pillow copy, which would hide a faint image), None when OpenCV answers that it cannot decode (no
    image returned, nothing raised: no decoder recognises the file), `CV_TOO_LARGE` when OpenCV refused the pixel
    count, `CV_UNSUPPORTED` for a pixel type this pass does not convert and for any other error OpenCV raised: an
    exception is not an answer about the file, so it is never a verdict (never a guess)."""
    import cv2
    import numpy as np

    if not data:
        return None
    try:
        arr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    except cv2.error as exc:
        return CV_TOO_LARGE if _is_size_refusal(exc) else CV_UNSUPPORTED
    if arr is None:
        return None
    picture = _array_to_image(arr)
    if isinstance(picture, str):
        return picture
    flat = bool((arr.min(axis=(0, 1)) == arr.max(axis=(0, 1))).all())  # every band, raw values
    return picture, flat


def _is_size_refusal(exc: BaseException) -> bool:
    """True only when OpenCV refused the PIXEL COUNT (`OPENCV_IO_MAX_IMAGE_PIXELS`, set in `configure_process`): the
    structured `func` (unqualified) and the failed-expression field `err` must both match. The same function also
    refuses a zero width and a width above OpenCV's cap; those are not the pixel rule and give `unprocessed`, as does
    an error missing either field or from a build that spells them otherwise (never a verdict from a guess)."""
    func, expr = getattr(exc, "func", None), getattr(exc, "err", None)
    if not isinstance(func, str) or not isinstance(expr, str):
        return False
    return func.rsplit("::", 1)[-1] == CV_SIZE_REFUSAL_FUNC and expr == CV_SIZE_REFUSAL_EXPR


def _array_to_image(arr: Any) -> Image.Image | str:
    import cv2
    import numpy as np

    if arr.dtype == np.uint16:
        arr = ((arr.astype(np.uint32) * 255 + 32767) // 65535).astype(np.uint8)
    if arr.dtype != np.uint8:
        return CV_UNSUPPORTED
    if arr.ndim == 2:
        return Image.fromarray(arr, "L")
    channels = arr.shape[2]
    if channels == 3:
        return Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGR2RGB), "RGB")
    if channels == 4:
        return Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGRA2RGBA), "RGBA")
    if channels == 1:
        return Image.fromarray(arr[:, :, 0], "L")
    return CV_UNSUPPORTED
