"""T-008b: the real PP-OCRv6 detector files (tiny, small, medium) through the real adapter on the CPU. OPT-IN: runs only with
`-m real_models`, and skips when the files are absent.

The files live in the main checkout's `models/` (a worktree has none). Point `T008B_MODELS_DIR` at that folder, or run from
the project root that holds it:

    <venv python> -B tools/agent-workflow/test_slot.py -- <venv python> -B -m pytest tests/gpu_pass/test_t008b_real_detector.py -m real_models -q

What it proves: the registry's size and SHA-256 equal the file's; the adapter loads each tier on the CPU provider and accepts
its graph; on a synthetic image of rendered text the fraction is higher than on a plain image, in both `area_mode`s.
What it does not prove: anything about real photographs, thresholds, the GPU or model quality (the deciding experiment and
the dev-GPU smoke are separate, authorised work). The rendered text is a synthetic fixture, the content is never read.

Platform note (Linux and Python 3.11): onnxruntime CPU and Pillow's built-in font renderer (needs FreeType, skipped
without); no OS call."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from curation.gpu_pass.adapters.onnx_text_detector import OnnxTextDetectorAdapter
from curation.gpu_pass.preprocess import prepare
from curation.gpu_pass.settings import ModelSpec, parse_model_entry
from curation.profile import load_profile, thaw

pytestmark = pytest.mark.real_models

REPO = Path(__file__).resolve().parents[2]
MODELS = Path(os.environ.get("T008B_MODELS_DIR", str(REPO / "models")))
TIERS = ("ppocrv6-tiny-det", "ppocrv6-small-det", "ppocrv6-medium-det")
LINES = (
    "Quarterly report 2026",
    "Terms and conditions apply",
    "Name Address Phone Email",
    "Total 1,234.56 USD",
)


def _spec(name: str, area_mode: str) -> ModelSpec:
    cfg = load_profile(REPO / "configs" / "curation.dev.example.yaml", project_root=REPO)
    entry = dict(thaw(cfg.values)["models"][name])
    entry["postprocess"] = {**entry["postprocess"], "area_mode": area_mode}
    return parse_model_entry(name, entry)


def _file(name: str, spec: ModelSpec) -> Path:
    path = MODELS / name / spec.files[0].path
    if not path.is_file():
        pytest.skip(f"{path} is absent (the model files are in the main checkout's models/)")
    return path


def _text_image() -> Image.Image:
    try:
        font = ImageFont.load_default(size=36)
    except (TypeError, OSError):
        pytest.skip("this Pillow build has no FreeType font renderer")
    img = Image.new("RGB", (640, 480), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    for n, line in enumerate(LINES * 2):
        draw.text((24, 16 + 58 * n), line, fill=(10, 10, 10), font=font)
    return img


def _plain_images() -> list[Image.Image]:
    ramp = np.tile(np.linspace(40, 215, 640, dtype=np.uint8), (480, 1))
    return [Image.new("RGB", (640, 480), (255, 255, 255)), Image.fromarray(np.stack([ramp] * 3, axis=2))]


@pytest.mark.parametrize("area_mode", ["map", "boxes"])
@pytest.mark.parametrize("name", TIERS)
def test_t008b_the_fraction_is_higher_on_rendered_text_than_on_a_plain_image(
    name: str, area_mode: str
) -> None:
    spec = _spec(name, area_mode)
    path = _file(name, spec)
    data = path.read_bytes()
    assert len(data) == spec.files[0].size_bytes and hashlib.sha256(data).hexdigest() == spec.files[0].sha256
    adapter = OnnxTextDetectorAdapter(spec)
    adapter.load({spec.files[0].path: path}, "cpu")
    try:
        batch = [prepare(img, spec.input) for img in [_text_image(), *_plain_images()]]
        assert batch[0].shape == (3, 480, 640)  # 640 x 480 are multiples of 32: no resize, no padding
        text, *plain = adapter.run(batch).ravel().tolist()
    finally:
        adapter.unload()
    print(f"{name} {area_mode}: text {text:.4f}, plain {plain[0]:.4f} and {plain[1]:.4f}")
    # criteria declared before the final run: text above every plain image; the white page (no structure at all) far below.
    # A smooth gradient is a harder negative: the small tier's `map` mode scored it 0.116 against 0.140 for the text
    # (the box score filter of `boxes` mode removed it), so only the ordering is required of it. Recorded in the task file.
    assert 0.0 <= min(plain) and max(plain) < text <= 1.0
    assert text > 0.01 and plain[0] < 0.5 * text
