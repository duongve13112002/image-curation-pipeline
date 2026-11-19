"""Stored dtype of the embedding table: explicit Arrow schema, size, resume identity (decision 333)."""

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

pytest.importorskip("torch")  # absent from the CPU CI profile
pytest.importorskip("transformers")
import torch
from PIL import Image
from transformers import SiglipImageProcessor, SiglipVisionConfig, SiglipVisionModel

from experiments.aesthetic import embed_cli
from experiments.aesthetic.embed_cli import embed_profile
from experiments.aesthetic.storage import embedding_list_type

IMAGES = 8


def _profile(base: Path, dtype: str) -> tuple[dict[str, Any], Path]:
    """Tiny real SigLIP tower on CPU; 256-wide embeddings so values dominate the file size."""
    model_dir, images, state = base / "model", base / "images", base / "state"
    for directory in (model_dir, images, state):
        directory.mkdir(parents=True)
    SiglipVisionModel(
        SiglipVisionConfig(
            hidden_size=256,
            intermediate_size=32,
            num_hidden_layers=1,
            num_attention_heads=2,
            image_size=16,
            patch_size=4,
        )
    ).save_pretrained(model_dir)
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
    rows = []
    for index in range(IMAGES):
        name = f"{index}.png"
        Image.new("RGB", (16, 16), (index * 20, 9 * index, 3)).save(images / name)
        rows.append(
            {
                "identity": name,
                "relative_path": name,
                "score": float(index),
                "split": ("train", "tune", "test", "test")[index % 4],
                "group": "fixture",
            }
        )
    pq.write_table(pa.Table.from_pylist(rows), state / "dataset.parquet")
    profile_path = base / "profile.json"
    profile_path.write_text("{}", encoding="utf-8")
    profile: dict[str, Any] = {
        "paths": {
            "dataset_table": state / "dataset.parquet",
            "images": images,
            "embedding_shards": state / "shards",
            "embedding_table": state / "all.parquet",
            "cache": base / "cache",
        },
        "runtime": {
            "device": "cpu",
            "precision": "float32",
            "batch_size": 4,
            "decode_workers": 2,
            "shard_size": IMAGES,
            "max_image_pixels": 1000,
            "vram_budget_bytes": 4096,
        },
        "download": {"chunk_bytes": 128},
        "embedding": {
            "tower_kind": "siglip",
            "artifact_ids": [entry["id"] for entry in entries],
            "storage_dtype": dtype,
        },
        "artifacts": entries,
    }
    return profile, profile_path


def test_storage_dtype_override_changes_stored_type_and_halves_size(tmp_path: Path) -> None:
    sizes: dict[str, int] = {}
    for dtype, arrow in (("float32", pa.float32()), ("float16", pa.float16())):
        profile, profile_path = _profile(tmp_path / dtype, dtype)
        table_path = embed_profile(profile, profile_path)
        for path in (table_path, profile["paths"]["embedding_shards"] / "00000000.parquet"):
            assert pq.read_table(path).schema.field("embedding").type == pa.list_(arrow)
        state = json.loads(
            (profile["paths"]["embedding_shards"] / "00000000.json").read_text(encoding="utf-8")
        )
        assert state["storage_dtype"] == dtype
        sizes[dtype] = table_path.stat().st_size
    assert sizes["float16"] < 0.65 * sizes["float32"]


def test_resume_refuses_a_shard_written_with_another_dtype(tmp_path: Path) -> None:
    profile, profile_path = _profile(tmp_path, "float16")
    embed_profile(profile, profile_path)
    other = copy.deepcopy(profile)
    other["embedding"]["storage_dtype"] = "float32"
    with pytest.raises(ValueError, match="storage dtype 'float16', not 'float32'"):
        embed_profile(other, profile_path)


def test_resume_refuses_a_pending_shard_with_another_dtype(tmp_path: Path) -> None:
    profile, profile_path = _profile(tmp_path, "float16")
    embed_profile(profile, profile_path)
    shards = profile["paths"]["embedding_shards"]
    record = json.loads((shards / "00000000.json").read_text(encoding="utf-8"))
    del record["output_sha256"]
    (shards / "00000000.pending.json").write_text(json.dumps(record), encoding="utf-8")
    (shards / "00000000.json").unlink()
    other = copy.deepcopy(profile)
    other["embedding"]["storage_dtype"] = "float32"
    with pytest.raises(ValueError, match="pending embedding shard was written with storage dtype"):
        embed_profile(other, profile_path)


def test_resume_refuses_a_shard_record_without_a_dtype(tmp_path: Path) -> None:
    profile, profile_path = _profile(tmp_path, "float16")
    embed_profile(profile, profile_path)
    record_path = profile["paths"]["embedding_shards"] / "00000000.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    del record["storage_dtype"]
    record_path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="storage dtype None"):
        embed_profile(profile, profile_path)


def test_shard_file_with_a_different_stored_type_is_refused(tmp_path: Path) -> None:
    """The record says float16 but the Parquet holds float32 (and its hash is recorded): refused."""
    profile, profile_path = _profile(tmp_path, "float16")
    embed_profile(profile, profile_path)
    shards = profile["paths"]["embedding_shards"]
    table_path, record_path = shards / "00000000.parquet", shards / "00000000.json"
    table = pq.read_table(table_path)
    widened = table.set_column(
        table.schema.get_field_index("embedding"),
        pa.field("embedding", pa.list_(pa.float32())),
        table.column("embedding").cast(pa.list_(pa.float32())),
    )
    pq.write_table(widened, table_path)
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["output_sha256"] = hashlib.sha256(table_path.read_bytes()).hexdigest()
    record_path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="stored type differs"):
        embed_profile(profile, profile_path)


@pytest.mark.parametrize(("dtype", "refused"), [("float16", True), ("float32", False)])
def test_value_outside_the_storage_range_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dtype: str, refused: bool
) -> None:
    """Labelled double: the tower output is replaced by 1e6, which overflows half precision to inf."""
    profile, profile_path = _profile(tmp_path, dtype)
    monkeypatch.setattr(embed_cli, "image_features", lambda *a, **k: torch.full((len(a[2]), 4), 1.0e6))
    if refused:
        with pytest.raises(ValueError, match="not finite"):
            embed_profile(profile, profile_path)
    else:
        assert pq.read_table(embed_profile(profile, profile_path)).num_rows == IMAGES


def test_unknown_storage_dtype_has_no_arrow_type() -> None:
    for value in ("float64", "bfloat16", ""):
        with pytest.raises(ValueError, match="unsupported"):
            embedding_list_type(value)
