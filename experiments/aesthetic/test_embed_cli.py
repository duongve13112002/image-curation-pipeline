import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

pytest.importorskip("torch")  # absent from the CPU CI profile
pytest.importorskip("transformers")
from PIL import Image
from transformers import SiglipImageProcessor, SiglipVisionConfig, SiglipVisionModel

from experiments.aesthetic.embed_cli import embed_profile
from experiments.aesthetic.fit_cli import fit_profile_head
from experiments.aesthetic.score_cli import score_profile


def test_tiny_tower_interrupted_shards_resume(tmp_path: Path) -> None:
    model_dir, images, state = tmp_path / "model", tmp_path / "images", tmp_path / "state"
    for directory in (model_dir, images, state):
        directory.mkdir()
    model = SiglipVisionModel(
        SiglipVisionConfig(
            hidden_size=16,
            intermediate_size=32,
            num_hidden_layers=1,
            num_attention_heads=2,
            image_size=16,
            patch_size=4,
        )
    )
    model.save_pretrained(model_dir)
    SiglipImageProcessor(size={"height": 16, "width": 16}).save_pretrained(model_dir)
    entries = [
        {
            "id": path.name,
            "category": "model",
            "path": path,
            "size": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "revision": "a" * 40,
        }
        for path in model_dir.iterdir()
    ]
    rows: list[dict[str, Any]] = []
    for index in range(4):
        name = f"{index}.png"
        Image.new("RGB", (16, 16), (index, 0, 0)).save(images / name)
        split = ("train", "train", "tune", "test")[index]
        rows.append(
            {
                "identity": name,
                "relative_path": name,
                "score": float(index),
                "split": split,
                "group": "fixture",
            }
        )
    source, profile_path = state / "dataset.parquet", tmp_path / "profile.json"
    pq.write_table(pa.Table.from_pylist(rows), source)
    profile_path.write_text("{}", encoding="utf-8")
    profile: dict[str, Any] = {
        "paths": {
            "dataset_table": source,
            "images": images,
            "embedding_shards": state / "shards",
            "embedding_table": state / "all.parquet",
            "cache": tmp_path / "cache",
        },
        "runtime": {
            "device": "cpu",
            "precision": "float32",
            "batch_size": 1,
            "decode_workers": 2,
            "shard_size": 1,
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
    }

    def interrupt(shard: int) -> None:
        if shard == 0:
            raise RuntimeError("simulated interruption")

    with pytest.raises(RuntimeError, match="interruption"):
        embed_profile(profile, profile_path, on_shard=interrupt)
    first = state / "shards/00000000.parquet"
    first_hash = hashlib.sha256(first.read_bytes()).hexdigest()
    written: list[int] = []
    result = embed_profile(profile, profile_path, on_shard=written.append)
    assert written == [1, 2, 3]
    assert hashlib.sha256(first.read_bytes()).hexdigest() == first_hash
    assert pq.read_table(result).num_rows == 4
    state_file = state / "shards/00000000.json"
    pending = json.loads(state_file.read_text(encoding="utf-8"))
    del pending["output_sha256"]
    (state / "shards/00000000.pending.json").write_text(json.dumps(pending), encoding="utf-8")
    state_file.unlink()
    recovered: list[int] = []
    assert embed_profile(profile, profile_path, on_shard=recovered.append) == result
    assert recovered == [0]
    profile["paths"].update(
        head_artifact=state / "head.parquet",
        score_shards=state / "score-shards",
        score_table=state / "scores.parquet",
    )
    profile["head"] = {"seed": 5, "epochs": 2, "learning_rate": 0.01, "batch_size": 2}
    profile["scoring"] = {
        "candidate": 1,
        "leak": "unknown",
        "leak_source": "fixture",
        "embedding_table_sha256": None,
        "head_artifact_id": None,
    }
    fit_profile_head(profile, profile_path)
    scored = score_profile(profile, profile_path, tmp_path)
    assert pq.read_table(scored).num_rows == 1
    assert score_profile(profile, profile_path, tmp_path) == scored
    profile_path.write_text('{"changed":true}', encoding="utf-8")
    assert embed_profile(profile, profile_path) == result  # the whole profile file is not the identity
    profile["runtime"]["precision"] = "float16"  # a field of the embedding stage is
    with pytest.raises(ValueError, match="state"):
        embed_profile(profile, profile_path)
    profile_path.write_text("{}", encoding="utf-8")
    Image.new("RGB", (16, 16), (9, 0, 0)).save(images / "0.png")
    with pytest.raises(ValueError, match="state"):
        embed_profile(profile, profile_path)
