"""Image preparation by `vlm.image_max_side` (decision 89): sizes, ratio, no upscale, formats, orientation."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from curation.vlm import ImageError
from curation.vlm.images import PreparedImage, prepare_image
from vlm_helpers import image_bytes, make_profile

# test-only: the example profile's `integrity.max_image_pixels` (it equals Pillow's own default)
PIXELS = 89478485


def prep(
    data: bytes,
    side: int | None,
    *,
    fmt: str = "jpeg",
    quality: int = 90,
    resample: str = "LANCZOS",
    pixels: int = PIXELS,
) -> PreparedImage:
    return prepare_image(
        data, max_side=side, resample=resample, max_image_pixels=pixels, fmt=fmt, jpeg_quality=quality
    )


def size_of(p: PreparedImage) -> tuple[int, int]:
    with Image.open(io.BytesIO(p.data)) as im:
        return im.size


def test_vlm_image_max_side_null_sends_original() -> None:
    data = image_bytes((3000, 2000), "PNG")
    p = prep(data, None)
    assert p.data == data and not p.resized and (p.width, p.height) == (3000, 2000) and p.mime == "image/png"


def test_vlm_image_max_side_downscales_keep_ratio() -> None:
    p = prep(image_bytes((200, 100), "PNG"), 50)
    assert p.resized and size_of(p) == (50, 25) and p.mime == "image/jpeg"
    assert (p.source_width, p.source_height) == (200, 100)
    odd = prep(image_bytes((1000, 333), "PNG"), 100)
    w, h = size_of(odd)
    assert w == 100 and abs(h - 33.3) <= 0.5 + 1e-9


def test_vlm_image_max_side_never_upscales() -> None:
    small = image_bytes((40, 20), "PNG")
    p = prep(small, 1024)
    assert p.data == small and not p.resized
    exact = image_bytes((64, 32), "PNG")
    assert prep(exact, 64).data == exact  # at most N: unchanged, boundary included
    assert prep(image_bytes((65, 32), "PNG"), 64).resized  # one pixel over: a copy


def test_vlm_image_max_side_override_1024() -> None:
    p = prep(image_bytes((3000, 2000), "PNG"), 1024)
    assert size_of(p) == (1024, 683)


@pytest.mark.parametrize("bad", [0, -5, True])
def test_vlm_image_max_side_zero_or_non_integer_refused(bad: Any) -> None:
    with pytest.raises(ImageError, match="null or a positive integer"):
        prep(image_bytes(), bad)


def test_vlm_image_max_side_in_config_hash(root: Path) -> None:
    """The value is in the S7 stage hash, so a resume is bound to it (docs/stages/S7-vlm.md)."""
    a = make_profile(root, tweak=lambda d: d["vlm"].update(image_max_side=512))
    b = make_profile(root, tweak=lambda d: d["vlm"].update(image_max_side=1024))
    c = make_profile(root, tweak=lambda d: d["vlm"].update(image_max_side=None))
    hashes = {x.stage_hash_input("S7") for x in (a, b, c)}
    assert len(hashes) == 3


@pytest.mark.parametrize("fmt", ["jpeg", "png", "webp"])
def test_vlm_image_role_formats_and_mime(fmt: str) -> None:
    p = prep(image_bytes((120, 80), "PNG"), 60, fmt=fmt)
    assert p.mime == f"image/{fmt}" and size_of(p) == (60, 40)
    with Image.open(io.BytesIO(p.data)) as im:
        assert (im.format or "").lower() == fmt


def test_vlm_image_jpeg_quality_and_resample_come_from_the_profile_values() -> None:
    noisy = Image.effect_noise((300, 300), 60).convert("RGB")
    buf = io.BytesIO()
    noisy.save(buf, format="PNG")
    src = buf.getvalue()
    assert len(prep(src, 150, quality=15).data) < len(prep(src, 150, quality=95).data)
    assert prep(src, 150, resample="NEAREST").data != prep(src, 150, resample="LANCZOS").data


def test_vlm_image_alpha_becomes_png_with_a_warning_not_a_made_up_background() -> None:
    p = prep(image_bytes((100, 100), "PNG", "RGBA"), 50, fmt="jpeg")
    assert p.mime == "image/png"
    assert [w.code for w in p.warnings] == ["IMAGE_FORMAT_CHANGED"]
    with Image.open(io.BytesIO(p.data)) as im:
        pixel = im.getpixel((0, 0))
        assert im.mode == "RGBA" and isinstance(pixel, tuple) and pixel[3] == 128  # the alpha channel is kept
    assert prep(image_bytes((100, 100), "PNG", "RGBA"), 50, fmt="webp").warnings == ()


@pytest.mark.parametrize("mode", ["L", "P", "CMYK", "I;16", "LA", "1"])
def test_vlm_image_unusual_modes_do_not_crash(mode: str) -> None:
    img = Image.new(mode, (90, 60))
    buf = io.BytesIO()
    img.save(buf, format="PNG" if mode not in ("CMYK",) else "TIFF")
    data = buf.getvalue()
    if mode == "CMYK":  # TIFF has no accepted media type: a copy in the role format, never a refusal (P2-4)
        assert prep(data, 30).resized
        unchanged = prep(data, None)
        assert unchanged.resized and unchanged.mime == "image/jpeg" and size_of(unchanged) == (90, 60)
        assert [w.code for w in unchanged.warnings] == ["IMAGE_FORMAT_CHANGED"]
    else:
        assert size_of(prep(data, 30)) == (30, 20)


def test_vlm_image_exif_orientation_is_baked_into_the_copy() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # the image is stored sideways: rotate 90 degrees to display
    buf = io.BytesIO()
    Image.new("RGB", (200, 100), (200, 30, 30)).save(buf, format="JPEG", exif=exif)
    p = prep(buf.getvalue(), 50)
    assert size_of(p) == (25, 50)


def test_vlm_image_gif_original_passes_unchanged_and_bad_bytes_are_refused() -> None:
    gif = image_bytes((20, 20), "GIF", "L")
    p = prep(gif, None)
    assert p.data == gif and p.mime == "image/gif"
    for bad in (b"", b"not an image", image_bytes()[:30]):
        with pytest.raises(ImageError, match="cannot be read"):
            prep(bad, 50)


def _mpo_bytes() -> bytes:
    buf = io.BytesIO()
    first = Image.new("RGB", (64, 32), (200, 10, 10))
    first.save(buf, format="MPO", save_all=True, append_images=[Image.new("RGB", (64, 32), (10, 10, 200))])
    return buf.getvalue()


def test_vlm_image_mpo_jpeg_is_sent_unchanged_as_jpeg_when_not_resized() -> None:
    """P2-4: a multi-picture JPEG (many cameras and phones write it) used to be refused when it was not resized."""
    data = _mpo_bytes()
    with Image.open(io.BytesIO(data)) as probe:
        assert probe.format == "MPO"  # the premise: Pillow names this file MPO, not JPEG
    for side in (None, 1024):
        p = prep(data, side)
        assert p.data == data and p.mime == "image/jpeg" and not p.resized and p.warnings == ()
    smaller = prep(data, 16)
    assert smaller.resized and size_of(smaller) == (16, 8)


def test_vlm_image_format_without_a_media_type_is_reencoded_with_a_warning_never_refused() -> None:
    """P2-4: TIFF has no media type the providers accept; the copy is in the role format at the source size."""
    buf = io.BytesIO()
    Image.new("RGB", (50, 40), (1, 2, 3)).save(buf, format="TIFF")
    for fmt, mime in (("jpeg", "image/jpeg"), ("png", "image/png"), ("webp", "image/webp")):
        p = prep(buf.getvalue(), None, fmt=fmt)
        assert p.resized and p.mime == mime and size_of(p) == (50, 40)
        assert [(w.code, w.field) for w in p.warnings] == [("IMAGE_FORMAT_CHANGED", "image.format")]
    capped = prep(buf.getvalue(), 20)
    assert size_of(capped) == (20, 16) and [w.code for w in capped.warnings] == ["IMAGE_FORMAT_CHANGED"]


def test_vlm_image_original_file_unchanged(tmp_path: Path) -> None:
    path = tmp_path / "a.png"
    path.write_bytes(image_bytes((400, 300), "PNG"))
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    prep(path.read_bytes(), 100)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


@given(
    w=st.integers(1, 400),
    h=st.integers(1, 400),
    n=st.integers(1, 450),
)
def test_vlm_image_size_invariants_property(w: int, h: int, n: int) -> None:
    """The longest side never exceeds N, never grows past the source, and the ratio holds within one pixel."""
    p = prep(image_bytes((w, h), "PNG"), n)
    out_w, out_h = size_of(p)
    assert max(out_w, out_h) <= max(n, 0) or not p.resized
    if max(w, h) <= n:
        assert not p.resized and (out_w, out_h) == (w, h)
    else:
        assert p.resized and max(out_w, out_h) == n and out_w >= 1 and out_h >= 1
        long_src, short_src = max(w, h), min(w, h)
        assert abs(min(out_w, out_h) - short_src * n / long_src) <= 1.0


# ---- the pixel limit comes from the call, never from the process (T-PIL) ----------------------------------------------------
def test_vlm_image_pixel_limit_is_the_argument_and_a_wide_process_value_does_not_matter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    big = image_bytes((700, 700), "PNG")  # 490000 pixels: over twice 200000, under the profile value
    for process_value in (None, 100, PIXELS):  # whatever the process holds, the argument decides
        monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", process_value)
        assert prep(big, None, pixels=PIXELS).source_width == 700
        assert prep(
            big, 100, pixels=PIXELS
        ).resized  # the second open (the resize path) uses the argument too
        with pytest.raises(ImageError, match="DecompressionBombError"):
            prep(big, None, pixels=200000)
        with pytest.raises(ImageError, match="DecompressionBombError"):
            prep(big, 100, pixels=200000)  # the resize path opens it again under the same limit


def test_vlm_image_pixel_limit_boundary_is_pillows_two_times_rule() -> None:
    at_limit = image_bytes((500, 400), "PNG")  # 200000 pixels: at the limit, allowed
    twice_over = image_bytes((501, 801), "PNG")  # 401301 pixels: more than twice 200000
    assert prep(at_limit, None, pixels=200000).source_height == 400
    with pytest.raises(ImageError, match="DecompressionBombError"):
        prep(twice_over, None, pixels=200000)


def test_vlm_image_pixel_limit_is_scoped_to_the_call(monkeypatch: pytest.MonkeyPatch) -> None:
    for process_value in (None, 4242):
        monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", process_value)
        prep(image_bytes((20, 20), "PNG"), 10, pixels=50000)
        with pytest.raises(ImageError):
            prep(b"not an image", None, pixels=50000)  # an error leaves it restored too
        with pytest.raises(ImageError):
            prep(image_bytes((700, 700), "PNG"), None, pixels=1000)
        assert Image.MAX_IMAGE_PIXELS == process_value


def test_vlm_image_pixel_limit_of_concurrent_calls_does_not_cross() -> None:
    """Threads share one process: each call must see its own limit (the lock covers the span the limit is read in)."""
    import threading

    big = image_bytes((700, 700), "PNG")
    outcomes: dict[str, list[str]] = {"low": [], "high": []}

    def work(name: str, pixels: int) -> None:
        for _ in range(25):
            try:
                prep(big, 64, pixels=pixels)
                outcomes[name].append("ok")
            except ImageError:
                outcomes[name].append("refused")

    threads = [threading.Thread(target=work, args=a) for a in (("low", 200000), ("high", PIXELS))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    assert set(outcomes["low"]) == {"refused"} and set(outcomes["high"]) == {"ok"}


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "9", None])
def test_vlm_image_pixel_limit_must_be_a_positive_integer(bad: Any) -> None:
    with pytest.raises(ImageError, match="max_image_pixels"):
        prep(image_bytes(), None, pixels=bad)
