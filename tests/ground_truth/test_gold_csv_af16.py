"""F-040 / R-013: production gold scanning must respect the source mapping CSV."""

import os
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from gt_helpers import folder_mode_values, gt_values, settings_of
from PIL import Image

from curation.ground_truth.build import build_context
from curation.ground_truth.config import FolderModeSettings, ScenarioSettings
from curation.ground_truth.errors import GoldChangedError, GoldError, GroundTruthConfigError
from curation.ground_truth.gold import listing_signature, scan_gold
from curation.ground_truth.plan import finish_opaque
from curation.ground_truth.rng import Stream
from curation.ground_truth.scenarios import concept_out, gold_baseline, split_folder


def test_production_scan_uses_mapping_csv(tmp_path: Path) -> None:
    config = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "configs/curation.example.yaml").read_text(encoding="utf-8")
    )
    fm = FolderModeSettings.from_values(config["input"]["folder_mode"])
    for name in ("folder_a", "folder_b"):
        (tmp_path / name).mkdir()
        Image.new("RGB", (2, 2)).save(tmp_path / name / "a.png")
    (tmp_path / fm.csv_name).write_text(
        "folder,name,description\nfolder_a,feline,cat\nfolder_b,feline,cat\n", encoding="utf-8"
    )
    gold = scan_gold(tmp_path, (), fm)
    assert [f.keywords for f in gold.folders] == [("feline",), ("feline",)]


def test_baseline_propagates_csv_metadata(tmp_path: Path) -> None:
    settings = settings_of(gt_values())
    root = tmp_path / "gold"
    (root / "cats").mkdir(parents=True)
    Image.new("RGB", (2, 2)).save(root / "cats" / "a.png")
    Image.new("RGB", (2, 2), "red").save(root / "cats" / "b.png")
    (root / settings.folder_mode.csv_name).write_text(
        "folder,name,description\ncats,feline,cat description\n", encoding="utf-8"
    )
    gold = scan_gold(root, (), settings.folder_mode)
    ctx = build_context(settings, gold, tmp_path)
    plan = gold_baseline(ctx, cast(ScenarioSettings, None), Stream(1, "test"))
    metadata = [e for e in plan.entries if e.role in {"concept", "csv"}]
    assert metadata, "CSV-derived metadata is absent from the generated baseline"
    assert any(b"feline" in (e.data or b"") and b"cat description" in (e.data or b"") for e in metadata)
    renamed = finish_opaque(
        Stream(2, "test"),
        [],
        {"renamed": concept_out(gold.folders[0])},
        folder_mode=settings.folder_mode,
        mixed_folders=set(),
        omitted=[],
        ops=[],
        report={},
    )
    csv_entry = next(entry for entry in renamed.entries if entry.role == "csv")
    assert csv_entry.data is not None
    assert b"renamed,feline,cat description" in csv_entry.data
    split = split_folder(ctx, ScenarioSettings("split_folder", True, 1, {"parts": 2}), Stream(3, "test"))
    assert split.skipped_reason is None
    csv_entry = next(entry for entry in split.entries if entry.role == "csv")
    assert csv_entry.data is not None
    assert csv_entry.data.count(b"feline,cat description") == 2


def test_csv_change_after_scan_is_refused(tmp_path: Path) -> None:
    settings = settings_of(gt_values())
    root = tmp_path / "gold"
    (root / "cats").mkdir(parents=True)
    Image.new("RGB", (2, 2)).save(root / "cats" / "a.png")
    mapping = root / settings.folder_mode.csv_name
    mapping.write_text("folder,name,description\ncats,feline,cat\n", encoding="utf-8")
    gold = scan_gold(root, (), settings.folder_mode)
    mapping.write_text("folder,name,description\ncats,canine,dog\n", encoding="utf-8")
    with pytest.raises(GoldChangedError, match="mapping CSV"):
        listing_signature(gold)


def test_csv_format_overrides_and_invalid_encoding(tmp_path: Path) -> None:
    fm = folder_mode_values()
    fm["concept_csv"].update(
        auto_name="override.csv",
        encoding="utf-16",
        header=False,
        folder_column=2,
        name_column=3,
        description_column=1,
    )
    fm["keyword_separator"] = ";"
    settings = settings_of(gt_values(), fm)
    root = tmp_path / "gold"
    (root / "cats").mkdir(parents=True)
    Image.new("RGB", (2, 2)).save(root / "cats" / "a.png")
    (root / settings.folder_mode.csv_name).write_text("cat description,cats,feline;chat\n", encoding="utf-16")
    gold = scan_gold(root, (), settings.folder_mode)
    assert gold.folders[0].keywords == ("feline", "chat")
    plan = gold_baseline(
        build_context(settings, gold, tmp_path), cast(ScenarioSettings, None), Stream(1, "test")
    )
    csv_entry = next(entry for entry in plan.entries if entry.role == "csv")
    assert csv_entry.data is not None
    assert "cat description,cats,feline;chat" in csv_entry.data.decode("utf-16")
    fm["concept_csv"]["encoding"] = "invalid-encoding-af16"
    with pytest.raises(GroundTruthConfigError, match="encoding"):
        settings_of(gt_values(), fm)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("auto_name", ""),
        ("header", "yes"),
        ("folder_column", 0),
        ("name_column", 0),
        ("description_column", 0),
        ("name_column_enabled", "yes"),
    ],
)
def test_invalid_csv_format_values_are_refused(field: str, bad: object) -> None:
    fm = folder_mode_values()
    fm["concept_csv"][field] = bad
    with pytest.raises(GroundTruthConfigError, match=field):
        settings_of(gt_values(), fm)


def test_invalid_metadata_precedence_is_refused() -> None:
    fm = folder_mode_values()
    fm["precedence"] = ["unknown"]
    with pytest.raises(GroundTruthConfigError, match="precedence"):
        settings_of(gt_values(), fm)


def test_text_file_overrides_and_disable(tmp_path: Path) -> None:
    fm = folder_mode_values()
    fm["concept_text_file"].update(names=["other.txt"], encoding="latin-1")
    settings = settings_of(gt_values(), fm)
    (tmp_path / "cats").mkdir()
    Image.new("RGB", (2, 2)).save(tmp_path / "cats" / "a.png")
    (tmp_path / "cats" / "other.txt").write_bytes("Café\nDescription".encode("latin-1"))
    assert scan_gold(tmp_path, (), settings.folder_mode).folders[0].keywords == ("Café",)
    fm["concept_text_file"]["enabled"] = False
    assert scan_gold(tmp_path, (), settings_of(gt_values(), fm).folder_mode).folders[0].keywords == ("cats",)


@pytest.mark.parametrize(("field", "bad"), [("names", []), ("encoding", "invalid-af16"), ("enabled", "yes")])
def test_invalid_text_file_values_are_refused(field: str, bad: object) -> None:
    fm = folder_mode_values()
    fm["concept_text_file"][field] = bad
    with pytest.raises(GroundTruthConfigError, match=field):
        settings_of(gt_values(), fm)


@pytest.mark.parametrize(
    "name", ["", ".", "..", "/absolute.txt", "C:relative.txt", "a/b.txt", "a\\b.txt", "a/../file.txt"]
)
@pytest.mark.parametrize("field", ["text", "csv"])
def test_folder_metadata_filename_refused_at_settings_load(field: str, name: str) -> None:
    fm = folder_mode_values()
    if field == "text":
        fm["concept_text_file"]["names"] = [name]
        key = "concept_text_file.names"
    else:
        fm["concept_csv"]["auto_name"] = name
        key = "concept_csv.auto_name"
    with pytest.raises(GroundTruthConfigError, match=key):
        FolderModeSettings.from_values(fm)


def test_folder_metadata_filenames_allow_non_default_unicode() -> None:
    fm = folder_mode_values()
    fm["concept_text_file"]["names"] = ["描述.txt"]
    fm["concept_csv"]["auto_name"] = "映射.csv"
    settings = FolderModeSettings.from_values(fm)
    assert settings.text_names == ("描述.txt",) and settings.csv_name == "映射.csv"


def test_parent_filename_refused_at_filesystem_root(monkeypatch: pytest.MonkeyPatch) -> None:
    fm = folder_mode_values()
    fm["concept_text_file"]["names"] = [".."]
    monkeypatch.chdir(Path(Path.cwd().anchor))
    with pytest.raises(GroundTruthConfigError, match="concept_text_file.names"):
        FolderModeSettings.from_values(fm)


def test_folder_metadata_filename_resolving_outside_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    outside = tmp_path / "outside"
    base.mkdir()
    outside.mkdir()
    if os.name == "nt":
        import _winapi

        cast(Any, _winapi).CreateJunction(str(outside), str(base / "linked"))
    else:
        (base / "linked").symlink_to(outside, target_is_directory=True)
    monkeypatch.chdir(base)
    fm = folder_mode_values()
    fm["concept_text_file"]["names"] = ["linked"]
    with pytest.raises(GroundTruthConfigError, match="concept_text_file.names"):
        FolderModeSettings.from_values(fm)


def test_gold_csv_match_override_changes_resolution(tmp_path: Path) -> None:
    fm = folder_mode_values()
    fm["csv_match"] = {"by": ["leaf_name"], "unicode_normalization": "NFKC", "trim": False}
    settings = settings_of(gt_values(), fm)
    (tmp_path / "1").mkdir()
    Image.new("RGB", (2, 2)).save(tmp_path / "1" / "a.png")
    mapping = tmp_path / settings.folder_mode.csv_name
    mapping.write_text("folder,name,description\n①,mapped,description\n", encoding="utf-8")
    assert scan_gold(tmp_path, (), settings.folder_mode).folders[0].keywords == ("mapped",)
    mapping.write_text("folder,name,description\n ① ,mapped,description\n", encoding="utf-8")
    assert scan_gold(tmp_path, (), settings.folder_mode).folders[0].keywords == ("1",)


@pytest.mark.parametrize(
    ("field", "bad"), [("by", []), ("unicode_normalization", "invalid"), ("trim", "yes")]
)
def test_invalid_csv_match_is_refused(field: str, bad: object) -> None:
    fm = folder_mode_values()
    fm["csv_match"][field] = bad
    with pytest.raises(GroundTruthConfigError, match=field):
        settings_of(gt_values(), fm)


def test_csv_name_cannot_escape_gold_root(tmp_path: Path) -> None:
    fm = folder_mode_values()
    fm["concept_csv"]["auto_name"] = "../mapping.csv"
    with pytest.raises(GroundTruthConfigError, match="concept_csv.auto_name"):
        settings_of(gt_values(), fm)


@pytest.mark.parametrize(
    "name",
    [
        "/outside/mapping.csv",
        pytest.param(
            "C:mapping.csv", marks=pytest.mark.skipif(os.name != "nt", reason="Windows drive-relative path")
        ),
    ],
)
def test_csv_absolute_and_drive_relative_names_are_refused(tmp_path: Path, name: str) -> None:
    fm = folder_mode_values()
    fm["concept_csv"]["auto_name"] = name
    with pytest.raises(GroundTruthConfigError, match="concept_csv.auto_name"):
        settings_of(gt_values(), fm)


@pytest.mark.parametrize(("winner", "text_name"), [("csv", "cats"), ("csv", ""), ("text_file", "cats")])
def test_description_conflict_when_winner_description_is_empty(
    tmp_path: Path, winner: str, text_name: str
) -> None:
    fm = folder_mode_values()
    fm["precedence"] = [winner, "text_file" if winner == "csv" else "csv", "folder_name"]
    (tmp_path / "cats").mkdir()
    Image.new("RGB", (2, 2)).save(tmp_path / "cats" / "a.png")
    text_desc, csv_desc = ("text description", "") if winner == "csv" else ("", "CSV description")
    (tmp_path / "cats" / "info.txt").write_text(f"{text_name}\n{text_desc}", encoding="utf-8")
    (tmp_path / "mapping.csv").write_text(
        f"folder,name,description\ncats,cats,{csv_desc}\n", encoding="utf-8"
    )
    with pytest.warns(RuntimeWarning, match="metadata conflict"):
        result = scan_gold(tmp_path, (), settings_of(gt_values(), fm).folder_mode)
    assert "text_csv:conflict" in result.folders[0].keyword_problems


def test_bad_csv_encoding_is_refused_with_filename(tmp_path: Path) -> None:
    settings = settings_of(gt_values())
    (tmp_path / settings.folder_mode.csv_name).write_bytes(b"\xff")
    with pytest.raises(GoldError, match=settings.folder_mode.csv_name):
        scan_gold(tmp_path, (), settings.folder_mode)


def test_csv_description_with_name_column_disabled_is_preserved(tmp_path: Path) -> None:
    fm = folder_mode_values()
    fm["concept_csv"]["name_column_enabled"] = False
    settings = settings_of(gt_values(), fm)
    (tmp_path / "cats").mkdir()
    Image.new("RGB", (2, 2)).save(tmp_path / "cats" / "a.png")
    (tmp_path / settings.folder_mode.csv_name).write_text(
        "folder,name,description\ncats,ignored,description\n"
    )
    gold = scan_gold(tmp_path, (), settings.folder_mode)
    assert gold.folders[0].keywords == ("cats",)
    assert gold.folders[0].description == "description"
    plan = gold_baseline(
        build_context(settings, gold, tmp_path), cast(ScenarioSettings, None), Stream(1, "test")
    )
    csv_entry = next(entry for entry in plan.entries if entry.role == "csv")
    assert csv_entry.data is not None and b"description" in csv_entry.data


@pytest.mark.parametrize(
    "precedence", [["text_file", "csv", "folder_name"], ["csv", "text_file", "folder_name"]]
)
def test_gold_reports_text_csv_conflict_in_both_orders(tmp_path: Path, precedence: list[str]) -> None:
    fm = folder_mode_values()
    fm["precedence"] = precedence
    settings = settings_of(gt_values(), fm)
    (tmp_path / "cats").mkdir()
    Image.new("RGB", (2, 2)).save(tmp_path / "cats" / "a.png")
    (tmp_path / "cats" / "info.txt").write_text("text name", encoding="utf-8")
    (tmp_path / settings.folder_mode.csv_name).write_text("folder,name,description\ncats,csv name,\n")
    with pytest.warns(RuntimeWarning, match="metadata conflict"):
        gold = scan_gold(tmp_path, (), settings.folder_mode)
    assert "text_csv:conflict" in gold.folders[0].keyword_problems


def test_shadowed_text_changes_gold_fingerprint(tmp_path: Path) -> None:
    fm = folder_mode_values()
    fm["precedence"] = ["csv", "text_file", "folder_name"]
    settings = settings_of(gt_values(), fm)
    (tmp_path / "cats").mkdir()
    Image.new("RGB", (2, 2)).save(tmp_path / "cats" / "a.png")
    text = tmp_path / "cats" / "info.txt"
    text.write_text("other", encoding="utf-8")
    (tmp_path / settings.folder_mode.csv_name).write_text("folder,name,description\ncats,cat,\n")
    with pytest.warns(RuntimeWarning, match="metadata conflict"):
        before = scan_gold(tmp_path, (), settings.folder_mode)
    text.write_text("cat", encoding="utf-8")
    after = scan_gold(tmp_path, (), settings.folder_mode)
    assert before.fingerprint != after.fingerprint
    assert not after.folders[0].keyword_problems
