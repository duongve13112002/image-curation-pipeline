"""S1 feature arithmetic: frozen values on known gradients (the same decoded pixels give the same numbers on Windows
and Linux: integer arithmetic, no BLAS, no libm in the hash) and independent float reference checks."""

from __future__ import annotations

import io
import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

import stage_helpers as h
from curation.decode import features, thumbs

# Values measured once from the generator in stage_helpers (96x64 ramp 0..255, working size 48 on the long side) and
# frozen here; the Linux half of the cross-platform claim is proven by the next CI run (docs/note/N124).
H_PHASH = "a8a000000000000000000000000000000000"
V_PHASH = "800000800000800000800000800000800000"
N_PHASH = "facd651562e6ab8018d9b837c2e141dbb3a3"
H_LAP, H_TEN = 0.803875236294896, 1841.0434782608695
V_LAP, V_TEN = 0.16555555555555557, 4149.866666666667
H_TONE = (127.0625, 74.32737445753078, 5.5849625007211605)


def working_gray(img: Image.Image, side: int = 48) -> np.ndarray:
    return np.asarray(features.resized(img, side, upscale=True).convert("L"))


def test_frozen_gradient_values() -> None:
    hgrad, vgrad = h.gradient(96, 64), h.gradient(96, 64, vertical=True)
    assert features.phash(hgrad, 144).hex() == H_PHASH
    assert features.phash(vgrad, 144).hex() == V_PHASH
    assert features.phash(h.noise(96, 64, 1), 144).hex() == N_PHASH
    g = working_gray(hgrad)
    assert features.laplacian_variance(g) == H_LAP and features.tenengrad(g) == H_TEN
    assert features.tone(g) == H_TONE
    g = working_gray(vgrad)
    assert features.laplacian_variance(g) == V_LAP and features.tenengrad(g) == V_TEN


def ref_laplacian_variance(a: np.ndarray) -> float:
    f = a.astype(np.float64)
    lap = f[:-2, 1:-1] + f[2:, 1:-1] + f[1:-1, :-2] + f[1:-1, 2:] - 4 * f[1:-1, 1:-1]
    return float(lap.var())


def ref_tenengrad(a: np.ndarray) -> float:
    f = a.astype(np.float64)
    total, count = 0.0, 0
    for y in range(1, f.shape[0] - 1):
        for x in range(1, f.shape[1] - 1):
            gx = (
                f[y - 1, x + 1]
                + 2 * f[y, x + 1]
                + f[y + 1, x + 1]
                - f[y - 1, x - 1]
                - 2 * f[y, x - 1]
                - f[y + 1, x - 1]
            )
            gy = (
                f[y + 1, x - 1]
                + 2 * f[y + 1, x]
                + f[y + 1, x + 1]
                - f[y - 1, x - 1]
                - 2 * f[y - 1, x]
                - f[y - 1, x + 1]
            )
            total += gx * gx + gy * gy
            count += 1
    return total / count


@pytest.mark.parametrize(
    "img", [h.gradient(96, 64), h.noise(60, 40, 4), h.noise(20, 20, 5)], ids=["ramp", "noise", "small"]
)
def test_sharpness_matches_float_references(img: Image.Image) -> None:
    g = np.asarray(img.convert("L"))
    assert features.laplacian_variance(g) == pytest.approx(ref_laplacian_variance(g), rel=1e-12, abs=1e-12)
    assert features.tenengrad(g) == pytest.approx(ref_tenengrad(g), rel=1e-12)
    mean, std, entropy = features.tone(g)
    assert mean == pytest.approx(float(g.mean()), rel=1e-12)
    assert std == pytest.approx(float(g.std()), rel=1e-9)
    hist = np.bincount(g.reshape(-1), minlength=256) / g.size
    assert entropy == pytest.approx(-sum(p * math.log2(p) for p in hist if p), rel=1e-12)


def test_sharpness_of_degenerate_sizes() -> None:
    assert features.laplacian_variance(np.zeros((2, 9), np.uint8)) is None
    assert features.tenengrad(np.zeros((9, 2), np.uint8)) is None
    assert features.laplacian_variance(np.zeros((3, 3), np.uint8)) == 0.0


def test_cosine_table_matches_libm_within_its_scale() -> None:
    table = features.cosine_table(12, 48)
    for u in (0, 1, 7, 11):
        for x in (0, 5, 47):
            assert abs(table[u, x] - round(math.cos(math.pi * (2 * x + 1) * u / 96) * 65536)) <= 1


def float_reference_hash(img: Image.Image) -> bytes:
    """Independent float DCT with libm cosines; agrees with the integer hash when no coefficient sits on the median."""
    px = np.asarray(img.convert("L").resize((48, 48), Image.Resampling.BOX), dtype=np.float64)
    c = np.array([[math.cos(math.pi * (2 * x + 1) * u / 96) for x in range(48)] for u in range(12)])
    coef = (c @ px @ c.T).reshape(-1)
    median = sorted(coef[1:])[len(coef[1:]) // 2]
    bits = "".join("1" if v > median else "0" for v in coef)
    return int(bits, 2).to_bytes(18, "big")


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_phash_agrees_with_float_reference_on_noise(seed: int) -> None:
    img = h.noise(96, 64, seed)
    assert features.phash(img, 144) == float_reference_hash(img)


def test_phash_depends_on_pixels_not_encoding() -> None:
    img = h.noise(96, 64, 9)
    png = Image.open(io.BytesIO(h.encode(img, "PNG")))
    bmp = Image.open(io.BytesIO(h.encode(img, "BMP")))
    assert features.phash(png, 144) == features.phash(bmp, 144) == features.phash(img, 144)
    assert features.phash(h.noise(96, 64, 10), 144) != features.phash(img, 144)
    assert len(features.phash(img, 144)) == 18


@given(
    st.integers(min_value=0, max_value=255),
    st.integers(min_value=1, max_value=40),
    st.integers(min_value=1, max_value=40),
)
def test_phash_of_any_flat_image_is_the_dc_bit_only(value: int, w: int, hgt: int) -> None:
    expected = bytes([0x80]) + bytes(17) if value > 0 else bytes(18)  # a black image's DC ties the median (0)
    assert features.phash(Image.new("RGB", (w, hgt), (value,) * 3), 144) == expected


def test_long_side_sizes() -> None:
    assert features.long_side_size(96, 64, 48, upscale=False) == (48, 32)
    assert features.long_side_size(64, 96, 48, upscale=False) == (32, 48)
    assert features.long_side_size(20, 10, 48, upscale=False) == (20, 10)  # never upscaled
    assert features.long_side_size(20, 10, 40, upscale=True) == (40, 20)
    assert features.long_side_size(1000, 1, 10, upscale=False) == (10, 1)  # the short side never reaches 0


def test_jpeg_quality_estimate_tracks_the_encoder_setting() -> None:
    for q in (30, 50, 75, 90, 95):
        im = Image.open(io.BytesIO(h.encode(h.noise(64, 64, 1), "JPEG", quality=q)))
        assert features.jpeg_quality_estimate(h.quantization(im)) == pytest.approx(q, abs=1.0)
    assert features.jpeg_quality_estimate(None) is None


def test_thumbnail_has_configured_size_and_quality() -> None:
    data = thumbs.encode_thumbnail(h.noise(300, 200, 2), 64, 80)
    out = Image.open(io.BytesIO(data))
    assert (out.format, out.size) == ("JPEG", (64, 43))
    assert features.jpeg_quality_estimate(h.quantization(out)) == pytest.approx(80, abs=1.0)
    assert data == thumbs.encode_thumbnail(h.noise(300, 200, 2), 64, 80)  # deterministic bytes
    small = Image.open(io.BytesIO(thumbs.encode_thumbnail(h.noise(30, 20, 2), 64, 80)))
    assert small.size == (30, 20)


def test_zero_variance_checks_every_band() -> None:
    assert features.is_zero_variance(Image.new("RGB", (5, 5), (3, 3, 3)))
    almost = Image.new("RGB", (5, 5), (3, 3, 3))
    almost.putpixel((4, 4), (3, 3, 4))
    assert not features.is_zero_variance(almost)
    assert features.is_zero_variance(Image.new("L", (5, 5), 9))


def test_high_depth_flat_image_does_not_divide_by_zero() -> None:
    flat = Image.frombytes("F", (2, 1), np.array([3.0, 3.0], "<f4").tobytes())
    assert list(features.high_depth_to_l(flat).tobytes()) == [0, 0]
    ramp = Image.frombytes("F", (3, 1), np.array([0.0, 0.5, 1.0], "<f4").tobytes())
    assert list(features.high_depth_to_l(ramp).tobytes()) == [
        0,
        128,
        255,
    ]  # min-max normalised, unlike Pillow's clip
