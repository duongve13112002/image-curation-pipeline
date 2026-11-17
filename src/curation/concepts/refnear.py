"""Stage `reference_nearest` of S3 (T-REFINFO B4 fix round 1b; R-030, R-031, R-032): the nearest other reference
centroid of every embedded reference row, the part of `concept_references` that grows with references x concepts.

The parent selects the references (greedy selection is sequential per concept) and commits the `inputs` shard: the
centroid sums of the selected references and every embedded reference row with its selected copies. Then one worker
task per S2 reference shard computes its rows against every centroid on the configured device and commits one shard
(`refs.nearest_others`: device products, tie band, host float64 rescoring). The parent assembles `concept_references`
from those shards with an unchanged layout. Each shard resumes on its own (R-031)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pyarrow as pa

from curation.storage import ShardState, Storage

from .compute import TaskResult, commit_shard
from .errors import ConceptsStale
from .inputs import ShardRef, read_embeddings, read_listed_table
from .kernels import Backend
from .plan import SourceContext, digest_of
from .references import CentroidSet, Selection, nearest_others, unit_map
from .settings import ConceptsSettings
from .tables import FILE_NEAR, FILE_NEAR_CENTS, FILE_NEAR_ROWS, STAGE_REF_NEAREST, fixed_list, vectors_of

ROWS_SCHEMA = pa.schema(
    [
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("content_id", pa.string(), nullable=False),
        # selected copies of the content in that concept (0: none)
        pa.field("copies", pa.int32(), nullable=False),
        pa.field("stage_hash", pa.string(), nullable=False),
    ]
)
NEAR_SCHEMA = pa.schema(
    [
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("content_id", pa.string(), nullable=False),
        pa.field("nearest_ordinal", pa.int32(), nullable=True),
        pa.field("nearest_cos", pa.float64(), nullable=True),
        pa.field("stage_hash", pa.string(), nullable=False),
    ]
)


def cents_schema(dim: int) -> pa.Schema:
    return pa.schema(
        [
            pa.field("concept_ordinal", pa.int32(), nullable=False),
            pa.field("n_references", pa.int64(), nullable=False),
            pa.field("vector_sum", pa.list_(pa.float64(), dim), nullable=False),
            pa.field("stage_hash", pa.string(), nullable=False),
        ]
    )


def inputs_digest(references_digest: str) -> str:
    """The inputs shard reads exactly what `concept_references` reads (its plan digest)."""
    return digest_of("reference-nearest-inputs", references_digest)


def task_digest(inputs_attempt: str, ref: ShardRef) -> str:
    """One task reads the inputs shard and its S2 reference shard."""
    return digest_of(
        "reference-nearest", inputs_attempt, ref.job.input_digest, ref.gpu_attempt_id, ref.files_digest
    )


def write_inputs(
    store: Storage,
    sel: Selection,
    rows: Sequence[tuple[int, str]],
    dim: int,
    stage_hash: str,
    shard: str,
    digest: str,
) -> None:
    cset = sel.centroids
    k, n = len(cset.ords), len(rows)
    cents = pa.table(
        {
            "concept_ordinal": pa.array(list(cset.ords), pa.int32()),
            "n_references": pa.array(list(cset.counts), pa.int64()),
            "vector_sum": fixed_list(cset.sums, np.float64, dim, k),
            "stage_hash": [stage_hash] * k,
        },
        schema=cents_schema(dim),
    )
    copies = [int(cset.members.get(c, {}).get(o, 0)) for o, c in rows]
    table = pa.table(
        {
            "concept_ordinal": pa.array([o for o, _ in rows], pa.int32()),
            "content_id": [c for _, c in rows],
            "copies": pa.array(copies, pa.int32()),
            "stage_hash": [stage_hash] * n,
        },
        schema=ROWS_SCHEMA,
    )
    files = {FILE_NEAR_CENTS: cents, FILE_NEAR_ROWS: table}
    commit_shard(store, STAGE_REF_NEAREST, shard, stage_hash, digest, files)


@dataclass(frozen=True)
class NearInputs:
    """A worker's cache of the inputs shard: the centroids (also on the device) and the rows of every content."""

    centroids: CentroidSet
    rows_of: dict[str, list[int]]  # content id -> concept ordinals of its embedded rows
    prepared: Any  # the unit centroids on the backend's device


def load_inputs(store: Storage, state: ShardState, dim: int, backend: Backend) -> NearInputs:
    cents = read_listed_table(store, state, FILE_NEAR_CENTS)
    columns = ["concept_ordinal", "content_id", "copies"]
    rows = read_listed_table(store, state, FILE_NEAR_ROWS, columns).to_pylist()
    members: dict[str, dict[int, int]] = {}
    rows_of: dict[str, list[int]] = {}
    for r in rows:
        rows_of.setdefault(r["content_id"], []).append(int(r["concept_ordinal"]))
        if r["copies"]:
            members.setdefault(r["content_id"], {})[int(r["concept_ordinal"])] = int(r["copies"])
    ords = tuple(int(o) for o in cents["concept_ordinal"].to_pylist())
    sums = vectors_of(cents["vector_sum"], dim, np.float64) if ords else np.zeros((0, dim))
    cset = CentroidSet(ords, sums, tuple(int(c) for c in cents["n_references"].to_pylist()), members)
    return NearInputs(cset, rows_of, backend.prepare_units(cset.units()))


def run_near_task(
    store: Storage,
    settings: ConceptsSettings,
    ctx: SourceContext,
    ref: ShardRef,
    shard: str,
    digest: str,
    inputs: NearInputs,
    backend: Backend,
) -> TaskResult:
    """The nearest other centroid of every embedded reference row of one S2 reference shard; one committed shard."""
    result = TaskResult(shard, "reference_nearest")
    stage_hash = ctx.hashes.ref_nearest
    if store.resume_check(STAGE_REF_NEAREST, shard, stage_hash, digest).done:
        result.skipped = True
        return result
    cids, x = read_embeddings(store, ref, int(settings.main.output_dim or 0))
    unit = unit_map(dict(zip(cids, x, strict=True)))
    rows = [(o, c) for c in sorted(unit) for o in inputs.rows_of.get(c, [])]
    # T-REFINFO B5 (G2): the device product in blocks of `concepts.run.score_block` contents (the output is per row)
    found = nearest_others(inputs.centroids, rows, unit, backend, inputs.prepared, settings.run.score_block)
    near = [found[r] for r in rows]
    table = pa.table(
        {
            "concept_ordinal": pa.array([o for o, _ in rows], pa.int32()),
            "content_id": [c for _, c in rows],
            "nearest_ordinal": pa.array([None if n is None else n[0] for n in near], pa.int32()),
            "nearest_cos": pa.array([None if n is None else n[1] for n in near], pa.float64()),
            "stage_hash": [stage_hash] * len(rows),
        },
        schema=NEAR_SCHEMA,
    )
    result.attempt_id, result.sweep_note = commit_shard(
        store, STAGE_REF_NEAREST, shard, stage_hash, digest, {FILE_NEAR: table}
    )
    result.statuses["rows"] = len(rows)
    return result


def read_nearest(
    store: Storage, states: Sequence[ShardState], wanted: Sequence[tuple[int, str]]
) -> Mapping[tuple[int, str], tuple[int, float] | None]:
    """(concept ordinal, content id) -> nearest other centroid, from the task shards in S2 plan order (the first shard
    that holds a content wins, as the parent keeps the first vector of a content)."""
    out: dict[tuple[int, str], tuple[int, float] | None] = {}
    for s in states:
        for r in read_listed_table(store, s, FILE_NEAR).to_pylist():
            o, key = r["nearest_ordinal"], (int(r["concept_ordinal"]), r["content_id"])
            out.setdefault(key, None if o is None else (o, r["nearest_cos"]))
    lost = [w for w in wanted if w not in out]
    if lost:
        raise ConceptsStale(f"reference_nearest lacks {len(lost)} reference row(s) of the current selection")
    return out
