"""Helpers of the S9 tests. TEST-ONLY values: an `export` block equal to the example profile's, and decision rows built
directly in the S8 schema. None is a recommendation."""

from __future__ import annotations

import copy
from collections.abc import Sequence
from typing import Any

import pyarrow as pa

from curation.decision.tables import DECISIONS_SCHEMA
from curation.export import ExportSettings


def export_block() -> dict[str, Any]:
    return {
        "format": "parquet",
        "untagged_folder": "_untagged",
        "extra_columns": ["outcome", "reasons", "content_id", "run_id", "config_hash"],
        "remove": {
            "outcomes": ["reject", "duplicate", "non_image", "invalid"],
            "no_match": False,
            "unresolved_review": False,
            "flags": [],
        },
    }


def export_values(**changes: Any) -> dict[str, Any]:
    """`{"export": block}` with dotted changes below `export` (for example `remove.no_match=True` as `remove__no_match`)."""
    block = copy.deepcopy(export_block())
    for dotted, value in changes.items():
        cur = block
        *head, last = dotted.split("__")
        for part in head:
            cur = cur[part]
        cur[last] = value
    return {"purpose": "production", "export": block}


def export_settings(**changes: Any) -> ExportSettings:
    return ExportSettings.from_values(export_values(**changes), config_hash="sha256:cfg")


def decision_row(
    path: str,
    outcome: str,
    tags: Sequence[str] = (),
    *,
    source: str = "a",
    flags: Sequence[str] = (),
    reasons: Sequence[str] = (),
    content: str | None = "sha256:" + "0" * 64,
    generated: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "occurrence_id": {"source_id": source, "relative_path": path},
        "run_id": "r0",
        "content_id": content,
        "cluster_id": None,
        "outcome": outcome,
        "tags": list(tags),
        "flags": list(flags),
        "reasons": list(reasons),
        "model_ids": [],
        "config_hash": "sha256:" + "1" * 64,
        "stage_hash": "sha256:s8",
        "generated_tags": list(generated),
    }


def decisions_table(rows: Sequence[dict[str, Any]]) -> pa.Table:
    return pa.Table.from_pylist(list(rows), schema=DECISIONS_SCHEMA)
