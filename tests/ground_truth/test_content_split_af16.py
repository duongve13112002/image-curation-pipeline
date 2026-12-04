"""F-081 / R-007: byte-identical gold images in different folders must share a split."""

from pathlib import Path

import pytest
from gt_helpers import gt_values, settings_of
from PIL import Image

from curation.ground_truth.build import build_context
from curation.ground_truth.config import ScenarioSettings
from curation.ground_truth.gold import scan_gold
from curation.ground_truth.rng import Stream
from curation.ground_truth.scenarios import shared_keyword_folders, units_of
from curation.ground_truth.split import FolderUnit, PinError, assign_split


def test_duplicate_content_split(tmp_path: Path) -> None:
    for name in ("cats", "cars"):
        (tmp_path / "gold" / name).mkdir(parents=True)
    image = tmp_path / "gold" / "cats" / "shared.png"
    Image.new("RGB", (8, 8), "red").save(image)
    (tmp_path / "gold" / "cars" / "shared.png").write_bytes(image.read_bytes())
    settings = settings_of(gt_values())
    gold = scan_gold(tmp_path / "gold", (), settings.folder_mode)
    side = build_context(settings, gold, tmp_path).split.side
    assert side["cats"] == side["cars"]


def test_content_duplicate_with_conflicting_pins_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "gold"
    for name in ("cats", "cars"):
        (root / name).mkdir(parents=True)
        Image.new("RGB", (2, 2)).save(root / name / "a.png")
    settings = settings_of(gt_values())
    units = units_of(scan_gold(root, (), settings.folder_mode).folders)
    with pytest.raises(PinError, match="shared keyword or content"):
        assign_split(units, "per_folder", 0.5, Stream(4, "split"), {"cats": "dev", "cars": "test"})


def test_content_groups_are_transitive() -> None:
    units = [
        FolderUnit("a", frozenset(), 1, frozenset({"h1"})),
        FolderUnit("b", frozenset(), 2, frozenset({"h1", "h2"})),
        FolderUnit("c", frozenset(), 1, frozenset({"h2"})),
    ]
    split = assign_split(units, "per_folder", 0.5, Stream(4, "split"))
    assert len({split.side[n] for n in ("a", "b", "c")}) == 1
    assert len({split.group[n] for n in ("a", "b", "c")}) == 1


def test_duplicate_content_does_not_create_a_shared_keyword_scenario(tmp_path: Path) -> None:
    root = tmp_path / "gold"
    for name in ("cats", "cars"):
        (root / name).mkdir(parents=True)
        Image.new("RGB", (2, 2)).save(root / name / "a.png")
    settings = settings_of(gt_values())
    gold = scan_gold(root, (), settings.folder_mode)
    plan = shared_keyword_folders(
        build_context(settings, gold, tmp_path),
        ScenarioSettings("shared_keyword_folders", True, 1, {}),
        Stream(4, "test"),
    )
    assert plan.skipped_reason == "no two gold folders share a keyword"
