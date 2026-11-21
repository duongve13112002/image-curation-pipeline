"""The three kinds of work of S3, each one a function of committed inputs that writes ONE shard (decision 92):
encoding the concept texts, the exact statistics of one block of columns, and the scoring of one S2 shard. A shard is
committed through the storage layer (state file last) and a finished one is skipped by its stage hash and input digest."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np
import pyarrow as pa

from curation.gpu_pass.errors import ModelContractError, VramBudgetExceeded
from curation.storage import Storage, StorageError
from curation.timing import Meter, record, timing_doc

from .adopt import adoption_of, hash_parts
from .errors import ConceptsStale
from .inputs import ShardRef, read_files_rows, read_population
from .kernels import Backend, exact_median_mad, leave_one_out_cosine, z_scores
from .loader import ConceptData, StatsData, TextData, keyword_index_of
from .plan import SourceContext, StatsBlock
from .queries import QueryRow
from .settings import ConceptsSettings
from .tables import (
    CONCEPT_STATS_SCHEMA,
    FILE_CONCEPT_STATS,
    FILE_KEYWORD_SCORES,
    FILE_KEYWORD_STATS,
    FILE_SCORES,
    FILE_TEXT,
    FILE_TEXT_META,
    KEYWORD_SCORES_SCHEMA,
    KEYWORD_STATS_SCHEMA,
    SCORES_SCHEMA,
    SPACE_CONCEPT,
    STAGE_SCORES,
    STAGE_STATS,
    STAGE_TEXT,
    nullable_floats,
    text_table,
)


class TextEncoder(Protocol):
    """The text adapter's surface (`siglip2_text`); a labelled test double has the same shape."""

    def encode(self, texts: Sequence[str]) -> tuple[np.ndarray, np.ndarray]: ...


@dataclass
class TaskResult:
    shard_id: str
    kind: str
    skipped: bool = False
    attempt_id: str | None = None
    statuses: Counter[str] = field(default_factory=Counter)
    peak_vram_mb: float | None = None
    sweep_note: str = ""
    timing_note: str = ""  # T-030 (scoring shards): why the timing file was not written
    timing: dict[str, Any] | None = None  # T-030: the scoring timing to write after the result is sent
    worker_id: int = -1
    adopted: bool = False  # skipped because a config-only stale shard was kept (T-ADOPTSTALE)


def commit_shard(
    store: Storage,
    stage: str,
    shard: str,
    stage_hash: str,
    digest: str,
    tables: Mapping[str, pa.Table],
    blobs: Mapping[str, bytes] | None = None,
    hash_parts: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    """Write the files and commit; returns (attempt id, sweep note). The sweep is housekeeping after the commit: a
    failure of it is reported and never fails a committed shard. `hash_parts` is given by the scoring stage only
    (T-ADOPTSTALE); every other S3 stage commits the state it always did."""
    with store.shard_writer(stage, shard, stage_hash, digest, hash_parts) as writer:
        for name, table in tables.items():
            writer.write_parquet(name, table)
        for name, data in (blobs or {}).items():
            writer.write_bytes(name, data)
    note = ""
    try:
        sweep = store.sweep_orphans(stage, shard)
        note = f"deleted={len(sweep.deleted)} kept_young={sweep.kept_young} skipped={sweep.skipped_reason}"
    except (OSError, StorageError) as exc:
        note = f"sweep failed: {exc!r}"
    return writer.result.attempt_id, note


# ---- 1. text ------------------------------------------------------------------------------------------------------
def encode_rows(
    adapter: TextEncoder, rows: Sequence[QueryRow], batch: int, dim: int
) -> tuple[np.ndarray, np.ndarray]:
    """Unit vectors `(n, dim)` and truncation flags for every row, in `batch` sized forward passes. A vector that is
    not unit length or not of the expected width is a model contract error (the shard is not written)."""
    vectors = np.zeros((len(rows), dim), np.float32)
    truncated = np.zeros(len(rows), bool)
    for start in range(0, len(rows), batch):
        part = rows[start : start + batch]
        v, t = adapter.encode([r.text for r in part])
        if v.shape != (len(part), dim):
            raise ModelContractError(f"the text encoder returned {v.shape}, expected {(len(part), dim)}")
        if not np.all(np.isfinite(v)) or not np.allclose(np.linalg.norm(v, axis=1), 1.0, atol=1e-3):
            raise ModelContractError(
                "the text encoder returned a vector that is not finite and L2-normalised"
            )
        vectors[start : start + len(part)] = v
        truncated[start : start + len(part)] = t
    return vectors, truncated


def text_shard_tables(
    rows: Sequence[QueryRow], vectors: np.ndarray, truncated: np.ndarray, text_model_id: str, stage_hash: str
) -> pa.Table:
    dim = int(vectors.shape[1])
    data = [
        {
            "concept_ordinal": r.concept_ordinal,
            "kind": r.kind,
            "text": r.text,
            "text_hash": r.text_hash,
            "truncated": bool(truncated[i]),
            "text_model_id": text_model_id,
            "stage_hash": stage_hash,
        }
        for i, r in enumerate(rows)
    ]
    return text_table(data, vectors, dim)


class _NoTextEncoder:
    """The encoder of an empty text shard (a source without a concept, decision 307): `encode_rows` never calls it for
    zero rows; a call is a defect, never a silent vector."""

    def encode(self, texts: Sequence[str]) -> tuple[np.ndarray, np.ndarray]:
        raise ModelContractError(
            f"no text encoder is loaded for a source without a concept ({len(texts)} texts)"
        )


NO_TEXT_ENCODER: Any = _NoTextEncoder()


def run_text_task(
    store: Storage,
    settings: ConceptsSettings,
    shard: str,
    digest: str,
    stage_hash: str,
    rows: Sequence[QueryRow],
    adapter: TextEncoder,
    compute: str,
    peak_mb: Callable[[], float | None] | None = None,
    budget_mb: float | None = None,
) -> TaskResult:
    """Encode and commit the concept texts. `budget_mb` (GPU runs only) is checked against the measured peak BEFORE the
    commit, as S2 does: an over-budget encoding is never committed, so a rerun cannot accept it silently. The peak is
    recorded with the shard in `concept_text_meta.json` (`peak_vram_mb`, as S2 does in `gpu_meta.json`; `compute` says
    why it is null on a CPU run; `texts` is the rows encoded), committed in the same attempt as the vectors."""
    result = TaskResult(shard, "text")
    if store.resume_check(STAGE_TEXT, shard, stage_hash, digest).done:
        result.skipped = True
        return result
    vectors, truncated = encode_rows(
        adapter, rows, settings.text.batch_size, int(settings.text.output_dim or 0)
    )
    peak = peak_mb() if peak_mb is not None else None
    if budget_mb is not None and peak is not None and peak > budget_mb:
        raise VramBudgetExceeded(
            f"text encoding: peak {peak:.0f} MiB is above runtime.vram_budget_gb ({budget_mb:.0f} MiB); "
            f"correct models.{settings.text.model_id}.vram_gb"
        )
    result.peak_vram_mb = peak
    table = text_shard_tables(rows, vectors, truncated, settings.text.model_ref, stage_hash)
    meta = json.dumps(
        {"compute": compute, "peak_vram_mb": peak, "texts": len(rows)}, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    result.attempt_id, result.sweep_note = commit_shard(
        store, STAGE_TEXT, shard, stage_hash, digest, {FILE_TEXT: table}, {FILE_TEXT_META: meta}
    )
    result.statuses["encoded"] = len(rows)
    return result


# ---- 2. statistics of one block of columns -------------------------------------------------------------------------
def fill_slab(
    store: Storage,
    refs: Sequence[ShardRef],
    dim: int,
    step: int,
    n_images: int,
    width: int,
    score: Callable[[np.ndarray], np.ndarray],
) -> np.ndarray:
    """The `(width, n_images)` float32 slab of one block of columns over every embedded image of `refs`, in S2 shard
    order, `step` images per call of `score` (which returns `(rows, width)`). Shared by `concept_stats` and
    `reference_stats` (T-REFINFO B4); a row count other than `n_images` is `ConceptsStale`."""
    slab = np.empty((width, n_images), np.float32)
    offset = 0
    for _cids, x in store.prefetch(list(refs), lambda ref: read_population(store, ref, dim)):
        for start in range(0, len(x), step):
            part = score(x[start : start + step])  # (m, width)
            end = offset + start + len(part)
            if end > n_images:
                raise ConceptsStale("S2 holds more embedded rows than the statistics were planned for")
            slab[:, offset + start : end] = part.T
        offset += len(x)
    if offset != n_images:
        raise ConceptsStale(f"S2 holds {offset} embedded rows, the statistics were planned for {n_images}")
    return slab


def run_stats_task(
    store: Storage,
    settings: ConceptsSettings,
    ctx: SourceContext,
    block: StatsBlock,
    text: TextData,
    backend: Backend,
) -> TaskResult:
    """Exact median and MAD of the columns [lo, hi) of one space over every image of the source (R-037: the slab of
    scores is `(hi - lo) x n_images` float32, and the block width was chosen so that it fits `host_memory_gb`)."""
    result = TaskResult(block.shard_id, "stats")
    if store.resume_check(STAGE_STATS, block.shard_id, ctx.hashes.stats, block.input_digest).done:
        result.skipped = True
        return result
    mats = text.concept_mats if block.space == SPACE_CONCEPT else [text.keyword_mat]
    prepared = backend.prepare([m[block.lo : block.hi] for m in mats])
    dim = int(settings.main.output_dim or 0)
    slab = fill_slab(
        store,
        ctx.refs,
        dim,
        settings.run.score_block,
        ctx.n_images,
        block.hi - block.lo,
        lambda x: backend.scores(x, prepared),
    )
    median, mad = exact_median_mad(slab)
    n = len(median)
    stage_hash = ctx.hashes.stats
    if block.space == SPACE_CONCEPT:
        table = pa.table(
            {
                "concept_ordinal": pa.array(range(block.lo, block.hi), pa.int32()),
                "median": median,
                "mad": mad,
                "n_images": pa.array([ctx.n_images] * n, pa.int64()),
                "model_id": [settings.main.model_ref] * n,
                "stage_hash": [stage_hash] * n,
            },
            schema=CONCEPT_STATS_SCHEMA,
        )
        name = FILE_CONCEPT_STATS
    else:
        table = pa.table(
            {
                "text_hash": list(text.keyword_hashes[block.lo : block.hi]),
                "median": median,
                "mad": mad,
                "n_images": pa.array([ctx.n_images] * n, pa.int64()),
                "model_id": [settings.main.model_ref] * n,
                "stage_hash": [stage_hash] * n,
            },
            schema=KEYWORD_STATS_SCHEMA,
        )
        name = FILE_KEYWORD_STATS
    result.attempt_id, result.sweep_note = commit_shard(
        store, STAGE_STATS, block.shard_id, stage_hash, block.input_digest, {name: table}
    )
    result.statuses["columns"] = n
    return result


# ---- 3. scoring of one S2 shard ---------------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class ScoringInputs:
    """Everything loaded once per source by a worker (a cache of committed shards, keyed by their attempt ids)."""

    text: TextData
    concepts: ConceptData
    stats: StatsData
    concept_prepared: Any
    keyword_prepared: Any
    keyword_of: list[list[int]]  # per concept, per keyword position: the row in the keyword matrix


def _own_columns(ordinal_lists: Sequence[Sequence[int]]) -> np.ndarray:
    width = max((len(o) for o in ordinal_lists), default=0)
    out = np.full((len(ordinal_lists), max(width, 1)), -1, np.int32)
    for i, o in enumerate(ordinal_lists):
        out[i, : len(o)] = o
    return out


def own_ordinals(
    store: Storage, ref: ShardRef, folder_to_ordinal: Mapping[str, int], content_ids: Sequence[str]
) -> list[list[int]]:
    """Per embedded content, the concepts of the folders that hold it in THIS shard (sorted, distinct)."""
    table = read_files_rows(store, ref)
    homes: dict[str, set[int]] = {}
    for cid, folder, status in zip(
        table["content_id"].to_pylist(), table["folder"].to_pylist(), table["status"].to_pylist(), strict=True
    ):
        if cid is not None and status == "ok" and folder in folder_to_ordinal:
            homes.setdefault(cid, set()).add(folder_to_ordinal[folder])
    return [sorted(homes.get(c, ())) for c in content_ids]


def score_shard(
    store: Storage,
    settings: ConceptsSettings,
    ctx: SourceContext,
    ref: ShardRef,
    digest: str,
    inputs: ScoringInputs,
    backend: Backend,
) -> TaskResult:
    """`concept_scores` and `keyword_scores` of one S2 shard. Statistics and prototypes are read-only here."""
    shard = ref.job.shard_id
    result = TaskResult(shard, "scores")
    stage_hash = ctx.hashes.scores
    verdict = store.resume_check(STAGE_SCORES, shard, stage_hash, digest, adoption_of(settings))
    if verdict.done:
        result.skipped = True
        result.adopted = verdict.adopted
        return result
    meter = Meter()  # T-030: evidence only, a timing file after the commit, read by no stage
    started = meter.now()
    dim = int(settings.main.output_dim or 0)
    with meter.span("read_s"):
        cids, x = read_population(store, ref, dim)
        own = own_ordinals(store, ref, inputs.concepts.folder_to_ordinal, cids)
    compute_started = meter.now()
    scores_rows: list[dict[str, Any]] = []
    keyword_rows: list[dict[str, Any]] = []
    step = settings.run.score_block
    model_id = settings.main.model_ref
    k = min(settings.top_k, ctx.n_concepts)
    st = inputs.stats
    for start in range(0, len(cids), step):
        xs = x[start : start + step]
        own_part = own[start : start + step]
        cols = _own_columns(own_part)
        feats = backend.rank_features(xs, inputs.concept_prepared, cols, k)
        topk_z = z_scores(
            feats.topk_val,
            st.concept_median[feats.topk_idx],
            st.concept_mad[feats.topk_idx],
            settings.mad_scale,
        )
        safe = np.maximum(cols, 0)
        own_z = z_scores(feats.col_val, st.concept_median[safe], st.concept_mad[safe], settings.mad_scale)
        sums = inputs.concepts.proto_sums[safe]  # (n, m, d)
        counts = inputs.concepts.proto_counts[safe]  # (n, m)
        m = cols.shape[1]
        proto = leave_one_out_cosine(
            np.repeat(xs[:, None, :], m, axis=1).reshape(-1, dim), sums.reshape(-1, dim), counts.reshape(-1)
        ).reshape(len(xs), m)
        margin = feats.col_val - feats.col_next
        kw_cols = _keyword_columns(own_part, feats.topk_idx, inputs)
        k_feats = backend.rank_features(xs, inputs.keyword_prepared, kw_cols, 0) if kw_cols.size else None
        if k_feats is not None:
            ksafe = np.maximum(kw_cols, 0)
            k_z = z_scores(
                k_feats.col_val, st.keyword_median[ksafe], st.keyword_mad[ksafe], settings.mad_scale
            )
        for i, cid in enumerate(cids[start : start + step]):
            valid = cols[i] >= 0
            scores_rows.append(
                {
                    "content_id": cid,
                    "model_id": model_id,
                    "topk_concept_ids": feats.topk_idx[i].tolist(),
                    "topk_scores": feats.topk_val[i].tolist(),
                    "topk_z": nullable_floats(topk_z[i]),
                    "own_concept_ids": cols[i][valid].tolist(),
                    "own_scores": feats.col_val[i][valid].tolist(),
                    "own_z": nullable_floats(own_z[i][valid]),
                    "own_rank": (feats.col_pos[i][valid] + 1).tolist(),
                    "own_margin": nullable_floats(margin[i][valid]),
                    "proto_cos_own": nullable_floats(proto[i][valid]),
                    "stage_hash": stage_hash,
                }
            )
            if k_feats is not None:
                keyword_rows.extend(
                    _keyword_rows(
                        cid, i, own_part[i], feats.topk_idx[i], inputs, k_feats, k_z, model_id, stage_hash
                    )
                )
    tables = {
        FILE_SCORES: pa.Table.from_pylist(scores_rows, schema=SCORES_SCHEMA),
        FILE_KEYWORD_SCORES: pa.Table.from_pylist(keyword_rows, schema=KEYWORD_SCORES_SCHEMA),
    }
    meter.add("compute_s", meter.now() - compute_started)
    with meter.span("write_s"):  # the table writes, the commit and the orphan sweep after it
        result.attempt_id, result.sweep_note = commit_shard(
            store, STAGE_SCORES, shard, stage_hash, digest, tables, hash_parts=hash_parts(settings)
        )
    result.statuses["scored"] = len(cids)
    # T-030: evidence only. The parent writes the timing (`record_timing`) after the shard left its in-flight set, so
    # the write never counts against the shard timeout and a failed write is a note on a committed shard
    phases = {p: meter.get(p) for p in ("read_s", "compute_s", "write_s")}
    result.timing = timing_doc(meter.now() - started, len(cids), phases)
    return result


def record_timing(store: Storage, result: TaskResult, run_id: str) -> str:
    """T-030: the parent writes a committed scoring shard's timing under the run's `run_id`, synchronously on its own
    store (bounded per call by the store's settings); "" when written or when the task has no timing, else the note."""
    if result.timing is None or result.attempt_id is None:
        return ""
    return record(store, STAGE_SCORES, result.shard_id, result.attempt_id, result.timing, run_id)


def commit_empty_scores(
    store: Storage, settings: ConceptsSettings, stage_hash: str, shard: str, digest: str
) -> str:
    """Commit the scoring shard of a source without a concept (decision 307: all its images in the root): both tables
    empty, the same files and hash parts as `score_shard`, so readers and resume treat it like any scoring shard."""
    tables = {
        FILE_SCORES: SCORES_SCHEMA.empty_table(),
        FILE_KEYWORD_SCORES: KEYWORD_SCORES_SCHEMA.empty_table(),
    }
    attempt_id, _note = commit_shard(
        store, STAGE_SCORES, shard, stage_hash, digest, tables, hash_parts=hash_parts(settings)
    )
    return attempt_id


def _wanted_concepts(own: Sequence[int], topk: np.ndarray, inputs: ScoringInputs) -> list[int]:
    """Concepts whose keywords are scored for one image: its own concepts (all their keywords) and every top-K concept
    that has several keywords (contracts/README.md, `keyword_scores`)."""
    wanted = list(own)
    seen = set(wanted)
    for c in topk.tolist():
        if c not in seen and len(inputs.concepts.keywords[c]) > 1:
            seen.add(c)
            wanted.append(c)
    return wanted


def _keyword_columns(
    own_part: Sequence[Sequence[int]], topk: np.ndarray, inputs: ScoringInputs
) -> np.ndarray:
    per_image: list[list[int]] = []
    for i, own in enumerate(own_part):
        cols: list[int] = []
        for c in _wanted_concepts(own, topk[i], inputs):
            for row in inputs.keyword_of[c]:
                if row not in cols:
                    cols.append(row)
        per_image.append(cols)
    return _own_columns(per_image)


def _keyword_rows(
    cid: str,
    i: int,
    own: Sequence[int],
    topk: np.ndarray,
    inputs: ScoringInputs,
    k_feats: Any,
    k_z: np.ndarray,
    model_id: str,
    stage_hash: str,
) -> list[dict[str, Any]]:
    slot_of: dict[int, int] = {}
    cols: list[int] = []
    for c in _wanted_concepts(own, topk, inputs):
        for row in inputs.keyword_of[c]:
            if row not in slot_of:
                slot_of[row] = len(cols)
                cols.append(row)
    rows: list[dict[str, Any]] = []
    for c in _wanted_concepts(own, topk, inputs):
        for index, row in enumerate(inputs.keyword_of[c]):
            j = slot_of[row]
            z = float(k_z[i, j])
            rows.append(
                {
                    "content_id": cid,
                    "concept_ordinal": c,
                    "keyword_index": index,
                    "model_id": model_id,
                    "score": float(k_feats.col_val[i, j]),
                    "z": None if z != z else z,
                    "rank": int(k_feats.col_pos[i, j]) + 1,
                    "stage_hash": stage_hash,
                }
            )
    return rows


def build_inputs(
    store: Storage, settings: ConceptsSettings, ctx: SourceContext, backend: Backend
) -> ScoringInputs:
    from .loader import load_concepts, load_stats, load_text

    text = load_text(store, settings, ctx)
    concepts = load_concepts(store, settings, ctx)
    stats = load_stats(store, ctx)
    return ScoringInputs(
        text,
        concepts,
        stats,
        backend.prepare(text.concept_mats),
        backend.prepare([text.keyword_mat]),
        keyword_index_of(settings, text, concepts.keywords),
    )
