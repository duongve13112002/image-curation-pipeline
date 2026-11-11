"""Header parsers for untrusted bytes: signature name, PNG chunk walk, JPEG segment walk, declared MIME type.

Everything here is metadata (R-019): a signature never decides whether a file is an image, decoding does. The walkers
never raise on any input and never read past the buffer (Hypothesis tests in tests/stages/test_formats.py).
"""

from __future__ import annotations

import mimetypes
import struct
from collections.abc import Iterator

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"  # protocol-bound: PNG specification
_HEIF_BRANDS = (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1")  # ISO 14496-12 brands
_AVIF_BRANDS = (b"avif", b"avis")

# Built-in extension table only: `mimetypes.guess_type` would also read the machine's registry or /etc files, so the
# same name would give different metadata on two hosts.
_MIME = mimetypes.MimeTypes(filenames=())


def sniff_magic(head: bytes) -> str | None:
    """Short name of the signature at the start of the file, or None. Metadata only."""
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(PNG_SIGNATURE):
        return "png"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if head.startswith(b"BM"):
        return "bmp"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in _AVIF_BRANDS:
            return "avif"
        if brand in _HEIF_BRANDS:
            return "heif"
        return "isobmff"
    if head.startswith(b"\x00\x00\x01\x00"):
        return "ico"
    if head.startswith(b"8BPS"):
        return "psd"
    if head.startswith(b"\x00\x00\x00\x0cjP  \r\n\x87\n"):
        return "jp2"
    return None


def declared_mime(name: str) -> str | None:
    """MIME type implied by the file name's extension (what a server would declare), None if unknown."""
    guessed, _ = _MIME.guess_type(name, strict=False)
    return guessed


def png_chunk_types(data: bytes) -> list[str]:
    """Chunk types of a PNG in file order, stopping at the first chunk that does not fit in the buffer. Not a
    validator: CRCs are not checked (the decoder does that)."""
    return [t for t, _, _ in iter_png_chunks(data)]


def iter_png_chunks(data: bytes) -> Iterator[tuple[str, int, int]]:
    """Yield (type, data offset, data length) for each complete chunk header whose data fits in the buffer."""
    if not data.startswith(PNG_SIGNATURE):
        return
    pos = len(PNG_SIGNATURE)
    while pos + 8 <= len(data):
        length, raw_type = struct.unpack(">I4s", data[pos : pos + 8])
        start = pos + 8
        if start + length + 4 > len(data):  # data and CRC must fit
            return
        yield raw_type.decode("latin-1"), start, length
        pos = start + length + 4
        if raw_type == b"IEND":
            return


def png_is_animated(data: bytes) -> bool:
    """True when an `acTL` chunk (animation control) precedes the first `IDAT`, as the APNG specification requires."""
    for chunk_type, _, _ in iter_png_chunks(data):
        if chunk_type == "acTL":
            return True
        if chunk_type == "IDAT":
            return False
    return False


def png_has_chunk(data: bytes, chunk_type: str) -> bool:
    return any(t == chunk_type for t, _, _ in iter_png_chunks(data))


def jpeg_app11_c2pa(data: bytes) -> bool:
    """True when a JPEG APP11 segment carries a JUMBF box labelled `c2pa` (C2PA manifest store), found by walking
    the marker segments up to the start of scan."""
    if not data.startswith(b"\xff\xd8"):
        return False
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            return False
        marker = data[pos + 1]
        if marker == 0xFF:  # fill byte
            pos += 1
            continue
        if marker in (0x01, *range(0xD0, 0xD8)):  # standalone markers without a length
            pos += 2
            continue
        if marker in (0xD9, 0xDA):  # end of image, start of scan: metadata segments are over
            return False
        (length,) = struct.unpack(">H", data[pos + 2 : pos + 4])
        if length < 2 or pos + 2 + length > len(data):
            return False
        if marker == 0xEB and b"c2pa" in data[pos + 4 : pos + 2 + length]:
            return True
        pos += 2 + length
    return False
