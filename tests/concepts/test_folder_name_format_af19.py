"""Decision 675: folder fallback formatting is configurable and scoped to fallback."""

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from curation.concepts.discover import FolderRules, SourceInput, discover
from curation.concepts.errors import ConceptsConfigError
from curation.ground_truth.gold import scan_gold


def profile():
    path = Path(__file__).resolve().parents[2] / "configs/curation.example.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_folder_fallback_format_and_precedence(tmp_path):
    class View:
        def stat(self, key):
            path = tmp_path / key
            return path.stat() if path.exists() else None

        def read(self, key):
            return (tmp_path / key).read_bytes()

    name = "Chợ__Bến+猫_屋"
    folder = tmp_path / name
    folder.mkdir()
    values = profile()
    values["input"]["folder_mode"]["keyword_separator"] = "+"
    source = SourceInput("main", str(tmp_path), "folder", "auto")

    def keywords():
        return discover(View(), source, FolderRules.from_values(values), {name: 1}).concepts[0].keywords

    assert keywords() == ("Chợ Bến", "猫 屋")
    values["input"]["folder_mode"]["folder_name_format"] = "verbatim"
    assert keywords() == (name,)
    (folder / "info.txt").write_text("A_B+C_D", encoding="utf-8")
    assert keywords() == ("A_B", "C_D")
    (folder / "info.txt").unlink()
    (tmp_path / "mapping.csv").write_text(
        f"folder,name,description\n{name},A_B+C_D,description\n", encoding="utf-8"
    )
    assert keywords() == ("A_B", "C_D")


@pytest.mark.parametrize("value", [None, "unknown"])
def test_folder_format_refuses_missing_or_unknown(value):
    values = profile()
    block = values["input"]["folder_mode"]
    if value is None:
        del block["folder_name_format"]
    else:
        block["folder_name_format"] = value
    with pytest.raises(ConceptsConfigError, match="folder_name_format"):
        FolderRules.from_values(values)


def test_gold_folder_uses_same_fallback(tmp_path):
    values = profile()
    block = values["input"]["folder_mode"]
    block["keyword_separator"] = "+"
    folder = tmp_path / "Chợ__Bến+猫_屋"
    folder.mkdir()
    (folder / "image.jpg").write_bytes(b"synthetic")
    rules = FolderRules.from_values(values)
    gold = scan_gold(tmp_path, (), rules.folder_mode)
    assert gold.folders[0].keywords == ("Chợ Bến", "猫 屋")
    block["folder_name_format"] = "verbatim"
    rules = FolderRules.from_values(values)
    assert scan_gold(tmp_path, (), rules.folder_mode).folders[0].keywords == ("Chợ__Bến+猫_屋",)


@pytest.mark.parametrize("name", ["__", "___", "++"])
def test_empty_formatted_folder_falls_back_in_discovery_and_gold(tmp_path, name):
    class View:
        def stat(self, key):
            path = tmp_path / key
            return path.stat() if path.exists() else None

        def read(self, key):
            return (tmp_path / key).read_bytes()

    folder = tmp_path / name
    folder.mkdir()
    (folder / "image.jpg").write_bytes(b"synthetic")
    values = profile()
    values["input"]["folder_mode"]["keyword_separator"] = "+"
    rules = FolderRules.from_values(values)
    concept = discover(
        View(), SourceInput("main", str(tmp_path), "folder", "auto"), rules, {name: 1}
    ).concepts[0]
    gold = scan_gold(tmp_path, (), rules.folder_mode).folders[0]
    assert concept.keywords == gold.keywords == (name,)
    assert "folder_name:empty_formatted_fallback" in concept.keyword_problems
    assert gold.keyword_problems == ("folder_name:empty_formatted_fallback",)


@pytest.mark.parametrize("name", ["__", "___", "++"])
def test_no_text_scenario_records_empty_folder_fallback(monkeypatch, name):
    from curation.ground_truth import scenarios
    from curation.ground_truth.plan import Row

    values = profile()
    values["input"]["folder_mode"]["keyword_separator"] = "+"
    fm = FolderRules.from_values(values).folder_mode
    folder = SimpleNamespace(name=name, concept_file=object())
    ctx = SimpleNamespace(folders=[folder], settings=SimpleNamespace(folder_mode=fm))
    stream = SimpleNamespace(sample=lambda items, count: items[:count])
    row = Row("source", "keep", (), ("original",), ("original",), (), "gold_exact", "dev", "group")
    monkeypatch.setattr(scenarios, "own_row", lambda *args: row)
    monkeypatch.setattr(scenarios, "plain_plan", lambda *args, **kwargs: kwargs)
    plan = scenarios.no_text_file(ctx, SimpleNamespace(params={"folders_fraction": 1.0}), stream)
    assert plan["row_fn"](folder, object()).expected == (name,)
    assert plan["report"]["folder_keyword_fallbacks"][name] == ["folder_name:empty_formatted_fallback"]
