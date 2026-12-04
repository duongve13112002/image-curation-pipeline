"""Content identities for the decode columns consumed by later stages."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any

from curation.storage import ShardState, Storage, StorageError

from .index import IndexStale


def _put(h: Any, value: Any) -> None:
    if isinstance(value, bytes):
        value = {"bytes": value.hex()}
    raw = json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    h.update(len(raw).to_bytes(8, "big"))
    h.update(raw)


def _put_many(h: Any, values: list[Any]) -> None:
    """Serialize one batch in C, retaining the v1 length-prefixed scalar encoding."""
    prepared = [{"bytes": v.hex()} if isinstance(v, bytes) else v for v in values]
    encoded = json.dumps(prepared, ensure_ascii=True, separators=(",", ":"))
    raw = memoryview(encoded.encode("ascii"))
    decoder = json.JSONDecoder()
    start = 1
    for _ in values:
        _, end = decoder.raw_decode(encoded, start)
        h.update((end - start).to_bytes(8, "big"))
        h.update(raw[start:end])
        start = end + 1


def _current(store: Storage, state: ShardState) -> None:
    if store.read_state(state.stage, state.shard) != state:
        raise IndexStale(f"decode shard {state.shard} changed while its inputs were read")


def projected_digest(
    store: Storage, state: ShardState, name: str, columns: Sequence[str], *, thumbnails: bool = False
) -> str:
    """Hash ordered projected values, and optionally the referenced thumbnail tar identities."""
    _current(store, state)
    entries = {f.key.rpartition("/")[2]: f for f in state.files}
    if name not in entries:
        raise StorageError(f"decode shard {state.shard} lists no {name}")
    h = hashlib.sha256()
    for part in ("decode.projection.v1", name, *columns):
        _put(h, part)
    tar_names: set[str] = set()
    with store.open_parquet(state, entries[name].key) as pf:
        for batch in pf.iter_batches(columns=list(columns)):
            rows = batch.to_pylist()
            _put_many(h, [row[column] for row in rows for column in columns])
            for row in rows:
                if thumbnails:
                    ref = row["thumb_shard"]
                    if not isinstance(ref, str):
                        raise StorageError("thumbnail shard must be a string")
                    owner, _, tar_name = ref.partition("/")
                    if owner != state.shard or not tar_name or tar_name not in entries:
                        raise StorageError(f"invalid thumbnail shard {ref!r}")
                    tar_names.add(tar_name)
    for tar_name in sorted(tar_names):
        _put(h, tar_name)
        _put(h, entries[tar_name].sha256)
    _current(store, state)
    return "sha256:" + h.hexdigest()
