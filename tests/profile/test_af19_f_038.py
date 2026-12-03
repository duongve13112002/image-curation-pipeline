"""F-038 / R-007: configured Claude model IDs must resolve to the same family."""

from pathlib import Path

import yaml

from curation.ground_truth.silver import family_of


def test_example_claude_aliases_share_family(tmp_path: Path) -> None:
    config = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "configs/curation.example.yaml").read_text(encoding="utf-8")
    )
    families = config["ground_truth"]["silver"]["families"]
    judge = config["review"]["agents"]["providers"]["claude_example"]["model"]
    teacher = config["vlm"]["backends"]["cloud_claude"]["model"]["id"]
    assert family_of(judge, families) == family_of(teacher, families)
