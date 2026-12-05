"""Stage names, shard ids, schemas and hashes of the probe (T-032; contracts/README.md#s3-probe-tables)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pyarrow as pa

from curation.storage.keys import shard_id_for

# protocol-bound: stage and file names (`registry/state/<stage>/<shard>.json`)
STAGE_PLAN = "concept_probe_plan"
STAGE_BLOCK = "concept_probe"
FILE_PLAN = "probe_plan.parquet"
FILE_SCORES = "probe_scores.parquet"
FILE_MODELS = "probe_models.parquet"
# protocol-bound: a change of the arithmetic or the layout re-runs every probe shard
CODE_VERSION = "probe.v2"  # artifact-bound: plan contains an attempt-bound shared population
STEP = "S3 probe"  # protocol-bound: the step name of `score` (the cooperative stop and the reports name it)

S = pa.string()
PLAN_SCHEMA = pa.schema(
    [
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("content_id", S, nullable=False),
        # a member of the concept's folder; else a sampled negative
        pa.field("positive", pa.bool_(), nullable=False),
        # the cross-fit fold of a positive (its S4 cluster's); null for a negative
        pa.field("fold", pa.int32()),
        pa.field("stage_hash", S, nullable=False),
    ]
)
SCORES_SCHEMA = pa.schema(
    [
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("content_id", S, nullable=False),
        pa.field("fold", pa.int32(), nullable=False),
        # out of fold: the model of `fold` never saw this content or its near-duplicates; null when that model has
        # fewer than `min_positives` training positives (no signal, never a guess)
        pa.field("logit", pa.float64()),
        pa.field("stage_hash", S, nullable=False),
    ]
)
MODELS_SCHEMA = pa.schema(
    [
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("fold", pa.int32(), nullable=False),
        pa.field("n_positives", pa.int32(), nullable=False),  # training positives (the concept's other folds)
        pa.field("n_negatives", pa.int32(), nullable=False),
        pa.field("fitted", pa.bool_(), nullable=False),
        pa.field("iterations", pa.int32()),  # of the block's batch fit; null for a model that was not fitted
        pa.field("max_grad", pa.float64()),
        pa.field("stage_hash", S, nullable=False),
    ]
)


def plan_shard_id(source_id: str) -> str:
    return shard_id_for(source_id, "concept-probe-plan")


def block_shard_id(source_id: str, lo: int, hi: int) -> str:
    """One block of concepts: positions [lo, hi) of the source's concept ordinals in ascending order."""
    return shard_id_for(source_id, "concept-probe", str(lo), str(hi))


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def digest_of(*parts: str) -> str:
    """Length-prefixed hash of strings (so ('a', 'bc') and ('ab', 'c') differ)."""
    h = hashlib.sha256()
    for part in parts:
        raw = part.encode("utf-8", errors="surrogatepass")
        h.update(len(raw).to_bytes(8, "big"))
        h.update(raw)
    return h.hexdigest()


def stage_hash(main_identity: Any, probe_view: dict[str, Any]) -> str:
    """One hash for the plan and the blocks: the image model the vectors come from and the probe's result settings."""
    body = {"stage": STAGE_BLOCK, "code_version": CODE_VERSION, "main": main_identity, "probe": probe_view}
    return "sha256:" + hashlib.sha256(canonical(body)).hexdigest()
