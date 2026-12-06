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

from curation.profile.enums import IMAGE_FORMAT_NAMES
from curation.vlm import ImageError
from curation.vlm.images import FORMAT_NAME_BY_PIL, MIME_BY_NAME, PreparedImage, prepare_image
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
    accepted: frozenset[str] = frozenset(IMAGE_FORMAT_NAMES),
) -> PreparedImage:
    return prepare_image(
        data,
        max_side=side,
        resample=resample,
        max_image_pixels=pixels,
        fmt=fmt,
        jpeg_quality=quality,
        accepted=accepted,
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


def test_vlm_accepted_image_formats_are_in_the_s7_config_hash(root: Path) -> None:
    """Pre-mortem 5: the list decides which bytes are sent, so a resume is bound to it."""

    def formats(*names: str) -> Any:
        return make_profile(
            root, tweak=lambda d: d["vlm"]["backends"]["main"].update(accepted_image_formats=list(names))
        )

    hashes = {
        formats("jpeg", "png").stage_hash_input("S7"),
        formats("jpeg", "png", "webp").stage_hash_input("S7"),
    }
    assert len(hashes) == 2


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


def _sideways_jpeg() -> bytes:
    exif = Image.Exif()
    exif[0x0112] = 6
    buf = io.BytesIO()
    Image.new("RGB", (200, 100), (200, 30, 30)).save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


def _raise(*_a: Any, **_k: Any) -> Any:
    raise SyntaxError("broken EXIF")  # a Pillow EXIF parse error is not OSError or ValueError


def test_vlm_image_failed_exif_transpose_applies_the_orientation_value_and_keeps_the_pixels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-AF-27: `exif_transpose` failing used to turn a decodable image into an ImageError (lost to S7, R-001)."""
    import curation.vlm.images as images

    monkeypatch.setattr(images.ImageOps, "exif_transpose", _raise)
    p = prep(_sideways_jpeg(), 50)
    assert size_of(p) == (25, 50) and not p.warnings


def test_vlm_image_unreadable_orientation_sends_the_pixels_as_stored_with_a_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import curation.vlm.images as images

    monkeypatch.setattr(images.ImageOps, "exif_transpose", _raise)
    monkeypatch.setattr(images.Image.Image, "getexif", _raise)
    p = prep(_sideways_jpeg(), 50)
    assert size_of(p) == (50, 25)
    assert [w.code for w in p.warnings] == ["IMAGE_ORIENTATION_IGNORED"]
    assert "SyntaxError, then SyntaxError" in p.warnings[0].message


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


# ---- `vlm.backends.<name>.accepted_image_formats` (T-012a follow-up): which formats are sent as the original bytes ----
ALL_FORMATS = frozenset(IMAGE_FORMAT_NAMES)
ROLE_MIME = {"jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


def _format_bytes(name: str, mode: str = "RGB") -> bytes:
    return image_bytes((64, 32), name.upper(), "L" if name == "gif" else mode)


@pytest.mark.parametrize("name", IMAGE_FORMAT_NAMES)
def test_vlm_image_a_listed_format_is_never_reencoded(name: str) -> None:
    """Pre-mortem 1: a source in a listed format is sent as the original bytes, with or without a cap, no note."""
    data = _format_bytes(name)
    for side in (None, 1024, 64):
        p = prep(data, side, accepted=frozenset({name}))
        assert p.data == data and not p.resized and p.warnings == ()
    alpha = image_bytes((64, 32), "PNG", "RGBA")
    assert (
        prep(alpha, 1024, accepted=frozenset({"png"})).data == alpha
    )  # alpha is kept too: nothing is re-encoded


@pytest.mark.parametrize("name", IMAGE_FORMAT_NAMES)
def test_vlm_image_a_format_the_backend_does_not_list_is_sent_as_the_role_copy(name: str) -> None:
    """Pre-mortem 2 (the phase B defect: WebP within the cap reached a decoder that cannot read it): a source whose
    format is not listed takes the re-encode path at its own size, in the role's format, with no new note."""
    data = _format_bytes(name)
    for role_format in ("jpeg", "png", "webp"):
        p = prep(data, 1024, fmt=role_format, accepted=ALL_FORMATS - {name})
        assert p.resized and p.mime == ROLE_MIME[role_format] and size_of(p) == (64, 32)
        assert (
            p.warnings == ()
        )  # re-encoded bytes may equal the source (PNG to PNG); `resized` marks the copy


def test_vlm_image_webp_within_the_cap_is_reencoded_when_the_backend_lists_no_webp() -> None:
    data = image_bytes((64, 32), "WEBP")
    p = prep(data, 1024, accepted=frozenset({"jpeg", "png"}))
    assert p.mime == "image/jpeg" and p.resized and p.data[:2] == b"\xff\xd8" and size_of(p) == (64, 32)
    assert prep(data, 1024, accepted=frozenset({"jpeg", "png", "webp"})).data == data


def test_vlm_image_the_format_name_tables_agree_with_the_profile_enum() -> None:
    assert set(FORMAT_NAME_BY_PIL.values()) == set(MIME_BY_NAME) == set(IMAGE_FORMAT_NAMES)


def test_vlm_image_mpo_counts_as_jpeg_for_the_list() -> None:
    data = _mpo_bytes()
    assert prep(data, 1024, accepted=frozenset({"jpeg"})).data == data
    p = prep(data, 1024, accepted=frozenset({"png", "webp"}), fmt="png")
    assert p.resized and p.mime == "image/png"


def test_vlm_image_png_under_a_jpeg_only_backend_takes_the_old_larger_image_path() -> None:
    """Pre-mortem: nothing new is refused. An opaque PNG becomes the role's JPEG exactly as an independent encode of
    its pixels; a PNG with alpha becomes a PNG with the existing note (the old path), still sent, never refused."""
    opaque = image_bytes((100, 60), "PNG", "RGB", (10, 200, 30))
    p = prep(opaque, 1024, accepted=frozenset({"jpeg"}), quality=77)
    expected = io.BytesIO()
    with Image.open(io.BytesIO(opaque)) as src:
        src.convert("RGB").save(expected, format="JPEG", quality=77)
    assert p.resized and p.mime == "image/jpeg" and p.data == expected.getvalue() and p.warnings == ()
    rgba = image_bytes((100, 60), "PNG", "RGBA")
    q = prep(rgba, 1024, accepted=frozenset({"jpeg"}))
    assert q.mime == "image/png" and [w.code for w in q.warnings] == ["IMAGE_FORMAT_CHANGED"]
    with Image.open(io.BytesIO(q.data)) as im:
        pixel = im.getpixel((0, 0))
        assert im.mode == "RGBA" and isinstance(pixel, tuple) and pixel[3] == 128
    above_the_cap = prep(image_bytes((200, 120), "PNG", "RGBA"), 100, accepted=frozenset({"jpeg"}))
    assert above_the_cap.mime == "image/png"  # the same alpha rule on the path an oversize image takes


def _oriented(fmt: str) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = 6  # stored sideways: rotate 90 degrees to display
    buf = io.BytesIO()
    Image.new("RGB", (60, 30), (200, 30, 30)).save(buf, format=fmt, exif=exif)
    return buf.getvalue()


def test_vlm_image_orientation_unchanged_path_keeps_the_exif_and_the_reencoded_path_bakes_it_in() -> None:
    """Pre-mortem 4: the unchanged path is the original bytes (EXIF kept, the provider's reader applies it, as before
    this change); the re-encoded path applies the orientation and carries no EXIF."""
    jpeg = _oriented("JPEG")
    kept = prep(jpeg, 1024, accepted=frozenset({"jpeg"}))
    with Image.open(io.BytesIO(kept.data)) as im:
        assert kept.data == jpeg and im.getexif().get(0x0112) == 6
    webp = _oriented("WEBP")
    baked = prep(webp, 1024, accepted=frozenset({"jpeg", "png"}))
    with Image.open(io.BytesIO(baked.data)) as im:
        assert baked.resized and im.size == (30, 60) and 0x0112 not in im.getexif()


def test_vlm_image_the_accepted_list_has_no_default() -> None:
    with pytest.raises(TypeError, match="accepted"):
        prepare_image(  # type: ignore[call-arg]
            image_bytes(),
            max_side=1024,
            resample="LANCZOS",
            max_image_pixels=PIXELS,
            fmt="jpeg",
            jpeg_quality=90,
        )
