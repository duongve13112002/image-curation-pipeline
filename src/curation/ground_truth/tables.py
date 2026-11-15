"""Explicit Arrow schemas of the two ground-truth tables and the file list (contracts/README.md, Tables).

`occurrence_id` is a struct `{source_id, relative_path}`: for a crawl row `source_id` is the scenario id (the pilot
profile names the input source after it) and the path is relative to the crawl root; for `source_occurrence_id` the
`source_id` is `gold` and the path is relative to the gold root. Rows are written sorted by key, so the row order is
stable; the Parquet bytes themselves are not promised to be identical (writer metadata), the rows are.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa

_STR = pa.string()
_LIST = pa.list_(pa.string())
OCCURRENCE = pa.struct(
    [pa.field("source_id", _STR, nullable=False), pa.field("relative_path", _STR, nullable=False)]
)

LABELS_SCHEMA = pa.schema(
    [
        pa.field("occurrence_id", OCCURRENCE, nullable=False),
        pa.field("scenario_id", _STR, nullable=False),
        pa.field("task", _STR, nullable=False),
        pa.field("expected_outcome", _STR),
        pa.field("forbidden_outcomes", _LIST, nullable=False),
        pa.field("expected_tags", _LIST, nullable=False),
        pa.field("known_present_tags", _LIST, nullable=False),
        pa.field("unknown_tags", _LIST, nullable=False),
        pa.field("label_certainty", _STR, nullable=False),
        pa.field("source_occurrence_id", OCCURRENCE, nullable=False),
        pa.field("dup_group", _STR),
        pa.field("near_dup_group", _STR),
        pa.field("mixed_folder", pa.bool_(), nullable=False),
        pa.field("label", _STR),
        pa.field("tier", _STR, nullable=False),
        pa.field("annotator", _STR, nullable=False),
        pa.field("seed", pa.int64(), nullable=False),
        pa.field("split", _STR, nullable=False),
        pa.field("split_group", _STR, nullable=False),
        pa.field("split_strategy", _STR, nullable=False),
    ]
)

SCENARIOS_SCHEMA = pa.schema(
    [
        pa.field("scenario_id", _STR, nullable=False),
        pa.field("kind", _STR, nullable=False),
        pa.field("instance_index", pa.int64(), nullable=False),
        pa.field("seed", pa.int64(), nullable=False),
        pa.field("config_hash", _STR, nullable=False),
        pa.field("gold_fingerprint", _STR, nullable=False),
        pa.field("steps", _STR, nullable=False),
        pa.field("materialise", _STR, nullable=False),
        pa.field("root", _STR),
        pa.field("n_rows", pa.int64(), nullable=False),
        pa.field("skipped_reason", _STR),
    ]
)

FILES_SCHEMA = pa.schema(
    [
        pa.field("relative_path", _STR, nullable=False),
        pa.field("role", _STR, nullable=False),
        pa.field("size", pa.int64(), nullable=False),
        pa.field("sha256", _STR, nullable=False),
        pa.field("source_relative_path", _STR),
    ]
)


# `labels_defect` (T-SYNTH, decision 221): labels of blur, compression and watermark that come from provenance (a
# synthetic transform, or a benchmark's own classes); never gold, never silver (R-007). One row per (file, field).
DEFECT_SCHEMA = pa.schema(
    [
        pa.field("occurrence_id", OCCURRENCE, nullable=False),
        pa.field("scenario_id", _STR, nullable=False),
        pa.field("field", _STR, nullable=False),
        pa.field("level", _STR, nullable=False),
        pa.field("label_source", _STR, nullable=False),
        pa.field("strength", _STR),  # canonical JSON of the op and its parameters; null for a negative
        pa.field(
            "provenance", _STR, nullable=False
        ),  # JSON: op, parameters, seed, library, source occurrence
        pa.field("source_occurrence_id", OCCURRENCE, nullable=False),
        pa.field("split", _STR, nullable=False),
        pa.field("split_group", _STR, nullable=False),
        pa.field("seed", pa.int64(), nullable=False),
    ]
)


def make_table(rows: list[dict[str, Any]], schema: pa.Schema) -> Any:
    """A table with exactly this schema; a missing column, a wrong type or a null in a required column raises."""
    return pa.Table.from_pylist(rows, schema=schema)
