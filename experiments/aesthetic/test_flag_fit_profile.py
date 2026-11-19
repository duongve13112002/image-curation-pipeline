import json
from pathlib import Path
from typing import Any

import pytest

from experiments.aesthetic.profile import load_profile
from experiments.aesthetic.test_profile import _ready_profile


def _fitted() -> dict[str, Any]:
    data = _ready_profile()
    data["metrics"] = {
        "human_low_cut": 2.0,
        "flag_cut": "fit_from_tune",
        "flag_fit": {
            "target_recall": 0.9,
            "fit_split": "tune",
            "report": "evidence/aesthetic/flag-fit.json",
            "max_flag_rate": 0.6,
            "sensitivity_targets": [0.8, 0.95],
        },
    }
    return data


def _load(tmp_path: Path, data: dict[str, Any]) -> dict[str, Any]:
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return load_profile(path, tmp_path)


def test_example_profile_carries_the_documented_flag_fit_block() -> None:
    example = json.loads(Path(__file__).with_name("profile.example.json").read_text(encoding="utf-8"))
    assert example["metrics"]["flag_cut"] == "fit_from_tune"
    assert example["metrics"]["flag_fit"]["target_recall"] == 0.9
    assert example["metrics"]["flag_fit"]["max_flag_rate"] == 0.6
    assert example["metrics"]["flag_fit"]["sensitivity_targets"] == [0.8, 0.95]


def test_sentinel_profile_loads_and_resolves_the_report_path(tmp_path: Path) -> None:
    metrics = _load(tmp_path, _fitted())["metrics"]
    assert metrics["flag_cut"] == "fit_from_tune"
    assert metrics["flag_fit"]["report"] == (tmp_path / "evidence" / "aesthetic" / "flag-fit.json").resolve()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("target_recall", 0.5),
        ("max_flag_rate", 1),
        ("sensitivity_targets", []),
        ("sensitivity_targets", [0.5]),
    ],
)
def test_flag_fit_overrides_are_accepted(tmp_path: Path, key: str, value: Any) -> None:
    data = _fitted()
    data["metrics"]["flag_fit"][key] = value
    assert _load(tmp_path, data)["metrics"]["flag_fit"][key] == value


def _drop(block: str) -> Any:
    return lambda data: data["metrics"]["flag_fit"].pop(block)


_REFUSALS: list[tuple[str, Any]] = [
    ("missing_flag_fit", lambda d: d["metrics"].pop("flag_fit")),  # sentinel without its block
    ("numeric_cut_with_block", lambda d: d["metrics"].update(flag_cut=3.0)),
    ("fit_from_gt_sentinel", lambda d: d["metrics"].update(flag_cut="fit_from_gt")),
    ("human_low_sentinel", lambda d: d["metrics"].update(human_low_cut="fit_from_tune")),
    ("missing_target", _drop("target_recall")),
    ("missing_ceiling", _drop("max_flag_rate")),
    ("missing_report", _drop("report")),
    ("missing_split", _drop("fit_split")),
    ("missing_sensitivity", _drop("sensitivity_targets")),
    ("extra_key", lambda d: d["metrics"]["flag_fit"].update(extra=1)),
    ("target_zero", lambda d: d["metrics"]["flag_fit"].update(target_recall=0)),
    ("target_above_one", lambda d: d["metrics"]["flag_fit"].update(target_recall=1.5)),
    ("target_bool", lambda d: d["metrics"]["flag_fit"].update(target_recall=True)),
    ("target_text", lambda d: d["metrics"]["flag_fit"].update(target_recall="0.9")),
    ("ceiling_zero", lambda d: d["metrics"]["flag_fit"].update(max_flag_rate=0)),
    ("ceiling_above_one", lambda d: d["metrics"]["flag_fit"].update(max_flag_rate=2)),
    ("split_test", lambda d: d["metrics"]["flag_fit"].update(fit_split="test")),
    ("split_train", lambda d: d["metrics"]["flag_fit"].update(fit_split="train")),
    ("sensitivity_out_of_range", lambda d: d["metrics"]["flag_fit"].update(sensitivity_targets=[0.5, 2])),
    ("sensitivity_duplicate", lambda d: d["metrics"]["flag_fit"].update(sensitivity_targets=[0.5, 0.5])),
    ("sensitivity_not_list", lambda d: d["metrics"]["flag_fit"].update(sensitivity_targets=0.5)),
    ("report_outside_evidence", lambda d: d["metrics"]["flag_fit"].update(report="data/flag-fit.json")),
    ("report_nested", lambda d: d["metrics"]["flag_fit"].update(report="evidence/aesthetic/sub/f.json")),
    ("report_absolute", lambda d: d["metrics"]["flag_fit"].update(report="/evidence/aesthetic/f.json")),
    (
        "report_is_evaluate_output",
        lambda d: d["metrics"]["flag_fit"].update(report="evidence/aesthetic/report.json"),
    ),
]


@pytest.mark.parametrize(("name", "mutate"), _REFUSALS, ids=[name for name, _ in _REFUSALS])
def test_flag_fit_refusals(tmp_path: Path, name: str, mutate: Any) -> None:
    assert _load(tmp_path, _fitted())
    data = _fitted()
    mutate(data)
    with pytest.raises(ValueError):
        _load(tmp_path, data)
