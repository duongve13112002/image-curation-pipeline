import json
from pathlib import Path

import pytest

from experiments.aesthetic.dataset_profile import load_dataset_profile


def test_profile_override_and_refusal(tmp_path: Path) -> None:
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({"labels": "data/labels", "seed": 9, "tune_count": 12}), encoding="utf-8")
    settings = load_dataset_profile(path, tmp_path)
    assert settings.seed == 9
    assert settings.tune_count == 12
    assert settings.labels == tmp_path / "data" / "labels"
    for invalid in [
        {"labels": "../outside", "seed": 9, "tune_count": 12},
        {"labels": "data", "seed": 9},
        {"labels": "data", "seed": True, "tune_count": 12},
        {"labels": "data", "seed": 9, "tune_count": 0},
    ]:
        path.write_text(json.dumps(invalid), encoding="utf-8")
        with pytest.raises(ValueError):
            load_dataset_profile(path, tmp_path)
    path.write_text('{"labels":"data","seed":1,"seed":2,"tune_count":2}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_dataset_profile(path, tmp_path)
    nested_root = tmp_path / "project"
    nested_root.mkdir()
    with pytest.raises(ValueError, match="profile escapes"):
        load_dataset_profile(path, nested_root)
