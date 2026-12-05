"""T-008b: the head `text_area_ratio` of the S2 pass (adapter `onnx_text_detector`) with the labelled doubles of the model
interface: settings (override and refusal of every new key), the stage hash, the `multiple_of` resize, the BGR channel
order, the score row, and the pass end to end. Every model here is a TEST DOUBLE (`gp_doubles.DoubleAdapter`): nothing in
this file is evidence about the real detector (that is `test_t008b_text_adapter.py`).

Platform note (Linux and Python 3.11): thread workers, no spawn, signal or temp behaviour; pure numpy, Pillow, pyarrow."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from checkout_guard import refuse_checkout_target
from curation.decode import read_current_rows, read_thumbnail
from curation.gpu_pass import GpuPassConfigError, GpuPassSettings, read_tables, stage_hash_of
from curation.gpu_pass import tables as T
from curation.gpu_pass.preprocess import decode_thumbnail, multiple_of_size, prepare
from curation.gpu_pass.settings import InputSpec, OnnxOptions, PostprocessSpec, SlotSpec
from curation.gpu_pass.shard import _score_rows  # noqa: PLC2701 - the pure helper is unit-tested
from curation.profile.sentinels import Sentinel
from gp_doubles import FaultPlan, reset_counters
from gp_helpers import MODELS_DIR, build_decoded, deleted, gp_values, run_pass, write_model_files

TXT = "textdet-test"
HEAD = "gpu_pass.heads.text_area_ratio"
MODEL = f"models.{TXT}"
# test-only values, each different from the example profile's so that an override test is non-default
INPUT: dict[str, Any] = {
    "resize": "multiple_of",
    "size": None,
    "resample": "BILINEAR",
    "mean": [0.5, 0.5, 0.5],
    "std": [0.25, 0.25, 0.25],
    "multiple_of": 16,
    "limit_side_len": 64,
    "limit_type": "max",
    "max_side_limit": 128,
    "channel_order": "bgr",
}


def _entry(root: Path) -> dict[str, Any]:
    data = b"text detector weights"
    refuse_checkout_target(root)  # T-012e: never the repository's own `models/`
    path = root / MODELS_DIR / TXT / "weights.bin"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {
        "adapter": "onnx_text_detector",
        "source": "huggingface",
        "path": None,
        "repository": f"repo/{TXT}",
        "revision": "rev-a",
        "files": [
            {"path": "weights.bin", "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        ],
        "precision": "fp32",
        "batch_size": 3,
        "vram_gb": 0.0,
        "input": dict(INPUT),
        "onnx": {"provider": "cpu", "intra_op_threads": 2, "inter_op_threads": 1},
        "postprocess": {
            "binarize_thresh": 0.3,
            "box_thresh": 0.5,
            "unclip_ratio": 1.5,
            "min_box_side": 2,
            "max_candidates": 100,
            "area_mode": "map",
        },
    }


def _values(root: Path, **overrides: Any) -> dict[str, Any]:
    registry = write_model_files(root)
    registry[TXT] = _entry(root)
    return gp_values(root, models=registry, **{HEAD: {"enabled": True, "model": TXT}, **overrides})


def _settings(root: Path, **overrides: Any) -> GpuPassSettings:
    return GpuPassSettings.from_values(_values(root, **overrides))


def _slot(s: GpuPassSettings) -> SlotSpec:
    return next(x for x in s.slots if x.slot == "text_area_ratio")


def _input(s: GpuPassSettings) -> InputSpec:
    return _slot(s).model.input


def _onnx(s: GpuPassSettings) -> OnnxOptions:
    options = _slot(s).model.onnx
    assert options is not None
    return options


def _post(s: GpuPassSettings) -> PostprocessSpec:
    post = _slot(s).model.postprocess
    assert post is not None
    return post


# ---- settings: one accepted non-default value and one refusal per new key --------------------------------------
OVERRIDES: list[Any] = [
    (f"{HEAD}.enabled", False, lambda s: [x.slot for x in s.slots], None),
    (f"{MODEL}.input.multiple_of", 32, lambda s: _input(s).multiple_of, 32),
    (f"{MODEL}.input.limit_side_len", 96, lambda s: _input(s).limit_side_len, 96),
    (f"{MODEL}.input.limit_type", "min", lambda s: _input(s).limit_type, "min"),
    (f"{MODEL}.input.limit_type", "resize_long", lambda s: _input(s).limit_type, "resize_long"),
    (f"{MODEL}.input.max_side_limit", 256, lambda s: _input(s).max_side_limit, 256),
    (f"{MODEL}.input.channel_order", "rgb", lambda s: _input(s).channel_order, "rgb"),
    (f"{MODEL}.input.mean", [0.1, 0.2, 0.3], lambda s: _input(s).mean, (0.1, 0.2, 0.3)),
    (f"{MODEL}.postprocess.binarize_thresh", 0.6, lambda s: _post(s).binarize_thresh, 0.6),
    (f"{MODEL}.postprocess.box_thresh", 0, lambda s: _post(s).box_thresh, 0.0),
    (f"{MODEL}.postprocess.unclip_ratio", 2.5, lambda s: _post(s).unclip_ratio, 2.5),
    (f"{MODEL}.postprocess.min_box_side", 5, lambda s: _post(s).min_box_side, 5.0),
    (f"{MODEL}.postprocess.max_candidates", 7, lambda s: _post(s).max_candidates, 7),
    (f"{MODEL}.postprocess.area_mode", "boxes", lambda s: _post(s).area_mode, "boxes"),
    (f"{MODEL}.onnx.intra_op_threads", 5, lambda s: _onnx(s).intra_op_threads, 5),
    (f"{MODEL}.onnx.provider", "cuda", lambda s: _onnx(s).provider, "cuda"),
]


@pytest.mark.parametrize(("path", "value", "get", "want"), OVERRIDES)
def test_t008b_a_non_default_value_reaches_the_settings(
    root: Path, path: str, value: Any, get: Callable[[GpuPassSettings], Any], want: Any
) -> None:
    extra = {f"{MODEL}.vram_gb": 1.0} if path.endswith("onnx.provider") else {}  # cuda holds VRAM
    s = _settings(root, **{**extra, path: value})
    if path == f"{HEAD}.enabled":
        assert "text_area_ratio" not in get(s)  # off: the slot and its model are gone
        assert TXT not in [m.model_id for m in s.models()]
        return
    assert get(s) == want


def test_t008b_the_slot_names_the_text_model_and_writes_after_the_watermark_head(root: Path) -> None:
    s = _settings(root)
    order = [x.slot for x in s.slots]
    assert order.index("watermark_p") < order.index("text_area_ratio")
    assert _slot(s).model.model_id == TXT and _slot(s).model.adapter == "onnx_text_detector"
    assert _input(s).resize == "multiple_of" and _input(s).size is None


def _refusal(path: str, value: Any, text: str) -> Any:
    return pytest.param(path, value, text, id=f"{path}={value!r}"[:90])


REFUSALS = [
    _refusal(f"{HEAD}.enabled", "yes", "enabled must be true or false"),
    _refusal(f"{HEAD}.model", "ghost", "'ghost' is not a key of models"),
    _refusal(f"{HEAD}.model", "freepik-nsfw", "the slot text_area_ratio needs 'onnx_text_detector'"),
    _refusal(f"{MODEL}.input.multiple_of", 0, "input.multiple_of must be an integer >= 1"),
    _refusal(f"{MODEL}.input.limit_side_len", 0, "input.limit_side_len must be an integer >= 1"),
    _refusal(f"{MODEL}.input.limit_type", "longest", "input.limit_type must be one of max, min, resize_long"),
    _refusal(f"{MODEL}.input.max_side_limit", 0, "input.max_side_limit must be an integer >= 1"),
    _refusal(f"{MODEL}.input.max_side_limit", 8, "multiple_of must not exceed"),
    _refusal(f"{MODEL}.input.channel_order", "gbr", "input.channel_order must be one of rgb, bgr"),
    _refusal(f"{MODEL}.input.size", 64, "size must be null when resize is multiple_of"),
    _refusal(f"{MODEL}.input.mean", None, "needs a mean and std"),
    _refusal(f"{MODEL}.input.std", None, "needs a mean and std"),
    _refusal(
        f"{MODEL}.input",
        {**INPUT, "resize": "pad", "size": 64},
        "resize multiple_of is the resize of the adapter onnx_text_detector",
    ),
    _refusal(f"{MODEL}.input.multiple_of", "fit_from_bench", "must be an integer >= 1"),
    _refusal(f"{MODEL}.postprocess", {}, "binarize_thresh is missing"),
    _refusal(f"{MODEL}.postprocess.binarize_thresh", 1.0, "binarize_thresh must be below 1"),
    _refusal(f"{MODEL}.postprocess.binarize_thresh", 0, "binarize_thresh must be > 0"),
    _refusal(f"{MODEL}.postprocess.binarize_thresh", "fit_from_gt", "must be a number"),
    _refusal(f"{MODEL}.postprocess.binarize_thresh", Sentinel("fit_from_gt"), "still holds the sentinel"),
    _refusal(f"{MODEL}.postprocess.area_mode", Sentinel("pin_required"), "still holds the sentinel"),
    _refusal(f"{MODEL}.postprocess.box_thresh", 1.5, "box_thresh must be in"),
    _refusal(f"{MODEL}.postprocess.box_thresh", -0.1, "box_thresh must be >= 0"),
    _refusal(f"{MODEL}.postprocess.unclip_ratio", 0, "unclip_ratio must be > 0"),
    _refusal(f"{MODEL}.postprocess.min_box_side", 0, "min_box_side must be > 0"),
    _refusal(f"{MODEL}.postprocess.max_candidates", 0, "max_candidates must be an integer >= 1"),
    _refusal(f"{MODEL}.postprocess.area_mode", "poly", "area_mode must be one of map, boxes"),
    _refusal(f"{MODEL}.postprocess.ghost", 1, "ghost is not a key of the post-processing"),
    _refusal(f"{MODEL}.precision", "fp16", "precision must be fp32 for the adapter onnx_text_detector"),
    _refusal(f"{MODEL}.onnx.provider", "tpu", "onnx.provider must be one of cpu, cuda"),
]


@pytest.mark.parametrize(("path", "value", "text"), REFUSALS)
def test_t008b_an_invalid_value_is_refused_naming_the_key(
    root: Path, path: str, value: Any, text: str
) -> None:
    with pytest.raises(GpuPassConfigError, match=text):
        _settings(root, **{path: value})


@pytest.mark.parametrize(
    ("dotted", "text"),
    [
        (HEAD, "text_area_ratio is missing"),
        (f"{HEAD}.model", "model is missing"),
        (f"{MODEL}.postprocess", "postprocess is required by the adapter onnx_text_detector"),
        (f"{MODEL}.postprocess.binarize_thresh", "binarize_thresh is missing"),
        (f"{MODEL}.postprocess.box_thresh", "box_thresh is missing"),
        (f"{MODEL}.postprocess.unclip_ratio", "unclip_ratio is missing"),
        (f"{MODEL}.postprocess.min_box_side", "min_box_side is missing"),
        (f"{MODEL}.postprocess.max_candidates", "max_candidates is missing"),
        (f"{MODEL}.postprocess.area_mode", "area_mode is missing"),
        (f"{MODEL}.input.multiple_of", "input.multiple_of is missing"),
        (f"{MODEL}.input.limit_side_len", "input.limit_side_len is missing"),
        (f"{MODEL}.input.limit_type", "input.limit_type is missing"),
        (f"{MODEL}.input.max_side_limit", "input.max_side_limit is missing"),
        (f"{MODEL}.input.channel_order", "input.channel_order is missing"),
        (f"{MODEL}.onnx", "onnx is required by the adapters"),
    ],
)
def test_t008b_a_missing_key_is_refused(root: Path, dotted: str, text: str) -> None:
    with pytest.raises(GpuPassConfigError, match=text):
        GpuPassSettings.from_values(deleted(_values(root), dotted))


def test_t008b_the_text_blocks_belong_to_the_text_detector_adapter_only(root: Path) -> None:
    for key, value, text in (
        ("postprocess", _entry(root)["postprocess"], "postprocess is required by the adapter"),
    ):
        values = _values(root)
        values["models"]["freepik-nsfw"][key] = value
        with pytest.raises(GpuPassConfigError, match=text):
            GpuPassSettings.from_values(values)
    for key, value in (
        ("multiple_of", 32),
        ("limit_side_len", 64),
        ("limit_type", "max"),
        ("max_side_limit", 128),
        ("channel_order", "bgr"),
    ):
        values = _values(root)
        values["models"]["freepik-nsfw"]["input"][key] = value
        with pytest.raises(GpuPassConfigError, match=f"input.{key} is refused by the adapter"):
            GpuPassSettings.from_values(values)
    values = _values(root)
    values["models"]["freepik-nsfw"]["input"]["resize"] = "multiple_of"
    values["models"]["freepik-nsfw"]["input"]["size"] = None
    with pytest.raises(
        GpuPassConfigError, match="multiple_of is the resize of the adapter onnx_text_detector"
    ):
        GpuPassSettings.from_values(values)


def test_t008b_one_file_only_and_zero_vram_only_on_the_cpu_provider(root: Path) -> None:
    values = _values(root)
    values["models"][TXT]["files"].append({"path": "b.bin", "size_bytes": 1, "sha256": "0" * 64})
    with pytest.raises(GpuPassConfigError, match="exactly one file for the adapter onnx_text_detector"):
        GpuPassSettings.from_values(values)
    assert _slot(_settings(root)).model.vram_gb == 0.0  # the cpu provider: accepted
    with pytest.raises(GpuPassConfigError, match=r"vram_gb must be > 0"):
        _settings(root, **{f"{MODEL}.onnx.provider": "cuda"})
    s = _settings(root, **{f"{MODEL}.onnx.provider": "cuda", f"{MODEL}.vram_gb": 0.5})
    assert _onnx(s).provider == "cuda"


# ---- stage hash ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("path", "value", "changes"),
    [
        (f"{HEAD}.enabled", False, True),  # enabling or disabling the head changes the S2 hash
        (f"{MODEL}.revision", "rev-b", True),  # re-pinning the model
        (f"{MODEL}.files[0].sha256", "1" * 64, True),
        (f"{MODEL}.files[0].size_bytes", 99, True),
        (f"{MODEL}.repository", "repo/other", True),
        (f"{MODEL}.postprocess.binarize_thresh", 0.6, True),
        (f"{MODEL}.postprocess.box_thresh", 0.9, True),
        (f"{MODEL}.postprocess.unclip_ratio", 2.5, True),
        (f"{MODEL}.postprocess.min_box_side", 5, True),
        (f"{MODEL}.postprocess.max_candidates", 7, True),
        (f"{MODEL}.postprocess.area_mode", "boxes", True),
        (f"{MODEL}.input.multiple_of", 32, True),
        (f"{MODEL}.input.limit_side_len", 96, True),
        (f"{MODEL}.input.limit_type", "min", True),
        (f"{MODEL}.input.max_side_limit", 256, True),
        (f"{MODEL}.input.channel_order", "rgb", True),
        (f"{MODEL}.input.mean", [0.1, 0.2, 0.3], True),
        (f"{MODEL}.input.resample", "BICUBIC", True),
        (f"{MODEL}.onnx.provider", "cuda", True),  # (needs a working set above 0 as well)
        (f"{MODEL}.onnx.intra_op_threads", 9, False),  # a resource, not a result
        (f"{MODEL}.batch_size", 5, False),
    ],
)
def test_t008b_the_stage_hash_follows_what_changes_a_result(
    root: Path, path: str, value: Any, changes: bool
) -> None:
    extra = {f"{MODEL}.vram_gb": 1.0} if path.endswith("provider") else {}
    base = stage_hash_of(_settings(root, **extra), {"numpy": "x"})
    other = stage_hash_of(_settings(root, **{**extra, path: value}), {"numpy": "x"})
    assert (base != other) is changes


def test_t008b_switching_to_another_text_model_changes_the_stage_hash(root: Path) -> None:
    values = _values(root)
    values["models"]["textdet-two"] = {**_entry(root), "revision": "rev-two"}
    base = stage_hash_of(GpuPassSettings.from_values(values), {"numpy": "x"})
    values["gpu_pass"]["heads"]["text_area_ratio"]["model"] = "textdet-two"
    assert stage_hash_of(GpuPassSettings.from_values(values), {"numpy": "x"}) != base


def test_t008b_the_hash_of_the_other_slots_does_not_know_the_text_detector(root: Path) -> None:
    off = _settings(root, **{HEAD: {"enabled": False}})
    view = off.hash_view()
    assert "text_area_ratio" not in view["slots"]
    assert all("postprocess" not in v["identity"] for v in view["slots"].values())
    assert all("multiple_of" not in v["identity"]["input"] for v in view["slots"].values())
    on = _settings(root).hash_view()["slots"]["text_area_ratio"]["identity"]
    assert on["postprocess"]["area_mode"] == "map" and on["input"]["channel_order"] == "bgr"


def test_t008b_the_libraries_of_the_adapter_are_hashed(root: Path) -> None:
    from curation.gpu_pass.stagehash import library_versions

    names = set(library_versions(_settings(root)))
    assert {"onnxruntime", "onnxruntime-gpu", "opencv-python-headless"} <= names
    assert "opencv-python-headless" not in set(
        library_versions(_settings(root, **{HEAD: {"enabled": False}}))
    )


# ---- the resize, the channel order ----------------------------------------------------------------------------------
def _spec(**kw: Any) -> InputSpec:
    base: dict[str, Any] = {
        "resize": "multiple_of",
        "size": None,
        "resample": "BILINEAR",
        "mean": (0.0, 0.0, 0.0),
        "std": (1.0, 1.0, 1.0),
        "multiple_of": 32,
        "limit_side_len": 960,
        "limit_type": "max",
        "max_side_limit": 4000,
        "channel_order": "rgb",
    }
    return InputSpec(**{**base, **kw})


@pytest.mark.parametrize(
    ("size", "kw", "want"),
    [
        ((640, 480), {}, (640, 480)),  # multiples already; `max` leaves a smaller image alone
        ((645, 470), {}, (640, 480)),  # each side to the nearest multiple of 32
        ((100, 40), {}, (96, 32)),
        ((3, 3), {}, (32, 32)),  # at least one multiple
        ((1920, 1080), {}, (960, 544)),  # `max`: the long side is limited to 960, ratio 0.5
        ((200, 100), {"limit_type": "min", "limit_side_len": 320}, (640, 320)),  # `min`: the short side grows
        ((600, 300), {"limit_type": "resize_long", "limit_side_len": 320}, (320, 160)),
        ((5000, 100), {"limit_side_len": 6000, "limit_type": "resize_long"}, (4000, 64)),  # capped
        ((48, 48), {"multiple_of": 16, "limit_side_len": 64}, (48, 48)),
        ((120, 120), {}, (128, 128)),  # 3.75 strides round up to 4 (a truncation would give 96)
        ((110, 110), {}, (96, 96)),  # 3.44 strides round down to 3
    ],
)
def test_t008b_multiple_of_size_follows_the_registry_rule(
    size: tuple[int, int], kw: dict[str, Any], want: tuple[int, int]
) -> None:
    assert multiple_of_size(size[0], size[1], _spec(**kw)) == want


@given(
    width=st.integers(1, 6000),
    height=st.integers(1, 6000),
    multiple=st.sampled_from([1, 8, 16, 32, 64]),
    side=st.integers(64, 2048),
    kind=st.sampled_from(["max", "min", "resize_long"]),
)
def test_t008b_every_side_is_a_positive_multiple_within_the_cap(
    width: int, height: int, multiple: int, side: int, kind: str
) -> None:
    cap = 3000
    w, h = multiple_of_size(
        width, height, _spec(multiple_of=multiple, limit_side_len=side, limit_type=kind, max_side_limit=cap)
    )
    assert w % multiple == 0 and h % multiple == 0 and w >= multiple and h >= multiple
    assert (
        max(w, h) <= cap + multiple
    )  # rounding to the nearest multiple may pass the cap by under one multiple


@given(width=st.integers(1, 4000), height=st.integers(1, 4000))
def test_t008b_a_max_limit_never_enlarges_beyond_rounding(width: int, height: int) -> None:
    w, h = multiple_of_size(width, height, _spec(limit_side_len=960))
    assert max(w, h) <= max(960, width + 16, height + 16)


def test_t008b_prepare_never_pads_and_follows_the_resize() -> None:
    img = Image.new("RGB", (100, 40), (10, 20, 30))
    arr = prepare(img, _spec())
    assert arr.shape == (3, 32, 96) and arr.dtype == np.float32
    assert np.allclose(arr[0], 10 / 255) and np.allclose(arr[2], 30 / 255)  # no padding colour anywhere


def test_t008b_the_channel_order_is_applied_before_the_normalisation() -> None:
    red = Image.new("RGB", (32, 32), (255, 0, 0))
    mean, std = (0.5, 0.25, 0.0), (1.0, 2.0, 4.0)
    rgb = prepare(red, _spec(mean=mean, std=std, channel_order="rgb"))
    bgr = prepare(red, _spec(mean=mean, std=std, channel_order="bgr"))
    assert np.allclose(rgb[0], (1.0 - 0.5) / 1.0) and np.allclose(rgb[2], 0.0)
    # BGR: the red value sits in the last channel, and that channel takes the last mean and std
    assert np.allclose(bgr[0], (0.0 - 0.5) / 1.0) and np.allclose(bgr[2], (1.0 - 0.0) / 4.0)


def test_t008b_the_other_resize_modes_are_unchanged_by_the_new_fields() -> None:
    img = Image.new("RGB", (100, 40), (10, 20, 30))
    plain = InputSpec("squash", 16, "BILINEAR", None, None)
    assert prepare(img, plain).shape == (3, 16, 16)


# ---- the score row ------------------------------------------------------------------------------------------------
def test_t008b_the_score_row_is_the_fraction_and_a_non_finite_one_drops_it(root: Path) -> None:
    slot = _slot(_settings(root))
    rows = _score_rows(slot, np.asarray([0.25], np.float32), ("text_area_ratio",), "cid")
    assert rows is not None and len(rows) == 1
    assert (rows[0].signal, rows[0].value, rows[0].extra) == ("text_area_ratio", 0.25, None)
    assert rows[0].model_id == slot.model.model_ref
    assert _score_rows(slot, np.asarray([np.nan], np.float32), ("text_area_ratio",), "cid") is None


# ---- the pass end to end (thread workers, doubles) -------------------------------------------------------------
def _scores(store: Any, settings: GpuPassSettings) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for _, table in read_tables(store, settings, "main", T.SCORES_FILE):
        rows += table.to_pylist()
    return rows


def test_t008b_the_pass_writes_one_fraction_per_image(root: Path) -> None:
    reset_counters()
    store, _, _ = build_decoded(root, 6)
    settings = _settings(root)
    log = root / "events"
    log.mkdir()
    report = run_pass(store, settings, FaultPlan(str(log)))
    assert not report.failed
    feats = list(read_current_rows(store, "main", "features"))
    rows = [r for r in _scores(store, settings) if r["signal"] == "text_area_ratio"]
    assert len(rows) == len(feats)
    spec = _slot(settings).model
    for f in feats:
        _, data = read_thumbnail(store, f["thumb_shard"], f["thumb_offset"])
        want = float(np.clip(np.mean(prepare(decode_thumbnail(data), spec.input)), 0.0, 1.0))
        got = next(r for r in rows if r["content_id"] == f["content_id"])
        assert got["value"] == pytest.approx(want, abs=1e-6) and got["model_id"] == spec.model_ref
        assert 0.0 <= got["value"] <= 1.0 and got["extra"] is None
    assert {r["stage_hash"] for r in rows} == {stage_hash_of(settings)}


def test_t008b_a_disabled_head_writes_no_column_and_runs_no_model(root: Path) -> None:
    reset_counters()
    store, _, _ = build_decoded(root, 4)
    settings = _settings(root, **{HEAD: {"enabled": False}})
    log = root / "events"
    log.mkdir()
    assert not run_pass(store, settings, FaultPlan(str(log))).failed
    assert "text_area_ratio" not in {r["signal"] for r in _scores(store, settings)}
    assert stage_hash_of(settings) != stage_hash_of(_settings(root))


def test_t008b_a_non_finite_answer_marks_that_image_bad_output(root: Path) -> None:
    reset_counters()
    store, _, _ = build_decoded(root, 6)
    settings = _settings(root)
    log = root / "events"
    log.mkdir()
    assert not run_pass(store, settings, FaultPlan(str(log), nan_on_run=1, fail_model=TXT)).failed
    index: list[dict[str, Any]] = []
    for _, table in read_tables(store, settings, "main", T.INDEX_FILE):
        index += table.to_pylist()
    bad = [r for r in index if r["status"] == T.STATUS_BAD_OUTPUT]
    assert len(bad) == 1 and "text_area_ratio" in bad[0]["problem"]
    rows = [r for r in _scores(store, settings) if r["signal"] == "text_area_ratio"]
    assert len(rows) == 5 and bad[0]["content_id"] not in {r["content_id"] for r in rows}
