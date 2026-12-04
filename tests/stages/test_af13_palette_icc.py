"""F-052: an RGB ICC profile on an opaque palette is applied."""

import struct
from typing import Any

import pytest
from PIL import Image, ImageCms

from curation.decode.features import to_rgb
from curation.decode.settings import ThumbColor


def test_palette_valid_icc() -> None:
    image = Image.new("P", (2, 2))
    image.putpalette([255, 0, 0] + [0] * 765)
    image.info["icc_profile"] = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    rgb, note = to_rgb(image, ThumbColor("discard", (0, 0, 0), "to_srgb"))
    assert note is None
    assert rgb.getpixel((0, 0)) == (255, 0, 0)


@pytest.mark.parametrize("mode", ["I;16", "LA"])
def test_real_lcms_rgb_profile_on_grayscale(mode: str) -> None:
    image = Image.new(mode, (2, 2), 32768 if mode == "I;16" else (80, 30))
    image.info["icc_profile"] = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    rgb, note = to_rgb(image, ThumbColor("discard", (0, 0, 0), "to_srgb"))
    assert note is None
    assert rgb.mode == "RGB"


def _gray_icc() -> bytes:
    source = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    count = struct.unpack_from(">I", source, 128)[0]
    tags = {}
    for index in range(count):
        name, offset, length = struct.unpack_from(">4sII", source, 132 + index * 12)
        tags[name] = source[offset : offset + length]
    selected = [(b"wtpt", tags[b"wtpt"]), (b"kTRC", tags[b"rTRC"])]
    body = bytearray(source[:128])
    body[16:20] = b"GRAY"
    body[84:100] = bytes(16)
    table = bytearray(struct.pack(">I", len(selected)))
    payload = bytearray()
    for tag, data in selected:
        offset = 128 + 4 + 12 * len(selected) + len(payload)
        table.extend(struct.pack(">4sII", tag, offset, len(data)))
        payload.extend(data)
        payload.extend(bytes(-len(payload) % 4))
    body.extend(table)
    body.extend(payload)
    struct.pack_into(">I", body, 0, len(body))
    return bytes(body)


@pytest.mark.parametrize("mode", ["I;16", "LA"])
def test_real_lcms_gray_profile_on_grayscale(mode: str) -> None:
    image = Image.new(mode, (2, 2), 32768 if mode == "I;16" else (80, 30))
    image.info["icc_profile"] = _gray_icc()
    rgb, note = to_rgb(image, ThumbColor("discard", (0, 0, 0), "to_srgb"))
    assert note is None
    assert rgb.mode == "RGB"


def test_high_depth_profile_reaches_transform(monkeypatch: pytest.MonkeyPatch) -> None:
    image = Image.new("I;16", (2, 2), 200)
    image.info["icc_profile"] = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    seen: list[str] = []

    def transform(base: Image.Image, src: Any, dst: Any, outputMode: str) -> Image.Image:
        seen.append(base.mode)
        return base.convert(outputMode)

    monkeypatch.setattr(ImageCms, "profileToProfile", transform)
    _, note = to_rgb(image, ThumbColor("discard", (0, 0, 0), "to_srgb"))
    assert seen == ["RGB"]
    assert note is None


def test_grayscale_alpha_preserves_alpha_and_profile_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    image = Image.new("LA", (1, 1), (80, 30))
    image.info["icc_profile"] = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    seen: list[str] = []

    def transform(base: Image.Image, src: Any, dst: Any, outputMode: str) -> Image.Image:
        seen.append(base.mode)
        return base.convert(outputMode)

    monkeypatch.setattr(ImageCms, "profileToProfile", transform)
    rgb, note = to_rgb(image, ThumbColor("discard", (0, 0, 0), "to_srgb"))
    assert seen == ["RGB"]
    assert rgb.getpixel((0, 0)) == (80, 80, 80)
    assert note is None
