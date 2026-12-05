"""T-008c: the real `onnx_detector` adapter on a TINY SYNTHETIC ONNX graph (built here with the `onnx` package), run by the
real onnxruntime on the CPU. The graph is not a detector: it reshapes the image to (batch, 3, pixels) and concatenates
it with itself, so its output has the shape of a YOLO head with 2 classes (4 box channels + 2 class channels) and the
class scores are the image's own channels 1 and 2: every expected value is a numpy maximum. No model file of the
project, no explicit image and no network is involved.

Tests that stand in for a CUDA machine replace `onnxruntime.get_available_providers` and `InferenceSession` with labelled
doubles (named below); no test here proves that CUDA works (that is the PM's GPU smoke).

Platform note (Linux and Python 3.11): onnxruntime ships CPU wheels for win_amd64 and manylinux x86_64 for cp311 and
cp312 (PyPI JSON of 1.31.1); the graph uses opset 17 only; skipped, never failed, where `onnx` or `onnxruntime` is
absent (reported as not run)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

onnx = pytest.importorskip("onnx")
ort = pytest.importorskip("onnxruntime")

from onnx import TensorProto, helper, numpy_helper  # noqa: E402

from curation.gpu_pass.adapters.onnx_detector import OnnxDetectorAdapter, class_maxima  # noqa: E402
from curation.gpu_pass.errors import ModelContractError, ModelLoadError  # noqa: E402
from curation.gpu_pass.settings import ModelSpec, parse_model_entry  # noqa: E402

SIZE = 8
NAMES = "{0: 'CLS_A', 1: 'CLS_B'}"


def _write_model(
    path: Path,
    *,
    names: str | None = NAMES,
    imgsz: str | None = f"[{SIZE}, {SIZE}]",
    fixed_batch: bool = False,
    out_channels: int = 6,
) -> Path:
    copies = out_channels // 3  # the image has 3 channels: a head of 6 channels is two copies of it
    tail = (
        helper.make_node("Concat", ["flat"] * copies, ["output0"], axis=1)
        if copies > 1
        else helper.make_node("Identity", ["flat"], ["output0"])
    )
    graph = helper.make_graph(
        [helper.make_node("Reshape", ["images", "shape"], ["flat"]), tail],
        "tiny-yolo-shape",
        [
            helper.make_tensor_value_info(
                "images", TensorProto.FLOAT, [1 if fixed_batch else "batch", 3, "h", "w"]
            )
        ],
        [
            helper.make_tensor_value_info(
                "output0", TensorProto.FLOAT, ["batch" if not fixed_batch else 1, out_channels, "n"]
            )
        ],
        initializer=[numpy_helper.from_array(np.asarray([0, 3, -1], np.int64), "shape")],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 10
    props = {k: v for k, v in (("names", names), ("imgsz", imgsz)) if v is not None}
    helper.set_model_props(model, props)
    onnx.save(model, str(path))
    return path


def _spec(path: Path, *, provider: str = "cpu", threads: int = 2, size: int = SIZE) -> ModelSpec:
    return parse_model_entry(
        "tiny-det",
        {
            "adapter": "onnx_detector",
            "source": "huggingface",
            "path": None,
            "repository": "repo/tiny",
            "revision": "rev",
            "files": [{"path": path.name, "size_bytes": 1, "sha256": "0" * 64}],
            "precision": "fp32",
            "batch_size": 2,
            "vram_gb": 0 if provider == "cpu" else 1,
            "input": {"resize": "pad", "size": size, "resample": "BILINEAR", "mean": None, "std": None},
            "onnx": {"provider": provider, "intra_op_threads": threads, "inter_op_threads": 1},
        },
    )


def _load(path: Path, **kw: Any) -> OnnxDetectorAdapter:
    adapter = OnnxDetectorAdapter(_spec(path, **kw))
    adapter.load({path.name: path}, "cpu")
    return adapter


def test_t008c_the_adapter_reads_the_classes_from_the_file_and_returns_class_maxima(tmp_path: Path) -> None:
    adapter = _load(_write_model(tmp_path / "m.onnx"))
    assert adapter.labels == ("CLS_A", "CLS_B")  # the file's own `names`, in index order
    rng = np.random.default_rng(3)
    batch = [rng.random((3, SIZE, SIZE), dtype=np.float32) for _ in range(3)]
    got = adapter.run(batch)
    want = np.stack([[a[1].max(), a[2].max()] for a in batch]).astype(np.float32)
    assert got.shape == (3, 2) and got.dtype == np.float32
    assert np.array_equal(got, want)
    assert (
        adapter.peak_vram_mb() is None
    )  # onnxruntime's memory is invisible to torch: documented, not guessed
    adapter.unload()
    with pytest.raises(AssertionError):
        adapter.run(batch)  # an unloaded adapter never answers


def test_t008c_a_fixed_batch_graph_is_fed_one_image_at_a_time(tmp_path: Path) -> None:
    adapter = _load(_write_model(tmp_path / "m.onnx", fixed_batch=True))
    batch = [np.full((3, SIZE, SIZE), v, np.float32) for v in (0.1, 0.5, 0.9)]
    assert np.allclose(adapter.run(batch), np.asarray([[0.1, 0.1], [0.5, 0.5], [0.9, 0.9]]), atol=1e-6)


@pytest.mark.parametrize(
    ("kw", "text"),
    [
        ({"names": None}, "has no `names`"),
        ({"imgsz": None}, "has no `imgsz`"),
        ({"names": "{0: 'A', 2: 'B'}"}, "not a class index to name map"),
        ({"names": "{0: 'A', 1: 'A'}"}, "empty or repeated"),
        ({"names": "{0: 'A', 1: ''}"}, "empty or repeated"),
        ({"names": "{}"}, "not a class index to name map"),
        ({"names": "__import__('os')"}, "not a literal"),
        ({"names": "{0: 'A', 1: 'B', 2: 'C'}"}, "the output must be"),  # three classes, a head with two
        ({"out_channels": 3}, "the output must be"),
        ({"imgsz": "[16, 16]"}, "trained at imgsz"),
        ({"imgsz": "[8, 16]"}, "trained at imgsz"),
    ],
)
def test_t008c_a_file_that_does_not_say_or_says_something_unusable_is_refused(
    tmp_path: Path, kw: dict[str, Any], text: str
) -> None:
    path = _write_model(tmp_path / "m.onnx", **kw)
    with pytest.raises(ModelLoadError, match=text):
        _load(path)


def test_t008c_the_profile_size_must_equal_the_trained_size(tmp_path: Path) -> None:
    path = _write_model(tmp_path / "m.onnx")
    adapter = OnnxDetectorAdapter(_spec(path, size=SIZE * 2))
    with pytest.raises(ModelLoadError, match="trained at imgsz"):
        adapter.load({path.name: path}, "cpu")


def test_t008c_the_thread_count_and_provider_reach_onnxruntime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}
    real = ort.InferenceSession

    def spy(
        path: str, sess_options: Any = None, providers: Any = None, **kw: Any
    ) -> Any:  # labelled spy, runs the real session
        seen.update(threads=sess_options.intra_op_num_threads, providers=providers)
        return real(path, sess_options=sess_options, providers=providers, **kw)

    monkeypatch.setattr(ort, "InferenceSession", spy)
    _load(_write_model(tmp_path / "m.onnx"), threads=3)
    assert seen == {"threads": 3, "providers": ["CPUExecutionProvider"]}


def test_t008c_a_cuda_provider_the_build_does_not_offer_is_refused(tmp_path: Path) -> None:
    if "CUDAExecutionProvider" in ort.get_available_providers():
        pytest.skip("this onnxruntime build offers CUDA: the refusal path cannot be reached honestly")
    path = _write_model(tmp_path / "m.onnx")
    with pytest.raises(ModelLoadError, match="does not offer"):
        OnnxDetectorAdapter(_spec(path, provider="cuda")).load({path.name: path}, "cuda:0")


class _FallbackSession:
    """TEST DOUBLE of an onnxruntime session whose CUDA provider failed to load: it reports the CPU provider only."""

    def get_providers(self) -> list[str]:
        return ["CPUExecutionProvider"]


def test_t008c_a_requested_cuda_that_did_not_load_is_never_replaced_by_the_cpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Any] = []

    def fake(path: str, sess_options: Any = None, providers: Any = None, **kw: Any) -> Any:
        calls.append(providers)
        return _FallbackSession()

    monkeypatch.setattr(
        ort, "get_available_providers", lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"]
    )  # TEST DOUBLE
    monkeypatch.setattr(ort, "InferenceSession", fake)  # TEST DOUBLE
    path = _write_model(tmp_path / "m.onnx")
    adapter = OnnxDetectorAdapter(_spec(path, provider="cuda"))
    with pytest.raises(ModelLoadError, match="was requested but the session runs on"):
        adapter.load({path.name: path}, "cuda:1")
    assert calls == [
        [("CUDAExecutionProvider", {"device_id": 1})]
    ]  # the device id of the pass reaches the provider
    assert adapter.labels is None
    with pytest.raises(ModelLoadError, match="pass device is 'cpu'"):
        adapter.load({path.name: path}, "cpu")  # a cuda provider on a cpu pass


def test_t008c_the_cuda_dlls_are_preloaded_before_a_cuda_session_and_only_then(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    monkeypatch.setattr(ort, "preload_dlls", lambda: order.append("preload"))  # labelled spy
    monkeypatch.setattr(
        ort, "get_available_providers", lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"]
    )  # TEST DOUBLE

    def fake(path: str, sess_options: Any = None, providers: Any = None, **kw: Any) -> Any:
        order.append("session")
        return _FallbackSession()  # TEST DOUBLE: fails the check after the order is recorded

    monkeypatch.setattr(ort, "InferenceSession", fake)
    path = _write_model(tmp_path / "m.onnx")
    with pytest.raises(ModelLoadError, match="was requested"):
        OnnxDetectorAdapter(_spec(path, provider="cuda")).load({path.name: path}, "cuda:0")
    assert order == ["preload", "session"]
    order.clear()
    monkeypatch.undo()  # the real onnxruntime again, the CPU provider
    monkeypatch.setattr(ort, "preload_dlls", lambda: order.append("preload"))
    _load(path)
    assert order == []  # the CPU provider never touches the CUDA DLLs


def test_t008c_a_missing_onnxruntime_is_a_load_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "onnxruntime", None)  # an import of it now raises ImportError
    path = tmp_path / "m.onnx"
    with pytest.raises(ModelLoadError, match="needs onnxruntime"):
        OnnxDetectorAdapter(_spec(path)).load({path.name: path}, "cpu")


# ---- the pure maxima function -------------------------------------------------------------------------------
def test_t008c_class_maxima_refuses_a_shape_or_a_range_the_head_cannot_produce() -> None:
    ok = np.zeros((2, 6, 5), np.float32)
    ok[1, 5, 3] = 0.75
    assert class_maxima(ok, 2, "m").tolist() == [[0.0, 0.0], [0.0, 0.75]]
    with pytest.raises(ModelContractError, match="not in \\[0, 1\\]"):
        class_maxima(ok + 1.5, 2, "m")
    with pytest.raises(ModelContractError, match="not in \\[0, 1\\]"):
        class_maxima(ok - 0.5, 2, "m")
    edge = ok.copy()
    edge[0, 4, 0] = 1.0
    assert class_maxima(edge, 2, "m")[0, 0] == 1.0  # the bound itself is a valid confidence
    edge[0, 4, 0] = 1.2
    with pytest.raises(ModelContractError, match="not in \\[0, 1\\]"):
        class_maxima(edge, 2, "m")  # just above it is refused
    with pytest.raises(ModelContractError, match="output shape"):
        class_maxima(ok, 3, "m")
    with pytest.raises(ModelContractError, match="output shape"):
        class_maxima(np.zeros((1, 6, 0), np.float32), 2, "m")
    nan = ok.copy()
    nan[0, 4, 0] = np.nan
    assert np.isnan(class_maxima(nan, 2, "m")[0, 0])  # passed on: the pass marks the image bad_output
    assert not np.isnan(class_maxima(nan, 2, "m")[1]).any()
    boxes_ignored = ok.copy()
    boxes_ignored[:, :4, :] = 99.0  # the four box channels are coordinates, never scores
    assert class_maxima(boxes_ignored, 2, "m").tolist() == [[0.0, 0.0], [0.0, 0.75]]
