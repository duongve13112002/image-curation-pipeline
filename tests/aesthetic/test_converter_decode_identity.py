"""The experiment converter follows the real decode index and thumbnail projection."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pyarrow as pa
import pytest

import stage_helpers as h
from curation.decode import DecodeSettings
from curation.decode.digest import projected_digest
from curation.gpu_pass import GpuPassSettings
from curation.gpu_pass.plan import input_digest_of
from experiments.aesthetic import pipeline_vectors as converter


def test_real_decode_generation_invalidates_converter(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = root / "input"
    source.mkdir(parents=True)
    h.write_tree(source, {"cat/image.png": h.png(1, size=(30, 30))})
    store = h.open_store(root)
    settings = h.settings_of(h.profile_values(root, source))
    first = h.run_inline(store, settings)
    shard = first.shards[0].shard_id
    state = store.read_state("decode", shard)
    assert state is not None
    projection = projected_digest(
        store, state, "features.parquet", ("content_id", "thumb_shard", "thumb_offset"), thumbnails=True
    )
    features = store.read_table(state, next(f.key for f in state.files if f.key.endswith("features.parquet")))
    cid = features["content_id"][0].as_py()
    vectors = pa.table(
        {
            "content_id": [cid],
            "model_id": ["m"],
            "vector": pa.array(np.array([[1, 0]], dtype=np.float16).tolist(), type=pa.list_(pa.float16(), 2)),
            "stage_hash": ["h1"],
        }
    )
    with store.shard_writer("gpu_pass", shard, "h1", input_digest_of(shard, projection)) as writer:
        writer.write_parquet("embedding.parquet", vectors)
    gpu = SimpleNamespace(
        slots=[SimpleNamespace(slot="main_embedding", model=SimpleNamespace(model_ref="m"))]
    )
    monkeypatch.setattr(GpuPassSettings, "from_config", lambda _: gpu)
    monkeypatch.setattr(DecodeSettings, "from_config", lambda _: settings)
    monkeypatch.setattr(converter, "gpu_stage_hash", lambda _: "h1")
    rows = [{"identity": "i", "relative_path": "cat/image.png", "score": 1.0, "split": "train"}]
    table, _ = converter.convert(root / "data", "main", "m", rows, store=store, config=object())
    assert table.num_rows == 1
    h.write_tree(source, {"cat/image.png": h.png(2, size=(32, 32))})
    h.run_inline(store, settings)
    with pytest.raises(ValueError, match="decode input identity"):
        converter.convert(root / "data", "main", "m", rows, store=store, config=object())
