"""Arrow schemas of the S8 tables `decisions` and `review_queue` (contracts/README.md). `tags` is `list<string>` and never
null (decision 152); a value unknown for a row is null, never a placeholder."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pyarrow as pa

# protocol-bound: stage name and file names (`registry/state/<stage>/<shard>.json`)
STAGE = "decisions"
DECISIONS_FILE = "decisions.parquet"
QUEUE_FILE = "review_queue.parquet"
COUNTS_FILE = "decide_counts.json"

S = pa.string()
OCCURRENCE = pa.struct(
    [pa.field("source_id", S, nullable=False), pa.field("relative_path", S, nullable=False)]
)
STR_LIST = pa.list_(pa.field("item", S, nullable=False))

DECISIONS_SCHEMA = pa.schema(
    [
        pa.field("occurrence_id", OCCURRENCE, nullable=False),
        pa.field("run_id", S, nullable=False),
        pa.field("content_id", S),  # null for a file that was never decoded (`non_image`, `unprocessed`)
        pa.field("cluster_id", S),
        pa.field("outcome", S, nullable=False),
        pa.field("tags", STR_LIST, nullable=False),
        pa.field("flags", STR_LIST, nullable=False),
        pa.field("reasons", STR_LIST, nullable=False),
        pa.field("model_ids", STR_LIST, nullable=False),  # the model revisions behind the decision
        # T-CTXGEN: the subset of `tags` whose every giving concept has VLM-written keyword text; always written, `[]`
        # when none (last column, so the earlier columns keep their positions)
        pa.field("generated_tags", STR_LIST, nullable=False),
        pa.field("config_hash", S, nullable=False),
        pa.field("stage_hash", S, nullable=False),
    ]
)

# `status`: `pending` (no usable verdict yet) or `unresolved` (the verdict was `unsure` or `refused`)
QUEUE_SCHEMA = pa.schema(
    [
        pa.field("occurrence_id", OCCURRENCE, nullable=False),
        pa.field("run_id", S, nullable=False),
        pa.field("content_id", S),
        pa.field("cluster_id", S),
        pa.field("queue_reason", S, nullable=False),
        pa.field("reasons", STR_LIST, nullable=False),
        pa.field("status", S, nullable=False),
        pa.field("verdict", S),
        pa.field("warnings", STR_LIST, nullable=False),
        pa.field("stage_hash", S, nullable=False),
    ]
)


def occurrence(source_id: str, relative_path: str) -> dict[str, str]:
    return {"source_id": source_id, "relative_path": relative_path}


def table_of(schema: pa.Schema, rows: Sequence[dict[str, Any]]) -> pa.Table:
    """Rows sorted by occurrence (so a rerun writes the same bytes), cast to the schema."""
    ordered = sorted(
        rows, key=lambda r: (r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"])
    )
    return pa.Table.from_pylist(ordered, schema=schema)
