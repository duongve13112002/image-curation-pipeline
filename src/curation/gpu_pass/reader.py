"""Read the committed GPU-pass tables of a source, refusing anything that is not the current result.

A reader asks for one source and gets, per current decode shard in listing order, the table of one file. Every shard
must be committed under THIS stage hash and the thumbnails' current decode attempt; a missing shard or a shard written
under other model revisions raises `GpuPassStale`, so a run interrupted between two model revisions is never mixed.

The check reads the state file itself and does not use `Storage.resume_check`: that call also answers "not done" when
`runtime.resume` is false (a rerun policy), which must not make finished tables unreadable."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from curation.storage import ShardState, Storage

from .errors import GpuPassStale
from .plan import STAGE, ShardJob, plan_jobs
from .settings import GpuPassSettings
from .stagehash import stage_hash_of


def _committed(store: Storage, job: ShardJob, stage_hash: str, source_id: str) -> ShardState:
    where = f"shard {job.shard_id} of source {source_id!r}"
    state = store.read_state(STAGE, job.shard_id)
    if state is None:
        raise GpuPassStale(f"{where}: no_state_file")
    if state.stage_hash != stage_hash:
        raise GpuPassStale(f"{where}: stage_hash_mismatch")
    if state.input_digest != job.input_digest:
        raise GpuPassStale(f"{where}: input_digest_mismatch")
    return state


def read_tables(
    store: Storage, settings: GpuPassSettings, source_id: str, file_name: str
) -> Iterator[tuple[ShardJob, Any]]:
    """Yield (job, pyarrow table of `file_name`) for every current shard of `source_id`. The shards are checked as
    they are read; call `check_current` first to refuse before reading anything."""
    stage_hash = stage_hash_of(settings)
    for job in plan_jobs(store, settings, [source_id]):
        state = _committed(store, job, stage_hash, source_id)
        key = next((f.key for f in state.files if f.key.rpartition("/")[2] == file_name), None)
        if key is None:
            raise GpuPassStale(f"shard {job.shard_id} lists no file {file_name!r}")
        yield job, store.read_table(state, key)


def check_current(store: Storage, settings: GpuPassSettings, source_id: str) -> None:
    """Raise `GpuPassStale` unless every current shard of the source is committed under the current stage hash."""
    stage_hash = stage_hash_of(settings)
    for job in plan_jobs(store, settings, [source_id]):
        _committed(store, job, stage_hash, source_id)
