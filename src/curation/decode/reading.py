"""Read each file once into one buffer and hash that buffer (docs/execution.md: one read, one decode).

The hash, the signature, and every decode attempt use the same bytes, so a file that changes during the pass cannot
give a hash and pixels from different contents. A file over `integrity.max_file_bytes` is stream-hashed (its
`content_id` exists) and never decoded.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from curation.storage import ObjectNotFound, ReadOnlyView, StorageError, StorageKeyError

from . import formats
from .listing import Entry
from .settings import DecodeSettings

# `files.problem` codes of a file that could not be read
READ_FAILED = "read_failed"
KEY_REFUSED = "key_refused"
OVER_BYTE_CAP = "over_byte_cap"
# protocol-bound: longest signature prefix `formats.sniff_magic` looks at (ISO box brand: 12 bytes)
_MAGIC_BYTES = 32


@dataclass(frozen=True, slots=True)
class ReadResult:
    content_id: str | None
    data: bytes | None  # None unless the file is to be decoded
    size: int | None
    magic: str | None
    mime: str | None
    problem: str | None


def read_and_hash(view: ReadOnlyView, entry: Entry, settings: DecodeSettings, chunk_bytes: int) -> ReadResult:
    """One read of `entry` (retried up to `runtime.retry_limit` times on a read error)."""
    mime = formats.declared_mime(entry.relative_path.rpartition("/")[2])
    for attempt in range(settings.retry_limit + 1):
        try:
            if entry.size > settings.max_file_bytes:
                return _hash_stream(view, entry, mime, chunk_bytes)
            data = _read_bounded(view, entry.relative_path, settings.max_file_bytes, chunk_bytes)
            if (
                len(data) > settings.max_file_bytes
            ):  # it grew after the listing: stream-hash it, never keep it
                return _hash_stream(view, entry, mime, chunk_bytes)
        except StorageKeyError:
            return ReadResult(None, None, None, None, mime, KEY_REFUSED)
        except (ObjectNotFound, StorageError, OSError):
            if attempt < settings.retry_limit:
                continue
            return ReadResult(None, None, None, None, mime, READ_FAILED)
        cid = "sha256:" + hashlib.sha256(data).hexdigest()
        magic = formats.sniff_magic(data[:_MAGIC_BYTES])
        return ReadResult(cid, data, len(data), magic, mime, None)
    return ReadResult(
        None, None, None, None, mime, READ_FAILED
    )  # unreachable: the loop returns on every path


def _read_bounded(view: ReadOnlyView, key: str, cap: int, chunk_bytes: int) -> bytes:
    """The file's bytes, at most `cap + 1` of them, in ranged reads of at most `chunk_bytes`: a file that grew past the
    cap after the listing is noticed by the extra byte and never held whole in memory (R-037). A short block is the
    end of the file."""
    parts: list[bytes] = []
    total = 0
    while total <= cap:
        want = min(chunk_bytes, cap + 1 - total)
        block = view.read_range(key, total, want)
        parts.append(block)
        total += len(block)
        if len(block) < want:
            break
    return b"".join(parts)


def _hash_stream(view: ReadOnlyView, entry: Entry, mime: str | None, chunk_bytes: int) -> ReadResult:
    h = hashlib.sha256()
    size = 0
    head = b""
    with view.open_reader(entry.relative_path) as reader:
        while True:
            block = reader.read(chunk_bytes)
            if not block:
                break
            if size == 0:
                head = block[:_MAGIC_BYTES]
            h.update(block)
            size += len(block)
    return ReadResult("sha256:" + h.hexdigest(), None, size, formats.sniff_magic(head), mime, OVER_BYTE_CAP)
