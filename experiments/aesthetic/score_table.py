"""Read a scored Parquet table and verify its run provenance against the current profile."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from .head_binding import check_evidence_block
from .locking import file_digest

RUN_KEYS = {
    "candidate",
    "leak",
    "leak_source",
    "elapsed_seconds",
    "peak_vram_bytes",
    "profile_sha256",
    "artifact_sha256",
    "input_sha256",
    "parse_failures",
    "unscored_images",
    "warnings",
}


@dataclass(frozen=True)
class ScoreTable:
    table: pa.Table
    run: dict[str, Any]
    source_sha256: str
    profile_sha256: str
    artifact_sha256: dict[str, str]


def assert_dataset_identities_unique(dataset_rows: list[dict[str, Any]]) -> None:
    """One identity names one dataset row, so it sits in exactly one split (a tune row cannot pass as a test row)."""
    names = [row["identity"] for row in dataset_rows]
    if not names or any(not isinstance(n, str) or not n for n in names) or len(set(names)) != len(names):
        raise ValueError("dataset identities must be unique and nonempty")


def read_score_table(profile: dict[str, Any], profile_path: Path, source: Path) -> ScoreTable:
    """Return the table with its provenance after lineage, digest and counter checks."""
    if source.is_symlink() or not source.is_file():
        raise ValueError("score table must be a regular file")
    chunk_bytes = profile["download"]["chunk_bytes"]
    source_hash, profile_hash = file_digest(source, chunk_bytes), file_digest(profile_path, chunk_bytes)
    table = pq.read_table(source)
    if set(table.column_names) != {"identity", "human", "predicted", "group"}:
        raise ValueError("score table columns are invalid")
    metadata = table.schema.metadata or {}
    try:
        run = json.loads(metadata[b"aesthetic_run"].decode("utf-8"))
    except (KeyError, ValueError, UnicodeDecodeError):
        raise ValueError("score table lacks valid run provenance") from None
    if not isinstance(run, dict) or set(run) not in (RUN_KEYS, RUN_KEYS | {"head_binding"}):
        raise ValueError("score table run provenance is invalid")
    if "head_binding" in run:  # written only when a head fitted on another dataset scored this table
        check_evidence_block(run["head_binding"])
    artifacts = {f"{item['category']}:{item['id']}": item["sha256"] for item in profile["artifacts"]}
    if run["profile_sha256"] != profile_hash or run["artifact_sha256"] != artifacts:
        raise ValueError("score table lineage does not match current profile and artifact pins")
    if (
        not isinstance(run["input_sha256"], str)
        or len(run["input_sha256"]) != 64
        or any(c not in "0123456789abcdef" for c in run["input_sha256"])
    ):
        raise ValueError("score table input digest is invalid")
    if (
        any(type(run[key]) is not int or run[key] < 0 for key in ("parse_failures", "unscored_images"))
        or not isinstance(run["warnings"], list)
        or any(not isinstance(item, str) for item in run["warnings"])
    ):
        raise ValueError("score table counters or warnings are invalid")
    return ScoreTable(table, run, source_hash, profile_hash, artifacts)


def unchanged(source: Path, profile_path: Path, loaded: ScoreTable, chunk_bytes: int) -> bool:
    """True while neither the score table nor the profile changed since `read_score_table`."""
    return (
        file_digest(source, chunk_bytes) == loaded.source_sha256
        and file_digest(profile_path, chunk_bytes) == loaded.profile_sha256
    )
