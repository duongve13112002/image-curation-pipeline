"""Shared fixtures for stage-level configuration-effect tests (test code only; every double is labelled).

A "world" is a tiny on-disk project: a random-weight SigLIP tower, eight 16x16 images, a dataset table with
train/tune/test rows and a stage-level profile dictionary. Stage observations (calls made, arguments
received, outputs written) are recorded by spies around the real stage code, so a profile override must
change what the stage observably does.
"""

from __future__ import annotations

import hashlib
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from PIL import Image
from transformers import SiglipImageProcessor, SiglipVisionConfig, SiglipVisionModel

SPLITS = ("train", "train", "train", "tune", "tune", "test", "test", "test")


class Stop(Exception):
    """Raised by a spy standing in for hardware the CPU test machine does not have."""


@dataclass
class World:
    base: Path
    p: dict[str, Any]
    profile_path: Path
    alt_images: Path
    alt_table: Path


def build_tower(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    SiglipVisionModel(
        SiglipVisionConfig(
            hidden_size=16,
            intermediate_size=32,
            num_hidden_layers=1,
            num_attention_heads=2,
            image_size=16,
            patch_size=4,
        )
    ).save_pretrained(directory)
    SiglipImageProcessor(size={"height": 16, "width": 16}).save_pretrained(directory)
    return directory


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_world(base: Path, tower: Path) -> World:
    base.mkdir(parents=True)
    model_dir = base / "model"
    shutil.copytree(tower, model_dir)
    entries = [
        {
            "id": path.name,
            "category": "model",
            "path": path,
            "size": path.stat().st_size,
            "sha256": _sha(path),
            "revision": "a" * 40,
            "filename": path.name,
            "url": f"https://example.org/{path.name}",
        }
        for path in sorted(model_dir.iterdir())
    ]
    images, alt_images, state = base / "images", base / "alt-images", base / "state"
    for directory in (images, alt_images, state, base / "evidence" / "aesthetic"):
        directory.mkdir(parents=True)
    rows: list[dict[str, Any]] = []
    alt_rows: list[dict[str, Any]] = []
    for index, split in enumerate(SPLITS):
        name = f"{index}.png"
        Image.new("RGB", (16, 16), (index * 30, 20, 10)).save(images / name)
        Image.new("RGB", (16, 16), (10, 20, index * 30)).save(alt_images / name)
        row: dict[str, Any] = {
            "identity": name,
            "relative_path": name,
            "score": float(index + 5),
            "split": split,
            "group": "g",
        }
        rows.append(row)
        alt_rows.append(dict(row, score=row["score"] + 100))
    pq.write_table(pa.Table.from_pylist(rows), state / "dataset.parquet")
    pq.write_table(pa.Table.from_pylist(alt_rows), state / "alt-dataset.parquet")
    (base / "pipeline.yaml").write_text("pipeline: one\n", encoding="utf-8")
    profile_path = base / "profile.json"
    profile_path.write_text("{}", encoding="utf-8")
    p: dict[str, Any] = {
        "paths": {
            "dataset_table": state / "dataset.parquet",
            "images": images,
            "embedding_shards": state / "shards",
            "embedding_table": state / "all.parquet",
            "cache": base / "cache",
            "head_artifact": state / "head.parquet",
            "score_shards": state / "score-shards",
            "score_table": state / "scores.parquet",
            "evidence_report": base / "evidence" / "aesthetic" / "report.json",
        },
        "runtime": {
            "device": "cpu",
            "precision": "float32",
            "batch_size": 1,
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
            "embedding_table_sha256": None,
            "head_artifact_id": None,
            "pipeline_profile": base / "pipeline.yaml",
            "pipeline_role": "judge",
            "run_id": "r1",
        },
        "vlm": {
            "provider": "openai_compatible",
            "mode": "generate",  # the letter modes have their own tests (test_vlm_candidate.py)
            "prompt_id": "p0",
            "prompt": "rate it",
            "score_key": "quality",
            "fallback_prompt": "pick one",
            "choice_letters": ["A", "B"],
            "choice_scores_artifact": state / "vlm-choice-scores.parquet",
            "work_dir": state / "vlm-work",
            "rejection_stop_after": 5,
            "time_budget_seconds": 3600.0,
            "sample": {"fit_items": 1, "tune_items": 1, "test_items": 3, "seed": 0, "strata": 1},
        },
        "metrics": {"human_low_cut": 5.5, "flag_cut": 100.0},
    }
    return World(base, p, profile_path, alt_images, state / "alt-dataset.parquet")


class Concurrency:
    """Counts overlapping calls of a wrapped function, holding each call briefly so overlap is visible."""

    def __init__(self, hold: float = 0.05) -> None:
        self.live = self.peak = 0
        self.lock = threading.Lock()
        self.hold = hold

    def wrap(self, function: Callable[..., Any], applies: Callable[..., bool] = lambda *a, **k: True) -> Any:
        def inner(*args: Any, **kwargs: Any) -> Any:
            if not applies(*args, **kwargs):
                return function(*args, **kwargs)
            with self.lock:
                self.live += 1
                self.peak = max(self.peak, self.live)
            try:
                time.sleep(self.hold)
                return function(*args, **kwargs)
            finally:
                with self.lock:
                    self.live -= 1

        return inner


def read_sizes(monkeypatch: pytest.MonkeyPatch) -> set[int]:
    """Record every positive `read(n)` size of binary files opened through `Path.open` from now on."""
    sizes: set[int] = set()
    real_open = Path.open

    class Spy:
        def __init__(self, stream: Any) -> None:
            self.stream = stream

        def __enter__(self) -> Spy:
            return self

        def __exit__(self, *args: Any) -> None:
            self.stream.close()

        def read(self, size: int = -1) -> bytes:
            if size > 0:
                sizes.add(size)
            data: bytes = self.stream.read(size)
            return data

        def __getattr__(self, name: str) -> Any:
            return getattr(self.stream, name)

    def opened(self: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        stream = real_open(self, mode, *args, **kwargs)
        return Spy(stream) if mode == "rb" else stream

    monkeypatch.setattr(Path, "open", opened)
    return sizes
