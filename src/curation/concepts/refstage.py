"""The two reference-evidence stages of S3 (T-REFINFO B4): `reference_stats` (the workers, one shard per block of
reference concepts, on the configured compute like `concept_stats`) and `reference_scores` (the workers, one shard per S2
image shard). The arithmetic is in `refscores.py`; this module finds the committed inputs, checks each against the stage
hash and input digest the current plan names, and commits."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pyarrow as pa

from curation.storage import ShardState, Storage

from .compute import TaskResult, _own_columns, commit_shard, fill_slab, own_ordinals
from .errors import ConceptsStale
from .inputs import ShardRef, committed, read_embeddings, read_listed_table
from .kernels import Backend, exact_median_mad, z_scores
from .plan import RefStatsBlock, SourceContext, digest_of, ref_stats_shard_id
from .refscores import (
    ConceptScale,
    ReferenceSearch,
    ReferenceSet,
    candidate_concepts,
    leave_one_out_scales,
    reference_row,
    unit64,
)
from .settings import ConceptsSettings
from .tables import (
    FILE_REF_SCORES,
    FILE_REF_STATS,
    FILE_REFERENCE_VECTORS,
    FILE_SCORES,
    REF_SCORES_SCHEMA,
    REF_STATS_SCHEMA,
    STAGE_REF_SCORES,
    STAGE_REF_STATS,
    STAGE_REFERENCES,
    STAGE_SCORES,
    nullable_floats,
    vectors_of,
)


@dataclass(frozen=True, slots=True)
class ReferenceContext:
    """What a `reference_scores` task needs to find the source's committed reference inputs (sent with every task)."""

    references: tuple[str, str]  # (shard id, input digest) of `concept_references`
    stats: tuple[tuple[str, str], ...]  # of every `reference_stats` block, in block order
    engine: str  # `ReferenceAnnSettings.engine_name` for the source's selected reference count


def ref_stats_digest(references_attempt: str, s2: str, n_images: int, lo: int, hi: int) -> str:
    """A `reference_stats` block reads the selected references and every image embedding of the source."""
    return digest_of("reference-stats", references_attempt, s2, str(n_images), str(lo), str(hi))


def ref_scores_digest(
    ref: ShardRef,
    concepts_attempt: str,
    stats_attempts: Sequence[str],
    score_attempt: str,
    references_attempt: str,
    ref_stats_attempts: Sequence[str],
    engine: str,
) -> str:
    """One `reference_scores` shard reads its S2 shard, the concepts and their statistics, the `concept_scores` shard of
    the same S2 shard (the text top-K), the selected references, every block of their statistics, and the engine."""
    return digest_of(
        "reference-scores",
        ref.job.input_digest,
        ref.gpu_attempt_id,
        ref.files_digest,
        concepts_attempt,
        *stats_attempts,
        score_attempt,
        references_attempt,
        str(len(ref_stats_attempts)),
        *ref_stats_attempts,
        engine,
    )


def load_reference_set(store: Storage, state: ShardState, dim: int) -> ReferenceSet:
    columns = ["concept_ordinal", "selection_rank", "content_id", "vector"]
    table = read_listed_table(store, state, FILE_REFERENCE_VECTORS, columns)
    return ReferenceSet.build(
        table["concept_ordinal"].to_pylist(),
        table["selection_rank"].to_pylist(),
        table["content_id"].to_pylist(),
        vectors_of(table["vector"], dim, np.float64),
        dim,
    )


def load_scales(store: Storage, states: Sequence[ShardState]) -> dict[int, ConceptScale]:
    rows = [r for s in states for r in read_listed_table(store, s, FILE_REF_STATS).to_pylist()]
    return {
        int(r["concept_ordinal"]): ConceptScale(
            int(r["n_references"]),
            r["centroid_median"],
            r["centroid_mad"],
            r["max_median"],
            r["max_mad"],
            r["topm_median"],
            r["topm_mad"],
        )
        for r in rows
    }


# ---- reference_stats (workers, one task per block of reference concepts) ---------------------------------------
def ref_stats_blocks(
    source_id: str, n_ref_concepts: int, width: int, references_attempt: str, s2: str, n_images: int
) -> tuple[RefStatsBlock, ...]:
    """Cut the reference concepts (ascending ordinal) into blocks of at most `width` (the `concept_stats` column budget,
    `block_width`); each digest binds the block to the references attempt, the image S2 shards and the image count."""
    out: list[RefStatsBlock] = []
    for lo in range(0, n_ref_concepts, width):
        hi = min(lo + width, n_ref_concepts)
        digest = ref_stats_digest(references_attempt, s2, n_images, lo, hi)
        out.append(RefStatsBlock(lo, hi, ref_stats_shard_id(source_id, lo, hi), digest))
    return tuple(out)


def run_ref_stats_task(
    store: Storage,
    settings: ConceptsSettings,
    ctx: SourceContext,
    block: RefStatsBlock,
    refs: ReferenceSet,
    backend: Backend,
) -> TaskResult:
    """Exact median/MAD of the centroid cosine over all images for the block's reference concepts (on the worker's
    backend and device, as `concept_stats`), and their leave-one-out scales of `ref_max` / `ref_topm`; one shard."""
    result = TaskResult(block.shard_id, "reference_stats")
    stage_hash = ctx.hashes.ref_stats
    if store.resume_check(STAGE_REF_STATS, block.shard_id, stage_hash, block.input_digest).done:
        result.skipped = True
        return result
    dim = int(settings.main.output_dim or 0)
    all_ordinals = refs.centroid_ordinals()
    if block.hi > len(all_ordinals):
        raise ConceptsStale("the selected references changed since the reference statistics were planned")
    ordinals = all_ordinals[block.lo : block.hi]
    cents, ok = refs.centroid_units(ordinals)
    med = np.full(len(ordinals), np.nan)
    mad = np.full(len(ordinals), np.nan)
    live = np.flatnonzero(ok)  # a centroid whose vectors cancel has no direction: no column, null statistics
    if live.size:
        prepared = backend.prepare_units(cents[live])

        def column_scores(x: np.ndarray) -> np.ndarray:
            # float64 products rounded to float32: the rounding hides the last-bit differences of another image block
            # size or device (implementation notes, T-REFINFO B4 (2))
            return backend.unit_cosines(unit64(x), prepared)

        step = settings.run.score_block
        slab = fill_slab(store, ctx.refs, dim, step, ctx.n_images, len(live), column_scores)
        med[live], mad[live] = exact_median_mad(slab)
    loo = leave_one_out_scales(refs, settings.references.top_m, ordinals)
    n = len(ordinals)
    n_images = ctx.n_images

    def part(i: int, which: int) -> float | None:
        mm = loo[ordinals[i]][which // 2]
        return None if mm is None else mm[which % 2]

    table = pa.table(
        {
            "concept_ordinal": pa.array(list(ordinals), pa.int32()),
            "n_references": pa.array([len(refs.rows_of[o]) for o in ordinals], pa.int64()),
            "centroid_median": pa.array(nullable_floats(med), pa.float64()),
            "centroid_mad": pa.array(nullable_floats(mad), pa.float64()),
            "n_images": pa.array([n_images] * n, pa.int64()),
            "max_median": pa.array([part(i, 0) for i in range(n)], pa.float64()),
            "max_mad": pa.array([part(i, 1) for i in range(n)], pa.float64()),
            "topm_median": pa.array([part(i, 2) for i in range(n)], pa.float64()),
            "topm_mad": pa.array([part(i, 3) for i in range(n)], pa.float64()),
            "model_id": [settings.main.model_ref] * n,
            "stage_hash": [stage_hash] * n,
        },
        schema=REF_STATS_SCHEMA,
    )
    result.attempt_id, result.sweep_note = commit_shard(
        store, STAGE_REF_STATS, block.shard_id, stage_hash, block.input_digest, {FILE_REF_STATS: table}
    )
    result.statuses["concepts"] = n
    return result


# ---- reference_scores (workers) ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class ReferenceInputs:
    """A worker's cache of one source's reference inputs, keyed by the attempts they came from."""

    refs: ReferenceSet
    scales: dict[int, ConceptScale]
    search: ReferenceSearch


def load_reference_inputs(
    store: Storage, settings: ConceptsSettings, ctx: SourceContext, rctx: ReferenceContext
) -> ReferenceInputs:
    dim = int(settings.main.output_dim or 0)
    (r_shard, r_digest), h = rctx.references, ctx.hashes
    r_state = committed(store, STAGE_REFERENCES, r_shard, h.references, r_digest)
    s_states = [committed(store, STAGE_REF_STATS, s, ctx.hashes.ref_stats, d) for s, d in rctx.stats]
    refs = load_reference_set(store, r_state, dim)
    search = ReferenceSearch(refs, settings.references.ann)
    if search.ann.engine_name(len(refs)) != rctx.engine:
        raise ConceptsStale("the selected references changed since the reference scores were planned")
    return ReferenceInputs(refs, load_scales(store, s_states), search)


def load_references_of(
    store: Storage, settings: ConceptsSettings, ctx: SourceContext, references: tuple[str, str]
) -> ReferenceSet:
    """The selected references of the committed `concept_references` shard (shard id, digest) the plan names."""
    state = committed(store, STAGE_REFERENCES, references[0], ctx.hashes.references, references[1])
    return load_reference_set(store, state, int(settings.main.output_dim or 0))


def text_topk(
    store: Storage, ctx: SourceContext, ref: ShardRef, score_digest: str, adopt: Any
) -> dict[str, list[int]]:
    """content id -> the text top-K concepts of the committed `concept_scores` shard of the same S2 shard."""
    state = committed(store, STAGE_SCORES, ref.job.shard_id, ctx.hashes.scores, score_digest, adopt)
    table = read_listed_table(store, state, FILE_SCORES, ["content_id", "topk_concept_ids"])
    return dict(zip(table["content_id"].to_pylist(), table["topk_concept_ids"].to_pylist(), strict=True))


def score_reference_shard(
    store: Storage,
    settings: ConceptsSettings,
    ctx: SourceContext,
    ref: ShardRef,
    digest: str,
    score_digest: str,
    inputs: Any,  # compute.ScoringInputs
    rin: ReferenceInputs,
    backend: Backend,
    adopt: Any,
) -> TaskResult:
    shard = ref.job.shard_id
    result = TaskResult(shard, "reference_scores")
    stage_hash = ctx.hashes.ref_scores
    if store.resume_check(STAGE_REF_SCORES, shard, stage_hash, digest).done:
        result.skipped = True
        return result
    dim = int(settings.main.output_dim or 0)
    cids, x = read_embeddings(store, ref, dim)
    own = own_ordinals(store, ref, inputs.concepts.folder_to_ordinal, cids)
    topk = text_topk(store, ctx, ref, score_digest, adopt)
    missing = [c for c in cids if c not in topk]
    if missing:
        raise ConceptsStale(f"concept_scores of shard {shard} lacks {len(missing)} embedded content(s)")
    step = settings.run.score_block
    hits = rin.search.nearest(x, cids, step)
    units = unit64(x)
    st = inputs.stats
    top_m, mad_scale = settings.references.top_m, settings.mad_scale
    rows: list[dict[str, Any]] = []
    for start in range(0, len(cids), step):
        xs = x[start : start + step]
        cands = [
            candidate_concepts(own[i], topk[cids[i]], rin.refs.concept[hits[i]].tolist())
            for i in range(start, min(start + step, len(cids)))
        ]
        cols = _own_columns([[o for o, _ in c] for c in cands])
        feats = backend.rank_features(xs, inputs.concept_prepared, cols, 0)
        safe = np.maximum(cols, 0)
        tz = z_scores(feats.col_val, st.concept_median[safe], st.concept_mad[safe], mad_scale)
        for j, cand in enumerate(cands):
            i = start + j
            valid = cols[j] >= 0
            ref_cols = reference_row(cids[i], units[i], cand, rin.refs, rin.scales, top_m, mad_scale)
            rows.append(
                {
                    "content_id": cids[i],
                    "model_id": settings.main.model_ref,
                    "concept_ids": [o for o, _ in cand],
                    "found_by": [b for _, b in cand],
                    **ref_cols,
                    "text_score": feats.col_val[j][valid].tolist(),
                    "text_z": nullable_floats(tz[j][valid]),
                    "text_rank": (feats.col_pos[j][valid] + 1).tolist(),
                    "stage_hash": stage_hash,
                }
            )
    table = pa.Table.from_pylist(rows, schema=REF_SCORES_SCHEMA)
    result.attempt_id, result.sweep_note = commit_shard(
        store, STAGE_REF_SCORES, shard, stage_hash, digest, {FILE_REF_SCORES: table}
    )
    result.statuses["scored"] = len(cids)
    return result
