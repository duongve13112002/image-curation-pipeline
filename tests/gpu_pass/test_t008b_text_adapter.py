"""T-008b: the real `onnx_text_detector` adapter on TINY SYNTHETIC ONNX graphs (built here with the `onnx` package), run by
the real onnxruntime on the CPU, and the pure area computation on hand-made probability maps.

The graphs are not detectors: `ReduceMean` over the three input channels gives a `(batch, 1, height, width)` map, so every
expected value is a numpy computation on the input. They prove the plumbing (shape grouping, order, graph checks, range
and non-finite handling, provider checks), never the quality of a real detector (`test_t008b_real_detector.py` runs the
real files when they are present). No explicit image and no network is involved.

Platform note (Linux and Python 3.11): onnxruntime CPU wheels exist for win_amd64 and manylinux x86_64 (cp311, cp312);
opset 17 only; skipped, never failed, where `onnx` or `onnxruntime` is absent (reported as not run)."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.extra import numpy as hnp

onnx = pytest.importorskip("onnx")
ort = pytest.importorskip("onnxruntime")

from onnx import TensorProto, helper  # noqa: E402

from curation.gpu_pass.adapters.onnx_text_detector import (  # noqa: E402
    OnnxTextDetectorAdapter,
    text_area_fraction,
)
from curation.gpu_pass.errors import ModelContractError, ModelLoadError  # noqa: E402
from curation.gpu_pass.settings import ModelSpec, PostprocessSpec, parse_model_entry  # noqa: E402

BINARIZE = 0.5
POST = PostprocessSpec(
    binarize_thresh=BINARIZE,
    box_thresh=0.5,
    unclip_ratio=1.0,
    min_box_side=3,
    max_candidates=50,
    area_mode="map",
)


def _replace(**kw: Any) -> PostprocessSpec:
    return dataclasses.replace(POST, **kw)


def _write_model(
    path: Path,
    *,
    kind: str = "mean",
    in_shape: list[Any] | None = None,
    out_channels: int = 1,
    second_input: bool = False,
) -> Path:
    """kind: mean (channel mean), double (2x the mean: out of range), nan (0/0), pool (halves the map's size)."""
    nodes = [helper.make_node("ReduceMean", ["x"], ["m"], axes=[1], keepdims=1)]
    out = "m"
    if kind == "double":
        nodes.append(helper.make_node("Add", ["m", "m"], ["y"]))
        out = "y"
    elif kind == "nan":
        nodes.append(helper.make_node("Sub", ["m", "m"], ["z"]))
        nodes.append(helper.make_node("Div", ["z", "z"], ["y"]))
        out = "y"
    elif kind == "pool":
        nodes.append(helper.make_node("AveragePool", ["m"], ["y"], kernel_shape=[2, 2], strides=[2, 2]))
        out = "y"
    if out_channels == 2:
        nodes.append(helper.make_node("Concat", [out, out], ["two"], axis=1))
        out = "two"
    inputs = [helper.make_tensor_value_info("x", TensorProto.FLOAT, in_shape or ["n", 3, "h", "w"])]
    if second_input:
        inputs.append(helper.make_tensor_value_info("extra", TensorProto.FLOAT, [1]))
    graph = helper.make_graph(
        nodes,
        "tiny-map",
        inputs,
        [helper.make_tensor_value_info(out, TensorProto.FLOAT, ["n", out_channels, "oh", "ow"])],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 10
    onnx.save(model, str(path))
    return path


def _spec(path: Path, *, provider: str = "cpu", post: PostprocessSpec = POST, threads: int = 2) -> ModelSpec:
    return parse_model_entry(
        "tiny-text",
        {
            "adapter": "onnx_text_detector",
            "source": "huggingface",
            "path": None,
            "repository": "repo/tiny",
            "revision": "rev",
            "files": [{"path": path.name, "size_bytes": 1, "sha256": "0" * 64}],
            "precision": "fp32",
            "batch_size": 4,
            "vram_gb": 0 if provider == "cpu" else 1,
            "input": {
                "resize": "multiple_of",
                "size": None,
                "resample": "BILINEAR",
                "mean": [0.0, 0.0, 0.0],
                "std": [1.0, 1.0, 1.0],
                "multiple_of": 8,
                "limit_side_len": 64,
                "limit_type": "max",
                "max_side_limit": 128,
                "channel_order": "rgb",
            },
            "onnx": {"provider": provider, "intra_op_threads": threads, "inter_op_threads": 1},
            "postprocess": {
                "binarize_thresh": post.binarize_thresh,
                "box_thresh": post.box_thresh,
                "unclip_ratio": post.unclip_ratio,
                "min_box_side": post.min_box_side,
                "max_candidates": post.max_candidates,
                "area_mode": post.area_mode,
            },
        },
    )


def _load(path: Path, **kw: Any) -> OnnxTextDetectorAdapter:
    adapter = OnnxTextDetectorAdapter(_spec(path, **kw))
    adapter.load({path.name: path}, "cpu")
    return adapter


def _gray(map_: np.ndarray) -> np.ndarray:
    """A (3, h, w) input whose channel mean is exactly `map_`."""
    return np.stack([map_, map_, map_]).astype(np.float32)


# ---- the adapter on a synthetic graph --------------------------------------------------------------------------
def test_t008b_the_adapter_returns_the_share_above_the_binarisation_threshold(tmp_path: Path) -> None:
    adapter = _load(_write_model(tmp_path / "m.onnx"))
    assert adapter.labels == ("text_area_ratio",)
    rng = np.random.default_rng(5)
    batch = [rng.random((3, 16, 24), dtype=np.float32) for _ in range(3)]
    got = adapter.run(batch)
    want = [[float((a.mean(axis=0) > BINARIZE).mean())] for a in batch]
    assert got.shape == (3, 1) and got.dtype == np.float32
    assert np.allclose(got, np.asarray(want, np.float32), atol=1e-6)
    assert adapter.peak_vram_mb() is None  # onnxruntime's memory is invisible to torch
    adapter.unload()
    with pytest.raises(AssertionError):
        adapter.run(batch)  # an unloaded adapter never answers


def test_t008b_images_of_different_shapes_are_grouped_and_keep_their_order(tmp_path: Path) -> None:
    adapter = _load(_write_model(tmp_path / "m.onnx"))
    small, wide = np.zeros((8, 8), np.float32), np.zeros((8, 32), np.float32)
    small[:4] = 1.0  # half of the small map
    wide[:, :8] = 1.0  # a quarter of the wide map
    batch = [_gray(small), _gray(wide), _gray(small), _gray(wide)]
    assert adapter.run(batch).ravel().tolist() == [0.5, 0.25, 0.5, 0.25]
    assert adapter.run([]).shape == (0, 1)


def test_t008b_a_map_that_is_not_the_inputs_size_is_a_contract_error(tmp_path: Path) -> None:
    adapter = _load(_write_model(tmp_path / "m.onnx", kind="pool"))
    with pytest.raises(ModelContractError, match="output shape"):
        adapter.run([_gray(np.zeros((8, 8), np.float32))])


def test_t008b_a_finite_value_outside_the_unit_range_is_a_contract_error(tmp_path: Path) -> None:
    adapter = _load(_write_model(tmp_path / "m.onnx", kind="double"))
    with pytest.raises(ModelContractError, match=r"not in \[0, 1\]"):
        adapter.run([_gray(np.full((8, 8), 0.75, np.float32))])
    assert adapter.run([_gray(np.full((8, 8), 0.5, np.float32))]).tolist() == [[1.0]]  # 2 * 0.5 is in range


def test_t008b_a_non_finite_map_answers_nan_for_that_image_only(tmp_path: Path) -> None:
    adapter = _load(_write_model(tmp_path / "m.onnx", kind="nan"))
    got = adapter.run([_gray(np.zeros((8, 8), np.float32))])
    assert np.isnan(got).all()  # the pass drops the image as `bad_output`


@pytest.mark.parametrize(
    ("kw", "text"),
    [
        ({"in_shape": ["n", 3, 64, 64]}, "fixed height or width"),
        ({"in_shape": ["n", 3, "h", 64]}, "fixed height or width"),
        ({"in_shape": ["n", 2, "h", "w"]}, "the input must be a float"),
        ({"in_shape": ["n", 3, "h"]}, "the input must be a float"),
        ({"out_channels": 2}, "the output must be a float"),
        ({"second_input": True}, "one input and one output"),
    ],
)
def test_t008b_a_file_with_another_graph_is_refused(tmp_path: Path, kw: dict[str, Any], text: str) -> None:
    path = _write_model(tmp_path / "m.onnx", **kw)
    adapter = OnnxTextDetectorAdapter(_spec(path))
    with pytest.raises(ModelLoadError, match=text):
        adapter.load({path.name: path}, "cpu")
    with pytest.raises(AssertionError):
        adapter.run([np.zeros((3, 8, 8), np.float32)])  # nothing was kept from the refused load


def test_t008b_the_thread_count_and_provider_reach_onnxruntime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}
    real = ort.InferenceSession

    def spy(path: str, sess_options: Any = None, providers: Any = None, **kw: Any) -> Any:  # labelled spy
        seen.update(threads=sess_options.intra_op_num_threads, providers=providers)
        return real(path, sess_options=sess_options, providers=providers, **kw)

    monkeypatch.setattr(ort, "InferenceSession", spy)
    _load(_write_model(tmp_path / "m.onnx"), threads=3)
    assert seen == {"threads": 3, "providers": ["CPUExecutionProvider"]}


def test_t008b_a_cuda_provider_the_build_does_not_offer_is_refused(tmp_path: Path) -> None:
    if "CUDAExecutionProvider" in ort.get_available_providers():
        pytest.skip("this onnxruntime build offers CUDA: the refusal path cannot be reached honestly")
    path = _write_model(tmp_path / "m.onnx")
    with pytest.raises(ModelLoadError, match="does not offer"):
        OnnxTextDetectorAdapter(_spec(path, provider="cuda")).load({path.name: path}, "cuda:0")


class _FallbackSession:
    """TEST DOUBLE of an onnxruntime session whose CUDA provider failed to load: it reports the CPU provider only."""

    def get_providers(self) -> list[str]:
        return ["CPUExecutionProvider"]


def test_t008b_a_requested_cuda_that_did_not_load_is_never_replaced_by_the_cpu(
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
    adapter = OnnxTextDetectorAdapter(_spec(path, provider="cuda"))
    with pytest.raises(ModelLoadError, match="was requested but the session runs on"):
        adapter.load({path.name: path}, "cuda:1")
    assert calls == [[("CUDAExecutionProvider", {"device_id": 1})]]


def test_t008b_a_spec_without_the_text_blocks_is_refused(tmp_path: Path) -> None:
    spec = _spec(_write_model(tmp_path / "m.onnx"))
    for bare in (dataclasses.replace(spec, onnx=None), dataclasses.replace(spec, postprocess=None)):
        with pytest.raises(ModelLoadError, match="are required"):
            OnnxTextDetectorAdapter(bare)


# ---- the area computation on hand-made maps --------------------------------------------------------------------
def _block(shape: tuple[int, int], *, y: int, x: int, h: int, w: int, value: float = 1.0) -> np.ndarray:
    m = np.zeros(shape, np.float32)
    m[y : y + h, x : x + w] = value
    return m


def test_t008b_map_mode_counts_pixels_above_the_threshold_strictly() -> None:
    assert text_area_fraction(np.zeros((8, 8), np.float32), POST) == 0.0
    assert text_area_fraction(np.ones((8, 8), np.float32), POST) == 1.0
    assert text_area_fraction(_block((8, 8), y=0, x=0, h=4, w=8), POST) == 0.5
    assert text_area_fraction(np.full((8, 8), BINARIZE, np.float32), POST) == 0.0  # `>`, not `>=`
    assert (
        text_area_fraction(
            np.full((8, 8), np.nextafter(np.float32(BINARIZE), np.float32(1)), np.float32), POST
        )
        == 1.0
    )


def test_t008b_boxes_mode_covers_the_union_of_the_unclipped_boxes() -> None:
    post = _replace(area_mode="boxes", unclip_ratio=1e-6)  # (almost) no growth: the box is the block
    m = _block((32, 64), y=8, x=10, h=8, w=16)
    assert text_area_fraction(m, post) == pytest.approx(8 * 16 / (32 * 64))
    grown = text_area_fraction(m, _replace(area_mode="boxes", unclip_ratio=1.5))
    assert grown > 8 * 16 / (32 * 64)  # the DB unclip makes the box larger than the shrunk text kernel


def test_t008b_the_unclip_distance_is_area_times_ratio_over_perimeter() -> None:
    m = _block((32, 64), y=8, x=10, h=8, w=16)
    # the contour of the block spans 15 x 7 pixel centres: the DB distance is 105 * 1.0 / 44 = 2.39 px on every side,
    # so the filled box is about 20 x 11 pixels; a distance of twice that (a perimeter taken as half) gives 25 x 17
    pixels = text_area_fraction(m, _replace(area_mode="boxes", unclip_ratio=1.0)) * 32 * 64
    assert 200 <= pixels <= 245


def test_t008b_overlapping_grown_boxes_are_counted_once() -> None:
    post = _replace(area_mode="boxes", unclip_ratio=2.0)
    a = _block((48, 48), y=10, x=10, h=6, w=6)
    b = _block((48, 48), y=10, x=19, h=6, w=6)  # a gap of 3 px: the grown boxes (about 4.5 px each side) meet
    fa, fb, both = (text_area_fraction(m, post) for m in (a, b, np.maximum(a, b)))
    assert max(fa, fb) < both < fa + fb  # a union, not a sum


def test_t008b_a_box_below_box_thresh_or_min_box_side_is_dropped() -> None:
    faint = _block((32, 32), y=8, x=8, h=8, w=8, value=0.4)  # above binarize 0.3, below box_thresh 0.5
    post = _replace(area_mode="boxes", binarize_thresh=0.3, box_thresh=0.5)
    assert text_area_fraction(faint, post) == 0.0
    assert text_area_fraction(faint, _replace(area_mode="boxes", binarize_thresh=0.3, box_thresh=0.35)) > 0.0
    thin = _block((32, 32), y=8, x=4, h=1, w=20)  # one pixel high: the contour's short side is 0
    assert text_area_fraction(thin, _replace(area_mode="boxes")) == 0.0
    sides = _block((32, 32), y=8, x=4, h=3, w=20)  # a short side of 2 (pixel centres): below min_box_side 3
    assert text_area_fraction(sides, _replace(area_mode="boxes", min_box_side=3)) == 0.0
    assert text_area_fraction(sides, _replace(area_mode="boxes", min_box_side=2)) > 0.0


def test_t008b_max_candidates_bounds_the_number_of_boxes() -> None:
    m = np.zeros((40, 40), np.float32)
    for k in range(3):
        m[4 + 12 * k : 10 + 12 * k, 4:10] = 1.0
    post = _replace(area_mode="boxes", unclip_ratio=1e-6)
    assert text_area_fraction(
        m, _replace(area_mode="boxes", unclip_ratio=1e-6, max_candidates=3)
    ) == pytest.approx(3 * 6 * 6 / 1600)
    one = text_area_fraction(m, _replace(area_mode="boxes", unclip_ratio=1e-6, max_candidates=1))
    assert 0 < one < text_area_fraction(m, post)


def test_t008b_a_full_or_empty_map_gives_the_extremes_in_both_modes() -> None:
    boxes = _replace(area_mode="boxes")
    assert text_area_fraction(np.zeros((16, 16), np.float32), boxes) == 0.0
    assert text_area_fraction(np.ones((16, 16), np.float32), boxes) == 1.0


def test_t008b_a_non_finite_map_is_nan_and_a_wrong_shape_is_refused() -> None:
    bad = np.ones((8, 8), np.float32)
    bad[2, 2] = np.nan
    assert np.isnan(text_area_fraction(bad, POST)) and np.isnan(
        text_area_fraction(bad, _replace(area_mode="boxes"))
    )
    for wrong in (np.ones((2, 8, 8), np.float32), np.ones((0, 8), np.float32)):
        with pytest.raises(ModelContractError, match="must be"):
            text_area_fraction(wrong, POST)


_MAPS = hnp.arrays(
    np.float32,
    st.tuples(st.integers(1, 24), st.integers(1, 24)),
    elements=st.floats(0.0, 1.0, width=32),
)


@given(m=_MAPS, mode=st.sampled_from(["map", "boxes"]), thresh=st.floats(0.05, 0.95))
def test_t008b_the_fraction_lies_in_the_unit_interval(m: np.ndarray, mode: str, thresh: float) -> None:
    value = text_area_fraction(m, _replace(area_mode=mode, binarize_thresh=thresh))
    assert 0.0 <= value <= 1.0


@given(m=_MAPS, y=st.integers(0, 23), x=st.integers(0, 23), thresh=st.floats(0.05, 0.95))
def test_t008b_raising_a_pixel_never_lowers_the_map_fraction(
    m: np.ndarray, y: int, x: int, thresh: float
) -> None:
    post = _replace(binarize_thresh=thresh)
    raised = m.copy()
    raised[y % m.shape[0], x % m.shape[1]] = 1.0
    assert text_area_fraction(raised, post) >= text_area_fraction(m, post)


@pytest.fixture(scope="module")
def mean_adapter(tmp_path_factory: pytest.TempPathFactory) -> OnnxTextDetectorAdapter:
    return _load(_write_model(tmp_path_factory.mktemp("graph") / "m.onnx"))


@given(
    maps=st.lists(
        hnp.arrays(
            np.float32, st.sampled_from([(8, 8), (8, 16), (16, 8)]), elements=st.floats(0.0, 1.0, width=32)
        ),
        min_size=1,
        max_size=5,
    ),
    seed=st.integers(0, 1000),
)
def test_t008b_the_answer_does_not_depend_on_the_order_of_the_batch(
    mean_adapter: OnnxTextDetectorAdapter, maps: list[np.ndarray], seed: int
) -> None:
    batch = [_gray(m) for m in maps]
    order = np.random.default_rng(seed).permutation(len(batch))
    straight = mean_adapter.run(batch).ravel()
    shuffled = mean_adapter.run([batch[i] for i in order]).ravel()
    assert np.array_equal(shuffled, straight[order])
