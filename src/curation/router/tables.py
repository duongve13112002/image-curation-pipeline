"""Arrow schema of the `routing` table (contracts/README.md) and its row building. A value unknown for a row is null,
never a placeholder."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

# protocol-bound: stage name and file names (`registry/state/<stage>/<shard>.json`)
STAGE = "router"
ROUTING_FILE = "routing.parquet"
REPORT_FILE = "route_report.json"
INDEX_STAGE, INDEX_SHARD, INDEX_FILE = "router_index", "all", "routing_index.parquet"
# protocol-bound: how a candidate concept was found
VIA_TOPK, VIA_MEMBER, VIA_BOTH = "topk", "member_folder", "topk+member_folder"
# T-REFINFO B5 (`router.candidates.reference_ann`): a concept only the S3 reference ANN found, alone or also a member folder
VIA_REFERENCE, VIA_REFERENCE_MEMBER = "reference_ann", "reference_ann+member_folder"

S = pa.string()
CANDIDATE = pa.struct(
    [
        pa.field("source_id", S, nullable=False),
        pa.field("concept_ordinal", pa.int32(), nullable=False),
        pa.field("folder", S, nullable=False),
        pa.field(
            "p_present", pa.float64()
        ),  # null for a member's folder outside the S3 top-K of the representative
        pa.field("via", S, nullable=False),
    ]
)
KEYWORD_P = pa.struct(
    [
        pa.field("keyword_index", pa.int32(), nullable=False),
        pa.field("p_present", pa.float64()),  # null: S3 has no score for that keyword of the representative
        pa.field("present_by_score", pa.bool_(), nullable=False),
    ]
)
ROUTING_SCHEMA = pa.schema(
    [
        pa.field("cluster_id", S, nullable=False),
        pa.field("content_id", S, nullable=False),  # the representative's content
        pa.field("source_id", S, nullable=False),  # the representative occurrence
        pa.field("relative_path", S, nullable=False),
        pa.field("band", S, nullable=False),
        pa.field("priority", pa.float64()),  # null for `general_only`: never queued
        pa.field(
            "concept_ordinal", pa.int32()
        ),  # the own concept (null for `general_only` or a folder S3 has no concept for)
        pa.field("n_keywords", pa.int32()),
        pa.field("p_present", pa.float64()),  # the own composite probability; null without S3 evidence
        pa.field("proto_cos_own", pa.float64()),
        pa.field(
            "folder_review", pa.bool_(), nullable=False
        ),  # the own folder is unhealthy: whole-folder review, no VLM
        # T-032: the calibrated out-of-fold probe probability of the own concept (null: probe off, calibrator not
        # fitted, or no probe score) and the second signal of an `absent` band (`prototype` or `probe`; null otherwise)
        pa.field("probe_p", pa.float64()),
        pa.field("absent_by", S),
        pa.field("keyword_p", pa.list_(KEYWORD_P), nullable=False),
        pa.field("candidates", pa.list_(CANDIDATE), nullable=False),
        pa.field("model_id", S),
        pa.field("stage_hash", S, nullable=False),
    ]
)


INDEX_SCHEMA = pa.schema(
    [
        pa.field("shard_id", S, nullable=False),
        pa.field("source_id", S, nullable=False),
        pa.field("attempt_id", S, nullable=False),
    ]
)


@dataclass(slots=True)
class RoutingRow:
    cluster_id: str
    content_id: str
    source_id: str
    relative_path: str
    band: str
    priority: float | None
    concept_ordinal: int | None
    n_keywords: int | None
    p_present: float | None
    proto_cos_own: float | None
    folder_review: bool
    keyword_p: list[dict[str, Any]] = field(default_factory=list)
    candidates: list[dict[str, Any]] = field(default_factory=list)
    model_id: str | None = None
    probe_p: float | None = None  # T-032
    absent_by: str | None = None


def routing_table(rows: Sequence[RoutingRow], stage_hash: str) -> pa.Table:
    cols: dict[str, Any] = {
        f.name: [getattr(r, f.name) for r in rows] for f in ROUTING_SCHEMA if f.name != "stage_hash"
    }
    cols["stage_hash"] = [stage_hash] * len(rows)
    return pa.table({f.name: pa.array(cols[f.name], f.type) for f in ROUTING_SCHEMA}, schema=ROUTING_SCHEMA)
