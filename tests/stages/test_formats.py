"""Header parsers for untrusted bytes: signatures, PNG chunk walk, JPEG segment walk. Hypothesis property tests run
under the derandomized `ci` profile (reviewers hunt with `explore`)."""

from __future__ import annotations

import struct

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import stage_helpers as h
from curation.decode import formats

SIGNATURES = {
    "jpeg": b"\xff\xd8\xff\xe0" + bytes(8),
    "png": formats.PNG_SIGNATURE + bytes(8),
    "gif": b"GIF89a" + bytes(8),
    "webp": b"RIFF\x00\x00\x00\x00WEBP",
    "tiff": b"II*\x00" + bytes(8),
    "bmp": b"BM" + bytes(8),
    "heif": b"\x00\x00\x00\x18ftypheic",
    "avif": b"\x00\x00\x00\x18ftypavif",
    "isobmff": b"\x00\x00\x00\x18ftypmp42",
}


@pytest.mark.parametrize("name", sorted(SIGNATURES))
def test_signature_names(name: str) -> None:
    assert formats.sniff_magic(SIGNATURES[name]) == name


def test_unknown_and_short_heads() -> None:
    assert formats.sniff_magic(b"") is None and formats.sniff_magic(b"hello world") is None
    assert formats.sniff_magic(b"\xff\xd8") is None  # two bytes are not the three-byte JPEG signature


def test_declared_mime_uses_the_builtin_table_only() -> None:
    assert formats.declared_mime("a.JPG") == "image/jpeg"
    assert formats.declared_mime("noext") is None and formats.declared_mime("x.png") == "image/png"


def test_apng_is_recognised_by_its_acTL_chunk() -> None:
    apng = h.encode(h.frames()[0], "PNG", save_all=True, append_images=h.frames()[1:], duration=50)
    assert formats.png_is_animated(apng) and not formats.png_is_animated(h.png(1))
    assert "acTL" in formats.png_chunk_types(apng) and formats.png_chunk_types(h.png(1))[0] == "IHDR"
    assert formats.png_has_chunk(h.png(1), "IEND")


def test_acTL_after_the_first_IDAT_does_not_count() -> None:
    data = h.png(1)
    idat = data.index(b"IDAT") - 4
    late = data[:idat] + h.png_chunk(b"IDAT", b"") + h.png_chunk(b"acTL", bytes(8)) + data[idat:]
    assert not formats.png_is_animated(late)


def test_c2pa_segment_found_only_before_scan() -> None:
    jpg = h.jpeg(1)
    seg = b"\xff\xeb" + struct.pack(">H", 10) + b"jumbc2pa"
    assert formats.jpeg_app11_c2pa(jpg[:2] + seg + jpg[2:])
    assert not formats.jpeg_app11_c2pa(jpg)
    assert not formats.jpeg_app11_c2pa(b"\x00\x01")


@given(st.binary(max_size=400))
def test_walkers_never_raise_and_stay_inside_the_buffer(data: bytes) -> None:
    formats.sniff_magic(data[:32])
    for kind, start, length in formats.iter_png_chunks(formats.PNG_SIGNATURE + data):
        assert (
            len(kind) == 4 and 8 + 8 <= start and start + length + 4 <= len(data) + len(formats.PNG_SIGNATURE)
        )
    formats.jpeg_app11_c2pa(b"\xff\xd8" + data)
    formats.png_is_animated(data)
    formats.png_chunk_types(data)


@given(st.lists(st.tuples(st.binary(min_size=4, max_size=4), st.binary(max_size=30)), max_size=6))
def test_png_walk_returns_the_chunks_that_were_written(chunks: list[tuple[bytes, bytes]]) -> None:
    data = formats.PNG_SIGNATURE + b"".join(h.png_chunk(k, b) for k, b in chunks)
    walked = []
    for kind, start, length in formats.iter_png_chunks(data):
        walked.append((kind.encode("latin-1"), data[start : start + length]))
        if kind == "IEND":
            break
    assert walked == chunks[: len(walked)]
    if not any(k == b"IEND" for k, _ in chunks):
        assert walked == chunks


@given(st.binary(max_size=200), st.integers(min_value=0, max_value=300))
def test_truncating_a_png_never_yields_a_chunk_that_does_not_fit(payload: bytes, cut: int) -> None:
    data = (formats.PNG_SIGNATURE + h.png_chunk(b"tEXt", payload) + h.png_chunk(b"IEND", b""))[:cut]
    for _, start, length in formats.iter_png_chunks(data):
        assert start + length + 4 <= len(data)


def test_the_ci_profile_is_the_default_and_an_explicit_profile_wins(request: pytest.FixtureRequest) -> None:
    """`--hypothesis-profile=explore` must take effect on `tests/stages` (the conftest only defaults to `ci`)."""
    chosen = request.config.getoption("--hypothesis-profile")
    expected = settings.get_profile(chosen or "ci")
    assert settings.default is not None
    assert settings.default.derandomize == expected.derandomize
    assert settings.default.max_examples == expected.max_examples
