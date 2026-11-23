"""Read the committed GPU-pass tables of a source, refusing anything that is not the current result.

A reader asks for one source and gets, per current decode shard in listing order, the table of one file. Every shard
must be committed under THIS stage hash and the current thumbnail content digest; a missing shard or a shard written
under other model revisions raises `GpuPassStale`, so a run interrupted between two model revisions is never mixed.

The check reads the state file itself and does not use `Storage.resume_check`: that call also answers "not done" when
`runtime.resume` is false (a rerun policy), which must not make finished tables unreadable."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from curation.storage import ShardState, StageAdoption, Storage, is_current

from .adopt import adoption_of
from .errors import GpuPassInputError, GpuPassStale
from .plan import STAGE, ShardJob, plan_jobs
from .settings import GpuPassSettings
from .stagehash import stage_hash_of


def _committed(
    store: Storage, job: ShardJob, stage_hash: str, source_id: str, adopt: StageAdoption | None = None
) -> ShardState:
    where = f"shard {job.shard_id} of source {source_id!r}"
    state = store.read_state(STAGE, job.shard_id)
    if state is None:
        raise GpuPassStale(f"{where}: no_state_file")
    if not is_current(state, stage_hash, adopt):  # a kept stale shard (listed stage) counts as current
        raise GpuPassStale(f"{where}: stage_hash_mismatch")
    if state.input_digest != job.input_digest:
        raise GpuPassStale(f"{where}: input_digest_mismatch")
    return state


def read_tables(
    store: Storage, settings: GpuPassSettings, source_id: str, file_name: str
) -> Iterator[tuple[ShardJob, Any]]:
    """Yield (job, pyarrow table of `file_name`) for every current shard of `source_id`. The shards are checked as
    they are read; call `check_current` first to refuse before reading anything."""
    stage_hash, adopt = stage_hash_of(settings), adoption_of(settings)
    for job in plan_jobs(store, settings, [source_id]):
        state = _committed(store, job, stage_hash, source_id, adopt)
        key = next((f.key for f in state.files if f.key.rpartition("/")[2] == file_name), None)
        if key is None:
            raise GpuPassStale(f"shard {job.shard_id} lists no file {file_name!r}")
        yield job, store.read_table(state, key)


def schedule_verified(store: Storage, settings: GpuPassSettings) -> tuple[bool, str]:
    """(True, "") when every planned image shard of every source is committed under this profile's `gpu_pass` hash
    (under `lazy`: the early pass; link L0 of the freshness chain), else (False, why). The schedule mode is part of
    that hash under `lazy` and absent under `eager`, so a root scored in the other mode is never verified. Evidence
    for the timing report: reads the decode index and state files, raises nothing for a stale or missing input."""
    from curation.decode import IndexStale

    try:
        for source_id in settings.source_ids:
            check_current(store, settings, source_id)
    except (GpuPassStale, GpuPassInputError, IndexStale, LookupError) as exc:  # no decode index: not verified
        return False, str(exc)
    return True, ""


def check_current(store: Storage, settings: GpuPassSettings, source_id: str) -> None:
    """Raise `GpuPassStale` unless every current shard of the source is committed under the current stage hash."""
    stage_hash, adopt = stage_hash_of(settings), adoption_of(settings)
    for job in plan_jobs(store, settings, [source_id]):
        _committed(store, job, stage_hash, source_id, adopt)
