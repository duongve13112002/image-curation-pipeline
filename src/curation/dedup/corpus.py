"""The corpus S4 works on: one node per distinct `content_id` of the `features` tables of every source, the 144-bit
hash, the stored float16 SSCD descriptor where S2 wrote one, and how many files (occurrences) carry the content.

`RawInputs` is what the readers produce (plain arrays, no storage); `Corpus` adds the centering. The readers of the
real stage (`StorageInputs`) use the decode-pass index and the GPU-pass reader, so a stale or half-finished earlier
stage is refused instead of read (R-031). A different `InputProvider` may feed the phases from memory in a test."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from curation.decode import IndexStale, read_current_rows
from curation.decode.digest import projected_digest
from curation.gpu_pass.errors import GpuPassInputError, GpuPassStale
from curation.gpu_pass.plan import STAGE as GPU_STAGE
from curation.gpu_pass.plan import plan_jobs
from curation.gpu_pass.reader import check_current, read_tables
from curation.gpu_pass.tables import DESCRIPTOR_FILE, EMBEDDING_FILE, vectors_of
from curation.storage import Storage

from .centering import DEGENERATE_NORM, F16, F32, F64, center_normalise, centered_norms
from .errors import DedupInputError
from .settings import DedupSettings
from .tables import EMB_ABSENT, EMB_DEGENERATE, EMB_OK

U8 = NDArray[np.uint8]
I64 = NDArray[np.int64]
_STATUS = (EMB_OK, EMB_ABSENT, EMB_DEGENERATE)
OK, ABSENT, DEGENERATE = 0, 1, 2


@dataclass
class RawInputs:
    content_ids: list[
        str
    ]  # node -> content id, first seen first (sources in profile order, shards in listing order)
    phash: U8  # (nodes, bytes)
    n_occurrences: I64
    first_source: list[str]
    first_path: list[str]
    thumb_shard: list[str | None]
    thumb_offset: list[int | None]
    desc_ids: list[str]  # content ids that have a descriptor, one row each (the first one read)
    vectors: F16  # (len(desc_ids), dim), the stored L2-normalised raw descriptor
    model_id: str | None = None
    notes: dict[str, float | int] = field(
        default_factory=dict
    )  # for the report, for example `descriptor_spread`
    # T-CROP (decision 213): the main-model embeddings, read only while `dedup.crop_copies.enabled`; None otherwise
    sem_ids: list[str] = field(
        default_factory=list
    )  # content ids that have a main-model embedding, one row each
    sem_vectors: F16 | None = None  # (len(sem_ids), width), the stored L2-normalised embedding
    sem_model_id: str | None = None
    # The smallest path among all occurrences, independent of input listing order.
    min_path: list[str] | None = None


class InputProvider(Protocol):
    def digest(self) -> str:
        """Hash of the manifests of the shard outputs the corpus is read from (cheap: no table is read)."""
        ...

    def load(self, max_vector_bytes: int) -> RawInputs: ...


class StorageInputs:
    """Reads `features`, `files` and `copy_descriptor` of every configured source through the stage readers."""

    def __init__(self, store: Storage, settings: DedupSettings) -> None:
        self.store, self.settings = store, settings

    def digest(self) -> str:
        gpu = self.settings.gpu_pass
        h = hashlib.sha256()

        def put(part: str) -> None:
            raw = part.encode("utf-8", errors="surrogatepass")
            h.update(len(raw).to_bytes(8, "big"))
            h.update(raw)

        put("dedup.corpus.v1")
        put(self.settings.descriptor.model_ref)
        if (
            self.settings.semantic is not None
        ):  # only while the crop option is on: the off digest is unchanged
            put("dedup.corpus.semantic.v1")
            put(self.settings.semantic.model_ref)
        for source in self.settings.source_ids:
            try:
                check_current(self.store, gpu, source)
                jobs = plan_jobs(self.store, gpu, [source])
            except (GpuPassStale, GpuPassInputError, IndexStale) as exc:
                raise DedupInputError(f"source {source!r}: {exc}; run the earlier stage first") from exc
            put(source)
            for job in jobs:
                decode = self.store.read_state("decode", job.shard_id)
                if decode is None or decode.attempt_id != job.decode_attempt_id:
                    raise DedupInputError(f"decode shard {job.shard_id} changed while planning")
                put(
                    projected_digest(
                        self.store,
                        decode,
                        "features.parquet",
                        ("content_id", "phash144", "thumb_shard", "thumb_offset"),
                    )
                )
                put(projected_digest(self.store, decode, "files.parquet", ("content_id", "relative_path")))
                state = self.store.read_state(GPU_STAGE, job.shard_id)
                if state is None:
                    raise DedupInputError(f"source {source!r}: shard {job.shard_id} has no GPU-pass state")
                for part in (job.shard_id, job.input_digest, state.attempt_id, state.stage_hash):
                    put(part)
        return "sha256:" + h.hexdigest()

    def load(self, max_vector_bytes: int) -> RawInputs:
        s = self.settings
        node_of: dict[str, int] = {}
        content_ids: list[str] = []
        phash: list[bytes] = []
        thumb_shard: list[str | None] = []
        thumb_offset: list[int | None] = []
        for source in s.source_ids:
            for feat in read_current_rows(self.store, source, "features"):
                cid = feat["content_id"]
                if cid in node_of:  # the same bytes in two shards or sources: one node, the first row wins
                    continue
                node_of[cid] = len(content_ids)
                content_ids.append(cid)
                phash.append(feat["phash144"])
                thumb_shard.append(feat["thumb_shard"])
                thumb_offset.append(feat["thumb_offset"])
        n = len(content_ids)
        count = np.zeros(n, dtype=np.int64)
        first_source = [""] * n
        first_path = [""] * n
        min_path = [""] * n
        for source in s.source_ids:
            for file_row in read_current_rows(self.store, source, "files"):
                node = node_of.get(file_row["content_id"]) if file_row["content_id"] is not None else None
                if node is None:  # a file without pixels (non-image, corrupt): not part of the corpus
                    continue
                if count[node] == 0:
                    first_source[node], first_path[node] = source, file_row["relative_path"]
                    min_path[node] = file_row["relative_path"]
                else:
                    min_path[node] = min(min_path[node], file_row["relative_path"])
                count[node] += 1
        desc_pos: dict[str, tuple[int, int]] = {}
        desc_ids: list[str] = []
        chunks: list[F16] = []
        spread = 0.0
        model_ref = s.descriptor.model_ref
        for source in s.source_ids:
            for _, table in read_tables(self.store, s.gpu_pass, source, DESCRIPTOR_FILE):
                if table.num_rows == 0:
                    continue
                models = set(table["model_id"].to_pylist())
                if models != {model_ref}:
                    raise DedupInputError(
                        f"source {source!r}: descriptors of {sorted(models)} found, expected only {model_ref}"
                    )
                vectors = vectors_of(table)
                if vectors.shape[1] != s.dim:
                    raise DedupInputError(
                        f"source {source!r}: descriptors have width {vectors.shape[1]}, expected {s.dim}"
                    )
                keep: list[int] = []
                for row, cid in enumerate(table["content_id"].to_pylist()):
                    if cid not in node_of:
                        raise DedupInputError(
                            f"descriptor of {cid} has no features row (inconsistent inputs)"
                        )
                    seen = desc_pos.get(cid)
                    if seen is None:
                        desc_pos[cid] = (len(chunks), len(keep))
                        desc_ids.append(cid)
                        keep.append(row)
                    else:  # a content id decoded in two shards: the descriptor of the first read counts
                        first = chunks[seen[0]][seen[1]] if seen[0] < len(chunks) else vectors[keep[seen[1]]]
                        spread = max(
                            spread,
                            float(np.abs(vectors[row].astype(np.float32) - first.astype(np.float32)).max()),
                        )
                chunks.append(vectors[keep])
                if sum(c.shape[0] for c in chunks) * s.dim * 2 > max_vector_bytes:
                    raise DedupInputError(
                        f"the descriptor matrix exceeds dedup.candidate_search.max_resident_gb ({s.max_resident_gb}); "
                        "raise it on a machine with more RAM"
                    )
        matrix = np.concatenate(chunks) if chunks else np.zeros((0, s.dim), dtype=np.float16)
        sem_ids: list[str] = []
        sem_matrix: F16 | None = None
        if s.semantic is not None:
            sem_ids, sem_matrix = self._load_semantic(node_of, max_vector_bytes - int(matrix.nbytes))
        return RawInputs(
            content_ids=content_ids,
            phash=np.frombuffer(b"".join(phash), dtype=np.uint8).reshape(n, -1)
            if n
            else np.zeros((0, 0), dtype=np.uint8),
            n_occurrences=count,
            first_source=first_source,
            first_path=first_path,
            min_path=min_path,
            thumb_shard=thumb_shard,
            thumb_offset=thumb_offset,
            desc_ids=desc_ids,
            vectors=matrix,
            model_id=model_ref if desc_ids else None,
            notes={"descriptor_spread": spread},
            sem_ids=sem_ids,
            sem_vectors=sem_matrix,
            sem_model_id=s.semantic.model_ref if s.semantic is not None else None,
        )

    def _load_semantic(self, node_of: dict[str, int], budget: int) -> tuple[list[str], F16]:
        """The main-model embeddings of S2 (`embedding.parquet`), one row per content id (the first one read), for the
        crop-copy signal. A table of another model or width, or a content without features, is refused; a missing file
        raises `GpuPassStale` like the descriptors (no fallback, AGENTS.md section 5)."""
        s = self.settings
        assert s.semantic is not None
        model_ref = s.semantic.model_ref
        seen: set[str] = set()
        ids: list[str] = []
        chunks: list[F16] = []
        width: int | None = None
        used = 0
        for source in s.source_ids:
            for _, table in read_tables(self.store, s.gpu_pass, source, EMBEDDING_FILE):
                if table.num_rows == 0:
                    continue
                models = set(table["model_id"].to_pylist())
                if models != {model_ref}:
                    raise DedupInputError(
                        f"source {source!r}: main embeddings of {sorted(models)} found, expected only {model_ref}"
                    )
                vectors = vectors_of(table)
                if width is None:
                    width = int(vectors.shape[1])
                if vectors.shape[1] != width:
                    raise DedupInputError(
                        f"source {source!r}: main embeddings have width {vectors.shape[1]}, expected {width}"
                    )
                keep: list[int] = []
                for row, cid in enumerate(table["content_id"].to_pylist()):
                    if cid not in node_of:
                        raise DedupInputError(
                            f"main embedding of {cid} has no features row (inconsistent inputs)"
                        )
                    if cid not in seen:  # a content id decoded in two shards: the first embedding read counts
                        seen.add(cid)
                        ids.append(cid)
                        keep.append(row)
                chunks.append(vectors[keep])
                used += len(keep) * width * 2
                if used > budget:
                    raise DedupInputError(
                        f"the descriptor and main-embedding matrices exceed dedup.candidate_search.max_resident_gb "
                        f"({s.max_resident_gb}); raise it on a machine with more RAM"
                    )
        if not chunks:
            raise DedupInputError(
                "dedup.crop_copies.enabled needs the main embeddings of S2, and no shard holds any "
                f"({EMBEDDING_FILE}); run the GPU pass first"
            )
        return ids, np.concatenate(chunks)


class Corpus:
    """Nodes in `RawInputs` order; `apply_mean` fixes the centering and marks degenerate descriptors."""

    def __init__(self, raw: RawInputs) -> None:
        if raw.min_path is None and (raw.n_occurrences > 1).any():
            raise DedupInputError(
                "minimum occurrence paths are required for content with multiple occurrences"
            )
        if raw.min_path is not None and len(raw.min_path) != len(raw.content_ids):
            raise DedupInputError("minimum occurrence paths must match the number of content IDs")
        self.raw = raw
        self.n = len(raw.content_ids)
        self.content_ids = raw.content_ids
        self.phash = raw.phash
        self.vectors = raw.vectors
        self.n_occurrences = raw.n_occurrences
        node_of = {cid: i for i, cid in enumerate(raw.content_ids)}
        self.vec_row = np.full(self.n, -1, dtype=np.int64)
        for row, cid in enumerate(raw.desc_ids):
            self.vec_row[node_of[cid]] = row
        self.status = np.where(self.vec_row >= 0, OK, ABSENT).astype(np.int8)
        self.mean: F32 | None = None
        # T-CROP: the row of a node in `raw.sem_vectors`, -1 when it has none (all -1 while the option is off)
        self.sem_row = np.full(self.n, -1, dtype=np.int64)
        for row, cid in enumerate(raw.sem_ids):
            self.sem_row[node_of[cid]] = row

    def apply_mean(self, mean: F64, block_rows: int) -> None:
        """Centre on `mean` (float64, from the committed centering table); descriptors that vanish are degenerate."""
        self.mean = mean.astype(np.float32)
        if self.vectors.shape[0]:
            norms = centered_norms(self.vectors, self.mean, block_rows)
            flat = np.where(self.vec_row >= 0, norms[np.maximum(self.vec_row, 0)] <= DEGENERATE_NORM, False)
            self.status = np.where(self.vec_row < 0, ABSENT, np.where(flat, DEGENERATE, OK)).astype(np.int8)

    @property
    def ok_nodes(self) -> I64:
        return np.flatnonzero(self.status == OK).astype(np.int64)

    def status_name(self, node: int) -> str:
        return _STATUS[int(self.status[node])]

    @property
    def has_semantic(self) -> bool:
        return self.raw.sem_vectors is not None

    def semantic_cosine(self, a: I64, b: I64, chunk: int) -> F32:
        """Cosine of the stored main-model embeddings of each pair (float32, no centering); NaN when either side has no
        embedding. The vectors are stored L2-normalised in float16, so the norm is taken again in float32."""
        out = np.full(len(a), np.nan, dtype=np.float32)
        vectors = self.raw.sem_vectors
        if vectors is None:
            return out
        ok = (self.sem_row[a] >= 0) & (self.sem_row[b] >= 0)
        where = np.flatnonzero(ok)
        for lo in range(0, len(where), chunk):
            idx = where[lo : lo + chunk]
            va = vectors[self.sem_row[a[idx]]].astype(np.float32)
            vb = vectors[self.sem_row[b[idx]]].astype(np.float32)
            norm = np.linalg.norm(va, axis=1) * np.linalg.norm(vb, axis=1)
            with np.errstate(invalid="ignore", divide="ignore"):
                out[idx] = np.where(norm > 0, (va * vb).sum(axis=1) / norm, np.nan)
        return out

    def centered(self, nodes: I64) -> F32:
        """Centred, re-normalised float32 descriptors of `nodes` (all must have a descriptor)."""
        if self.mean is None:
            raise RuntimeError("apply_mean first")
        rows = self.vec_row[nodes]
        if (rows < 0).any():
            raise ValueError("a node without a descriptor was asked for a vector")
        return center_normalise(self.vectors[rows], self.mean)
