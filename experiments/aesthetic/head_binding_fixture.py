"""Test support for the head-binding tests (test code only): tiny deterministic tables and a normalised snapshot.

The snapshot exists so a same-dataset rescore can be compared with the output of the code before decision 352: every
file digest is replaced by a token (Parquet bytes depend on the installed pyarrow) and every clock value is zeroed.
It imports nothing from `head_binding`, so the capture script runs against the unchanged code too.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

WIDTH = 4
SPLITS = ("train",) * 3 + ("tune",) * 2 + ("test",) * 6


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def vector(index: int, width: int = WIDTH) -> list[float]:
    """Exact in half precision: multiples of 1/8 below 8."""
    return [((index * (k + 2)) % 7) / 8 for k in range(width)]


def build(base: Path, *, name: str = "d", width: int = WIDTH) -> tuple[dict[str, Any], Path]:
    """A tiny project for candidate 1: dataset table, float16 embeddings, a legacy-shaped head record."""
    state = base / f"state-{name}"
    state.mkdir(parents=True)
    (base / "images").mkdir(exist_ok=True)
    (base / "evidence" / "aesthetic").mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "identity": f"{name}{index}.png",
            "relative_path": f"{name}{index}.png",
            "score": float(index) + 0.5,
            "split": split,
            "group": "g",
        }
        for index, split in enumerate(SPLITS)
    ]
    pq.write_table(pa.Table.from_pylist(rows), state / "dataset.parquet")
    emb_schema = pa.schema(
        [
            ("identity", pa.string()),
            ("score", pa.float64()),
            ("split", pa.string()),
            ("embedding", pa.list_(pa.float16())),
        ]
    )
    emb_rows = [
        {"identity": r["identity"], "score": r["score"], "split": r["split"], "embedding": vector(i, width)}
        for i, r in enumerate(rows)
    ]
    pq.write_table(pa.Table.from_pylist(emb_rows, schema=emb_schema), state / "embeddings.parquet")
    profile_path = base / f"profile-{name}.json"
    profile_path.write_text("{}", encoding="utf-8")
    entries = [
        {
            "id": item,
            "category": "model",
            "path": base / item,
            "size": 1,
            "sha256": hashlib.sha256(item.encode()).hexdigest(),
            "revision": "a" * 40,
            "filename": item,
            "url": f"https://example.org/{item}",
        }
        for item in ("tower-config", "tower-model")
    ]
    profile: dict[str, Any] = {
        "paths": {
            "dataset_table": state / "dataset.parquet",
            "images": base / "images",
            "embedding_shards": state / "embedding-shards",
            "embedding_table": state / "embeddings.parquet",
            "cache": base / "cache",
            "head_artifact": state / "head.parquet",
            "score_shards": state / "score-shards",
            "score_table": state / "scores.parquet",
            "evidence_report": base / "evidence" / "aesthetic" / f"{name}.json",
        },
        "runtime": {
            "device": "cpu",
            "precision": "float32",
            "batch_size": 2,
            "decode_workers": 1,
            "shard_size": 4,
            "max_image_pixels": 1000,
            "vram_budget_bytes": 4096,
        },
        "download": {"chunk_bytes": 128},
        "embedding": {
            "tower_kind": "siglip",
            "artifact_ids": [entry["id"] for entry in entries],
            "storage_dtype": "float16",
        },
        "artifacts": entries,
        "head": {"seed": 5, "epochs": 3, "learning_rate": 0.01, "batch_size": 2},
        "scoring": {
            "candidate": 1,
            "leak": "unknown",
            "leak_source": "fixture",
            "embedding_table_sha256": _digest(state / "embeddings.parquet"),
            "head_artifact_id": None,
            "pipeline_profile": base / "pipeline.yaml",
            "pipeline_role": "judge",
            "run_id": "r1",
        },
        "metrics": {"human_low_cut": 2.5, "flag_cut": 100.0},
    }
    return profile, profile_path


def write_legacy_head(profile: dict[str, Any], profile_path: Path) -> None:
    """A head record in the shape written before decision 352, with fixed weights (the fit is tested elsewhere)."""
    record = {
        "weights": [0.25, -0.5, 0.125, 1.0],
        "bias": 0.75,
        "best_epoch": 1,
        "tune_mse": 0.5,
        "embedding_sha256": _digest(profile["paths"]["embedding_table"]),
        "profile_sha256": _digest(profile_path),
        "seed": 5,
        "epochs": 3,
        "learning_rate": 0.01,
        "batch_size": 2,
        "device": "cpu",
    }
    pq.write_table(pa.Table.from_pylist([record]), profile["paths"]["head_artifact"])


def snapshot(profile: dict[str, Any], profile_path: Path, report: Path) -> dict[str, Any]:
    """Score shards, run metadata, rows and the evidence report with digests tokenised and clocks zeroed."""
    paths = profile["paths"]
    tokens = {
        _digest(paths["dataset_table"]): "<dataset>",
        _digest(paths["embedding_table"]): "<embedding>",
        _digest(paths["head_artifact"]): "<head>",
        _digest(profile_path): "<profile>",
        _digest(paths["score_table"]): "<score_table>",
    }

    def clean(value: Any) -> Any:
        if isinstance(value, str):
            return tokens.get(value, value)
        if isinstance(value, list):
            return [clean(item) for item in value]
        if isinstance(value, dict):
            return {
                tokens.get(key, key): (
                    0 if key in {"elapsed_seconds", "wall_seconds_per_image"} else clean(item)
                )
                for key, item in value.items()
            }
        return value

    shards = {}
    for state_path in sorted(paths["score_shards"].glob("*.json")):
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["output_sha256"] = "<shard>"
        shards[state_path.name] = clean(state)
    table = pq.read_table(paths["score_table"])
    run = json.loads((table.schema.metadata or {})[b"aesthetic_run"])
    run["input_sha256"] = "<input>"
    return {
        "shards": shards,
        "run": clean(run),
        "rows": table.to_pylist(),
        "columns": table.column_names,
        "evidence": clean(json.loads(report.read_text(encoding="utf-8"))),
    }


def golden_digest(shot: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(shot, sort_keys=True).encode()).hexdigest()
