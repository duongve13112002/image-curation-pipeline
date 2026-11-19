from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

pytest.importorskip("torch")  # the head fit trains with torch, absent from the CPU CI profile

from experiments.aesthetic.fit_cli import fit_profile_head


def _profile(tmp_path: Path, source: Path, target: Path) -> dict[str, Any]:
    """Fit-stage profile with the tower identity a head record now binds (decision 352); the shards are absent."""
    dataset = tmp_path / "dataset.parquet"
    if not dataset.exists():
        pq.write_table(pa.table({"identity": ["a", "b", "c"]}), dataset)
    entry = {"id": "tower", "category": "model", "revision": "a" * 40, "sha256": "b" * 64}
    return {
        "paths": {
            "embedding_table": source,
            "head_artifact": target,
            "dataset_table": dataset,
            "embedding_shards": tmp_path / "no-shards",
        },
        "head": {"seed": 4, "epochs": 3, "learning_rate": 0.1, "batch_size": 2},
        "runtime": {"device": "cpu", "precision": "float32", "max_image_pixels": 1000},
        "download": {"chunk_bytes": 32},
        "embedding": {"tower_kind": "siglip", "artifact_ids": ["tower"], "storage_dtype": "float16"},
        "artifacts": [entry],
    }


def _fit(tmp_path: Path, name: str, embedding_type: pa.DataType) -> dict[str, object]:
    source, target, profile_path = (
        tmp_path / f"{name}.parquet",
        tmp_path / f"{name}-head.parquet",
        tmp_path / "p.json",
    )
    profile_path.write_text("{}", encoding="utf-8")
    rows = [
        {"identity": "a", "split": "train", "score": 1.0, "embedding": [1.0, 0.0]},
        {"identity": "b", "split": "train", "score": 2.0, "embedding": [0.0, 1.0]},
        {"identity": "c", "split": "tune", "score": 1.5, "embedding": [0.5, 0.5]},
    ]
    schema = pa.schema(
        [
            ("identity", pa.string()),
            ("split", pa.string()),
            ("score", pa.float64()),
            ("embedding", pa.list_(embedding_type)),
        ]
    )
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), source)
    profile = _profile(tmp_path, source, target)
    fit_profile_head(profile, profile_path)
    result: dict[str, object] = pq.read_table(target).to_pylist()[0]
    return result


def test_fit_reads_float16_float32_and_legacy_float64_tables_alike(tmp_path: Path) -> None:
    """Values here are exact in half precision, so the three stored types must fit the same head."""
    fits = {str(kind): _fit(tmp_path, str(kind), kind) for kind in (pa.float64(), pa.float32(), pa.float16())}
    assert fits["double"]["weights"] == fits["float"]["weights"] == fits["halffloat"]["weights"]


def test_fit_refuses_a_non_float_embedding_column(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="float16, float32 or float64"):
        _fit(tmp_path, "bad", pa.int32())


def test_fit_profile_head_cpu_fixture_and_refusal(tmp_path: Path) -> None:
    source, target, profile_path = (
        tmp_path / "input.parquet",
        tmp_path / "head.parquet",
        tmp_path / "profile.json",
    )
    profile_path.write_text("{}", encoding="utf-8")
    rows = [
        {"identity": "a", "split": "train", "score": 1.0, "embedding": [1.0, 0.0]},
        {"identity": "b", "split": "train", "score": 2.0, "embedding": [0.0, 1.0]},
        {"identity": "c", "split": "tune", "score": 1.5, "embedding": [0.5, 0.5]},
    ]
    pq.write_table(pa.Table.from_pylist(rows), source)
    profile = _profile(tmp_path, source, target)
    assert fit_profile_head(profile, profile_path) == target
    result = pq.read_table(target).to_pylist()[0]
    assert result["seed"] == 4 and len(result["weights"]) == 2 and len(result["embedding_sha256"]) == 64
    with pytest.raises(FileExistsError):
        fit_profile_head(profile, profile_path)
    rows.append(rows[0])
    pq.write_table(pa.Table.from_pylist(rows), source)
    with pytest.raises(ValueError, match="unique"):
        fit_profile_head(profile, profile_path)
