"""Transforms (Pillow 13.0.0 behaviour recorded in docs/note/N113): metadata, modes, animated sources, determinism."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from gt_helpers import gt_values, only, settings_of
from PIL import Image, ImageCms

from curation.ground_truth import BuildError, build_all, load_scenario
from curation.ground_truth.rng import Stream
from curation.ground_truth.transforms import (
    TransformSkip,
    apply_transform,
    format_extension,
    library_record,
    validate_format,
    validate_resample,
)
from curation.storage import Storage


def encode(im: Image.Image, fmt: str, **kw: object) -> bytes:
    out = io.BytesIO()
    im.save(out, format=fmt, **kw)
    return out.getvalue()


def jpeg_with_metadata() -> tuple[bytes, bytes, bytes]:
    exif = Image.Exif()
    exif[0x010F] = "MakerX"
    exif_bytes = exif.tobytes()
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    im = Image.new("RGB", (16, 12), (10, 20, 30))
    return encode(im, "JPEG", quality=90, exif=exif_bytes, icc_profile=icc), exif_bytes, icc


def test_gt_resample_names_come_from_the_installed_library() -> None:
    """Every filter the library offers is accepted; the filter changes the pixels (a gradient shows it)."""
    for member in Image.Resampling:
        assert validate_resample(member.name) is member
    with pytest.raises(BuildError, match="not a filter"):
        validate_resample("lanczos")
    gradient = Image.new("L", (16, 16))
    gradient.putdata([(x * 16 + y * 5) % 256 for y in range(16) for x in range(16)])
    data = encode(gradient, "PNG")
    outputs = {
        name: apply_transform("resize", {"scale": 0.3, "resample": name}, data, Stream(1, "t"))
        for name in ("NEAREST", "LANCZOS")
    }
    assert outputs["NEAREST"][0] != outputs["LANCZOS"][0]
    assert outputs["NEAREST"][2]["resample"] == "NEAREST" and outputs["LANCZOS"][2]["resample"] == "LANCZOS"


def test_gt_metadata_is_passed_not_stripped() -> None:
    data, exif, icc = jpeg_with_metadata()
    for op, params in (
        ("reencode", {"format": "jpeg", "quality": 60}),
        ("reencode", {"format": "webp", "quality": 60}),
        ("resize", {"scale": 0.5, "resample": "LANCZOS"}),
        ("crop", {"keep_fraction": 0.5}),
    ):
        out, ext, record = apply_transform(op, params, data, Stream(1, "t"))
        info = Image.open(io.BytesIO(out))
        assert info.info.get("exif") == exif or info.getexif().get(0x010F) == "MakerX", op
        assert info.info.get("icc_profile") == icc, op
        assert record["metadata_passed"] == ["exif", "icc_profile"] and record["library"] == "Pillow"
        assert ext in (".jpeg", ".webp", ".png")


@pytest.mark.parametrize(
    ("mode", "op", "params"),
    [
        ("RGBA", "reencode", {"format": "jpeg", "quality": 80}),
        ("P", "reencode", {"format": "jpeg", "quality": 80}),
        ("LA", "reencode", {"format": "jpeg", "quality": 80}),
        ("CMYK", "resize", {"scale": 0.5, "resample": "LANCZOS"}),
    ],
)
def test_gt_unwritable_mode_falls_back_to_rgb_and_says_so(
    mode: str, op: str, params: dict[str, object]
) -> None:
    source = encode(Image.new(mode, (8, 8)), "TIFF")
    out, _, record = apply_transform(op, params, source, Stream(1, "t"))
    assert record["converted_to"] == "RGB" and Image.open(io.BytesIO(out)).mode == "RGB"
    plain = encode(Image.new("RGB", (8, 8)), "PNG")
    assert apply_transform(op, params, plain, Stream(1, "t"))[2]["converted_to"] is None


def test_gt_animated_and_broken_sources_are_skipped() -> None:
    frames = [Image.new("RGB", (8, 8), c) for c in ((255, 0, 0), (0, 255, 0))]
    gif = io.BytesIO()
    frames[0].save(gif, format="GIF", save_all=True, append_images=frames[1:])
    with pytest.raises(TransformSkip, match="multi-frame"):
        apply_transform("resize", {"scale": 0.5, "resample": "LANCZOS"}, gif.getvalue(), Stream(1, "t"))
    with pytest.raises(TransformSkip, match="cannot decode"):
        apply_transform("crop", {"keep_fraction": 0.5}, b"not an image", Stream(1, "t"))


def test_gt_transforms_are_reproducible_and_the_crop_box_is_seeded() -> None:
    data = encode(Image.effect_noise((32, 32), 40).convert("RGB"), "PNG")
    a = apply_transform("crop", {"keep_fraction": 0.5}, data, Stream(4, "c"))
    b = apply_transform("crop", {"keep_fraction": 0.5}, data, Stream(4, "c"))
    assert a[0] == b[0] and a[2]["box"] == b[2]["box"]
    boxes = {
        tuple(apply_transform("crop", {"keep_fraction": 0.5}, data, Stream(s, "c"))[2]["box"])
        for s in range(12)
    }
    assert len(boxes) > 3
    for box in boxes:
        assert 0 <= box[0] and box[2] <= 32 and box[2] - box[0] == 16 and box[3] - box[1] == 16
    r1 = apply_transform("resize", {"scale": 0.5, "resample": "LANCZOS"}, data, Stream(1, "r"))
    assert (
        r1[0] == apply_transform("resize", {"scale": 0.5, "resample": "LANCZOS"}, data, Stream(9, "other"))[0]
    ), "resize uses no randomness"
    assert library_record()["version"]


def test_gt_format_names_and_extensions() -> None:
    assert validate_format("jpeg") == "JPEG" and validate_format("PNG") == "PNG"
    assert format_extension("jpeg") == ".jpeg" and format_extension("png") == ".png"
    assert format_extension("tiff") in (".tiff", ".tif")
    with pytest.raises(BuildError, match="cannot be written"):
        validate_format("definitely-not-a-format")


def test_gt_animated_gold_image_is_skipped_and_listed(project: Path, store: Storage) -> None:
    frames = [Image.new("RGB", (8, 8), c) for c in ((255, 0, 0), (0, 255, 0))]
    frames[0].save(
        project / "gold" / "Xe" / "anim.gif", format="GIF", save_all=True, append_images=frames[1:]
    )
    values = gt_values(scenarios=only("near_duplicates", copies_fraction=1.0, copies_per_image=1))
    result = next(r for r in build_all(settings_of(values), store, project) if r.kind == "near_duplicates")
    loaded = load_scenario(store, result.scenario_id)
    assert loaded is not None
    skipped = loaded.report["plan"]["transform_skipped"]
    assert [s["source"] for s in skipped] == ["Xe/anim.gif"] and "multi-frame" in skipped[0]["reason"]
    groups = {r["near_dup_group"] for r in loaded.labels if r["near_dup_group"]}
    n_images = sum(1 for r in loaded.labels if r["label_certainty"] != "construction_only")
    assert len(groups) == n_images - 1, "every image except the animated one has a transformed copy"
