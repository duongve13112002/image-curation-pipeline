import hashlib
import runpy
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image

from experiments.aesthetic.qjudger import (
    QJudgerSettings,
    judge_prompt_parts,
    load_prompt_data,
    parse_checklist,
    prepare_judge_image,
    reduce_checklist,
)


def test_prompt_sources_and_checklist_reduction() -> None:
    settings = QJudgerSettings("dataset_label", "", 0, 60, 100)
    assert settings.prompt("  portrait  ") == "  portrait  "
    assert settings.reduce_aesthetics([0, 1, 2, None]) == pytest.approx(160 / 3)
    assert settings.reduce_aesthetics([0]) == 0
    assert settings.reduce_aesthetics([2]) == 100
    assert settings.reduce_aesthetics([None, None]) is None
    fixed = QJudgerSettings("fixed", "a photograph", 2, 3, 7)
    assert fixed.prompt("") == "a photograph"
    assert fixed.reduce_aesthetics([0, 2]) == 4.5
    with pytest.raises(ValueError):
        settings.prompt("")
    with pytest.raises(ValueError):
        settings.reduce_aesthetics([True])
    with pytest.raises(ValueError):
        QJudgerSettings("fixed", "", 0, 60, 100)


def test_parse_and_repair_checklist() -> None:
    config = QJudgerSettings("fixed", "photo", 2, 10, 40)
    parsed = parse_checklist(
        'ignored </think> prefix {"wrong": {"Lighting & Atmosphere": {"score": 2}}, '
        '"Composition": {"Composition": {"score": "N/A"}}} suffix'
    )
    assert parsed is not None
    assert reduce_checklist(parsed, config) == 40
    flat = {"Composition": {"score": "0"}, "Color Harmony": {"score": 1}}
    assert reduce_checklist(flat, config) == 6
    assert reduce_checklist({"Composition": {"score": "N/A"}}, config) is None
    assert parse_checklist("invalid") is None


@settings(derandomize=True, max_examples=100, deadline=None)
@given(st.text())
def test_parse_checklist_arbitrary_text_never_raises(text: str) -> None:
    result = parse_checklist(text)
    assert result is None or isinstance(result, dict)


def test_pinned_prompt_data_matches_upstream() -> None:
    path = Path(__file__).with_name("qjudger_prompts.json")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    prompts = load_prompt_data(path, digest)
    system, before, after = judge_prompt_parts(prompts, "theme")
    assert system == prompts["SYSTEM_PROMPT"] and "theme" in before and "Aesthetics" in after
    with pytest.raises(ValueError, match="SHA-256"):
        load_prompt_data(path, "0" * 64)
    source = Path("D:/Project_github/image-curation-pipeline/.tmp/qib-src/checklists.py")
    if not source.is_file():
        pytest.skip("PM-supplied upstream source is absent")
    upstream = runpy.run_path(str(source))
    for key in ("SYSTEM_PROMPT", "USER_PROMPT_TEMPLATE", "AESTHETICS_CHECKLIST"):
        assert prompts[key] == upstream[key]


def test_image_preparation_modes_and_refusal() -> None:
    image = Image.new("RGB", (1200, 600))
    assert prepare_judge_image(image, mode="upstream_square_1024", max_side=10).size == (1024, 1024)
    assert prepare_judge_image(image, mode="keep_ratio_max_side", max_side=100).size == (100, 50)
    with pytest.raises(ValueError):
        prepare_judge_image(image, mode="keep_ratio_max_side", max_side=0)
