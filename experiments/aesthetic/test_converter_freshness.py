"""Converter currentness: synthetic committed records and labelled planning doubles."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation.decode import DecodeSettings
from curation.gpu_pass import GpuPassSettings
from experiments.aesthetic import pipeline_vectors as converter
from experiments.aesthetic.test_pipeline_vectors import ROWS, _idx, _vec, _write


def test_converter_checks_profile_and_decode_input(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(
        tmp_path, [_idx("a.jpg", "c1"), _idx("b.jpg", "c2")], [_vec("c1", [1.0, 0.0]), _vec("c2", [0.0, 1.0])]
    )
    model = SimpleNamespace(model_ref="m")
    gpu = SimpleNamespace(slots=[SimpleNamespace(slot="main_embedding", model=model)])
    monkeypatch.setattr(GpuPassSettings, "from_config", lambda _: gpu)
    monkeypatch.setattr(DecodeSettings, "from_config", lambda _: object())
    active = {"stage_hash": "h1"}
    monkeypatch.setattr(converter, "gpu_stage_hash", lambda _: active["stage_hash"])
    monkeypatch.setattr(converter, "decode_stage_hash", lambda _: "decode")
    job = SimpleNamespace(shard_id="s0", decode_attempt_id="a" * 32, input_digest="input")
    monkeypatch.setattr(converter, "plan_jobs", lambda *_: [job])
    decode = SimpleNamespace(attempt_id=job.decode_attempt_id, stage_hash="decode")
    s2 = SimpleNamespace(stage_hash="h1", input_digest="input")
    store: Any = SimpleNamespace(
        backend=SimpleNamespace(name="posix", root=tmp_path),
        read_state=lambda stage, shard: decode if stage == "decode" else s2,
    )
    table, _ = converter.convert(tmp_path, "src", "m", ROWS, store=store, config=object())
    assert table.num_rows == 2
    with pytest.raises(ValueError, match="storage data root"):
        converter.convert(tmp_path / "other", "src", "m", ROWS, store=store, config=object())
    decode.stage_hash = "other"
    with pytest.raises(ValueError, match="decode identity"):
        converter.convert(tmp_path, "src", "m", ROWS, store=store, config=object())
    decode.stage_hash = "decode"
    active["stage_hash"] = "other"
    with pytest.raises(ValueError, match="S2 profile identity"):
        converter.convert(tmp_path, "src", "m", ROWS, store=store, config=object())
    active["stage_hash"] = "h1"
    job.input_digest = "changed"
    with pytest.raises(ValueError, match="decode input identity"):
        converter.convert(tmp_path, "src", "m", ROWS, store=store, config=object())
    with pytest.raises(ValueError, match="model identity"):
        converter.convert(tmp_path, "src", "different", ROWS, store=store, config=object())


def test_converter_requires_active_profile(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="active profile"):
        converter.convert(tmp_path, "src", "m", [])
