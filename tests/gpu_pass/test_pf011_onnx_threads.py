"""PF-011: configured inter-op threads reach ORT and preserve graph results."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import onnx
import pytest
from onnx import TensorProto, helper

from curation.gpu_pass.adapters._onnx_runtime import open_session
from curation.gpu_pass.settings import GpuPassConfigError, _onnx


def test_onnx_session_bounds_interop_threads(tmp_path: Path) -> None:
    graph = helper.make_graph(
        [helper.make_node("Identity", ["x"], ["y"])],
        "tiny",
        [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])],
        [helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 10
    path = tmp_path / "tiny.onnx"
    onnx.save(model, str(path))
    outputs = []
    for threads in (1, 3):
        options = _onnx({"provider": "cpu", "intra_op_threads": 1, "inter_op_threads": threads}, "tiny")
        spec: Any = SimpleNamespace(model_id="tiny", adapter="onnx_detector", onnx=options)
        session = open_session(spec, path, "cpu")
        assert session.get_session_options().inter_op_num_threads == threads
        outputs.append(session.run(None, {"x": np.asarray([2.0], dtype=np.float32)})[0])
    assert np.array_equal(outputs[0], outputs[1])


@pytest.mark.parametrize("value", [None, 0, -1, True, 1.5])
def test_interop_threads_missing_or_invalid_refused(value: object) -> None:
    raw: dict[str, object] = {"provider": "cpu", "intra_op_threads": 1}
    if value is not None:
        raw["inter_op_threads"] = value
    with pytest.raises(GpuPassConfigError, match="inter_op_threads"):
        _onnx(raw, "tiny")
