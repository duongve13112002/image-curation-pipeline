"""Synthetic source archives: no real data, network, or model is used."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from PIL import Image

from curation.embedding_eval import aigc_materialize
from curation.embedding_eval.aigc_materialize import MaterializeConfig, main, materialize


def _image(color: tuple[int, int, int] = (60, 70, 80)) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (3, 3), color).save(output, format="PNG")
    return output.getvalue()


def _fixture(root: Path) -> dict[str, Any]:
    incoming = root / "data" / "datasets" / "t021p"
    incoming.mkdir(parents=True)
    with zipfile.ZipFile(incoming / "source.zip", "w") as archive:
        archive.writestr("first.png", _image())
        archive.writestr("bad.png", b"not an image")
    pq.write_table(
        pa.Table.from_pylist([{"image": {"bytes": _image((10, 20, 30)), "path": None}}]),
        incoming / "source.parquet",
    )
    records = []
    for name in ("source.zip", "source.parquet"):
        data = (incoming / name).read_bytes()
        records.append(
            {
                "filename": name,
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "url": f"https://example.invalid/rev/{name}",
                "revision": "a" * 40,
                "licence": "cc0-1.0",
            }
        )
    (incoming / "provenance.json").write_text(json.dumps(records), encoding="utf-8")
    return {
        "input_root": "data/datasets/t021p",
        "output_root": "data/t021p/materialized",
        "provenance_file": "provenance.json",
        "max_member_bytes": 100000,
        "max_image_bytes": 1000000,
        "max_archive_members": 100,
        "max_parquet_rows": 100,
        "max_pixels": 10000,
        "parquet_batch_rows": 8,
        "workers": 2,
        "seed": 4,
        "dev_fraction": 0.2,
        "test_fraction": 0.2,
        "heldout_family": "dalle3",
        "sources": [
            {"file": "source.zip", "kind": "zip", "family": "diffusion", "source_id": "diffusion"},
            {"file": "source.parquet", "kind": "parquet", "family": "dalle3", "source_id": "dalle3"},
        ],
    }


def test_materialize_records_rejections_and_resumes(tmp_path: Path) -> None:
    config = MaterializeConfig.from_dict(_fixture(tmp_path))
    manifest = materialize(tmp_path, config)
    rows = pq.read_table(manifest).to_pylist()
    assert len(rows) == 3
    assert sum(row["status"] == "ok" for row in rows) == 2
    assert [row["reason"] for row in rows if row["status"] != "ok"] == ["undecodable"]
    assert next(row for row in rows if row["family"] == "dalle3")["split"] == "test"
    assert all(row["source_file"] and row["member"] and row["licence"] == "cc0-1.0" for row in rows)
    before = manifest.read_bytes()
    assert materialize(tmp_path, config) == manifest
    assert manifest.read_bytes() == before


def test_refuses_missing_config_or_tampered_source(tmp_path: Path) -> None:
    raw = _fixture(tmp_path)
    del raw["max_member_bytes"]
    with pytest.raises(ValueError, match="max_member_bytes"):
        MaterializeConfig.from_dict(raw)
    raw["max_member_bytes"] = 100000
    (tmp_path / "data/datasets/t021p/source.zip").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="source"):
        materialize(tmp_path, MaterializeConfig.from_dict(raw))


def test_disk_write_failure_is_not_reported_as_bad_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = MaterializeConfig.from_dict(_fixture(tmp_path))
    original = Path.open

    def fail_image(path: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if mode == "xb" and path.name.endswith(".png.part"):
            raise OSError("disk full")
        return original(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_image)
    with pytest.raises(OSError, match="disk full"):
        materialize(tmp_path, config)


def test_duplicate_images_are_recorded_without_double_counting(tmp_path: Path) -> None:
    raw = _fixture(tmp_path)
    incoming = tmp_path / "data/datasets/t021p"
    with zipfile.ZipFile(incoming / "source.zip", "a") as archive:
        archive.writestr("same.png", _image())
    records = json.loads((incoming / "provenance.json").read_text(encoding="utf-8"))
    data = (incoming / "source.zip").read_bytes()
    records[0].update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
    (incoming / "provenance.json").write_text(json.dumps(records), encoding="utf-8")
    rows = pq.read_table(materialize(tmp_path, MaterializeConfig.from_dict(raw))).to_pylist()
    assert sum(row["status"] == "ok" for row in rows) == 2
    assert sum(row["reason"] == "duplicate_content" for row in rows) == 1


def test_count_command_reports_family_split_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    manifest = materialize(tmp_path, MaterializeConfig.from_dict(_fixture(tmp_path)))
    monkeypatch.setattr(
        sys,
        "argv",
        ["aigc_materialize", "count", "--project-root", str(tmp_path), "--manifest", str(manifest)],
    )
    main()
    output = capsys.readouterr().out
    assert "dalle3 test ok: 1" in output
    assert "rejected: 1" in output


@pytest.mark.parametrize("key", sorted(MaterializeConfig.__dataclass_fields__))
def test_every_materialization_key_is_required(tmp_path: Path, key: str) -> None:
    raw = _fixture(tmp_path)
    del raw[key]
    with pytest.raises(ValueError, match=key):
        MaterializeConfig.from_dict(raw)


def test_example_materialization_profile_is_valid() -> None:
    root = Path(__file__).resolve().parents[2]
    raw = json.loads((root / "experiments/aigc_pilot.materialize.example.json").read_text(encoding="utf-8"))
    config = MaterializeConfig.from_dict(raw)
    assert config.output_root == "data/t021p/materialized"
    assert {source.family for source in config.sources} == {"diffusion", "dalle3"}


def test_source_kind_zip_and_parquet_are_supported_but_other_kinds_refused(tmp_path: Path) -> None:
    raw = _fixture(tmp_path)
    assert {source.kind for source in MaterializeConfig.from_dict(raw).sources} == {"zip", "parquet"}
    raw["sources"][0]["kind"] = "unsupported"
    with pytest.raises(ValueError, match="kind"):
        MaterializeConfig.from_dict(raw)


@pytest.mark.parametrize("key", ["max_member_bytes", "max_image_bytes", "max_archive_members"])
def test_nondefault_limits_refuse_oversized_inputs_or_outputs(tmp_path: Path, key: str) -> None:
    raw = _fixture(tmp_path)
    raw[key] = 1
    with pytest.raises(ValueError, match="bound|budget"):
        materialize(tmp_path, MaterializeConfig.from_dict(raw))


def test_configured_pixel_limit_records_rejection(tmp_path: Path) -> None:
    raw = _fixture(tmp_path)
    raw["max_pixels"] = 1
    rows = pq.read_table(materialize(tmp_path, MaterializeConfig.from_dict(raw))).to_pylist()
    assert sum(row["reason"] == "too_many_pixels" for row in rows) == 2


def test_configured_parquet_row_limit_is_enforced(tmp_path: Path) -> None:
    raw = _fixture(tmp_path)
    incoming = tmp_path / "data/datasets/t021p"
    pq.write_table(
        pa.Table.from_pylist([{"image": {"bytes": _image(), "path": None}}] * 2), incoming / "source.parquet"
    )
    records = json.loads((incoming / "provenance.json").read_text(encoding="utf-8"))
    data = (incoming / "source.parquet").read_bytes()
    records[1].update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
    (incoming / "provenance.json").write_text(json.dumps(records), encoding="utf-8")
    raw["max_parquet_rows"] = 1
    with pytest.raises(ValueError, match="row count"):
        materialize(tmp_path, MaterializeConfig.from_dict(raw))


def test_configured_worker_and_batch_limits_reach_real_consumers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = _fixture(tmp_path)
    raw.update(workers=1, parquet_batch_rows=3)
    seen: dict[str, int] = {}
    executor = aigc_materialize.__dict__["ThreadPoolExecutor"]
    parquet_file = pq.ParquetFile

    def make_executor(*, max_workers: int) -> Any:
        seen["workers"] = max_workers
        return executor(max_workers=max_workers)

    class ParquetSpy:
        def __init__(self, path: Path) -> None:
            self.file = parquet_file(path)
            self.metadata = self.file.metadata

        def iter_batches(self, *, batch_size: int, columns: list[str]) -> Any:
            seen["batch"] = batch_size
            return self.file.iter_batches(batch_size=batch_size, columns=columns)

    monkeypatch.setattr(aigc_materialize, "ThreadPoolExecutor", make_executor)
    monkeypatch.setattr(pq, "ParquetFile", ParquetSpy)
    materialize(tmp_path, MaterializeConfig.from_dict(raw))
    assert seen == {"workers": 1, "batch": 3}
    for key in ("workers", "parquet_batch_rows"):
        changed = dict(raw)
        changed[key] = 0
        with pytest.raises(ValueError, match=key):
            MaterializeConfig.from_dict(changed)


def test_source_and_path_overrides_change_materialized_manifest(tmp_path: Path) -> None:
    raw = _fixture(tmp_path)
    original = tmp_path / "data/datasets/t021p"
    relocated = tmp_path / "data/datasets/alternate"
    original.rename(relocated)
    (relocated / "provenance.json").rename(relocated / "alternate.json")
    (relocated / "source.zip").rename(relocated / "changed.zip")
    provenance = relocated / "alternate.json"
    records = json.loads(provenance.read_text(encoding="utf-8"))
    records[0]["filename"] = "changed.zip"
    provenance.write_text(json.dumps(records), encoding="utf-8")
    raw.update(
        input_root="data/datasets/alternate",
        output_root="data/t021p/alternate",
        provenance_file="alternate.json",
        heldout_family="alternate_family",
    )
    raw["sources"][1].update(family="alternate_family", source_id="alternate_source")
    raw["sources"][0]["file"] = "changed.zip"
    output = materialize(tmp_path, MaterializeConfig.from_dict(raw))
    assert output == tmp_path / "data/t021p/alternate/manifest.parquet"
    rows = pq.read_table(output).to_pylist()
    assert any(
        row["family"] == "alternate_family"
        and row["source_id"] == "alternate_source"
        and row["split"] == "test"
        for row in rows
    )
    assert any(row["source_file"] == "changed.zip" for row in rows)
