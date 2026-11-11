"""Folder health (docs/stages/S3-concept-scores.md): the share of a folder's images whose own concept ranks within
`concepts.health.coherence_rank_fraction` of the concept count, and `healthy` when that share reaches `min_coherence`.
Both numbers are fitted (experiment A1); while the profile holds a sentinel they are null here and the table still lists
every folder with its count, never a placeholder (R-004). The ranks themselves stay in `concept_scores.own_rank`, so
the experiment can recompute the share for any fraction."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pyarrow as pa

from curation.storage import ShardState, Storage

from .inputs import file_key
from .settings import HealthSettings
from .tables import FILE_SCORES, HEALTH_SCHEMA


def folder_counts_of(
    store: Storage, states: Sequence[ShardState], n_concepts: int, fraction: float | None
) -> tuple[np.ndarray, np.ndarray]:
    """(scored, coherent) per concept over the `concept_scores` shards: one count per (image, own concept) pair."""

    def one(state: ShardState) -> tuple[np.ndarray, np.ndarray]:
        with store.open_parquet(state, file_key(state, FILE_SCORES)) as pf:
            table = pf.read(columns=["own_concept_ids", "own_rank"])
        ids = np.asarray([i for row in table["own_concept_ids"].to_pylist() for i in row], dtype=np.int64)
        ranks = np.asarray([r for row in table["own_rank"].to_pylist() for r in row], dtype=np.float64)
        scored = np.bincount(ids, minlength=n_concepts).astype(np.int64)
        if fraction is None:
            return scored, np.zeros(n_concepts, np.int64)
        near = ranks <= fraction * n_concepts
        return scored, np.bincount(ids[near], minlength=n_concepts).astype(np.int64)

    scored = np.zeros(n_concepts, np.int64)
    coherent = np.zeros(n_concepts, np.int64)
    for s, c in store.map_reads(one, list(states)):
        scored += s
        coherent += c
    return scored, coherent


def health_table(
    scored: np.ndarray,
    coherent: np.ndarray,
    health: HealthSettings,
    model_id: str,
    stage_hash: str,
) -> pa.Table:
    n = len(scored)
    known = health.coherence_rank_fraction is not None
    coherence: list[float | None] = []
    healthy: list[bool | None] = []
    n_coherent: list[int | None] = []
    for i in range(n):
        if not known or scored[i] == 0:
            coherence.append(None)
            n_coherent.append(None if not known else int(coherent[i]))
            healthy.append(None)
            continue
        share = float(coherent[i]) / float(scored[i])
        coherence.append(share)
        n_coherent.append(int(coherent[i]))
        healthy.append(None if health.min_coherence is None else share >= health.min_coherence)
    return pa.table(
        {
            "concept_ordinal": pa.array(range(n), pa.int32()),
            "n_scored": pa.array(scored.tolist(), pa.int64()),
            "n_coherent": pa.array(n_coherent, pa.int64()),
            "coherence": pa.array(coherence, pa.float64()),
            "healthy": pa.array(healthy, pa.bool_()),
            "model_id": [model_id] * n,
            "stage_hash": [stage_hash] * n,
        },
        schema=HEALTH_SCHEMA,
    )
