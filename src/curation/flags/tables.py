"""Arrow schemas of the S5 tables and the file names inside each shard (contracts/README.md, "S5 tables").

Both stages write one global shard (`shard_id_for(stage, "all")`), like S4's clusters: the `flags` table is sparse (a
row only where a filter fired) and the representative table has one row per occurrence."""

from __future__ import annotations

import pyarrow as pa

from curation.storage.keys import shard_id_for

# protocol-bound: stage names (state files `registry/state/<stage>/<shard>.json`), shard name and file names
FLAGS_STAGE = "flags"
REP_STAGE = "dedup_rep"
ALL_SHARD = "all"
FLAGS_FILE = "flags.parquet"
FLAGS_REPORT_FILE = "flags_report.json"
REP_FILE = "clusters_rep.parquet"
REP_REPORT_FILE = "rep_report.json"


def rep_shard_id() -> str:
    """The id the `dedup_rep` writer commits its one global shard under and every reader looks it up by (never the bare
    `ALL_SHARD` name: a state is found by its id). One spelling for the writer, the router and the decision stage."""
    return shard_id_for(REP_STAGE, ALL_SHARD)


# protocol-bound: the stored order of the actions, least to most severe (the merge of two rows keeps the worst)
ACTION_RANK = {"flag": 0, "review": 1, "reject": 2}

OCCURRENCE_TYPE = pa.struct(
    [
        pa.field("source_id", pa.string(), nullable=False),
        pa.field("relative_path", pa.string(), nullable=False),
    ]
)

FLAGS_SCHEMA = pa.schema(
    [
        pa.field("content_id", pa.string(), nullable=False),
        pa.field(
            "flag", pa.string(), nullable=False
        ),  # contracts/README.md#enums; (content_id, flag) is the key
        pa.field(
            "filter", pa.string(), nullable=False
        ),  # the filter or filters that raised it, joined with `+`
        pa.field(
            "level", pa.string(), nullable=False
        ),  # the level inside the filter (a label, a band or `below`)
        pa.field(
            "action", pa.string(), nullable=False
        ),  # flag | review | reject, from `filters.<name>.actions`
        pa.field("signal_value", pa.float64(), nullable=False),
    ]
)

REP_SCHEMA = pa.schema(
    [
        pa.field("occurrence_id", OCCURRENCE_TYPE, nullable=False),
        pa.field("content_id", pa.string(), nullable=False),
        pa.field("cluster_id", pa.string(), nullable=False),
        pa.field("is_rep", pa.bool_(), nullable=False),
        pa.field("rep_occurrence_id", OCCURRENCE_TYPE, nullable=False),  # the representative of the cluster
    ]
)
