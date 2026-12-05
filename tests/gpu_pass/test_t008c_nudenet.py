"""T-008c: the detector slot `nudenet` of the S2 pass with the labelled doubles of the model interface.

Settings (override and refusal of every new key), the stage hash, the class-mapping check, the per-level scores written
to `scores.parquet`, the gate `run_on.mode: nsfw_level_at_least` and the failure path of a non-finite answer. Every
model here is a TEST DOUBLE (`gp_doubles.DoubleAdapter`): nothing in this file is evidence about a real model.

Platform note (Linux and Python 3.11): thread workers, no spawn, signal or temp behaviour; pure numpy and pyarrow."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from checkout_guard import refuse_checkout_target
from curation.decode import read_current_rows, read_thumbnail
from curation.gpu_pass import GpuPassConfigError, GpuPassSettings, read_tables, stage_hash_of
from curation.gpu_pass import tables as T
from curation.gpu_pass.errors import ModelContractError
from curation.gpu_pass.preprocess import decode_thumbnail, prepare
from curation.gpu_pass.settings import DetectorHead, OnnxOptions, SlotSpec
from curation.gpu_pass.shard import (  # noqa: PLC2701 - the pure helpers are unit-tested
    _check_detector_classes,
    _gate_passes,
    _score_rows,
    nsfw_level_value,
)
from curation.profile.sentinels import Sentinel
from gp_doubles import (
    DETECTOR_LABELS,
    NSFW_LABELS,
    DoubleAdapter,
    FaultPlan,
    detector_scores_of,
    probs_of,
    reset_counters,
)
from gp_helpers import MODELS_DIR, build_decoded, deleted, gp_values, run_pass, write_model_files

DET = "nudenet-test"
LEVELS = {
    "COVER_A": "suggestive",
    "COVER_B": "suggestive",
    "EXPOSED_A": "explicit",
    "EXPOSED_B": "explicit",
    "FACE": "ignore",
}
assert tuple(LEVELS) == DETECTOR_LABELS  # the mapping names exactly the double's classes, in its order


def _entry(root: Path) -> dict[str, Any]:
    data = b"detector weights"
    refuse_checkout_target(root)  # T-012e: never the repository's own `models/`
    path = root / MODELS_DIR / DET / "weights.bin"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {
        "adapter": "onnx_detector",
        "source": "huggingface",
        "path": None,
        "repository": f"repo/{DET}",
        "revision": "rev-a",
        "files": [
            {"path": "weights.bin", "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        ],
        "precision": "fp32",
        "batch_size": 3,
        "vram_gb": 0.0,
        "input": {"resize": "pad", "size": 16, "resample": "BILINEAR", "mean": None, "std": None},
        "onnx": {"provider": "cpu", "intra_op_threads": 2, "inter_op_threads": 1},
    }


def _values(root: Path, **overrides: Any) -> dict[str, Any]:
    registry = write_model_files(root)
    registry[DET] = _entry(root)
    head = {
        "enabled": True,
        "model": DET,
        "class_levels": dict(LEVELS),
        "run_on": {"mode": "all", "min_nsfw_level": None},
    }
    return gp_values(root, models=registry, **{"gpu_pass.heads.nudenet": head, **overrides})


def _settings(root: Path, **overrides: Any) -> GpuPassSettings:
    return GpuPassSettings.from_values(_values(root, **overrides))


def _slot(s: GpuPassSettings) -> SlotSpec:
    return next(x for x in s.slots if x.slot == "nudenet")


def _det(s: GpuPassSettings) -> DetectorHead:
    detector = _slot(s).detector
    assert detector is not None
    return detector


def _onnx(s: GpuPassSettings) -> OnnxOptions:
    options = _slot(s).model.onnx
    assert options is not None
    return options


# ---- settings: one accepted non-default value and one refusal per new key ---------------------------------------
OVERRIDES: list[Any] = [
    ("models.nudenet-test.onnx.provider", "cuda", lambda s: _onnx(s).provider, "cuda"),
    ("models.nudenet-test.onnx.intra_op_threads", 7, lambda s: _onnx(s).intra_op_threads, 7),
    ("models.nudenet-test.onnx.inter_op_threads", 3, lambda s: _onnx(s).inter_op_threads, 3),
    ("models.nudenet-test.input.size", 32, lambda s: _slot(s).model.input.size, 32),
    ("models.nudenet-test.input.resize", "squash", lambda s: _slot(s).model.input.resize, "squash"),
    ("models.nudenet-test.vram_gb", 0.5, lambda s: _slot(s).model.vram_gb, 0.5),
    (
        "gpu_pass.heads.nudenet.class_levels",
        {**LEVELS, "FACE": "suggestive", "COVER_B": "explicit"},
        lambda s: _det(s).level_of(),
        {**LEVELS, "FACE": "suggestive", "COVER_B": "explicit"},
    ),
    (
        "gpu_pass.heads.nudenet.run_on",
        {"mode": "nsfw_level_at_least", "min_nsfw_level": 1.5},
        lambda s: (_det(s).run_mode, _det(s).min_nsfw_level),
        ("nsfw_level_at_least", 1.5),
    ),
    (
        "gpu_pass.heads.nudenet.run_on",
        {"mode": "nsfw_level_at_least", "min_nsfw_level": 0},
        lambda s: _det(s).min_nsfw_level,
        0.0,
    ),
    ("gpu_pass.heads.nudenet.enabled", False, lambda s: [x.slot for x in s.slots], None),
]


@pytest.mark.parametrize(("path", "value", "get", "want"), OVERRIDES)
def test_t008c_a_non_default_value_reaches_the_settings(
    root: Path, path: str, value: Any, get: Callable[[GpuPassSettings], Any], want: Any
) -> None:
    extra = {"models.nudenet-test.vram_gb": 1.0} if path.endswith("onnx.provider") else {}  # cuda holds VRAM
    s = _settings(root, **{**extra, path: value})
    if path.endswith("heads.nudenet.enabled"):
        assert "nudenet" not in get(s)  # off: the slot and its model are gone
        return
    assert get(s) == want


def test_t008c_the_slot_follows_nsfw_level_and_names_the_detector_model(root: Path) -> None:
    s = _settings(root)
    order = [x.slot for x in s.slots]
    assert (
        order.index("nsfw_level") < order.index("nudenet") == len(order) - 1
    )  # the gate reads nsfw_level first
    assert _slot(s).model.model_id == DET and _det(s).run_mode == "all"
    assert [m.model_id for m in s.models()][-1] == DET


def _refusal(path: str, value: Any, text: str) -> Any:
    return pytest.param(path, value, text, id=f"{path}={value!r}"[:90])


REFUSALS = [
    _refusal("gpu_pass.heads.nudenet.enabled", "yes", "enabled must be true or false"),
    _refusal("gpu_pass.heads.nudenet.model", "ghost", "'ghost' is not a key of models"),
    _refusal("gpu_pass.heads.nudenet.model", "freepik-nsfw", "the slot nudenet needs 'onnx_detector'"),
    _refusal("gpu_pass.heads.nudenet.class_levels", {}, "class_levels must be a non-empty mapping"),
    _refusal("gpu_pass.heads.nudenet.class_levels", ["FACE"], "class_levels must be a non-empty mapping"),
    _refusal(
        "gpu_pass.heads.nudenet.class_levels",
        {"FACE": "high", **{"A": "explicit"}},
        "class_levels.FACE must be one of",
    ),
    _refusal("gpu_pass.heads.nudenet.class_levels", {"FACE": "ignore"}, "maps no class to explicit"),
    _refusal("gpu_pass.heads.nudenet.class_levels", {"": "explicit"}, "not a class name"),
    _refusal("gpu_pass.heads.nudenet.run_on.mode", "sometimes", "run_on.mode must be one of"),
    _refusal(
        "gpu_pass.heads.nudenet.run_on",
        {"mode": "all", "min_nsfw_level": 1.0},
        "must be null when mode is all",
    ),
    _refusal(
        "gpu_pass.heads.nudenet.run_on",
        {"mode": "all", "min_nsfw_level": Sentinel("fit_from_gt")},
        "must be null when mode is all",
    ),
    _refusal(
        "gpu_pass.heads.nudenet.run_on",
        {"mode": "nsfw_level_at_least", "min_nsfw_level": None},
        "min_nsfw_level must not be null",
    ),
    _refusal(
        "gpu_pass.heads.nudenet.run_on",
        {"mode": "nsfw_level_at_least", "min_nsfw_level": -1},
        "min_nsfw_level must be >= 0",
    ),
    _refusal(
        "gpu_pass.heads.nudenet.run_on",
        {"mode": "nsfw_level_at_least", "min_nsfw_level": True},
        "min_nsfw_level must be a number",
    ),
    _refusal(
        "gpu_pass.heads.nudenet.run_on",
        {"mode": "nsfw_level_at_least", "min_nsfw_level": Sentinel("fit_from_gt")},
        "still holds the sentinel 'fit_from_gt'",
    ),
    _refusal("gpu_pass.heads.nudenet.run_on", {"mode": "nsfw_level_at_least"}, "min_nsfw_level is missing"),
    _refusal("models.nudenet-test.onnx", {"provider": "cpu"}, "intra_op_threads is missing"),
    _refusal("models.nudenet-test.onnx.provider", "tpu", "onnx.provider must be one of cpu, cuda"),
    _refusal("models.nudenet-test.onnx.intra_op_threads", 0, "intra_op_threads must be an integer >= 1"),
    _refusal("models.nudenet-test.precision", "fp16", "precision must be fp32"),
    _refusal(
        "models.nudenet-test.input.mean", [0.5, 0.5, 0.5], "needs resize squash or pad and null mean and std"
    ),
    _refusal(
        "models.nudenet-test.input.std", [0.5, 0.5, 0.5], "needs resize squash or pad and null mean and std"
    ),
    _refusal(
        "models.nudenet-test.input",
        {"resize": "none", "size": None, "resample": "BILINEAR", "mean": None, "std": None},
        "needs resize squash or pad",
    ),
    _refusal(
        "models.nudenet-test.input",
        {"resize": "short_side", "size": 16, "resample": "BILINEAR", "mean": None, "std": None},
        "needs resize squash or pad",
    ),
]


@pytest.mark.parametrize(("path", "value", "text"), REFUSALS)
def test_t008c_an_invalid_value_is_refused_naming_the_key(
    root: Path, path: str, value: Any, text: str
) -> None:
    with pytest.raises(GpuPassConfigError, match=text):
        _settings(root, **{path: value})


@pytest.mark.parametrize(
    ("dotted", "text"),
    [
        ("gpu_pass.heads.nudenet.class_levels", "class_levels is missing"),
        ("gpu_pass.heads.nudenet.run_on", "run_on is missing"),
        ("gpu_pass.heads.nudenet.model", "model is missing"),
        ("models.nudenet-test.onnx.provider", "onnx.provider is missing"),
        ("models.nudenet-test.onnx.intra_op_threads", "intra_op_threads is missing"),
    ],
)
def test_t008c_a_missing_key_is_refused(root: Path, dotted: str, text: str) -> None:
    with pytest.raises(GpuPassConfigError, match=text):
        GpuPassSettings.from_values(deleted(_values(root), dotted))


def test_t008c_the_onnx_block_belongs_to_the_detector_adapter_only(root: Path) -> None:
    values = _values(root)
    values["models"]["freepik-nsfw"]["onnx"] = {
        "provider": "cpu",
        "intra_op_threads": 1,
        "inter_op_threads": 1,
    }
    with pytest.raises(
        GpuPassConfigError,
        match="onnx is required by the adapters onnx_detector, onnx_text_detector and refused",
    ):
        GpuPassSettings.from_values(values)
    values = _values(root)
    del values["models"][DET]["onnx"]
    with pytest.raises(GpuPassConfigError, match="onnx is required by the adapters onnx_detector"):
        GpuPassSettings.from_values(values)


def test_t008c_one_file_only_and_zero_vram_only_on_the_cpu_provider(root: Path) -> None:
    values = _values(root)
    values["models"][DET]["files"].append({"path": "b.bin", "size_bytes": 1, "sha256": "0" * 64})
    with pytest.raises(GpuPassConfigError, match="exactly one file"):
        GpuPassSettings.from_values(values)
    assert _slot(_settings(root)).model.vram_gb == 0.0  # the cpu provider: accepted
    with pytest.raises(GpuPassConfigError, match=r"vram_gb must be > 0"):
        _settings(root, **{"models.nudenet-test.onnx.provider": "cuda"})


def test_t008c_a_cuda_provider_is_refused_on_compute_cpu(root: Path) -> None:
    with pytest.raises(GpuPassConfigError, match="onnx.provider is cuda but gpu_pass.compute is cpu"):
        _settings(
            root,
            **{
                "models.nudenet-test.onnx.provider": "cuda",
                "models.nudenet-test.vram_gb": 1,
                "gpu_pass.compute": "cpu",
            },
        )


def test_t008c_the_gate_needs_the_classifier_head(root: Path) -> None:
    gated = {"mode": "nsfw_level_at_least", "min_nsfw_level": 1.0}
    with pytest.raises(GpuPassConfigError, match="needs gpu_pass.heads.nsfw_level.enabled"):
        _settings(
            root, **{"gpu_pass.heads.nudenet.run_on": gated, "gpu_pass.heads.nsfw_level.enabled": False}
        )
    assert _det(_settings(root, **{"gpu_pass.heads.nudenet.run_on": gated})).min_nsfw_level == 1.0


def test_t008c_a_disabled_head_is_not_read(root: Path) -> None:
    s = _settings(root, **{"gpu_pass.heads.nudenet": {"enabled": False}})
    assert "nudenet" not in [x.slot for x in s.slots] and DET not in [m.model_id for m in s.models()]


# ---- stage hash ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("path", "value", "changes"),
    [
        ("gpu_pass.heads.nudenet.class_levels", {**LEVELS, "FACE": "suggestive"}, True),
        ("gpu_pass.heads.nudenet.run_on", {"mode": "nsfw_level_at_least", "min_nsfw_level": 1.0}, True),
        ("models.nudenet-test.onnx.provider", "cuda", True),  # (needs a working set above 0 as well)
        ("models.nudenet-test.input.size", 32, True),
        ("models.nudenet-test.onnx.intra_op_threads", 9, False),  # a resource, not a result
        ("models.nudenet-test.batch_size", 5, False),
    ],
)
def test_t008c_the_stage_hash_follows_what_changes_a_result(
    root: Path, path: str, value: Any, changes: bool
) -> None:
    extra = {"models.nudenet-test.vram_gb": 1.0} if path.endswith("provider") else {}
    base = stage_hash_of(_settings(root, **extra), {"numpy": "x"})
    other = stage_hash_of(_settings(root, **{**extra, path: value}), {"numpy": "x"})
    assert (base != other) is changes


def test_t008c_the_gate_cut_alone_changes_the_stage_hash(root: Path) -> None:
    """T-FUP-B (T-008c review F1): the cut moves with the mode in the other rows, so a hash that forgot `min_nsfw_level`
    passed; here the mode stays `nsfw_level_at_least` and only the cut changes (1.0 to 1.5)."""
    key = "gpu_pass.heads.nudenet.run_on"
    gated = _settings(root, **{key: {"mode": "nsfw_level_at_least", "min_nsfw_level": 1.0}})
    moved = _settings(root, **{key: {"mode": "nsfw_level_at_least", "min_nsfw_level": 1.5}})
    assert _det(gated).run_mode == _det(moved).run_mode == "nsfw_level_at_least"
    assert stage_hash_of(gated, {"numpy": "x"}) != stage_hash_of(moved, {"numpy": "x"})
    assert gated.hash_view()["slots"]["nudenet"]["detector"]["min_nsfw_level"] == 1.0


def test_t008c_the_hash_of_the_other_slots_does_not_know_the_detector(root: Path) -> None:
    off = _settings(root, **{"gpu_pass.heads.nudenet": {"enabled": False}})
    view = off.hash_view()
    assert "nudenet" not in view["slots"]
    assert all("onnx" not in v["identity"] and "detector" not in v for v in view["slots"].values())
    on = _settings(root).hash_view()["slots"]["nudenet"]
    assert on["identity"]["onnx"] == {"provider": "cpu"} and on["detector"]["run_mode"] == "all"


# ---- the class mapping is checked against the artifact's own list ----------------------------------------------
def _adapter(s: GpuPassSettings) -> DoubleAdapter:
    return DoubleAdapter(_slot(s).model, FaultPlan("unused"))


def test_t008c_the_mapping_must_name_exactly_the_artifacts_classes(root: Path) -> None:
    s = _settings(root)
    _check_detector_classes(_slot(s), _adapter(s))  # exact: accepted
    short = {k: v for k, v in LEVELS.items() if k != "FACE"}
    with pytest.raises(ModelContractError, match=r"not mapped \['FACE'\]"):
        _check_detector_classes(
            _slot(_settings(root, **{"gpu_pass.heads.nudenet.class_levels": short})), _adapter(s)
        )
    longer = {**LEVELS, "GHOST": "ignore"}
    with pytest.raises(ModelContractError, match=r"not in the file \['GHOST'\]"):
        _check_detector_classes(
            _slot(_settings(root, **{"gpu_pass.heads.nudenet.class_levels": longer})), _adapter(s)
        )
    nameless = _adapter(s)
    nameless.labels = None
    with pytest.raises(ModelContractError, match="no class names"):
        _check_detector_classes(_slot(s), nameless)


# ---- pure functions ---------------------------------------------------------------------------------------------
def test_t008c_the_gate_keeps_doubt_and_compares_with_greater_or_equal() -> None:
    row = np.asarray([0.0, 0.0, 1.0, 0.0], np.float32)  # level 2
    assert _gate_passes(row, 2.0) and _gate_passes(row, 1.5) and not _gate_passes(row, 2.5)
    assert _gate_passes(None, 3.0) and _gate_passes(np.asarray([np.nan, 0, 0, 0], np.float32), 3.0)
    assert nsfw_level_value(np.asarray([0.25, 0.25, 0.25, 0.25])) == pytest.approx(1.5)


def test_t008c_a_signal_exists_only_for_a_level_that_has_a_class(root: Path) -> None:
    only_explicit = {k: ("explicit" if v == "explicit" else "ignore") for k, v in LEVELS.items()}
    s = _settings(root, **{"gpu_pass.heads.nudenet.class_levels": only_explicit})
    rows = _score_rows(_slot(s), np.asarray([0.9, 0.8, 0.1, 0.2, 0.7], np.float32), DETECTOR_LABELS, "cid")
    assert rows is not None and [r.signal for r in rows] == ["nudenet_explicit"]
    assert rows[0].value == pytest.approx(0.2)


def test_t008c_a_non_finite_class_score_drops_the_slot_row(root: Path) -> None:
    s = _settings(root)
    bad = np.asarray([0.1, np.nan, 0.1, 0.1, 0.1], np.float32)
    assert _score_rows(_slot(s), bad, DETECTOR_LABELS, "cid") is None


_LEVEL_NAMES = st.sampled_from(("ignore", "suggestive", "explicit"))


@given(
    scores=st.lists(st.floats(0.0, 1.0, width=32), min_size=5, max_size=5),
    levels=st.lists(_LEVEL_NAMES, min_size=5, max_size=5).filter(lambda x: "explicit" in x),
)
def test_t008c_a_level_score_is_the_highest_class_score_of_that_level(
    tmp_path: Path, scores: list[float], levels: list[str]
) -> None:
    mapping = dict(zip(DETECTOR_LABELS, levels, strict=True))
    s = _settings(tmp_path, **{"gpu_pass.heads.nudenet.class_levels": mapping})
    row = np.asarray(scores, np.float32)
    rows = _score_rows(_slot(s), row, DETECTOR_LABELS, "cid")
    assert rows is not None
    got = {r.signal: r for r in rows}
    for level, signal in (("suggestive", "nudenet_suggestive"), ("explicit", "nudenet_explicit")):
        of_level = [float(v) for v, lv in zip(row, levels, strict=True) if lv == level]
        if of_level:
            assert got[signal].value == pytest.approx(max(of_level))
        else:
            assert signal not in got
    assert got["nudenet_explicit"].extra == {
        "classes": {n: float(v) for n, v in zip(DETECTOR_LABELS, row, strict=True)}
    }
    assert all(r.extra is None for r in rows if r.signal == "nudenet_suggestive")


# ---- the pass end to end (thread workers, doubles) -------------------------------------------------------------
def _expected_input(
    store: Any, settings: GpuPassSettings, feature: dict[str, Any], model_id: str
) -> np.ndarray:
    _, data = read_thumbnail(store, feature["thumb_shard"], feature["thumb_offset"])
    spec = next(m for m in settings.models() if m.model_id == model_id)
    return prepare(decode_thumbnail(data), spec.input)


def _scores(store: Any, settings: GpuPassSettings) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for _, table in read_tables(store, settings, "main", T.SCORES_FILE):
        rows += table.to_pylist()
    return rows


def test_t008c_the_pass_writes_two_level_signals_per_image(root: Path) -> None:
    reset_counters()
    store, _, _ = build_decoded(root, 6)
    settings = _settings(root)
    log = root / "events"
    log.mkdir()
    report = run_pass(store, settings, FaultPlan(str(log)))
    assert not report.failed
    feats = list(read_current_rows(store, "main", "features"))
    scores = _scores(store, settings)
    by = {(r["content_id"], r["signal"]): r for r in scores}
    assert len(scores) == len(feats) * 5  # iqa, nsfw_level, watermark_p and the two detector signals
    ref = _slot(settings).model.model_ref
    for f in feats:
        got = detector_scores_of(_expected_input(store, settings, f, DET), len(DETECTOR_LABELS))
        cid = f["content_id"]
        soft, hard = by[(cid, "nudenet_suggestive")], by[(cid, "nudenet_explicit")]
        assert soft["value"] == pytest.approx(float(max(got[0], got[1])), abs=1e-6)
        assert hard["value"] == pytest.approx(float(max(got[2], got[3])), abs=1e-6)
        assert soft["extra"] is None and soft["model_id"] == hard["model_id"] == ref
        assert json.loads(hard["extra"])["classes"] == pytest.approx(
            dict(zip(DETECTOR_LABELS, map(float, got), strict=True)), abs=1e-6
        )
    assert {r["stage_hash"] for r in scores} == {stage_hash_of(settings)}


def test_t008c_the_gate_runs_the_detector_only_where_the_classifier_level_reaches_the_cut(root: Path) -> None:
    reset_counters()
    store, _, _ = build_decoded(root, 8)
    open_settings = _settings(root)
    feats = list(read_current_rows(store, "main", "features"))
    level = {
        f["content_id"]: nsfw_level_value(
            probs_of(_expected_input(store, open_settings, f, "freepik-nsfw"), len(NSFW_LABELS))
        )
        for f in feats
    }
    cut = sorted(level.values())[len(level) // 2]
    settings = _settings(
        root, **{"gpu_pass.heads.nudenet.run_on": {"mode": "nsfw_level_at_least", "min_nsfw_level": cut}}
    )
    log = root / "events"
    log.mkdir()
    assert not run_pass(store, settings, FaultPlan(str(log))).failed
    scores = _scores(store, settings)
    ran = {r["content_id"] for r in scores if r["signal"] == "nudenet_explicit"}
    want = {c for c, v in level.items() if v >= cut}
    assert ran == want and 0 < len(want) < len(feats)
    assert {r["content_id"] for r in scores if r["signal"] == "nsfw_level"} == set(
        level
    )  # the others are untouched
    assert {r["content_id"] for r in scores if r["signal"] == "nudenet_suggestive"} == want


def test_t008c_a_non_finite_detector_answer_marks_that_image_bad_output(root: Path) -> None:
    reset_counters()
    store, _, _ = build_decoded(root, 6)
    settings = _settings(root)
    log = root / "events"
    log.mkdir()
    assert not run_pass(store, settings, FaultPlan(str(log), nan_on_run=1, fail_model=DET)).failed
    index: list[dict[str, Any]] = []
    for _, table in read_tables(store, settings, "main", T.INDEX_FILE):
        index += table.to_pylist()
    bad = [r for r in index if r["status"] == T.STATUS_BAD_OUTPUT]
    assert len(bad) == 1 and "nudenet" in bad[0]["problem"]
    scores = _scores(store, settings)
    assert not [
        r for r in scores if r["content_id"] == bad[0]["content_id"] and r["signal"].startswith("nudenet")
    ]
    assert len([r for r in scores if r["signal"] == "nudenet_explicit"]) == 5
