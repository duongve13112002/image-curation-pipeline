"""S0 facts and S1 facts: one synthetic file per `files.status` value and per flag, asserting the exact row."""

from __future__ import annotations

import io
import struct
from pathlib import Path
from typing import Any

import pillow_heif
import pytest
from PIL import Image, ImageCms, UnidentifiedImageError

import stage_helpers as h
from curation.decode import analyse, features
from curation.decode.settings import DecodeSettings
from curation.storage import Storage
from stage_helpers import ConfigureProcess

pillow_heif.register_heif_opener()

FACT_KEYS = (
    "status",
    "problem",
    "decoder",
    "format",
    "width",
    "height",
    "mode",
    "n_frames",
    "flags",
    "exif_orientation",
)


def facts(row: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(row[k] for k in FACT_KEYS)


def run(
    root: Path, inp: Path, store: Storage, files: dict[str, bytes], **over: Any
) -> tuple[dict[str, Any], dict[str, Any]]:
    h.write_tree(inp, files)
    values = h.profile_values(root, inp)
    for dotted, value in over.items():
        values = h.override(values, dotted.replace("__", "."), value)
    report = h.run_inline(store, h.settings_of(values))
    frows, grows = h.read_all(store, report)
    return h.by_path(frows), {r["content_id"]: r for r in grows}


def test_every_status_and_flag_has_its_exact_row(root: Path, inp: Path, store: Storage) -> None:
    jpg = h.jpeg(1)
    mpo = h.encode(h.frames()[0], "MPO", save_all=True, append_images=h.frames()[1:])
    tif = h.encode(h.frames()[0], "TIFF", save_all=True, append_images=h.frames()[1:])
    gif = h.encode(h.frames()[0], "GIF", save_all=True, append_images=h.frames()[1:], duration=50)
    apng = h.encode(h.frames()[0], "PNG", save_all=True, append_images=h.frames()[1:], duration=50)
    webp = h.encode(
        h.frames()[0], "WEBP", save_all=True, append_images=h.frames()[1:], duration=50, lossless=True
    )
    files = {
        "ok.jpg": jpg,
        "text.jpg": b"this is not an image" * 8,  # extension and MIME say image; decoding says no (R-019)
        "empty.bin": b"",
        "cut.jpg": jpg[: len(jpg) // 2],
        "cut_header.jpg": jpg[:100],
        "anim.gif": gif,
        "anim.png": apng,
        "anim.webp": webp,
        "huge.png": h.encode(Image.new("L", (900, 900)), "PNG"),  # 810000 px > 2 * 200000
        "over.png": h.encode(h.noise(500, 500), "PNG"),  # 250000 px: over the limit, under twice it
        "pages.tif": tif,
        "burst.mpo": mpo,
    }
    frows, _ = run(root, inp, store, files)
    expect = {
        "ok.jpg": ("ok", None, "pillow", "JPEG", 96, 64, "RGB", 1, [], None),
        "text.jpg": ("non_image", None, None, None, None, None, None, None, [], None),
        "empty.bin": ("non_image", None, None, None, None, None, None, None, [], None),
        "cut.jpg": ("truncated", None, "pillow", "JPEG", 96, 64, "RGB", 1, [], None),
        "cut_header.jpg": (
            "corrupt",
            "open_failed_fallback_declined",
            None,
            None,
            None,
            None,
            None,
            None,
            [],
            None,
        ),
        "anim.gif": ("animated", None, "pillow", "GIF", 24, 24, "P", 3, [], None),
        "anim.png": ("animated", None, "pillow", "PNG", 24, 24, "RGB", 3, [], None),
        "anim.webp": ("animated", None, "pillow", "WEBP", 24, 24, "RGB", 3, [], None),
        "huge.png": ("too_large", None, "pillow", "PNG", 900, 900, None, None, [], None),
        "over.png": ("ok", None, "pillow", "PNG", 500, 500, "RGB", 1, ["too_large"], None),
        "pages.tif": ("ok", None, "pillow", "TIFF", 24, 24, "RGB", 3, ["multi_frame"], None),
        "burst.mpo": ("ok", None, "pillow", "MPO", 24, 24, "RGB", 3, ["multi_frame"], None),
    }
    assert {p: facts(r) for p, r in frows.items()} == expect
    assert frows["text.jpg"]["mime_declared"] == "image/jpeg" and frows["text.jpg"]["magic"] is None
    assert frows["ok.jpg"]["magic"] == "jpeg" and frows["ok.jpg"]["size_bytes"] == len(jpg)
    assert frows["ok.jpg"]["content_id"].startswith("sha256:") and len(frows["ok.jpg"]["content_id"]) == 71


def test_unprocessed_over_byte_cap_keeps_the_hash(root: Path, inp: Path, store: Storage) -> None:
    data = h.png(1)
    frows, grows = run(
        root, inp, store, {"big.png": data, "small.png": h.solid()}, integrity__max_file_bytes=len(data) - 1
    )
    assert facts(frows["big.png"]) == (
        "unprocessed",
        "over_byte_cap",
        None,
        None,
        None,
        None,
        None,
        None,
        [],
        None,
    )
    assert frows["big.png"]["content_id"] is not None and frows["big.png"]["size_bytes"] == len(data)
    assert (
        frows["small.png"]["status"] == "ok" and len(grows) == 1
    )  # no features row and no thumbnail for the big one


def _grey16(values: list[int]) -> Image.Image:
    return Image.frombytes("I;16", (len(values), 1), b"".join(struct.pack("<H", v) for v in values))


def _alpha_logo(color: tuple[int, ...], mode: str) -> Image.Image:
    """A flat colour whose only variation is the alpha band: a logo on a transparent background."""
    im = Image.new(mode, (40, 30), color)
    for x in range(10, 30):
        for y in range(8, 22):
            im.putpixel((x, y), (*color[:-1], 255))
    return im


def test_zero_variance_is_a_fact_of_the_decoded_image_whatever_the_thumbnail_colour_choice(
    root: Path, inp: Path, store: Storage
) -> None:
    """P2-1: alpha is a band and 16-bit values count raw, so a white logo on a transparent background, white text in LA,
    a shape defined only by alpha and a dark 16-bit image are NOT zero variance; truly flat images of every mode
    family are. The value must not move when `paths.thumb_color` changes (a representation choice)."""
    files = {
        "logo_rgba.png": h.encode(_alpha_logo((255, 255, 255, 0), "RGBA"), "PNG"),
        "text_la.png": h.encode(_alpha_logo((255, 0), "LA"), "PNG"),
        "alpha_only_black.png": h.encode(_alpha_logo((0, 0, 0, 0), "RGBA"), "PNG"),
        "dark_16bit.png": h.encode(_grey16(list(range(0, 129)) * 2), "PNG"),
        "flat_rgb.png": h.solid(),
        "flat_rgba.png": h.encode(Image.new("RGBA", (40, 30), (9, 9, 9, 255)), "PNG"),
        "flat_la.png": h.encode(Image.new("LA", (40, 30), (9, 255)), "PNG"),
        "flat_l.png": h.encode(Image.new("L", (40, 30), 9), "PNG"),
        "flat_16bit.png": h.encode(_grey16([700] * 40), "PNG"),
        "ramp_f32.tif": h.encode(Image.frombytes("F", (3, 1), struct.pack("<3f", 0.0, 0.5, 1.0)), "TIFF"),
        "flat_f32.tif": h.encode(Image.frombytes("F", (3, 1), struct.pack("<3f", 2.0, 2.0, 2.0)), "TIFF"),
        "ramp_i32.tif": h.encode(Image.frombytes("I", (3, 1), struct.pack("<3i", 0, 1, 70000)), "TIFF"),
        "flat_i32.tif": h.encode(Image.frombytes("I", (3, 1), struct.pack("<3i", 5, 5, 5)), "TIFF"),
    }
    expected = {name: name.startswith("flat_") for name in files}
    configs: list[dict[str, Any]] = [
        {},
        {"paths__thumb_color__alpha": "discard"},
        {"paths__thumb_color__background_rgb": [0, 0, 0]},
        {"paths__thumb_color__icc": "to_srgb"},
    ]
    for over in configs:
        frows, grows = run(root, inp, store, files, **over)
        got = {n: grows[frows[n]["content_id"]]["zero_variance"] for n in files if frows[n]["status"] == "ok"}
        assert got == expected, over
        assert all(frows[n]["status"] == "ok" for n in files), over


def test_open_time_error_goes_to_the_fallbacks_and_a_decline_is_recorded(
    root: Path, inp: Path, monkeypatch: pytest.MonkeyPatch, configure_process: ConfigureProcess
) -> None:
    settings = settings_for(root, inp)
    configure_process(settings)

    def refused(data: bytes) -> Any:
        raise OSError("unsupported layout")  # the class Pillow raises for a layout it does not implement

    monkeypatch.setattr(analyse, "_open_only", refused)
    decoded = analyse.analyse(h.png(3), settings)  # a real PNG that OpenCV decodes
    assert (decoded.facts.status, decoded.facts.decoder, decoded.facts.problem) == ("ok", "opencv", None)
    declined = analyse.analyse(
        b"BM" + bytes(60), settings
    )  # OpenCV cannot decode it either: two decoders agree
    assert (declined.facts.status, declined.facts.problem) == ("corrupt", "open_failed_fallback_declined")
    assert declined.decode_calls == 1
    bare = DecodeSettings.from_values(
        h.override(h.profile_values(root, inp), "integrity.decode_fallbacks", [])
    )
    alone = analyse.analyse(b"BM" + bytes(60), bare)  # no fallback configured: nothing was consulted
    assert (alone.facts.status, alone.facts.problem, alone.decode_calls) == ("corrupt", "open_failed", 0)


@pytest.mark.filterwarnings(
    "ignore:Corrupt EXIF data", "ignore:Truncated File Read"
)  # Pillow's own TIFF warnings
@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "GIF", "BMP", "TIFF", "WEBP"])
def test_a_file_cut_inside_its_header_is_never_ok_through_the_fallback(
    root: Path, inp: Path, fmt: str, configure_process: ConfigureProcess
) -> None:
    """R-003: the fallback now also sees open-time errors, so a header-truncated file must still never become `ok`."""
    settings = settings_for(root, inp)
    configure_process(settings)
    data = h.encode(h.noise(40, 30, 4), fmt)
    for cut in (4, 12, 20, 30, 45, 60):
        got = analyse.analyse(data[:cut], settings)
        assert got.facts.status != "ok", (fmt, cut)


def test_opencv_fallback_flags_an_image_above_the_pixel_limit(
    root: Path, inp: Path, monkeypatch: pytest.MonkeyPatch, configure_process: ConfigureProcess
) -> None:
    """The fallback path applies the same comparison as the Pillow path (limit 200000 pixels in the test profile)."""
    settings = settings_for(root, inp)
    configure_process(settings)

    def unidentified(data: bytes) -> Any:
        raise UnidentifiedImageError("test double")

    monkeypatch.setattr(analyse, "_open_only", unidentified)
    over = analyse.analyse(
        h.encode(h.noise(500, 500), "PNG"), settings
    )  # 250000 px: over the limit, under twice it
    under = analyse.analyse(h.encode(h.noise(400, 400), "PNG"), settings)  # 160000 px
    assert (over.facts.status, over.facts.decoder, over.facts.flags) == ("ok", "opencv", ("too_large",))
    assert (under.facts.status, under.facts.decoder, under.facts.flags) == ("ok", "opencv", ())


def test_pixel_limit_boundaries_are_exact(root: Path, inp: Path, store: Storage) -> None:
    """The profile limit is 200000 pixels: at it nothing is flagged, above it the flag, above twice it the status."""
    sizes = {"at.png": 200000, "over.png": 200001, "twice.png": 400000, "beyond.png": 400001}
    files = {n: h.encode(Image.new("L", (px, 1)), "PNG") for n, px in sizes.items()}
    frows, _ = run(root, inp, store, files)
    got = {n: (frows[n]["status"], frows[n]["flags"]) for n in sizes}
    assert got == {
        "at.png": ("ok", []),
        "over.png": ("ok", ["too_large"]),
        "twice.png": ("ok", ["too_large"]),
        "beyond.png": ("too_large", []),
    }


def test_too_large_and_multi_frame_flags_keep_their_fixed_order(
    root: Path, inp: Path, store: Storage
) -> None:
    big = h.frames(2, (500, 500))  # 250000 px per frame: over the 200000 limit, under twice it
    tif = h.encode(big[0], "TIFF", save_all=True, append_images=big[1:])
    frows, _ = run(root, inp, store, {"both.tif": tif})
    assert (frows["both.tif"]["status"], frows["both.tif"]["flags"]) == ("ok", ["too_large", "multi_frame"])


def test_min_side_and_byte_cap_boundaries_are_exact(root: Path, inp: Path, store: Storage) -> None:
    """A side equal to `integrity.min_side_px` (20) is not below it; a file whose size equals the byte cap is read."""
    data = h.png(1)
    files = {
        "s20.png": h.encode(h.noise(20, 20), "PNG"),
        "s19.png": h.encode(h.noise(19, 19), "PNG"),
        "cap.png": data,
    }
    frows, grows = run(root, inp, store, files, integrity__max_file_bytes=len(data))
    by_name = {n: grows[frows[n]["content_id"]]["below_min_side"] for n in ("s20.png", "s19.png")}
    assert by_name == {"s20.png": False, "s19.png": True}
    assert frows["cap.png"]["status"] == "ok" and frows["cap.png"]["size_bytes"] == len(data)


def test_features_zero_variance_and_min_side(root: Path, inp: Path, store: Storage) -> None:
    files = {"flat.png": h.solid(), "tiny.png": h.encode(h.noise(10, 10), "PNG"), "ok.png": h.png(2)}
    frows, grows = run(root, inp, store, files)
    flat, tiny, ok = (grows[frows[p]["content_id"]] for p in ("flat.png", "tiny.png", "ok.png"))
    assert (flat["zero_variance"], tiny["zero_variance"], ok["zero_variance"]) == (True, False, False)
    assert (flat["below_min_side"], tiny["below_min_side"], ok["below_min_side"]) == (
        False,
        True,
        False,
    )  # min_side_px = 20
    assert flat["phash144"] == bytes([0x80]) + bytes(17)  # only the DC bit: every coefficient ties the median
    assert flat["bytes_per_pixel"] == frows["flat.png"]["size_bytes"] / (40 * 30)


def test_min_side_sentinel_records_dimensions_and_decides_nothing(
    root: Path, inp: Path, store: Storage
) -> None:
    from curation.profile.sentinels import Sentinel

    h.write_tree(inp, {"tiny.png": h.encode(h.noise(10, 10), "PNG")})
    values = h.override(h.profile_values(root, inp), "integrity.min_side_px", Sentinel("fit_from_gt"))
    report = h.run_inline(store, h.settings_of(values))
    frows, grows = h.read_all(store, report)
    assert (frows[0]["width"], frows[0]["height"]) == (10, 10) and grows[0]["below_min_side"] is None


def test_other_multi_frame_modes(root: Path, inp: Path, store: Storage) -> None:
    tif = h.encode(h.frames()[0], "TIFF", save_all=True, append_images=h.frames()[1:])
    cases: list[tuple[str, str, list[str]]] = [("first_frame", "ok", []), ("animated", "animated", [])]
    for mode, status, flags in cases:
        sub = inp / mode
        h.write_tree(sub, {"p.tif": tif})
        values = h.override(h.profile_values(root, sub), "integrity.other_multi_frame", mode)
        rows, _ = h.read_all(store, h.run_inline(store, h.settings_of(values)))
        assert (rows[0]["status"], rows[0]["flags"]) == (status, flags), mode


def test_animated_formats_list_decides_which_formats_are_animated(
    root: Path, inp: Path, store: Storage
) -> None:
    gif = h.encode(h.frames()[0], "GIF", save_all=True, append_images=h.frames()[1:], duration=50)
    frows, _ = run(root, inp, store, {"a.gif": gif}, integrity__animated_formats=["webp"])
    assert (frows["a.gif"]["status"], frows["a.gif"]["flags"]) == (
        "ok",
        ["multi_frame"],
    )  # gif no longer listed


def test_exif_orientation_applies_to_features_not_to_stored_size(
    root: Path, inp: Path, store: Storage
) -> None:
    exif = Image.Exif()
    exif[0x0112] = 6
    data = h.encode(h.noise(96, 64, 3), "JPEG", quality=85, exif=exif)
    frows, grows = run(root, inp, store, {"r.jpg": data})
    row = frows["r.jpg"]
    assert (row["width"], row["height"], row["exif_orientation"]) == (96, 64, 6)
    feat = next(iter(grows.values()))
    assert feat["aspect"] == 64 / 96  # oriented: portrait


def test_high_depth_and_alpha_modes_convert_by_configured_rule(root: Path, inp: Path, store: Storage) -> None:
    rgba = Image.new("RGBA", (40, 30), (10, 20, 30, 0))  # fully transparent
    sixteen = Image.frombytes("I;16", (4, 1), b"".join(struct.pack("<H", v) for v in (0, 256, 65535, 30000)))
    # Pillow clips I;16 at 255 (docs/note/N121); the pass scales 0..65535 to 0..255
    assert list(features.high_depth_to_l(sixteen).tobytes()) == [0, 1, 255, 117]
    white, _ = features.to_rgb(rgba, h.settings_of(h.profile_values(root, inp)).thumb_color)
    assert white.getpixel((0, 0)) == (255, 255, 255)
    values = h.override(h.profile_values(root, inp), "paths.thumb_color.alpha", "discard")
    stored, _ = features.to_rgb(rgba, h.settings_of(values).thumb_color)
    assert stored.getpixel((0, 0)) == (10, 20, 30)
    values = h.override(h.profile_values(root, inp), "paths.thumb_color.background_rgb", [0, 0, 0])
    black, _ = features.to_rgb(rgba, h.settings_of(values).thumb_color)
    assert black.getpixel((0, 0)) == (0, 0, 0)
    frows, _ = run(root, inp, store, {"a.png": h.encode(rgba, "PNG")})
    assert frows["a.png"]["status"] == "ok"


def test_icc_to_srgb_and_unusable_profile(root: Path, inp: Path, store: Storage) -> None:
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    good = h.encode(h.noise(40, 30, 5), "PNG", icc_profile=srgb)
    bad = h.encode(h.noise(40, 30, 6), "PNG", icc_profile=b"not an icc profile")
    frows, _ = run(
        root,
        inp,
        store,
        {"good.png": good, "bad.png": bad},
        paths__thumb_color={"alpha": "composite", "background_rgb": [255, 255, 255], "icc": "to_srgb"},
    )
    assert (frows["good.png"]["status"], frows["good.png"]["problem"]) == ("ok", None)
    assert (frows["bad.png"]["status"], frows["bad.png"]["problem"]) == (
        "ok",
        "icc_unusable",
    )  # recall first: image kept


def test_metadata_marks_in_fixed_order(root: Path, inp: Path, store: Storage) -> None:
    exif = Image.Exif()
    exif[0x0131] = "SomeSoftware"
    xmp = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:Description Iptc4xmpExt:DigitalSourceType="x"/></x:xmpmeta>'
    jpg_xmp = h.encode(h.noise(40, 30, 7), "JPEG", exif=exif, xmp=xmp)
    png = h.with_png_text(h.with_png_text(h.png(8), "workflow", "{}"), "parameters", "a prompt")
    c2pa_png = png[:-12] + h.png_chunk(b"caBX", b"jumb") + png[-12:]
    seg = b"\xff\xeb" + struct.pack(">H", 2 + 8) + b"jumbc2pa"
    jpg_c2pa = h.jpeg(9)[:2] + seg + h.jpeg(9)[2:]
    plain = h.png(10)
    frows, grows = run(
        root,
        inp,
        store,
        {"x.jpg": jpg_xmp, "p.png": png, "c.png": c2pa_png, "c.jpg": jpg_c2pa, "plain.png": plain},
    )
    marks = {
        p: grows[r["content_id"]]["ai_meta_source"] for p, r in frows.items() if r["content_id"] in grows
    }
    assert marks["x.jpg"] == ["exif_software", "xmp_digital_source_type"]
    assert marks["p.png"] == ["png_parameters", "png_workflow"]  # fixed order, not file order
    assert marks["c.png"] == ["png_parameters", "png_workflow", "c2pa"]
    assert marks["c.jpg"] == ["c2pa"]
    assert marks["plain.png"] == []


def test_heic_single_burst_and_truncated(root: Path, inp: Path, store: Storage) -> None:
    img = h.noise(64, 48, 11)
    single = h.encode(img, "HEIF", quality=80)
    burst = h.encode(
        img, "HEIF", save_all=True, append_images=[img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)], quality=80
    )
    frows, _ = run(
        root, inp, store, {"s.heic": single, "b.heic": burst, "t.heic": single[: len(single) // 2]}
    )
    assert (frows["s.heic"]["status"], frows["s.heic"]["format"], frows["s.heic"]["flags"]) == (
        "ok",
        "HEIF",
        [],
    )
    assert (frows["b.heic"]["status"], frows["b.heic"]["n_frames"], frows["b.heic"]["flags"]) == (
        "ok",
        2,
        ["multi_frame"],
    )
    assert frows["t.heic"]["status"] in (
        "corrupt",
        "truncated",
    )  # which one depends on where the cut falls; never `ok`


# ---- fallback decoders (R-003: a fallback never turns damage into ok) ----------------------------------------------
def settings_for(root: Path, inp: Path) -> DecodeSettings:
    return h.settings_of(h.profile_values(root, inp))


def test_opencv_fallback_only_when_pillow_cannot_identify(
    root: Path, inp: Path, monkeypatch: pytest.MonkeyPatch, configure_process: ConfigureProcess
) -> None:
    settings = settings_for(root, inp)
    configure_process(settings)
    jpg = h.jpeg(1)
    calls: list[int] = []
    real = analyse._opencv_decode

    def counting(d: bytes) -> Any:
        calls.append(1)
        return real(d)

    monkeypatch.setattr(analyse, "_opencv_decode", counting)
    cut = analyse.analyse(jpg[: len(jpg) // 2], settings)
    assert cut.facts.status == "truncated" and calls == []  # identified by Pillow: OpenCV is never asked

    # TEST DOUBLE: Pillow's open is made to fail to identify a real PNG, so the fallback path decodes it
    def unidentified(data: bytes) -> Any:
        raise UnidentifiedImageError("test double")

    monkeypatch.setattr(analyse, "_open_only", unidentified)
    result = analyse.analyse(h.png(3), settings)
    assert (result.facts.status, result.facts.decoder, result.facts.format) == ("ok", "opencv", None)
    assert result.features is not None and calls == [1]
    junk = analyse.analyse(b"junk" * 50, settings)
    assert junk.facts.status == "non_image" and junk.decode_calls == 1


def test_opencv_path_measures_zero_variance_on_the_raw_16_bit_array(
    root: Path, inp: Path, monkeypatch: pytest.MonkeyPatch, configure_process: ConfigureProcess
) -> None:
    """The narrowed 8-bit copy of a 16-bit array 0..128 is all zeros; the fact is measured on the raw values."""
    import cv2
    import numpy as np

    settings = settings_for(root, inp)
    configure_process(settings)

    def unidentified(data: bytes) -> Any:
        raise UnidentifiedImageError("test double")  # TEST DOUBLE: force the fallback path

    monkeypatch.setattr(analyse, "_open_only", unidentified)
    faint = np.tile(np.arange(0, 129, 2, dtype=np.uint16), (65, 1))  # 65 values 0..128 across, 65 rows
    flat = np.full((65, 65), 40000, np.uint16)
    out = {}
    for name, arr in (("faint", faint), ("flat", flat)):
        ok, png = cv2.imencode(".png", arr)
        assert ok
        result = analyse.analyse(png.tobytes(), settings)
        assert (result.facts.status, result.facts.decoder) == ("ok", "opencv")
        assert result.features is not None
        out[name] = result.features.zero_variance
    assert out == {"faint": False, "flat": True}


def test_opencv_unsupported_pixel_type_is_unprocessed_not_a_verdict() -> None:
    import numpy as np

    assert analyse._array_to_image(np.zeros((4, 4), np.float32)) == "unsupported"
    assert isinstance(analyse._array_to_image(np.zeros((4, 4, 3), np.uint16)), Image.Image)
    assert analyse._array_to_image(np.zeros((4, 4, 2), np.uint8)) == "unsupported"


def test_decoder_exception_is_unprocessed(
    root: Path, inp: Path, monkeypatch: pytest.MonkeyPatch, configure_process: ConfigureProcess
) -> None:
    settings = settings_for(root, inp)
    configure_process(settings)

    def boom(im: Image.Image) -> Image.Image:
        raise RuntimeError("plugin bug")

    monkeypatch.setattr(analyse, "decode_pixels", boom)
    out = analyse.analyse(h.png(1), settings)
    assert (out.facts.status, out.facts.problem) == ("unprocessed", "decoder_exception")


def test_pixel_limit_set_per_process_and_header_read_leaves_it(
    root: Path, inp: Path, configure_process: ConfigureProcess
) -> None:
    settings = settings_for(root, inp)
    configure_process(settings)
    assert Image.MAX_IMAGE_PIXELS == settings.max_image_pixels
    analyse.analyse(h.encode(Image.new("L", (900, 900)), "PNG"), settings)
    assert (
        Image.MAX_IMAGE_PIXELS == settings.max_image_pixels
    )  # lifted only while reading the header, then restored


def test_truncation_tolerance_is_restored_after_a_failure(
    root: Path, inp: Path, configure_process: ConfigureProcess
) -> None:
    from PIL import ImageFile

    settings = settings_for(root, inp)
    configure_process(settings)
    jpg = h.jpeg(1)
    analyse.analyse(jpg[: len(jpg) // 2], settings)
    assert ImageFile.LOAD_TRUNCATED_IMAGES is False


def test_decode_entry_counts(root: Path, inp: Path, configure_process: ConfigureProcess) -> None:
    settings = settings_for(root, inp)
    configure_process(settings)
    assert analyse.analyse(h.png(1), settings).decode_calls == 1
    jpg = h.jpeg(1)
    assert (
        analyse.analyse(jpg[: len(jpg) // 2], settings).decode_calls == 2
    )  # the load, then the truncation probe
    assert analyse.analyse(io.BytesIO(b"x").getvalue(), settings).decode_calls == 1  # the fallback only


# ---- D-N2 (T-007a): an image only OpenCV reads, above twice the pixel limit --------------------------------------------


def radiance_hdr(side: int) -> bytes:
    """A Radiance `.hdr` picture: OpenCV's own codec, which Pillow does not identify (so the file reaches the fallback)."""
    import cv2
    import numpy as np

    ok, buf = cv2.imencode(".hdr", np.zeros((side, side, 3), np.float32))
    assert ok
    return buf.tobytes()


def analyse_in_worker(settings: DecodeSettings, data: bytes, scratch: Path) -> Any:
    """One file through a REAL worker process: OpenCV reads `OPENCV_IO_MAX_IMAGE_PIXELS` once at import, which only a
    fresh process (a spawned worker, as in production) guarantees whatever the test process imported before."""
    from curation.decode import DecodePool

    pool = DecodePool(
        settings, workers=1, scratch=scratch
    )  # a per-test folder, never the checkout's `.tmp` (T-N209)
    try:
        return pool.submit(data).result(timeout=120)
    finally:
        pool.close()


def test_an_image_only_opencv_reads_above_twice_the_limit_is_too_large_like_the_pillow_path(
    root: Path, inp: Path
) -> None:
    """The reviewer's N2: it was `non_image`. 700 x 700 = 490000 px against the profile limit 200000 (hard at 400000)."""
    settings = settings_for(root, inp)
    data = radiance_hdr(700)
    assert not _pillow_identifies(data)  # a format only OpenCV reads: this is the fallback path
    got = analyse_in_worker(settings, data, root)
    assert (got.facts.status, got.facts.problem, got.facts.decoder) == ("too_large", None, "opencv")
    # OpenCV refuses before it reports a size and Pillow cannot read the header: format and size stay empty, exactly
    # the shape `_header_size` gives when it finds no header; no features, no thumbnail
    assert (got.facts.format, got.facts.width, got.facts.height, got.facts.flags) == (None, None, None, ())
    assert got.features is None and got.thumbnail is None


def _pillow_identifies(data: bytes) -> bool:
    try:
        Image.open(io.BytesIO(data))
    except UnidentifiedImageError:
        return False
    return True


def test_the_limit_is_the_profile_value_not_a_constant_for_the_opencv_refusal(root: Path, inp: Path) -> None:
    """Non-default override: with a limit of 600000 the same 490000-px file is under the guard, so OpenCV decodes it;
    the float pixel type is one this pass does not convert, so the answer is `unprocessed`: never a verdict."""
    values = h.override(h.profile_values(root, inp), "integrity.max_image_pixels", 600000)
    got = analyse_in_worker(h.settings_of(values), radiance_hdr(700), root)
    assert (got.facts.status, got.facts.problem) == ("unprocessed", "decoder_exception")


def test_a_file_no_decoder_recognises_stays_non_image_through_the_real_opencv(root: Path, inp: Path) -> None:
    got = analyse_in_worker(settings_for(root, inp), b"this is plain text, not a picture " * 20, root)
    assert (got.facts.status, got.facts.problem, got.facts.decoder) == ("non_image", None, None)


def test_an_opencv_error_that_is_not_the_size_refusal_is_unprocessed_never_a_verdict(
    root: Path, inp: Path, monkeypatch: pytest.MonkeyPatch, configure_process: ConfigureProcess
) -> None:
    """TEST DOUBLE of `cv2.imdecode`: an error without the size-refusal fields (any other, or a build that names them
    differently) cannot be classed with certainty, so it is neither `too_large` nor `non_image`. Platform and Python
    independent: the double replaces the library call."""
    import cv2

    settings = settings_for(root, inp)
    configure_process(settings)

    def failing(*args: Any, **kwargs: Any) -> Any:
        raise cv2.error("a decoder complained")

    monkeypatch.setattr(cv2, "imdecode", failing)
    got = analyse.analyse(b"\x00" * 40, settings)
    assert (got.facts.status, got.facts.problem) == ("unprocessed", "decoder_exception")
    assert analyse._is_size_refusal(cv2.error("x")) is False


class _CvLike(Exception):
    """TEST DOUBLE shaped like `cv2.error` for the two structured fields the classifier reads."""

    def __init__(self, func: Any, err: Any) -> None:
        super().__init__("a message the classifier must never read")
        self.func, self.err = func, err


@pytest.mark.parametrize(
    ("func", "err", "expected"),
    [
        (
            "cv::validateInputImageSize",
            analyse.CV_SIZE_REFUSAL_EXPR,
            True,
        ),  # spelling measured on Windows (MSVC)
        (
            "validateInputImageSize",
            analyse.CV_SIZE_REFUSAL_EXPR,
            True,
        ),  # unqualified spelling (gcc/clang: assumption)
        (
            "cv::imdecode_",
            analyse.CV_SIZE_REFUSAL_EXPR,
            False,
        ),  # an unrelated function with the same expression
        ("cv::xvalidateInputImageSize", analyse.CV_SIZE_REFUSAL_EXPR, False),  # the tail must match whole
        ("cv::validateInputImageSize", "size.width > 0", False),  # the same function, zero width
        (
            "cv::validateInputImageSize",
            "static_cast<size_t>(size.width) <= CV_IO_MAX_IMAGE_WIDTH",
            False,
        ),  # width cap
        ("validateInputImageSize", "", False),  # a bare `cv2.error("x")` has an empty `err`
        ("validateInputImageSize", None, False),
        (None, analyse.CV_SIZE_REFUSAL_EXPR, False),
    ],
)
def test_only_the_pixel_count_refusal_of_the_named_function_is_a_size_refusal(
    func: Any, err: Any, expected: bool
) -> None:
    """F1 and F2: the `cv::` qualifier is the compiler's, and the function raises for three different checks."""
    assert analyse._is_size_refusal(_CvLike(func, err)) is expected


def test_the_other_refusals_of_the_size_function_are_unprocessed_through_the_real_opencv(
    root: Path, inp: Path
) -> None:
    """The reviewer's two files, through a real worker: OpenCV's size function raises for a zero width (a PFM header)
    and for a width above its own cap (a Radiance header), neither is the pixel rule, so neither may be `too_large`.
    Neither format is identified by Pillow, so both reach the fallback. The checks sit in OpenCV's source (platform and
    Python independent); only the spelling of `func` varies by build, and the `err` field is the same text."""
    zero_width = b"PF\n0 100\n-1.0\n" + bytes(1200)
    width_cap = b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 1 +X 2000000\n" + bytes(64)
    for data in (zero_width, width_cap):
        assert not _pillow_identifies(data)
        got = analyse_in_worker(settings_for(root, inp), data, root)
        assert (got.facts.status, got.facts.problem) == ("unprocessed", "decoder_exception")
        assert got.features is None and got.thumbnail is None


def test_the_size_refusal_fields_are_what_the_installed_opencv_reports() -> None:
    """Pins `CV_SIZE_REFUSAL_FUNC`, `CV_SIZE_REFUSAL_EXPR` and error code -215 to the installed OpenCV in a fresh
    process (the limit is read at import). After an upgrade, or on a build that spells `func` differently, it fails
    here and not silently: the real refusal would then be `unprocessed`. The unqualified tail is compared, so the test
    passes for `cv::validateInputImageSize` (Windows, measured) and `validateInputImageSize` (assumed on Linux until
    CI); it goes red for any other function. Also proves `err` tells the three refusals apart."""
    import json
    import subprocess
    import sys

    code = (
        "import json, os\n"
        "os.environ['OPENCV_IO_MAX_IMAGE_PIXELS'] = '1000'\n"
        "import cv2, numpy as np\n"
        "files = {\n"
        "    'pixels': cv2.imencode('.bmp', np.zeros((100, 100, 3), np.uint8))[1].tobytes(),\n"
        "    'zero_width': b'PF\\n0 100\\n-1.0\\n' + bytes(1200),\n"
        "    'width_cap': b'#?RADIANCE\\nFORMAT=32-bit_rle_rgbe\\n\\n-Y 1 +X 2000000\\n' + bytes(64),\n"
        "}\n"
        "out = {}\n"
        "for name, data in files.items():\n"
        "    try:\n"
        "        cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)\n"
        "    except cv2.error as exc:\n"
        "        out[name] = [exc.func, exc.err, exc.code]\n"
        "print(json.dumps(out))\n"
    )
    done = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", code],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    seen = json.loads(done.stdout)
    assert set(seen) == {"pixels", "zero_width", "width_cap"}  # all three raised
    assert all(
        v[0].rsplit("::", 1)[-1] == analyse.CV_SIZE_REFUSAL_FUNC and v[2] == -215 for v in seen.values()
    )
    assert seen["pixels"][1] == analyse.CV_SIZE_REFUSAL_EXPR
    assert seen["zero_width"][1] != analyse.CV_SIZE_REFUSAL_EXPR
    assert seen["width_cap"][1] != analyse.CV_SIZE_REFUSAL_EXPR
