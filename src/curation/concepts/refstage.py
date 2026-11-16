"""The two reference-evidence stages of S3 (T-REFINFO B4): `reference_stats` (the parent, CPU, one shard per source)
and `reference_scores` (the workers, one shard per S2 image shard). The arithmetic is in `refscores.py`; this module finds
the committed inputs, checks each against the stage hash and input digest the current plan names, and commits."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pyarrow as pa

from curation.storage import ShardState, Storage

from .compute import TaskResult, _own_columns, commit_shard, fill_slab, own_ordinals
from .errors import ConceptsStale
from .inputs import ShardRef, committed, read_embeddings, read_listed_table
from .kernels import Backend, exact_median_mad, z_scores
from .plan import SourceContext, digest_of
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
    stats: tuple[str, str]  # of `reference_stats`
    engine: str  # `ReferenceAnnSettings.engine_name` for the source's selected reference count


def ref_stats_digest(references_attempt: str, s2: str, n_images: int) -> str:
    """`reference_stats` reads the selected references and every image embedding of the source."""
    return digest_of("reference-stats", references_attempt, s2, str(n_images))


def ref_scores_digest(
    ref: ShardRef,
    concepts_attempt: str,
    stats_attempts: Sequence[str],
    score_attempt: str,
    references_attempt: str,
    ref_stats_attempt: str,
    engine: str,
) -> str:
    """One `reference_scores` shard reads its S2 shard, the concepts and their statistics, the `concept_scores` shard of
    the same S2 shard (the text top-K), the selected references, their statistics, and the search engine in use."""
    return digest_of(
        "reference-scores",
        ref.job.input_digest,
        ref.gpu_attempt_id,
        ref.files_digest,
        concepts_attempt,
        *stats_attempts,
        score_attempt,
        references_attempt,
        ref_stats_attempt,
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


def load_scales(store: Storage, state: ShardState) -> dict[int, ConceptScale]:
    rows = read_listed_table(store, state, FILE_REF_STATS).to_pylist()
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


# ---- reference_stats (parent) ---------------------------------------------------------------------------------
def write_reference_stats(
    store: Storage,
    settings: ConceptsSettings,
    refs_images: Sequence[ShardRef],
    n_images: int,
    width: int,
    refs: ReferenceSet,
    stage_hash: str,
    shard: str,
    digest: str,
) -> None:
    """Exact median/MAD of the centroid cosine over all `n_images` images, `width` centroid columns per slab (the
    `concept_stats` budget), and the leave-one-out scales of `ref_max` / `ref_topm`; one committed shard."""
    dim = int(settings.main.output_dim or 0)
    ordinals = refs.centroid_ordinals()
    cents, ok = refs.centroid_units(ordinals)
    med = np.full(len(ordinals), np.nan)
    mad = np.full(len(ordinals), np.nan)
    live = np.flatnonzero(ok)  # a centroid whose vectors cancel has no direction: no column, null statistics

    def column_scores(block: np.ndarray) -> Callable[[np.ndarray], np.ndarray]:
        # float64 products rounded to float32: the rounding hides the last-bit differences of another image block
        # size (implementation notes, T-REFINFO B4 (2))
        return lambda x: (unit64(x) @ block.T).astype(np.float32)

    step = settings.run.score_block
    for lo in range(0, len(live), width):
        cols = live[lo : lo + width]
        slab = fill_slab(store, refs_images, dim, step, n_images, len(cols), column_scores(cents[cols]))
        med[cols], mad[cols] = exact_median_mad(slab)
    loo = leave_one_out_scales(refs, settings.references.top_m)
    n = len(ordinals)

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
    commit_shard(store, STAGE_REF_STATS, shard, stage_hash, digest, {FILE_REF_STATS: table})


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
    s_state = committed(store, STAGE_REF_STATS, rctx.stats[0], ctx.hashes.ref_stats, rctx.stats[1])
    refs = load_reference_set(store, r_state, dim)
    search = ReferenceSearch(refs, settings.references.ann)
    if search.ann.engine_name(len(refs)) != rctx.engine:
        raise ConceptsStale("the selected references changed since the reference scores were planned")
    return ReferenceInputs(refs, load_scales(store, s_state), search)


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
