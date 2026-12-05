"""F-073, R-039: a read-only input nested inside scratch must be rejected."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "profile"))
from curation.profile import ProfileError
from profile_helpers import load_data, make_root, ready_data


def test_input_nested_in_scratch_is_rejected(tmp_path: Path) -> None:
    root = make_root(tmp_path / "project")
    config = ready_data(root)
    config["storage"]["scratch"]["path"] = str(root / "scratch")
    config["input"]["sources"][0]["root"] = str(root / "scratch" / "input")
    with pytest.raises(ProfileError, match="(?i)(scratch|read.only|input)"):
        load_data(root, config, mode="score")
