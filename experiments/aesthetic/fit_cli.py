"""Fit an aesthetic head from an explicit Parquet embedding table."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .head import HeadSettings, fit_head
from .head_binding import fit_columns
from .locking import file_digest
from .storage import check_readable_embedding


def fit_profile_head(profile: dict[str, Any], profile_path: Path) -> Path:
    """Train on train rows, select on tune rows and persist the head as Parquet."""
    paths = profile["paths"]
    source, destination = Path(paths["embedding_table"]), Path(paths["head_artifact"])
    if source == destination or source.is_symlink() or destination.is_symlink() or not source.is_file():
        raise ValueError("embedding input and new head output must be distinct regular paths")
    if not destination.parent.is_dir():
        raise ValueError("head output directory must exist")
    chunk_bytes = profile["download"]["chunk_bytes"]

    def input_hash() -> str:
        digest = hashlib.sha256()
        with source.open("rb") as stream:
            for block in iter(lambda: stream.read(chunk_bytes), b""):
                digest.update(block)
        return digest.hexdigest()

    dataset_source = Path(paths["dataset_table"])
    if dataset_source.is_symlink() or not dataset_source.is_file():
        raise ValueError("dataset table is missing or linked")
    dataset_before = file_digest(dataset_source, chunk_bytes)
    before = input_hash()
    profile_hash = hashlib.sha256(profile_path.read_bytes()).hexdigest()
    table = pq.read_table(source)
    if set(table.column_names) != {"identity", "split", "score", "embedding"}:
        raise ValueError("embedding table columns are invalid")
    check_readable_embedding(table)  # float16, float32 or legacy float64; rows are cast to float32 below
    binding = fit_columns(
        profile, table, dataset_before, chunk_bytes
    )  # tower, settings, fit dataset (decision 352)
    rows = table.to_pylist()
    identities = [row["identity"] for row in rows]
    if any(not isinstance(item, str) or not item for item in identities) or len(set(identities)) != len(rows):
        raise ValueError("embedding identities must be present and unique")
    if any(row["split"] not in {"train", "tune", "test"} for row in rows):
        raise ValueError("embedding split is invalid")
    train, tune = ([row for row in rows if row["split"] == part] for part in ("train", "tune"))
    if not train or not tune:
        raise ValueError("train and tune embeddings are required")
    try:
        arrays = [
            np.asarray([row[field] for row in part], dtype=np.float32)
            for part, field in ((train, "embedding"), (train, "score"), (tune, "embedding"), (tune, "score"))
        ]
    except (TypeError, ValueError, OverflowError):
        raise ValueError("invalid embedding values") from None
    config = profile["head"]
    settings = HeadSettings(
        config["seed"],
        config["epochs"],
        config["learning_rate"],
        config["batch_size"],
        profile["runtime"]["device"],
    )
    result = fit_head(arrays[0], arrays[1], arrays[2], arrays[3], settings)
    if input_hash() != before:
        raise ValueError("embedding input changed while fitting")
    if file_digest(dataset_source, chunk_bytes) != dataset_before:
        raise ValueError("dataset table changed while fitting")
    if hashlib.sha256(profile_path.read_bytes()).hexdigest() != profile_hash:
        raise ValueError("profile changed while fitting")
    record = pa.Table.from_pylist(
        [
            {
                "weights": result.weights.tolist(),
                "bias": result.bias,
                "best_epoch": result.best_epoch,
                "tune_mse": result.tune_mse,
                "embedding_sha256": before,
                "profile_sha256": profile_hash,
                "seed": settings.seed,
                "epochs": settings.epochs,
                "learning_rate": settings.learning_rate,
                "batch_size": settings.batch_size,
                "device": settings.device,
                **binding,
            }
        ]
    )
    with destination.open("xb") as stream:
        pq.write_table(record, stream)
    return destination
