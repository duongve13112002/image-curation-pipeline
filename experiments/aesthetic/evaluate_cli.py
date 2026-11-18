"""Evaluate a Parquet score table with explicit run provenance metadata."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from .evidence import ImageScore, build_evidence, write_run_evidence


def evaluate_profile(profile: dict[str, Any], project_root: Path, profile_path: Path) -> Path:
    """Evaluate scored rows and persist evidence bound to profile and input hashes."""
    source = profile["paths"]["score_table"]
    if source.is_symlink() or not source.is_file():
        raise ValueError("score table must be a regular file")
    chunk_bytes = profile["download"]["chunk_bytes"]

    def digest(path: Path) -> str:
        value = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(chunk_bytes), b""):
                value.update(block)
        return value.hexdigest()

    source_hash, profile_hash = digest(source), digest(profile_path)
    table = pq.read_table(source)
    if set(table.column_names) != {"identity", "human", "predicted", "group"}:
        raise ValueError("score table columns are invalid")
    metadata = table.schema.metadata or {}
    try:
        run = json.loads(metadata[b"aesthetic_run"].decode("utf-8"))
    except (KeyError, ValueError, UnicodeDecodeError):
        raise ValueError("score table lacks valid run provenance") from None
    if not isinstance(run, dict) or set(run) != {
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
    }:
        raise ValueError("score table run provenance is invalid")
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
    rows = [
        ImageScore(row["identity"], row["human"], row["predicted"], row["group"]) for row in table.to_pylist()
    ]
    report = build_evidence(
        rows,
        **{
            key: run[key]
            for key in ("candidate", "leak", "leak_source", "elapsed_seconds", "peak_vram_bytes")
        },
        **profile["metrics"],
    )
    if run["unscored_images"] != report["unscored_count"] or run["parse_failures"] > run["unscored_images"]:
        raise ValueError("score table counters do not match its rows")
    if digest(source) != source_hash or digest(profile_path) != profile_hash:
        raise ValueError("evaluation input changed while reading")
    report["score_table_sha256"] = source_hash
    report["score_input_sha256"] = run["input_sha256"]
    report["parse_failures"] = run["parse_failures"]
    report["reported_unscored_images"] = run["unscored_images"]
    report["warnings"] = run["warnings"]
    report["artifact_hash_scope"] = "declared manifest pins; artifact files not verified by evaluation"
    return write_run_evidence(
        project_root,
        profile["paths"]["evidence_report"].name,
        report,
        profile_sha256=profile_hash,
        artifact_sha256=artifacts,
    )
