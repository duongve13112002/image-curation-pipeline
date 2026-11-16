"""The per-source pass index: which committed decode shards are the CURRENT ones (contracts/README.md, Tables).

A re-cut listing (a file inserted or deleted before a shard boundary) gives new shard ids, and the shards of the old cut
stay committed under their old ids. Nothing in a shard says whether it is current, so after every shard of a source has
committed the pass writes one more small result, stage `decode_index`, that lists the current shard ids in listing order
with each shard's input digest and committed attempt id. It goes through the storage layer like any shard (data file
first, state file last, one writer per index shard on shared storage, no process-local state: decision 92), and a reader
takes exactly one `files` row per listed occurrence by following it, without replaying the listing.

A pass that changes any shard first replaces the committed index by a small "open" marker (`mark_open`, one more commit
of the same index shard, written before the first changing shard commits). The final `write_index` replaces the marker.
A reader that meets the marker, or the old index after a shard of a newer listing was committed, gets `IndexStale`
from `read_index` while a pass is unfinished or was killed. The marker lives on shared storage through the layer, so it
holds across processes and restarts (decision 92). Known limit: ONE pass per source at a time. The marker is a state
file, not a lock: if a second pass over the same source starts while the first runs, the first one's final write clears
the marker while the second's new shards are committed, and a reader can get the first pass's rows. An unparsable index
state file raises the layer's `StateFileError`, not `IndexStale`. See docs/execution.md (Pass index).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from curation.storage import ShardState, StateFileError, Storage, StorageError, shard_id_for

from .listing import IMAGE_ENTRY, INFO_REFERENCE_ENTRY, REFERENCE_ENTRY

INDEX_STAGE = "decode_index"
INDEX_FILE = "pass_index.parquet"
SWEEP_FAILED = (
    "sweep failed"  # protocol-bound: the note of a sweep that raised (a finished pass is never failed by it)
)
# protocol-bound: the one file of the "open" marker (a layer shard written by `mark_open`) and its input digest
OPEN_FILE = "pass_index_open.json"
OPEN_DIGEST = "sha256:" + hashlib.sha256(b"decode-pass-index-open").hexdigest()
INDEX_SCHEMA = pa.schema(
    [
        pa.field("source_id", pa.string(), nullable=False),
        pa.field("position", pa.int64(), nullable=False),  # order of the shard in the source's listing
        pa.field("shard_id", pa.string(), nullable=False),
        pa.field("files", pa.int64(), nullable=False),  # occurrences in the shard
        pa.field("input_digest", pa.string(), nullable=False),
        pa.field("attempt_id", pa.string(), nullable=False),  # the attempt whose state file is current
    ]
)


class IndexStale(LookupError):
    """The index cannot be trusted: it names a shard whose committed state is gone or was replaced after the index was
    written, or a pass over the source started and has not finished (the "open" marker)."""


@dataclass(frozen=True, slots=True)
class IndexEntry:
    source_id: str
    position: int
    shard_id: str
    files: int
    input_digest: str
    attempt_id: str


def index_shard_id(source_id: str, place: str = IMAGE_ENTRY) -> str:
    """The index shard of a source's image shards, or of its reference shards (decisions 273, 274): two indexes, so a
    stage that reads the image index can never meet a reference image."""
    if place == REFERENCE_ENTRY:
        return shard_id_for(source_id, "decode-reference-index")
    if place == INFO_REFERENCE_ENTRY:  # the reference folders of the source's info tree (T-REFINFO B2)
        return shard_id_for(source_id, "decode-info-reference-index")
    if place != IMAGE_ENTRY:
        raise ValueError(f"unknown listing place {place!r}")
    return shard_id_for(source_id, "decode-pass-index")


def index_digest(entries: Sequence[IndexEntry]) -> str:
    h = hashlib.sha256()
    for e in entries:
        for part in (e.source_id, str(e.position), e.shard_id, str(e.files), e.input_digest, e.attempt_id):
            raw = part.encode("utf-8", errors="surrogatepass")
            h.update(len(raw).to_bytes(8, "big"))
            h.update(raw)
    h.update(len(entries).to_bytes(8, "big"))
    return "sha256:" + h.hexdigest()


def index_table(entries: Sequence[IndexEntry]) -> pa.Table:
    cols: dict[str, list[Any]] = {f.name: [] for f in INDEX_SCHEMA}
    for e in entries:
        cols["source_id"].append(e.source_id)
        cols["position"].append(e.position)
        cols["shard_id"].append(e.shard_id)
        cols["files"].append(e.files)
        cols["input_digest"].append(e.input_digest)
        cols["attempt_id"].append(e.attempt_id)
    return pa.table(cols, schema=INDEX_SCHEMA)


def is_open_marker(state: ShardState) -> bool:
    """True for the state of the "open" marker (a pass over the source started and has not written its index yet)."""
    return any(f.key.rpartition("/")[2] == OPEN_FILE for f in state.files)


def mark_open(store: Storage, stage_hash: str, source_id: str, place: str = IMAGE_ENTRY) -> bool:
    """Replace the committed index of `source_id` by the "open" marker, unless there is none (a reader gets
    `LookupError` then) or the marker is already there; True when written. Called before the first shard of a pass that
    changes anything commits. The decision is read from the state file on shared storage, never from process memory;
    two threads or processes that both write the marker end with one complete state file (layer rule, decision 92).
    A state file that cannot be parsed is left for the final `write_index` and fails every reader meanwhile."""
    sid = index_shard_id(source_id, place)
    try:
        state = store.read_state(INDEX_STAGE, sid)
    except StateFileError:
        return False
    if state is None or is_open_marker(state):
        return False
    with store.shard_writer(INDEX_STAGE, sid, stage_hash, OPEN_DIGEST) as writer:
        writer.write_bytes(OPEN_FILE, b'{"state":"open"}')
    return True


def write_index(
    store: Storage, stage_hash: str, source_id: str, entries: Sequence[IndexEntry], place: str = IMAGE_ENTRY
) -> bool:
    """Commit the index of `source_id` unless the committed one is already exactly this (the "open" marker never is);
    True when written. A transient refusal of a read while the state file is replaced is retried by the layer."""
    ordered = sorted(entries, key=lambda e: e.position)
    sid, digest = index_shard_id(source_id, place), index_digest(ordered)
    if store.resume_check(INDEX_STAGE, sid, stage_hash, digest).done:
        return False
    with store.shard_writer(INDEX_STAGE, sid, stage_hash, digest) as writer:
        writer.write_parquet(INDEX_FILE, index_table(ordered))
    return True


def sweep_index(store: Storage, source_id: str, place: str = IMAGE_ENTRY) -> str:
    """Remove the index shard's own leftovers (superseded attempts, markers, killed writes), never a decode shard
    (decision 107) and never the attempt the state file names (`sweep_orphans` skips it, re-reads the state file before
    each removal and keeps what was superseded less than `storage.write.orphan_min_age_s` ago). A failure is a note,
    never an error of a finished pass."""
    try:
        sweep = store.sweep_orphans(INDEX_STAGE, index_shard_id(source_id, place))
    except (OSError, StorageError) as exc:
        return f"{SWEEP_FAILED}: {exc!r}"
    return f"deleted={len(sweep.deleted)} kept_young={sweep.kept_young} skipped={sweep.skipped_reason}"


def read_index(store: Storage, source_id: str, place: str = IMAGE_ENTRY) -> list[IndexEntry]:
    """The current shards of a source in listing order (image shards, or reference shards with `REFERENCE_ENTRY`);
    `LookupError` when no index is committed, `IndexStale` while a pass over the source is unfinished (the "open"
    marker)."""
    state = store.read_state(INDEX_STAGE, index_shard_id(source_id, place))
    if state is None:
        suffix = "" if place == IMAGE_ENTRY else f" ({place} shards)"
        raise LookupError(f"no committed decode index for source {source_id!r}{suffix}")
    if is_open_marker(state):
        raise IndexStale(f"a decode pass over source {source_id!r} started and did not finish; run it again")
    key = next(f.key for f in state.files if f.key.rpartition("/")[2] == INDEX_FILE)
    rows: list[dict[str, Any]] = store.read_table(state, key).to_pylist()
    return [IndexEntry(**r) for r in sorted(rows, key=lambda r: r["position"])]


def read_current_rows(
    store: Storage, source_id: str, table: str = "files", place: str = IMAGE_ENTRY
) -> Iterator[dict[str, Any]]:
    """Every row of `files` or `features` of the CURRENT shards of a source, in listing order, by following the index.
    `IndexStale` when a listed shard was replaced after the index was written or a pass is unfinished."""
    from .shard import STAGE

    for entry in read_index(store, source_id, place):
        state = store.read_state(STAGE, entry.shard_id)
        if state is None or state.attempt_id != entry.attempt_id:
            raise IndexStale(f"shard {entry.shard_id} is not the attempt {entry.attempt_id} the index lists")
        key = next(f.key for f in state.files if f.key.rpartition("/")[2] == f"{table}.parquet")
        yield from store.read_table(state, key).to_pylist()
