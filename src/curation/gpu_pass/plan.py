"""The units of work: one GPU-pass shard per current decode shard of each source (decision 92: the decode shard's
committed state is the input, stage state lives on shared storage, nothing is kept in a process)."""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Mapping, Sequence, Set
from dataclasses import dataclass
from typing import TYPE_CHECKING

from curation.decode import IndexStale, read_index
from curation.decode.digest import projected_digest
from curation.decode.listing import INFO_REFERENCE_ENTRY, ORIGIN_DATASET, ORIGIN_INFO_TREE, REFERENCE_ENTRY
from curation.storage import Storage

from .errors import GpuPassInputError
from .settings import GpuPassSettings

if TYPE_CHECKING:
    from curation.concepts.discover import FolderRules

STAGE = "gpu_pass"  # the stage name in `registry/state/<stage>/<shard>.json`


@dataclass(frozen=True)
class ShardJob:
    source_id: str
    position: int  # order of the shard in its source's listing
    shard_id: str  # the decode shard id; the GPU-pass shard reuses it
    decode_attempt_id: str  # the committed decode attempt this job read
    decode_input_digest: str
    input_digest: str
    # None: every features row of the decode shard (an image job). A reference job (T-REFINFO B3) runs only the
    # selected contents of a reference shard, sorted; they are part of `input_digest`
    content_ids: tuple[str, ...] | None = None


LATE_STAGE = "gpu_pass_late"  # the state stage of the late pass of lazy mode (T-030 Part 3)
REFERENCE_TAG = "gpu_pass.reference.v1"  # protocol-bound: digest tag of a reference job's content list
LATE_TAG = "gpu_pass.late.v1"  # protocol-bound: digest tag of a late job's content list (never equal to a reference's)


def input_digest_of(
    shard_id: str,
    thumbnail_digest: str,
    content_ids: Sequence[str] | None = None,
    selection_tag: str = REFERENCE_TAG,
) -> str:
    """Bind a shard to its ordered thumbnail mapping and the referenced tar contents; a job that selects contents (a
    reference job, a late job) also to that list under its own tag (an image job's digest is unchanged)."""
    h = hashlib.sha256()
    parts = ["gpu_pass.input.v2", shard_id, thumbnail_digest]
    if content_ids is not None:
        parts += [selection_tag, str(len(content_ids)), *content_ids]
    for part in parts:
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


def plan_late_jobs(store: Storage, settings: GpuPassSettings, wanted: Collection[str]) -> list[ShardJob]:
    """The jobs of the late pass (`gpu_pass.schedule.mode: lazy`): one per image decode shard, in the order of
    `plan_jobs`, holding the sorted content ids of that shard that are in `wanted` (the contents of the elected
    representatives). The digest binds the list, so a moved representative reruns only the shards whose list changed.
    A shard with no wanted content still gets a job (an empty list): the parent commits it with no model work, so a
    reader finds one current late state per image shard. Reference shards get none: no reader of their scores exists."""
    jobs: list[ShardJob] = []
    # hashed once: callers pass the sorted tuple of `wanted_of`, and a scan of it per image row is quadratic
    selected = wanted if isinstance(wanted, Set) else frozenset(wanted)
    for job in plan_jobs(store, settings):
        state = store.read_state("decode", job.shard_id)
        if state is None or state.attempt_id != job.decode_attempt_id:
            raise IndexStale(f"decode shard {job.shard_id} is not the attempt the index lists")
        key = next(f.key for f in state.files if f.key.rpartition("/")[2] == "features.parquet")
        with store.open_parquet(state, key) as pf:
            held = pf.read(columns=["content_id"]).column("content_id").to_pylist()
        # sorted per shard: the digest binds this list
        cids = tuple(sorted({c for c in held if c in selected}))
        thumbnail_digest = projected_digest(
            store, state, "features.parquet", ("content_id", "thumb_shard", "thumb_offset"), thumbnails=True
        )
        jobs.append(
            ShardJob(
                job.source_id,
                job.position,
                job.shard_id,
                job.decode_attempt_id,
                job.decode_input_digest,
                input_digest_of(job.shard_id, thumbnail_digest, cids, LATE_TAG),
                cids,
            )
        )
    return jobs


# T-REFINFO B3: the reference shards' jobs. `plan_jobs` stays image-only, so no S4-S9 reader can see a reference.
PLACE_OF_ORIGIN = {ORIGIN_DATASET: REFERENCE_ENTRY, ORIGIN_INFO_TREE: INFO_REFERENCE_ENTRY}  # protocol-bound


def plan_reference_jobs(
    store: Storage, source_id: str, wanted: Mapping[str, Collection[str]]
) -> list[ShardJob]:
    """The S2 jobs of one source's reference shards: `wanted` maps an origin (`dataset`, `info_tree`) to the relative
    paths (in that origin) whose embedding a later stage needs (references are keyed by origin and path: one path may
    exist in both origins). Only the shards of an origin that holds a wanted path get a job, holding only the wanted
    contents. A wanted path that no current shard lists is a refusal (the decode pass changed: run it again)."""
    jobs: list[ShardJob] = []
    for origin in sorted(wanted):
        paths = set(wanted[origin])
        if not paths:
            continue
        place = PLACE_OF_ORIGIN[origin]
        try:
            entries = read_index(store, source_id, place)
        except (LookupError, IndexStale) as exc:
            raise GpuPassInputError(f"source {source_id!r}: {exc}") from exc
        found: set[str] = set()
        for e in entries:
            state = store.read_state("decode", e.shard_id)
            if state is None or state.attempt_id != e.attempt_id:
                raise IndexStale(f"decode shard {e.shard_id} is not the attempt the index lists")
            key = next(f.key for f in state.files if f.key.rpartition("/")[2] == "files.parquet")
            with store.open_parquet(state, key) as pf:
                rows = pf.read(columns=["relative_path", "content_id"]).to_pylist()
            hits = [r for r in rows if r["relative_path"] in paths and r["content_id"] is not None]
            found |= {r["relative_path"] for r in hits}
            if not hits:
                continue
            cids = tuple(sorted({r["content_id"] for r in hits}))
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
                    input_digest_of(e.shard_id, thumbnail_digest, cids),
                    cids,
                )
            )
        if paths - found:
            raise IndexStale(
                f"source {source_id!r}: {len(paths - found)} reference file(s) of origin {origin!r} are in no current "
                f"{place} shard (e.g. {sorted(paths - found)[0]!r}); run the decode pass again"
            )
    return jobs


def reference_jobs(store: Storage, rules: FolderRules, source_ids: Sequence[str]) -> list[ShardJob]:
    """The reference jobs of every folder-mode source in `source_ids` (decisions 273, 274; PM answer 4): the winning
    origin's references of each concept, the first `max_images` usable ones in natural order (`order: natural`) or
    every usable one (`order: diverse`, the selection needs them all). Empty when the reference folder is disabled."""
    from curation.concepts.references import embedding_wanted, reference_plan  # concepts imports this module

    if not rules.folder_mode.reference.enabled:
        return []
    jobs: list[ShardJob] = []
    for source in rules.sources:
        if source.mode == "folder" and source.id in source_ids:
            plan = reference_plan(store, rules, source)
            jobs += plan_reference_jobs(store, source.id, embedding_wanted(rules, plan))
    return jobs
