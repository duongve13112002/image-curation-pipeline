"""PF-012: dynamic detector graphs process a batch in one session call."""

from types import SimpleNamespace
from typing import Any

import numpy as np

from curation.gpu_pass.adapters.onnx_detector import OnnxDetectorAdapter


def test_dynamic_detector_batches() -> None:
    class Session:
        def __init__(self) -> None:
            self.sizes: list[int] = []

        def get_inputs(self) -> list[Any]:
            return [SimpleNamespace(shape=["batch", 3, 4, 4], type="tensor(float)", name="x")]

        def get_outputs(self) -> list[Any]:
            return [SimpleNamespace(shape=["batch", 5, 1])]

        def run(self, outputs: Any, inputs: Any) -> list[Any]:
            n = next(iter(inputs.values())).shape[0]
            self.sizes.append(n)
            return [np.zeros((n, 5, 1), dtype=np.float32)]

    spec: Any = SimpleNamespace(onnx=object(), model_id="tiny")
    adapter = OnnxDetectorAdapter(spec)
    session = Session()
    adapter._session = session
    adapter._check_graph(session, "tiny", 1)
    adapter.labels = ("one",)
    result = adapter.run([np.zeros((3, 4, 4), np.float32) for _ in range(3)])
    assert result.shape == (3, 1)
    assert session.sizes == [3]
