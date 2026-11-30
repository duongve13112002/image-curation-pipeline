"""Pilot configuration uses explicit values with no missing-field fallbacks."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from curation.embedding_eval.aigc_config import PilotConfig


def example() -> dict[str, Any]:
    return {
        "models": [{"name": "a", "identity": "model@revision", "pipeline_profile": "configs/a.yaml"}],
        "download_budget_bytes": 2500000000,
        "seed": 3,
        "heldout_family": "other",
        "dev_fraction": 0.2,
        "test_fraction": 0.2,
        "dev_fpr_budget": 0.05,
        "confidence": 0.95,
        "max_fpr": 0.05,
        "min_recall": 0.8,
        "l2": 0.1,
        "max_iter": 100,
        "tolerance": 1e-8,
        "output_dir": "runs/t021p",
    }


@pytest.mark.parametrize("key", list(example()))
def test_missing_setting_is_refused(key: str) -> None:
    data = example()
    del data[key]
    with pytest.raises(ValueError, match=key):
        PilotConfig.from_dict(data)


def test_overrides_and_invalid_values() -> None:
    data = example()
    data["seed"] = 91
    data["heldout_family"] = "family-b"
    data["max_fpr"] = 0.03
    data["dev_fpr_budget"] = 0.02
    config = PilotConfig.from_dict(data)
    assert config.seed == 91 and config.heldout_family == "family-b" and config.max_fpr == 0.03
    for key, bad in (
        ("seed", -1),
        ("models", []),
        ("confidence", 1.0),
        ("l2", 0.0),
        ("output_dir", "../out"),
    ):
        changed = copy.deepcopy(data)
        changed[key] = bad
        with pytest.raises(ValueError):
            PilotConfig.from_dict(changed)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("models", [{"name": "b", "identity": "other@revision", "pipeline_profile": "other/b.yaml"}]),
        ("download_budget_bytes", 1200),
        ("seed", 91),
        ("heldout_family", "family-b"),
        ("dev_fraction", 0.3),
        ("test_fraction", 0.3),
        ("dev_fpr_budget", 0.1),
        ("confidence", 0.9),
        ("max_fpr", 0.03),
        ("min_recall", 0.7),
        ("l2", 0.2),
        ("max_iter", 25),
        ("tolerance", 0.0001),
        ("output_dir", "runs/t021p/alternate"),
    ],
)
def test_each_profile_override_reaches_the_parsed_config(key: str, value: Any) -> None:
    data = example()
    data[key] = value
    if key == "max_fpr":
        data["dev_fpr_budget"] = 0.02
    elif key == "dev_fpr_budget":
        data["max_fpr"] = 0.2
    parsed = PilotConfig.from_dict(data)
    if key == "models":
        assert parsed.models[0].name == value[0]["name"]
        assert parsed.models[0].pipeline_profile == value[0]["pipeline_profile"]
    else:
        assert getattr(parsed, key) == value


def test_example_profile_covers_both_dev_towers() -> None:
    root = Path(__file__).resolve().parents[2]
    profile = json.loads((root / "experiments/aigc_pilot.profile.example.json").read_text(encoding="utf-8"))
    config = PilotConfig.from_dict(profile)
    assert {model.pipeline_profile for model in config.models} == {
        "experiments/aigc_pilot.siglip.example.yaml",
        "experiments/aigc_pilot.qwen.example.yaml",
    }
    assert (config.confidence, config.max_fpr, config.min_recall) == (0.95, 0.05, 0.8)


def test_model_name_cannot_escape_a_report_or_run_id() -> None:
    data = example()
    data["models"][0]["name"] = "../escape"
    with pytest.raises(ValueError):
        PilotConfig.from_dict(data)


def test_development_budget_cannot_exceed_maximum() -> None:
    data = example()
    data["dev_fpr_budget"] = 0.06
    with pytest.raises(ValueError, match="dev_fpr_budget"):
        PilotConfig.from_dict(data)
    data["dev_fpr_budget"] = 0.0
    data["max_fpr"] = 0.0
    with pytest.raises(ValueError, match="max_fpr"):
        PilotConfig.from_dict(data)
