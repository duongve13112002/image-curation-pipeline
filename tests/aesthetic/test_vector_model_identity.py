"""F-010, decision 663: changed Qwen preprocessing must invalidate a fitted S2 head."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from curation.aesthetic.head import active_vector_settings, check_binding
from curation.aesthetic.settings import AestheticConfigError
from curation.decode import DecodeSettings
from curation.gpu_pass import GpuPassSettings
from curation.gpu_pass.settings import ArtifactFile, InputSpec, ModelSpec, SlotSpec


def test_qwen_pixel_budget_is_part_of_head_binding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    inp = InputSpec("dynamic", None, "BICUBIC", None, None, 1024, "old prompt")
    model = ModelSpec(
        "qwen",
        "qwen3vl_embedding_image",
        "huggingface",
        None,
        "repo",
        "rev",
        (ArtifactFile("weights", 1, "a" * 64),),
        "float32",
        1,
        1.0,
        inp,
        None,
        4,
    )
    changed = replace(model, input=replace(inp, max_pixels=2048))
    assert model.identity() != changed.identity()
    assert model.model_ref == changed.model_ref
    # test double: settings providers supply synthetic model and decode values; projection and binding are real.
    decode = SimpleNamespace(
        thumb_long_side=32,
        thumb_jpeg_quality=90,
        thumb_resample="BILINEAR",
        thumb_jpeg_subsampling="4:2:0",
        thumb_color=SimpleNamespace(alpha="composite", background_rgb=(0, 0, 0), icc="ignore"),
    )
    monkeypatch.setattr(DecodeSettings, "from_config", lambda config: decode)
    monkeypatch.setattr(
        GpuPassSettings,
        "from_config",
        lambda config: SimpleNamespace(slots=[SlotSpec("main_embedding", config)]),
    )
    original = active_vector_settings(model)
    active = active_vector_settings(changed)
    binding = {"config": {"vector_source": {"kind": "pipeline_s2", "settings": original}}}
    check_binding(binding, original)
    with pytest.raises(AestheticConfigError, match="vector"):
        check_binding(binding, active)
