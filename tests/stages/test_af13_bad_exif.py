"""F-051: valid pixels with malformed auxiliary EXIF survive orientation."""

import io
import struct
from types import SimpleNamespace
from typing import Any, cast

import pytest
from PIL import Image, ImageOps

from curation.decode import analyse as analyse_module
from curation.decode import features, thumbs
from curation.decode.analyse import analyse
from curation.decode.settings import DecodeSettings, ThumbColor


def test_bad_auxiliary_exif_does_not_discard_pixels() -> None:
    exif = b"Exif\0\0II" + struct.pack("<HIH", 42, 8, 2)
    exif += struct.pack("<HHI4s", 274, 3, 1, struct.pack("<H", 6) + b"\0\0")
    exif += struct.pack("<HHIf", 270, 11, 1, 1.25) + struct.pack("<I", 0)
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buf, format="JPEG", exif=exif)
    settings = DecodeSettings(
        100000,
        (),
        frozenset(),
        "first_frame_and_flag",
        None,
        1,
        1,
        1,
        100000,
        144,
        48,
        32,
        85,
        ThumbColor("discard", (0, 0, 0), "ignore"),
        "BILINEAR",
        "4:2:0",
        1,
        1,
        True,
        0,
        False,
        (),
        (),
        "concept.csv",
        False,
        cast(Any, None),
    )
    result = analyse(buf.getvalue(), settings)
    assert result.facts.status == "ok"
    assert result.thumbnail is not None
    assert "metadata_invalid" in result.facts.flags


def test_failed_exif_serialization_still_orients_pixels(monkeypatch: pytest.MonkeyPatch) -> None:
    image = Image.new("RGB", (2, 3))
    image.getexif()[274] = 6
    monkeypatch.setattr(ImageOps, "exif_transpose", lambda im: (_ for _ in ()).throw(ValueError()))
    sizes: list[tuple[int, int]] = []

    def flat(im: Image.Image) -> bool:
        sizes.append(im.size)
        return False

    monkeypatch.setattr(features, "is_zero_variance", flat)
    monkeypatch.setattr(features, "to_rgb", lambda im, color: (im, None))
    monkeypatch.setattr(features, "compute_features", lambda *a, **kw: None)
    monkeypatch.setattr(thumbs, "encode_thumbnail", lambda *a, **kw: b"")
    settings = SimpleNamespace(
        thumb_color=None,
        thumb_resample="BILINEAR",
        phash_bits=4,
        working_size_long_side=8,
        thumb_long_side=8,
        thumb_jpeg_quality=80,
        thumb_jpeg_subsampling="4:2:0",
    )
    result = analyse_module._features(
        image, b"", cast(Any, settings), decoder="pillow", n_frames=1, flags=(), calls=0
    )
    assert sizes == [(3, 2)]
    assert "metadata_invalid" in result.facts.flags


def test_software_exif_read_failure_marks_metadata_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    image = Image.new("RGB", (2, 3))
    calls = 0

    def getexif() -> dict[int, int]:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise ValueError("software metadata")
        return {}

    monkeypatch.setattr(image, "getexif", getexif)
    monkeypatch.setattr(features, "is_zero_variance", lambda im: False)
    monkeypatch.setattr(features, "to_rgb", lambda im, color: (im, None))
    monkeypatch.setattr(features, "compute_features", lambda *a, **kw: None)
    monkeypatch.setattr(thumbs, "encode_thumbnail", lambda *a, **kw: b"")
    settings = SimpleNamespace(
        thumb_color=None,
        thumb_resample="BILINEAR",
        phash_bits=4,
        working_size_long_side=8,
        thumb_long_side=8,
        thumb_jpeg_quality=80,
        thumb_jpeg_subsampling="4:2:0",
    )
    result = analyse_module._features(
        image, b"", cast(Any, settings), decoder="pillow", n_frames=1, flags=(), calls=0
    )
    assert "metadata_invalid" in result.facts.flags
