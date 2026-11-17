"""What S3 reads of the earlier stages (decision 92: committed state on the shared storage is the only input):
the decode shards' `files` rows (folder of every occurrence) and the S2 shards' `embedding.parquet`. Every S2 shard must
be committed under the CURRENT S2 stage hash and the decode attempt the index lists; anything else is refused, so a run
is never mixed across two model revisions or two listings."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np
import pyarrow as pa

from curation.decode import STAGE as DECODE_STAGE
from curation.decode import IndexStale
from curation.decode.digest import projected_digest
from curation.gpu_pass.adopt import adoption_of as gpu_adoption_of
from curation.gpu_pass.errors import GpuPassInputError
from curation.gpu_pass.plan import STAGE as GPU_STAGE
from curation.gpu_pass.plan import ShardJob, plan_jobs
from curation.gpu_pass.stagehash import stage_hash_of
from curation.source_mode import ROOT_FOLDER
from curation.storage import ShardState, StageAdoption, Storage, StorageError, is_current

from .errors import ConceptsInputError, ConceptsStale
from .settings import ConceptsSettings
from .tables import vectors_of

NON_IMAGE = (
    "non_image"  # protocol-bound: `files.status` of a file no decoder identified (contracts/README.md)
)
OK_STATUS = (
    "ok"  # protocol-bound: `files.status` of a file that decoded as a still image (contracts/README.md)
)


@dataclass(frozen=True, slots=True)
class ShardRef:
    """One S2 shard and the decode shard it was computed from."""

    job: ShardJob
    gpu_attempt_id: str
    files_digest: str


def file_key(state: ShardState, name: str) -> str:
    for f in state.files:
        if f.key.rpartition("/")[2] == name:
            return f.key
    raise StorageError(f"shard {state.shard} lists no file {name!r}")


def read_listed_table(
    store: Storage, state: ShardState, name: str, columns: Sequence[str] | None = None
) -> pa.Table:
    key = file_key(state, name)
    if columns is None:
        return store.read_table(state, key)
    with store.open_parquet(state, key) as pf:
        return pf.read(columns=list(columns))


def committed(
    store: Storage,
    stage: str,
    shard: str,
    stage_hash: str,
    input_digest: str,
    adopt: StageAdoption | None = None,
) -> ShardState:
    """The shard's state when it is complete under exactly this hash and input digest; else `ConceptsStale`. `adopt`
    (a stage listed in `runtime.adopt_stale_config`) also accepts a shard that differs in its config component only."""
    where = f"{stage} shard {shard}"
    state = store.read_state(stage, shard)
    if state is None:
        raise ConceptsStale(f"{where}: no_state_file")
    if not is_current(state, stage_hash, adopt):
        raise ConceptsStale(f"{where}: stage_hash_mismatch")
    if state.input_digest != input_digest:
        raise ConceptsStale(f"{where}: input_digest_mismatch")
    return state


def plan_s2(store: Storage, settings: ConceptsSettings, source_id: str) -> list[ShardRef]:
    """The S2 shards of a source in listing order, each checked against the current S2 stage hash."""
    expected = stage_hash_of(settings.gpu)
    adopt = gpu_adoption_of(settings.gpu)  # None unless `gpu_pass` is listed in `runtime.adopt_stale_config`
    try:
        jobs = plan_jobs(store, settings.gpu, [source_id])
    except GpuPassInputError as exc:
        raise ConceptsInputError(str(exc)) from exc
    refs: list[ShardRef] = []
    for job in jobs:
        try:
            state = committed(store, GPU_STAGE, job.shard_id, expected, job.input_digest, adopt)
        except ConceptsStale as exc:
            raise ConceptsInputError(
                f"S2 is not current for source {source_id!r} ({exc}); run the GPU pass first"
            ) from exc
        decode = store.read_state(DECODE_STAGE, job.shard_id)
        if decode is None or decode.attempt_id != job.decode_attempt_id:
            raise IndexStale(f"decode shard {job.shard_id} is not the attempt the index lists")
        files_digest = projected_digest(store, decode, "files.parquet", ("content_id", "folder", "status"))
        refs.append(ShardRef(job, state.attempt_id, files_digest))
    if not refs:
        raise ConceptsInputError(f"source {source_id!r} has no S2 shard")
    return refs


def s2_digest(refs: Iterable[ShardRef]) -> str:
    h = hashlib.sha256()
    for ref in refs:
        for part in (ref.job.shard_id, ref.job.input_digest, ref.gpu_attempt_id, ref.files_digest):
            raw = part.encode("utf-8", errors="surrogatepass")
            h.update(len(raw).to_bytes(8, "big"))
            h.update(raw)
    return "sha256:" + h.hexdigest()


def read_files_rows(store: Storage, ref: ShardRef) -> pa.Table:
    """`content_id`, `folder`, `status` of the occurrences of the decode shard behind `ref`."""
    state = store.read_state(DECODE_STAGE, ref.job.shard_id)
    if state is None or state.attempt_id != ref.job.decode_attempt_id:
        raise IndexStale(
            f"decode shard {ref.job.shard_id} is not the attempt {ref.job.decode_attempt_id} the index lists"
        )
    return read_listed_table(store, state, "files.parquet", ["content_id", "folder", "status"])


def read_embeddings(store: Storage, ref: ShardRef, dim: int) -> tuple[list[str], np.ndarray]:
    """(content ids, float32 vectors `(n, dim)`) of the S2 shard; the vectors are the stored float16 widened."""
    state = store.read_state(GPU_STAGE, ref.job.shard_id)
    if state is None or state.attempt_id != ref.gpu_attempt_id:
        raise ConceptsStale(f"S2 shard {ref.job.shard_id} changed while S3 ran")
    table = read_listed_table(store, state, "embedding.parquet", ["content_id", "vector"])
    cids: list[str] = table["content_id"].to_pylist()
    return cids, vectors_of(table["vector"], dim)


def concept_contents(store: Storage, ref: ShardRef) -> set[str]:
    """The contents of the decode shard behind `ref` with an `ok` occurrence in a concept folder: every folder that
    holds images except the source root, whose files are free-style (decision 307) and never enter S3."""
    table = read_files_rows(store, ref)
    return {
        cid
        for cid, folder, status in zip(
            table["content_id"].to_pylist(),
            table["folder"].to_pylist(),
            table["status"].to_pylist(),
            strict=True,
        )
        if cid is not None and status == OK_STATUS and folder != ROOT_FOLDER
    }


def read_population(store: Storage, ref: ShardRef, dim: int) -> tuple[list[str], np.ndarray]:
    """`read_embeddings` restricted to S3's image population (`concept_contents`), in S2 row order: what the statistics,
    the scores and the reference scores run over. A root-only content has no S3 row, exactly like a free-style one."""
    cids, x = read_embeddings(store, ref, dim)
    wanted = concept_contents(store, ref)
    keep = [i for i, c in enumerate(cids) if c in wanted]
    if len(keep) == len(cids):
        return cids, x
    return [cids[i] for i in keep], x[np.asarray(keep, dtype=np.int64)].reshape(len(keep), x.shape[1])


def population_rows(store: Storage, ref: ShardRef) -> int:
    """The number of S2 rows of `ref` in S3's image population (`read_population`)."""
    state = store.read_state(GPU_STAGE, ref.job.shard_id)
    if state is None or state.attempt_id != ref.gpu_attempt_id:
        raise ConceptsStale(f"S2 shard {ref.job.shard_id} changed while S3 ran")
    table = read_listed_table(store, state, "embedding.parquet", ["content_id"])
    wanted = concept_contents(store, ref)
    return sum(1 for c in table["content_id"].to_pylist() if c in wanted)


def folder_counts(store: Storage, refs: Sequence[ShardRef]) -> dict[str, int]:
    """Files per folder that are images (every status except `non_image`: an image that did not decode still sits in
    its folder), over the current decode shards of the source. The root (`""`) is listed too: discovery reports its
    count and never makes it a concept (decision 307)."""
    counts: dict[str, int] = defaultdict(int)
    for table in store.map_reads(lambda r: read_files_rows(store, r), list(refs)):
        folders = table["folder"].to_pylist()
        statuses = table["status"].to_pylist()
        for folder, status in zip(folders, statuses, strict=True):
            if status != NON_IMAGE:
                counts[folder] += 1
    return dict(counts)


def content_key(content_id: str) -> bytes:
    """16 bytes of a `sha256:<hex>` content id (128 bits: a collision is not a practical concern)."""
    return bytes.fromhex(content_id.split(":", 1)[-1][:32])
