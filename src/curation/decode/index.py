"""The per-source pass index: which committed decode shards are the CURRENT ones (contracts/README.md, Tables).

A re-cut listing (a file inserted or deleted before a shard boundary) gives new shard ids, and the shards of the old cut
stay committed under their old ids. Nothing in a shard says whether it is current, so after every shard of a source has
committed the pass writes one more small result, stage `decode_index`, that lists the current shard ids in listing order
with each shard's input digest and committed attempt id. It goes through the storage layer like any shard (data file
first, state file last, one writer per index shard on shared storage, no process-local state: decision 92), and a reader
takes exactly one `files` row per listed occurrence by following it, without replaying the listing.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from curation.storage import Storage, shard_id_for

from .retry import retry_permission_error

INDEX_STAGE = "decode_index"
INDEX_FILE = "pass_index.parquet"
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
    """The index names a shard whose committed state is gone or was replaced after the index was written."""


@dataclass(frozen=True, slots=True)
class IndexEntry:
    source_id: str
    position: int
    shard_id: str
    files: int
    input_digest: str
    attempt_id: str


def index_shard_id(source_id: str) -> str:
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


def write_index(
    store: Storage,
    stage_hash: str,
    source_id: str,
    entries: Sequence[IndexEntry],
    *,
    retries: int,
    wait_s: float,
) -> bool:
    """Commit the index of `source_id` unless the committed one is already exactly this; True when written."""
    ordered = sorted(entries, key=lambda e: e.position)
    sid, digest = index_shard_id(source_id), index_digest(ordered)
    verdict = retry_permission_error(
        lambda: store.resume_check(INDEX_STAGE, sid, stage_hash, digest), retries=retries, wait_s=wait_s
    )
    if verdict.done:
        return False
    with store.shard_writer(INDEX_STAGE, sid, stage_hash, digest) as writer:
        writer.write_parquet(INDEX_FILE, index_table(ordered))
    return True


def read_index(store: Storage, source_id: str) -> list[IndexEntry]:
    """The current shards of a source in listing order; `LookupError` when no index is committed."""
    state = store.read_state(INDEX_STAGE, index_shard_id(source_id))
    if state is None:
        raise LookupError(f"no committed decode index for source {source_id!r}")
    key = next(f.key for f in state.files if f.key.rpartition("/")[2] == INDEX_FILE)
    with store.open_parquet(state, key) as pf:
        rows: list[dict[str, Any]] = pf.read().to_pylist()
    return [IndexEntry(**r) for r in sorted(rows, key=lambda r: r["position"])]


def read_current_rows(store: Storage, source_id: str, table: str = "files") -> Iterator[dict[str, Any]]:
    """Every row of `files` or `features` of the CURRENT shards of a source, in listing order, by following the index.
    `IndexStale` when a listed shard was replaced after the index was written."""
    from .shard import STAGE

    for entry in read_index(store, source_id):
        state = store.read_state(STAGE, entry.shard_id)
        if state is None or state.attempt_id != entry.attempt_id:
            raise IndexStale(f"shard {entry.shard_id} is not the attempt {entry.attempt_id} the index lists")
        key = next(f.key for f in state.files if f.key.rpartition("/")[2] == f"{table}.parquet")
        with store.open_parquet(state, key) as pf:
            yield from pf.read().to_pylist()
