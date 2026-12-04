"""F-091: R-031 incompatible S2 stage hashes cannot be merged in a training table."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from experiments.aesthetic.pipeline_vectors import _convert_unchecked, vector_source
from experiments.aesthetic.test_pipeline_vectors import _idx, _vec, _write


def test_native_processor_without_mean_std() -> None:
    """F-091, decision 377: native processor with null mean/std must produce a vector binding."""
    # test double: lightweight settings with the actual native processor profile shape; no model is loaded.
    spec = SimpleNamespace(resize="none", size=None, resample="BICUBIC", mean=None, std=None)
    model = SimpleNamespace(
        input=spec, model_id="native", revision="r", precision="float32", identity=lambda: {"native": True}
    )
    color = SimpleNamespace(alpha="composite", background_rgb=(0, 0, 0), icc="ignore")
    decode = SimpleNamespace(
        thumb_long_side=640,
        thumb_jpeg_quality=90,
        thumb_resample="BICUBIC",
        thumb_jpeg_subsampling=0,
        thumb_color=color,
    )
    try:
        source = vector_source(decode, model)
    except TypeError as exc:
        pytest.fail(f"native processor null normalization rejected: {exc}")
    assert source["settings"]["input"][-2:] == [None, None]


def test_mixed_s2_stage_hashes_are_refused(tmp_path: Path) -> None:
    vectors = [_vec(str(i), [1.0, 0.0]) for i in range(2)]
    vectors[1]["stage_hash"] = "h2"
    _write(tmp_path, [_idx(f"{i}.jpg", str(i)) for i in range(2)], vectors)
    rows = [dict(identity=str(i), relative_path=f"{i}.jpg", score=1.0, split="train") for i in range(2)]
    with pytest.raises(ValueError):
        _convert_unchecked(tmp_path, "src", "m", rows)
