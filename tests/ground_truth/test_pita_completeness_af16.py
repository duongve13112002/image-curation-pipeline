"""F-080 / R-031: PITA must refuse a manifest with a missing parquet shard."""

import hashlib
import io
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from gt_helpers import open_store
from PIL import Image

from curation.ground_truth import BuildError
from curation.ground_truth.benchmarks import PitaSettings, import_pita


def test_missing_manifest_shard(tmp_path: Path) -> None:
    root = tmp_path / "pita"
    root.mkdir()
    present = root / "one.parquet"
    image = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(image, format="PNG")
    pq.write_table(
        pa.table(
            {"image": [{"bytes": image.getvalue(), "path": "one.png"}], "image_id": [1], "category_id": [1]}
        ),
        present,
    )
    data = present.read_bytes()
    entries = [
        {"file": "pita/one.parquet", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()},
        {"file": "pita/missing.parquet", "bytes": 11, "sha256": "0" * 64},
    ]
    (tmp_path / "manifest.json").write_text(json.dumps({"pita": {"files": entries}}))
    settings = PitaSettings("pita", "pita", "manifest.json", "pita", "medium", 1, 0.5, 3)
    store = open_store(tmp_path)
    try:
        with pytest.raises(BuildError, match="missing.parquet"):
            import_pita(settings, store, tmp_path, "crawl")
    finally:
        store.close()


def test_duplicate_manifest_member_is_refused(tmp_path: Path) -> None:
    (tmp_path / "pita").mkdir()
    member = {"file": "pita/one.parquet", "bytes": 1, "sha256": "0" * 64}
    (tmp_path / "manifest.json").write_text(json.dumps({"pita": {"files": [member, member]}}))
    settings = PitaSettings("pita", "pita", "manifest.json", "pita", "medium", 1, 0.5, 3)
    store = open_store(tmp_path)
    try:
        with pytest.raises(BuildError, match="duplicate parquet"):
            import_pita(settings, store, tmp_path, "crawl")
    finally:
        store.close()


def test_manifest_member_without_hash_is_refused(tmp_path: Path) -> None:
    (tmp_path / "pita").mkdir()
    (tmp_path / "manifest.json").write_text(
        json.dumps({"pita": {"files": [{"file": "pita/one.parquet", "bytes": 1}]}})
    )
    settings = PitaSettings("pita", "pita", "manifest.json", "pita", "medium", 1, 0.5, 3)
    store = open_store(tmp_path)
    try:
        with pytest.raises(BuildError, match="one.parquet.*SHA-256"):
            import_pita(settings, store, tmp_path, "crawl")
    finally:
        store.close()
