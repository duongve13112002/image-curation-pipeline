"""PF-021, R-027: S1 compute_features makes three int64 copies of the same gray image."""

from typing import Any

import numpy as np
import pytest
from PIL import Image

from curation.decode import features


def test_s1_reuses_spatial_conversion(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    image = Image.fromarray(np.arange(768, dtype=np.uint16).astype(np.uint8).reshape(16, 16, 3))
    args: dict[str, Any] = dict(
        bits=16,
        working_long_side=16,
        quantization=None,
        marks=(),
        zero_variance=False,
        resample=Image.Resampling.BOX,
    )
    expected = features.compute_features(image, **args)
    casts: list[Any] = []

    # test double: instrument the real spatial kernels' input array without changing their arithmetic.
    class Tracked(np.ndarray):
        def astype(self, dtype: Any, *args: Any, **kwargs: Any) -> Any:
            casts.append(np.dtype(dtype))
            return super().astype(dtype, *args, **kwargs)

    for name in ("tone", "laplacian_variance", "tenengrad"):
        original = getattr(features, name)

        def observe(gray: Any, original: Any = original) -> Any:
            return original(gray.view(Tracked))

        monkeypatch.setattr(features, name, observe)
    assert features.compute_features(image, **args) == expected
    assert casts.count(np.dtype(np.int64)) <= 1, f"made {len(casts)} separate integer casts"
