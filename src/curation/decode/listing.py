"""Streamed listing of an input root and its cut into shards (docs/execution.md#shards).

Order is the order the storage layer lists keys: full-key order (the UTF-8 bytes of the key) on every backend, since
T-005c (docs/storage-backends.md, listing order and input names), so the same tree gives the same cut on a local disk
and on an object store; the cut is a pure function of that order and `runtime.shard_size`. A name the layer lists but
refuses to read (not valid UTF-8, or a name Windows would open as another file) still gets its row, as `key_refused`
(decisions 108 to 110). Nothing here holds more than one shard in memory (R-037).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from curation.storage import ObjectInfo, ReadOnlyView, shard_id_for

from .settings import DecodeSettings, SourceSpec


@dataclass(frozen=True, slots=True)
class Entry:
    relative_path: str
    size: int
    modified: float


@dataclass(frozen=True, slots=True)
class ShardPlan:
    source_id: str
    shard_id: str
    entries: tuple[Entry, ...]
    digest: str  # input digest: hash of every member's path, size and modification time
    position: int = 0  # order of the shard in the source's listing (the pass index keeps it)


def concept_file_filter(spec: SourceSpec, settings: DecodeSettings) -> frozenset[str]:
    """Relative paths of the concept CSV that must never be listed (decision 67); concept text files are matched
    by base name in every folder (see `is_concept_file`)."""
    if not settings.exclude_concept_files or spec.concept_csv is None:
        return frozenset()
    name = settings.concept_csv_auto_name if spec.concept_csv == "auto" else spec.concept_csv
    return frozenset({name.replace("\\", "/").lstrip("/")})


def is_concept_file(relative_path: str, csv_paths: frozenset[str], settings: DecodeSettings) -> bool:
    if not settings.exclude_concept_files:
        return False
    if relative_path in csv_paths:
        return True
    return relative_path.rpartition("/")[2] in settings.concept_text_names


def list_source(view: ReadOnlyView, spec: SourceSpec, settings: DecodeSettings) -> Iterator[Entry]:
    """Every file under the source root except configured concept files, in the backend's listing order, one page
    at a time."""
    csv_paths = concept_file_filter(spec, settings)
    for page in view.list_pages(""):
        for info in page.items:
            if not is_concept_file(info.key, csv_paths, settings):
                yield entry_of(info)


def entry_of(info: ObjectInfo) -> Entry:
    return Entry(info.key, info.size, info.modified)


def input_digest(entries: Iterable[Entry]) -> str:
    h = hashlib.sha256()
    count = 0
    for e in entries:
        raw = e.relative_path.encode("utf-8", errors="surrogateescape")
        h.update(len(raw).to_bytes(8, "big"))
        h.update(raw)
        h.update(e.size.to_bytes(8, "big"))
        h.update(repr(e.modified).encode("ascii"))
        count += 1
    h.update(count.to_bytes(8, "big"))
    return "sha256:" + h.hexdigest()


def shard_id_of(source_id: str, entries: tuple[Entry, ...]) -> str:
    """`(source_id, first relative_path, count)` of docs/execution.md, as a storable id."""
    return shard_id_for(source_id, entries[0].relative_path, str(len(entries)))


def plan_shards(source_id: str, entries: Iterable[Entry], shard_size: int) -> Iterator[ShardPlan]:
    """Cut a stream of entries into consecutive shards of `shard_size` (the last may be shorter). Every entry lands in
    exactly one shard and the cut depends only on the order and the size."""
    if shard_size < 1:
        raise ValueError("shard_size must be >= 1")
    batch: list[Entry] = []
    position = 0
    for entry in entries:
        batch.append(entry)
        if len(batch) == shard_size:
            yield _plan(source_id, batch, position)
            batch = []
            position += 1
    if batch:
        yield _plan(source_id, batch, position)


def _plan(source_id: str, batch: list[Entry], position: int) -> ShardPlan:
    members = tuple(batch)
    return ShardPlan(source_id, shard_id_of(source_id, members), members, input_digest(members), position)
