"""Resumable per-population-shard scores for exact statistics."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from curation.storage import Storage
from curation.storage.keys import shard_id_for

from .errors import ConceptsStale
from .inputs import ShardRef, committed, file_key, read_population
from .kernels import Backend
from .loader import TextData
from .plan import RefStatsBlock, SourceContext, StatsBlock, digest_of
from .refscores import ReferenceSet, unit64
from .settings import ConceptsSettings
from .tables import SPACE_CONCEPT

CONCEPT_STAGE = "s3_stat_parts"
REFERENCE_STAGE = "s3_ref_parts"
ROUTE = "shard-scores.v2"
FILE = "parts.parquet"
SCHEMA = pa.schema([pa.field("scores", pa.large_list(pa.float32()))])


def identity(
    ctx: SourceContext,
    ref: ShardRef,
    blocks: Sequence[StatsBlock | RefStatsBlock],
    reference_attempt: str = "",
) -> tuple[str, str]:
    shard = shard_id_for(ctx.source_id, ref.job.shard_id, "stat-parts")
    digest = digest_of(
        ROUTE,
        ref.job.input_digest,
        ref.gpu_attempt_id,
        ref.files_digest,
        ctx.concepts[1],
        ctx.text[1],
        reference_attempt,
        *(b.input_digest for b in blocks),
    )
    return shard, digest


def write_part(
    store: Storage,
    settings: ConceptsSettings,
    ctx: SourceContext,
    ref: ShardRef,
    blocks: Sequence[StatsBlock | RefStatsBlock],
    backend: Backend,
    text: TextData | None = None,
    refs: ReferenceSet | None = None,
    reference_attempt: str = "",
) -> str:
    stage = REFERENCE_STAGE if refs is not None else CONCEPT_STAGE
    stage_hash = ctx.hashes.ref_stats if refs is not None else ctx.hashes.stats
    shard, digest = identity(ctx, ref, blocks, reference_attempt)
    if store.resume_check(stage, shard, stage_hash, digest).done:
        return shard
    _, images = read_population(store, ref, int(settings.main.output_dim or 0))
    with (
        store.shard_writer(stage, shard, stage_hash, digest) as writer,
        writer.open(FILE) as sink,
        pq.ParquetWriter(sink, SCHEMA) as parquet,
    ):
        for block in blocks:
            width = block.hi - block.lo
            if isinstance(block, StatsBlock):
                assert text is not None
                mats = text.concept_mats if block.space == SPACE_CONCEPT else [text.keyword_mat]
                concept_prepared = backend.prepare([m[block.lo : block.hi] for m in mats])
                live = None
            else:
                assert refs is not None
                ordinals = refs.centroid_ordinals()[block.lo : block.hi]
                cents, ok = refs.centroid_units(ordinals)
                live = np.flatnonzero(ok)
                reference_prepared = backend.prepare_units(cents[live]) if live.size else None
            if len(images) == 0:
                parquet.write_table(
                    pa.Table.from_arrays([pa.array([None], type=SCHEMA.field(0).type)], schema=SCHEMA)
                )
            for start in range(0, len(images), settings.run.score_block):
                part = images[start : start + settings.run.score_block]
                scores = np.full((len(part), width), np.nan, dtype=np.float32)
                if live is None:
                    scores[:] = backend.scores(part, concept_prepared)
                elif live.size:
                    scores[:, live] = backend.unit_cosines(unit64(part), reference_prepared)
                values = pa.array(scores.reshape(-1), type=pa.float32())
                offsets = pa.array(np.arange(len(part) + 1, dtype=np.int64) * width)
                lists = pa.LargeListArray.from_arrays(offsets, values)
                parquet.write_table(pa.Table.from_arrays([lists], schema=SCHEMA))
    return shard


def read_slab(
    store: Storage,
    ctx: SourceContext,
    blocks: Sequence[StatsBlock | RefStatsBlock],
    block: StatsBlock | RefStatsBlock,
    reference_attempt: str = "",
) -> np.ndarray:
    reference = isinstance(block, RefStatsBlock)
    stage = REFERENCE_STAGE if reference else CONCEPT_STAGE
    stage_hash = ctx.hashes.ref_stats if reference else ctx.hashes.stats
    width = block.hi - block.lo
    slab = np.empty((width, ctx.n_images), np.float32)
    offset = 0
    for ref in ctx.refs:
        shard, digest = identity(ctx, ref, blocks, reference_attempt)
        state = committed(store, stage, shard, stage_hash, digest)
        with store.open_parquet(state, file_key(state, FILE)) as parquet:
            if parquet.num_row_groups % len(blocks):
                raise ConceptsStale("statistics intermediate has an unexpected block layout")
            groups = parquet.num_row_groups // len(blocks)
            first = blocks.index(block) * groups
            for group in range(first, first + groups):
                column = parquet.read_row_group(group)["scores"].combine_chunks()
                if column.null_count:
                    if len(column) != 1 or column.null_count != 1 or groups != 1:
                        raise ConceptsStale("statistics intermediate has unexpected null scores")
                    continue
                values = column.values.to_numpy().reshape(-1, width)
                end = offset + len(values)
                if end > ctx.n_images:
                    raise ConceptsStale("statistics intermediate has too many rows")
                slab[:, offset:end] = values.T
                offset = end
    if offset != ctx.n_images:
        raise ConceptsStale("statistics intermediate has an unexpected row count")
    return slab
