"""The units of work: one GPU-pass shard per current decode shard of each source (decision 92: the decode shard's
committed state is the input, stage state lives on shared storage, nothing is kept in a process)."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass

from curation.decode import IndexStale, read_index
from curation.decode.digest import projected_digest
from curation.storage import Storage

from .errors import GpuPassInputError
from .settings import GpuPassSettings

STAGE = "gpu_pass"  # the stage name in `registry/state/<stage>/<shard>.json`


@dataclass(frozen=True)
class ShardJob:
    source_id: str
    position: int  # order of the shard in its source's listing
    shard_id: str  # the decode shard id; the GPU-pass shard reuses it
    decode_attempt_id: str  # the committed decode attempt this job read
    decode_input_digest: str
    input_digest: str


def input_digest_of(shard_id: str, thumbnail_digest: str) -> str:
    """Bind a shard to its ordered thumbnail mapping and the referenced tar contents."""
    h = hashlib.sha256()
    for part in ("gpu_pass.input.v2", shard_id, thumbnail_digest):
        raw = part.encode("utf-8", errors="surrogatepass")
        h.update(len(raw).to_bytes(8, "big"))
        h.update(raw)
    return "sha256:" + h.hexdigest()


def plan_jobs(
    store: Storage, settings: GpuPassSettings, source_ids: Sequence[str] | None = None
) -> list[ShardJob]:
    """Every current decode shard of every configured source, in source and listing order. A source whose decode
    index is missing or stale is a refusal: run the decode pass first."""
    jobs: list[ShardJob] = []
    for source_id in source_ids if source_ids is not None else settings.source_ids:
        try:
            entries = read_index(store, source_id)
        except (LookupError, IndexStale) as exc:
            raise GpuPassInputError(f"source {source_id!r}: {exc}") from exc
        for e in entries:
            state = store.read_state("decode", e.shard_id)
            if state is None or state.attempt_id != e.attempt_id:
                raise IndexStale(f"decode shard {e.shard_id} is not the attempt the index lists")
            thumbnail_digest = projected_digest(
                store,
                state,
                "features.parquet",
                ("content_id", "thumb_shard", "thumb_offset"),
                thumbnails=True,
            )
            jobs.append(
                ShardJob(
                    e.source_id,
                    e.position,
                    e.shard_id,
                    e.attempt_id,
                    e.input_digest,
                    input_digest_of(e.shard_id, thumbnail_digest),
                )
            )
    return jobs
