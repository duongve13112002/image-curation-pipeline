"""Readers for verified human-score dataset label layouts."""

from __future__ import annotations

import csv
import hashlib
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pyarrow.parquet as pq


@dataclass(frozen=True)
class Label:
    identity: str
    score: float
    themes: tuple[str, ...]
    split: str


def read_aadb_normalized(records: Sequence[Label]) -> list[Label]:
    """Validate normalized AADB records; the upstream artifact layout is not yet known."""
    seen: set[str] = set()
    for row in records:
        if not row.identity or row.identity in seen:
            raise ValueError("AADB identities must be present and unique")
        if row.split not in {"train", "tune", "test"} or not math.isfinite(row.score):
            raise ValueError("AADB split or score is invalid")
        if not row.themes or any(not item for item in row.themes):
            raise ValueError("AADB attribute labels are required")
        seen.add(row.identity)
    if not records:
        raise ValueError("AADB records are empty")
    return list(records)


def read_aadb(path: Path) -> list[Label]:
    """Read the normalized AADB interchange file; the live upstream MAT layout is unverified."""
    rows = pq.read_table(path).to_pylist()
    labels = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"identity", "score", "attributes", "split"}:
            raise ValueError("AADB row fields are invalid")
        if (
            not isinstance(row["identity"], str)
            or type(row["score"]) not in (int, float)
            or not isinstance(row["attributes"], list)
            or any(not isinstance(value, str) for value in row["attributes"])
            or not isinstance(row["split"], str)
        ):
            raise ValueError("AADB row types are invalid")
        labels.append(Label(row["identity"], float(row["score"]), tuple(row["attributes"]), row["split"]))
    return read_aadb_normalized(labels)


def _read_csv(path: Path) -> dict[str, float]:
    rows: dict[str, float] = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != ["image", "score"]:
            raise ValueError(f"invalid label header: {path}")
        for row in reader:
            name, value = row["image"], row["score"]
            if not name or name in rows or "/" in name or "\\" in name or name in {".", ".."}:
                raise ValueError(f"invalid or duplicate image identity: {name!r}")
            score = float(value)
            if not math.isfinite(score) or not 1 <= score <= 10:
                raise ValueError(f"invalid aesthetic score: {value!r}")
            rows[name] = score
    return rows


def read_tad66k(root: Path, *, seed: int, tune_count: int) -> list[Label]:
    """Read official train/test, deterministically reserving train images for tuning."""
    if type(seed) is not int or seed < 0 or type(tune_count) is not int or tune_count <= 0:
        raise ValueError("seed and tune count are invalid")
    merged = {part: _read_csv(root / "merge" / f"{part}.csv") for part in ("train", "test")}
    if not merged["test"] or tune_count >= len(merged["train"]):
        raise ValueError("empty test set or tune split leaves no train images")
    if set(merged["train"]) & set(merged["test"]):
        raise ValueError("official train/test identity overlap")
    themes: dict[str, list[str]] = {name: [] for rows in merged.values() for name in rows}
    authoritative = {name: score for rows in merged.values() for name, score in rows.items()}
    for split in merged:
        files = sorted((root / "unmerge" / split).glob("*.csv"))
        if not files:
            raise ValueError("theme files are missing")
        for path in files:
            for name, score in _read_csv(path).items():
                if name not in authoritative or authoritative[name] != score:
                    raise ValueError("theme row is absent from or differs from merged labels")
                themes[name].append(path.stem)
    if any(not names for names in themes.values()):
        raise ValueError("an image has no theme")
    order = sorted(
        merged["train"], key=lambda name: (hashlib.sha256(f"{seed}\0{name}".encode()).digest(), name)
    )
    tune = set(order[:tune_count])
    return [
        Label(name, score, tuple(themes[name]), "tune" if part == "train" and name in tune else part)
        for part, rows in merged.items()
        for name, score in rows.items()
    ]
