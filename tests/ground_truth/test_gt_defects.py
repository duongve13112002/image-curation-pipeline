"""T-SYNTH: the `blur` and `watermark` ops, the `defect_positives` scenario and its `labels_defect` provenance rows.

Labels come from provenance (the op, its parameters, the seed), live in their own table and never enter `labels_gt`
(R-007). Every strength parameter is a profile value: an override changes the output and a bad value is refused.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from gt_helpers import gt_values, override, settings_of
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from curation.ground_truth import BuildError, GroundTruthConfigError, build_all, load_scenario
from curation.ground_truth.config import _defects
from curation.ground_truth.hooks import load_defect_rows
from curation.ground_truth.rng import Stream
from curation.ground_truth.transforms import TransformSkip, apply_transform, motion_blur
from curation.storage import Storage

BLUR = {"op": "blur", "kind": "gaussian", "radius": 2.0, "level": "mild"}
MOTION = {"op": "blur", "kind": "motion", "length_px": 7, "angle_degrees": 0, "level": "severe"}
REENCODE = {"op": "reencode", "format": "jpeg", "quality": 20, "level": "severe"}
WATERMARK = {
    "op": "watermark",
    "kind": "text",
    "texts": ["A"],
    "font_size_fraction": 0.4,
    "opacity": 0.5,
    "position": "center",
    "rotation_degrees": 0,
    "color": [255, 255, 255],
    "level": "slight",
}


def png(im: Image.Image) -> bytes:
    out = io.BytesIO()
    im.save(out, format="PNG")
    return out.getvalue()


def params(entry: dict[str, Any]) -> dict[str, Any]:
    """The transform parameters of a validated profile entry (everything but `op` and `level`)."""
    (defect,) = _defects([entry], "defects")
    return dict(defect.params)


def decode(data: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(data)))


def lap_var(arr: np.ndarray) -> float:
    a = arr.astype(float)
    lap = a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:] - 4 * a[1:-1, 1:-1]
    return float(lap.var())


def noise(size: tuple[int, int] = (64, 64)) -> bytes:
    return png(Image.effect_noise(size, 60).convert("L"))


# ---- the ops --------------------------------------------------------------------------------------------------
def test_gt_gaussian_blur_strength_is_monotone_and_follows_the_profile_radius() -> None:
    data = noise()
    sharp = lap_var(decode(data))
    variances = []
    for radius in (1.0, 3.0, 6.0):
        out, ext, record = apply_transform("blur", params({**BLUR, "radius": radius}), data, Stream(1, "b"))
        variances.append(lap_var(decode(out)))
        assert ext == ".png" and record["radius"] == radius and record["op"] == "blur"
    assert sharp > variances[0] > variances[1] > variances[2]


def test_gt_motion_blur_kernel_is_a_line_of_shifted_copies() -> None:
    """Pin: the mean of `length_px` copies shifted along the line, offsets floor(s*cos+0.5), floor(-s*sin+0.5)."""
    impulse = np.zeros((21, 21), dtype=np.uint8)
    impulse[10, 10] = 245
    horizontal = np.asarray(motion_blur(Image.fromarray(impulse, "L"), 7, 0))
    assert sorted(np.flatnonzero(horizontal.ravel())) == [10 * 21 + x for x in range(7, 14)]
    assert set(horizontal[10, 7:14]) == {35}  # 245 / 7
    diagonal = np.asarray(motion_blur(Image.fromarray(impulse, "L"), 7, 45))
    hit = {(int(y), int(x)) for y, x in zip(*np.nonzero(diagonal), strict=True)}
    assert hit == {(10 - dy, 10 - dx) for dx, dy in ((-2, 2), (-1, 1), (0, 0), (1, -1), (2, -2))}
    assert diagonal[10, 10] == 35 and diagonal[9, 9] == 0 or diagonal[9, 11] == 70 or diagonal[11, 9] == 70
    flat = np.full((9, 9), 90, dtype=np.uint8)
    assert (np.asarray(motion_blur(Image.fromarray(flat, "L"), 5, 30)) == 90).all()


def test_gt_motion_blur_length_and_angle_change_the_pixels() -> None:
    data = noise()
    base = apply_transform("blur", params(MOTION), data, Stream(1, "m"))[0]
    longer = apply_transform("blur", params({**MOTION, "length_px": 15}), data, Stream(1, "m"))[0]
    turned = apply_transform("blur", params({**MOTION, "angle_degrees": 60}), data, Stream(1, "m"))[0]
    assert len({base, longer, turned}) == 3
    assert lap_var(decode(longer)) < lap_var(decode(base))


def test_gt_watermark_changes_pixels_inside_its_box_only_and_opacity_scales_it() -> None:
    data = png(Image.new("RGB", (64, 48), (100, 100, 100)))
    out, _, record = apply_transform("watermark", params(WATERMARK), data, Stream(1, "w"))
    before, after = decode(data).astype(int), decode(out).astype(int)
    x0, y0, x1, y1 = record["box"]
    changed = np.argwhere((before != after).any(axis=2))
    assert len(changed) > 0
    assert all(y0 <= y < y1 and x0 <= x < x1 for y, x in changed)
    assert record["text"] == "A" and record["font_size_px"] == round(0.4 * 48)
    bright = apply_transform("watermark", params({**WATERMARK, "opacity": 1.0}), data, Stream(1, "w"))[0]
    faint = apply_transform("watermark", params({**WATERMARK, "opacity": 0.2}), data, Stream(1, "w"))[0]
    assert decode(bright).max() > decode(out).max() > decode(faint).max() > 100


def test_gt_watermark_text_and_position_are_seeded_and_every_value_matters() -> None:
    data = png(Image.new("RGB", (64, 48), (100, 100, 100)))
    entry = {**WATERMARK, "texts": ["A", "B", "C"], "position": "random"}
    a = apply_transform("watermark", params(entry), data, Stream(3, "w"))
    assert a == apply_transform("watermark", params(entry), data, Stream(3, "w"))
    seen = {
        (r["text"], tuple(r["box"]))
        for s in range(10)
        for r in [apply_transform("watermark", params(entry), data, Stream(s, "w"))[2]]
    }
    assert len({t for t, _ in seen}) > 1 and len({b for _, b in seen}) > 3
    for position, expected in (("top_left", (0, 0)), ("bottom_right", None)):
        box = apply_transform("watermark", params({**WATERMARK, "position": position}), data, Stream(1, "w"))[
            2
        ]["box"]
        assert tuple(box[:2]) == expected if expected else (box[2], box[3]) == (64, 48)
    other = {**WATERMARK, "color": [0, 0, 0], "rotation_degrees": 20, "font_size_fraction": 0.3}
    assert (
        apply_transform("watermark", params(other), data, Stream(1, "w"))[0]
        != apply_transform("watermark", params(WATERMARK), data, Stream(1, "w"))[0]
    )


def test_gt_watermark_that_does_not_fit_is_skipped_not_clipped() -> None:
    tiny = png(Image.new("RGB", (6, 6), (9, 9, 9)))
    with pytest.raises(TransformSkip, match="does not fit"):
        apply_transform(
            "watermark",
            params({**WATERMARK, "texts": ["WIDE TEXT"], "font_size_fraction": 0.9}),
            tiny,
            Stream(1, "w"),
        )


def test_gt_defect_ops_keep_alpha_and_convert_palette_sources() -> None:
    rgba = png(Image.new("RGBA", (32, 32), (10, 20, 30, 128)))
    out = apply_transform("blur", params(BLUR), rgba, Stream(1, "a"))
    assert Image.open(io.BytesIO(out[0])).mode == "RGBA" and out[2]["working_mode"] == "RGBA"
    pal = png(Image.new("P", (32, 32), 3))
    assert apply_transform("watermark", params(WATERMARK), pal, Stream(1, "p"))[2]["working_mode"] == "RGB"


def test_gt_reencode_defect_quality_changes_the_bytes() -> None:
    data = noise()
    sizes = [
        len(apply_transform("reencode", params({**REENCODE, "quality": q}), data, Stream(1, "r"))[0])
        for q in (10, 90)
    ]
    assert sizes[0] < sizes[1]


# ---- the profile entries ----------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("entry", "fragment"),
    [
        ({**BLUR, "radius": 0}, "radius"),
        ({**BLUR, "radius": float("nan")}, "radius"),
        ({**BLUR, "level": "obvious"}, "level"),
        ({**BLUR, "level": None}, "level"),
        ({**BLUR, "extra": 1}, "unknown key"),
        ({**MOTION, "length_px": 1}, "length_px"),
        ({**BLUR, "kind": "box"}, "kind"),
        ({**REENCODE, "quality": 101}, "quality"),
        ({**WATERMARK, "opacity": 0}, "opacity"),
        ({**WATERMARK, "opacity": 1.5}, "opacity"),
        ({**WATERMARK, "texts": []}, "texts"),
        ({**WATERMARK, "texts": [""]}, "texts"),
        ({**WATERMARK, "color": [1, 2]}, "color"),
        ({**WATERMARK, "color": [1, 2, 256]}, "color"),
        ({**WATERMARK, "position": "left"}, "position"),
        ({**WATERMARK, "kind": "logo"}, "kind"),
        ({**WATERMARK, "level": "mild"}, "level"),
        ({"op": "crop", "keep_fraction": 0.5, "level": "mild"}, "op"),
    ],
)
def test_gt_defect_entries_are_refused_before_anything_is_written(
    entry: dict[str, Any], fragment: str
) -> None:
    with pytest.raises(GroundTruthConfigError, match=fragment):
        _defects([entry], "defects")


def test_gt_defect_list_must_not_be_empty_and_a_missing_value_is_refused() -> None:
    with pytest.raises(GroundTruthConfigError, match="non-empty"):
        _defects([], "defects")
    for key in ("radius", "level", "kind"):
        entry = {k: v for k, v in BLUR.items() if k != key}
        with pytest.raises(GroundTruthConfigError):
            _defects([entry], "defects")


@given(radius=st.floats(allow_nan=True, allow_infinity=True, width=32))
def test_gt_gaussian_radius_is_accepted_exactly_when_finite_and_positive(radius: float) -> None:
    ok = np.isfinite(radius) and radius > 0
    try:
        (d,) = _defects([{**BLUR, "radius": radius}], "defects")
    except GroundTruthConfigError:
        assert not ok
    else:
        assert ok and d.params["radius"] == float(radius) and d.field == "blur"


def defect_values(**fields: Any) -> dict[str, Any]:
    block = {
        "enabled": True,
        "instances": 1,
        "images_fraction": 0.5,
        "defects": [BLUR, REENCODE, WATERMARK],
    }
    block.update(fields)
    scenarios = {n: {**c, "enabled": False} for n, c in gt_values()["scenarios"].items()}
    scenarios["defect_positives"] = block
    return gt_values(scenarios=scenarios)


def test_gt_defect_positives_is_optional_and_its_values_are_refused_when_bad() -> None:
    assert "defect_positives" not in settings_of(gt_values()).scenarios
    assert settings_of(defect_values()).scenarios["defect_positives"].params["images_fraction"] == 0.5
    for bad in (0, 1.5, "half", None):
        with pytest.raises(GroundTruthConfigError, match="images_fraction"):
            settings_of(defect_values(images_fraction=bad))
    with pytest.raises(GroundTruthConfigError, match="unknown key"):
        settings_of(defect_values(surprise=1))


# ---- the scenario ---------------------------------------------------------------------------------------------
def build_defects(project: Path, store: Storage, **fields: Any) -> tuple[Any, list[dict[str, Any]]]:
    result = next(
        r
        for r in build_all(settings_of(defect_values(**fields)), store, project)
        if r.kind == "defect_positives"
    )
    return result, load_defect_rows(store, result.scenario_id)


def test_gt_defect_positives_writes_provenance_labels_and_no_gold_rows(project: Path, store: Storage) -> None:
    result, rows = build_defects(project, store)
    loaded = load_scenario(store, result.scenario_id)
    assert loaded is not None and loaded.labels == [], "synthetic labels never enter labels_gt"
    assert result.status == "built" and result.n_rows == len(rows) > 0
    by_file: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_file.setdefault(r["occurrence_id"]["relative_path"], []).append(r)
        assert r["label_source"] == "synthetic" and r["scenario_id"] == result.scenario_id
        assert r["occurrence_id"]["source_id"] == result.scenario_id
    names = list(by_file)
    assert all(re.fullmatch(r"[0-9a-f]{20}\.\w+", n) for n in names), "opaque names, flat crawl"
    negatives = [fs for fs in by_file.values() if len(fs) == 3]
    positives = [fs for fs in by_file.values() if len(fs) == 1]
    assert negatives and len(positives) == 3 * len(negatives)
    for fs in negatives:
        assert {(f["field"], f["level"], f["strength"]) for f in fs} == {
            ("blur", "none", None),
            ("compression", "none", None),
            ("watermark", "none", None),
        }
    seen = {(p[0]["field"], p[0]["level"]) for p in positives}
    assert seen == {("blur", "mild"), ("compression", "severe"), ("watermark", "slight")}
    for (p,) in positives:
        prov = json.loads(p["provenance"])
        assert prov["seed"] == p["seed"] == loaded.scenario["seed"] and prov["transform"]["op"] in {
            "blur",
            "reencode",
            "watermark",
        }
        assert json.loads(p["strength"])["op"] == prov["transform"]["op"]
        assert prov["source"] == p["source_occurrence_id"]["relative_path"]
    sources = {(r["source_occurrence_id"]["relative_path"], r["split"]) for r in rows}
    assert len({s for s, _ in sources}) == len(sources), "a pair never straddles dev and test"
    crawl = loaded.root
    assert crawl is not None and len(loaded.files) == len(names)
    assert all(f["role"] == "image" for f in loaded.files)


def test_gt_defect_positives_levels_and_strengths_follow_the_profile_and_resume(
    project: Path, store: Storage
) -> None:
    first, rows = build_defects(project, store)
    again, _ = build_defects(project, store)
    assert (again.scenario_id, again.status) == (first.scenario_id, "resumed")
    changed, rows2 = build_defects(project, store, defects=[{**BLUR, "radius": 5.0, "level": "severe"}])
    assert changed.status == "built"
    assert {(r["field"], r["level"]) for r in rows2 if r["level"] != "none"} == {("blur", "severe")}
    assert json.loads(next(r["strength"] for r in rows2 if r["strength"]))["radius"] == 5.0
    assert len({r["occurrence_id"]["relative_path"] for r in rows2}) < len(
        {r["occurrence_id"]["relative_path"] for r in rows}
    )
    _, fewer = build_defects(project, store, images_fraction=0.2)
    assert len(fewer) < len(rows2) or fewer != rows2


def test_gt_defect_positives_skips_an_image_a_defect_cannot_be_applied_to(
    project: Path, store: Storage
) -> None:
    wide = {**WATERMARK, "texts": ["MUCH TOO WIDE FOR EIGHT PIXELS"], "font_size_fraction": 0.9}
    result = next(
        r
        for r in build_all(settings_of(defect_values(defects=[wide])), store, project)
        if r.kind == "defect_positives"
    )
    assert result.status == "skipped" and "no image could be transformed" in str(result.skipped_reason)


def test_gt_other_scenarios_and_their_stage_hash_do_not_see_the_new_scenario() -> None:
    block = {"enabled": True, "instances": 1, "images_fraction": 0.5, "defects": [BLUR]}
    plain, with_defects = (
        settings_of(gt_values()),
        settings_of(gt_values(scenarios={"defect_positives": block})),
    )
    assert plain.stage_hash("near_duplicates") == with_defects.stage_hash("near_duplicates")
    assert plain.config_hash() != with_defects.config_hash()
    assert (
        override(defect_values(), "scenarios.defect_positives.enabled", False)["scenarios"][
            "defect_positives"
        ]["enabled"]
        is False
    )
    assert BuildError is not None
