"""T-REFINFO B1 G guard (decisions 273, 274): a gold folder may hold a reference folder; its images become
`GoldFolder.references` in natural order and are never rows; any other subfolder is still refused; a gold set without
reference folders keeps its digest."""

from __future__ import annotations

from pathlib import Path

import pytest
from gt_helpers import folder_mode_values, gt_values, make_image, override, settings_of

from curation.ground_truth.errors import GoldError
from curation.ground_truth.gold import scan_gold


def _gold(root: Path) -> Path:
    gold = root / "gold"
    (gold / "cats" / "Reference").mkdir(parents=True)
    make_image(gold / "cats" / "a.png", "a")
    for name in ("r10.png", "r2.png", "r1.png"):
        make_image(gold / "cats" / "Reference" / name, name)
    return gold


def test_references_are_read_in_natural_order_and_never_rows(tmp_path: Path) -> None:
    fm = settings_of(gt_values()).folder_mode
    gold = scan_gold(_gold(tmp_path), (), fm)
    (cats,) = gold.folders
    assert [i.name for i in cats.images] == ["a.png"]
    assert [r.name for r in cats.references] == ["r1.png", "r2.png", "r10.png"]
    assert {r.folder for r in cats.references} == {"cats/Reference"}


def test_references_enter_the_digest_and_a_plain_gold_set_keeps_its_digest(tmp_path: Path) -> None:
    fm = settings_of(gt_values()).folder_mode
    root = _gold(tmp_path)
    with_refs = scan_gold(root, (), fm).fingerprint
    for f in (root / "cats" / "Reference").iterdir():
        f.unlink()
    (root / "cats" / "Reference").rmdir()
    plain = scan_gold(root, (), fm)
    assert plain.fingerprint != with_refs and plain.folders[0].references == ()


@pytest.mark.parametrize(
    ("dotted", "value"),
    [
        ("input.folder_mode.reference_folder.enabled", False),
        ("input.folder_mode.reference_folder.name", "refs"),
    ],
)
def test_another_subfolder_is_still_refused(tmp_path: Path, dotted: str, value: object) -> None:
    changed = override({"input": {"folder_mode": folder_mode_values()}}, dotted, value)
    fm_values = changed["input"]["folder_mode"]
    fm = settings_of(gt_values(), fm_values).folder_mode
    with pytest.raises(GoldError, match="holds a folder Reference"):
        scan_gold(_gold(tmp_path), (), fm)


def test_a_non_image_in_a_reference_folder_is_refused(tmp_path: Path) -> None:
    root = _gold(tmp_path)
    (root / "cats" / "Reference" / "notes.txt").write_bytes(b"x")
    with pytest.raises(GoldError, match="not an image"):
        scan_gold(root, (), settings_of(gt_values()).folder_mode)
