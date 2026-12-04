"""Converter from pipeline S2 vectors and the `embedding.vector_source` binding (T-AESSCORE part 1). Synthetic tables only."""

import copy
import hashlib
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from curation.storage.state import FileEntry, ShardState, dumps

pytest.importorskip("torch")  # embed_cli imports torch; absent from the CPU CI profile

from experiments.aesthetic import embed_cli, head_binding, pipeline_vectors, profile

SOURCE = {"kind": "pipeline_s2", "settings": {"model_id": "m", "thumb_long_side": 640, "normalisation": "l2"}}


def _write(root: Path, index_rows: list[dict[str, Any]], vector_rows: list[dict[str, Any]]) -> None:
    attempt = "a" * 32
    decode_dir = root / "shards" / "decode" / "s0" / attempt
    vector_dir = root / "shards" / "gpu_pass" / "s0" / attempt
    decode_dir.mkdir(parents=True)
    vector_dir.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(index_rows), decode_dir / "index.parquet")
    schema = pa.schema(
        [
            ("content_id", pa.string()),
            ("model_id", pa.string()),
            ("vector", pa.list_(pa.float16(), 2)),
            ("stage_hash", pa.string()),
        ]
    )
    pq.write_table(pa.Table.from_pylist(vector_rows, schema=schema), vector_dir / "embeddings.parquet")
    for stage, path in (
        ("decode", decode_dir / "index.parquet"),
        ("gpu_pass", vector_dir / "embeddings.parquet"),
    ):
        raw = path.read_bytes()
        entry = FileEntry(path.relative_to(root).as_posix(), len(raw), hashlib.sha256(raw).hexdigest())
        state = ShardState(stage, "s0", "h1", "input", attempt, "2026-01-01T00:00:00+00:00", (entry,))
        registry = root / "registry" / "state" / stage
        registry.mkdir(parents=True)
        (registry / "s0.json").write_bytes(dumps(state))


def _idx(path: str, cid: str | None, source: str = "src") -> dict[str, Any]:
    return {"source_id": source, "relative_path": path, "content_id": cid, "status": "ok"}


def _vec(cid: str, values: list[float], model: str = "m") -> dict[str, Any]:
    return {"content_id": cid, "model_id": model, "vector": values, "stage_hash": "h1"}


ROWS = [
    {"identity": "b.jpg", "relative_path": "b.jpg", "score": 6.0, "split": "train"},
    {"identity": "a.jpg", "relative_path": "a.jpg", "score": 4.0, "split": "test"},
]


def test_convert_keeps_dataset_order_and_vectors(tmp_path: Path) -> None:
    _write(
        tmp_path,
        [_idx("a.jpg", "c1"), _idx("b.jpg", "c2"), _idx("x.jpg", "c3", "other")],
        [_vec("c1", [0.6, 0.8]), _vec("c2", [1.0, 0.0]), _vec("c1", [9.0, 9.0], "other-model")],
    )
    table, report = pipeline_vectors._convert_unchecked(tmp_path, "src", "m", ROWS)
    assert table.column("identity").to_pylist() == ["b.jpg", "a.jpg"]
    got = np.asarray(table.column("embedding").to_pylist(), dtype=np.float32)
    np.testing.assert_allclose(got, [[1.0, 0.0], [0.6, 0.8]], atol=1e-3)
    assert table.schema == pipeline_vectors.OUTPUT_SCHEMA
    assert report["rows"] == 2 and report["s2_stage_hashes"] == ["h1"]


def test_convert_refuses_missing_content_id(tmp_path: Path) -> None:
    _write(tmp_path, [_idx("a.jpg", "c1"), _idx("b.jpg", None)], [_vec("c1", [0.6, 0.8])])
    with pytest.raises(ValueError, match="1 rows have no decoded content id"):
        pipeline_vectors._convert_unchecked(tmp_path, "src", "m", ROWS)


def test_convert_refuses_missing_vector(tmp_path: Path) -> None:
    _write(tmp_path, [_idx("a.jpg", "c1"), _idx("b.jpg", "c2")], [_vec("c1", [0.6, 0.8])])
    with pytest.raises(ValueError, match="1 have no S2 vector"):
        pipeline_vectors._convert_unchecked(tmp_path, "src", "m", ROWS)


def test_convert_refuses_conflicting_vectors(tmp_path: Path) -> None:
    _write(
        tmp_path,
        [_idx("a.jpg", "c1"), _idx("b.jpg", "c2")],
        [_vec("c1", [0.6, 0.8]), _vec("c1", [0.8, 0.6]), _vec("c2", [1.0, 0.0])],
    )
    with pytest.raises(ValueError, match="two different vectors"):
        pipeline_vectors._convert_unchecked(tmp_path, "src", "m", ROWS)


def test_convert_refuses_other_model_only(tmp_path: Path) -> None:
    _write(
        tmp_path,
        [_idx("a.jpg", "c1"), _idx("b.jpg", "c2")],
        [_vec("c1", [0.6, 0.8], "x"), _vec("c2", [1.0, 0.0], "x")],
    )
    with pytest.raises(ValueError, match="no S2 vector of model m"):
        pipeline_vectors._convert_unchecked(tmp_path, "src", "m", ROWS)


def test_convert_refuses_changed_committed_file(tmp_path: Path) -> None:
    _write(tmp_path, [_idx("a.jpg", "c1")], [_vec("c1", [1.0, 0.0])])
    path = next((tmp_path / "shards" / "gpu_pass").rglob("*.parquet"))
    with path.open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(ValueError, match="committed file"):
        pipeline_vectors._convert_unchecked(tmp_path, "src", "m", ROWS)


def _profile() -> dict[str, Any]:
    return {
        "runtime": {"precision": "float32", "max_image_pixels": 100},
        "embedding": {"tower_kind": "siglip", "artifact_ids": ["t"], "storage_dtype": "float16"},
        "artifacts": [{"id": "t", "revision": "r", "sha256": "s", "category": "model"}],
    }


def _table() -> pa.Table:
    return pa.table({"embedding": pa.array([[0.5, 0.5]], type=pa.list_(pa.float16()))})


def test_raw_binding_has_no_vector_source_key() -> None:
    config = head_binding.tower_binding(_profile(), _table())["config"]
    assert set(config) == {"tower_kind", "precision", "max_image_pixels", "storage_dtype"}


def test_pipeline_head_and_raw_head_refuse_each_other() -> None:
    raw = head_binding.tower_binding(_profile(), _table())
    piped = copy.deepcopy(_profile())
    piped["embedding"]["vector_source"] = SOURCE
    pipe = head_binding.tower_binding(piped, _table())
    assert head_binding.first_difference(raw, pipe) == "embedding setting vector_source differs"
    assert head_binding.first_difference(pipe, raw) == "embedding setting vector_source differs"
    other = copy.deepcopy(piped)
    other["embedding"]["vector_source"]["settings"]["thumb_long_side"] = 256
    assert (
        head_binding.first_difference(pipe, head_binding.tower_binding(other, _table()))
        == "embedding setting vector_source differs"
    )
    assert head_binding.first_difference(pipe, head_binding.tower_binding(piped, _table())) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "other", "settings": {"a": 1}},
        {"kind": "pipeline_s2", "settings": {}},
        {"kind": "pipeline_s2"},
        {"kind": "pipeline_s2", "settings": {"a": None}},
        {"kind": "pipeline_s2", "settings": {"a": {"nested": 1}}},
    ],
)
def test_vector_source_refusals(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="vector_source"):
        profile.check_vector_source(bad)


def test_vector_source_accepted() -> None:
    assert profile.check_vector_source(SOURCE) is SOURCE


def test_embed_refuses_a_pipeline_vector_profile(tmp_path: Path) -> None:
    piped = _profile()
    piped["embedding"]["vector_source"] = SOURCE
    with pytest.raises(ValueError, match="come from the pipeline S2"):
        embed_cli.embed_profile(piped, tmp_path / "p.json")


def test_active_vector_settings_equal_the_experiment_vector_source() -> None:
    """The column's binding check (`curation.aesthetic.head.active_vector_settings`) and the experiment's writer
    (`pipeline_vectors.vector_source`) must name the same keys and values for one profile, or every head is refused (or,
    worse, a changed key goes unchecked). Pinned on the committed dev smoke profile."""
    import json

    from curation.aesthetic.head import active_vector_settings
    from curation.decode import DecodeSettings
    from curation.gpu_pass import GpuPassSettings
    from curation.profile import load_profile

    repo = Path(__file__).resolve().parents[2]
    # the dev smoke profile names a main embedding model (the example profile still holds the `fit_from_gt` sentinel)
    config = load_profile(repo / "configs/curation.dev.smoke.yaml", project_root=repo)
    slot = next(s for s in GpuPassSettings.from_config(config).slots if s.slot == "main_embedding")
    written = pipeline_vectors.vector_source(DecodeSettings.from_config(config), slot.model)
    expected = json.loads(json.dumps(written["settings"]))
    assert written["kind"] == "pipeline_s2"
    assert set(active_vector_settings(config)) == set(expected)
    assert active_vector_settings(config) == expected
