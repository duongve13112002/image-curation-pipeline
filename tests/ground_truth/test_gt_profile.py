"""The example profiles and the build command: the shipped `ground_truth` blocks must be accepted by the builder."""

from __future__ import annotations

from pathlib import Path

import pytest

from curation.ground_truth import GroundTruthSettings
from curation.ground_truth.__main__ import main
from curation.profile import load_profile

REPO = Path(__file__).resolve().parents[2]
PROFILES = ("configs/curation.example.yaml", "configs/curation.dev.example.yaml")


@pytest.mark.parametrize("profile", PROFILES)
def test_gt_example_profile_block_is_accepted(profile: str) -> None:
    settings = GroundTruthSettings.from_config(load_profile(REPO / profile, project_root=REPO))
    assert settings.min_items_per_class == "design_required" or isinstance(settings.min_items_per_class, int)
    assert {s.kind for s in settings.scenarios.values()} >= {"merged_folders", "near_duplicates"}
    assert settings.folder_mode.separator and settings.materialise in ("copies", "manifests")


def test_gt_build_command_refuses_a_bad_profile_with_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("not: a profile\n", encoding="utf-8")
    assert main(["build", "--profile", str(bad), "--project-root", str(tmp_path), "--run-id", "r1"]) == 2
    assert "refused" in capsys.readouterr().err
