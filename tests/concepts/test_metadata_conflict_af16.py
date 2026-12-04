"""F-016, R-013: report a disagreement between a folder text file and its CSV row."""

from pathlib import Path
from typing import Any

import pytest

from c_helpers import s3_values
from curation.concepts.discover import FolderRules, SourceInput, discover
from curation.ground_truth.keywords import Compare


def test_disagreement_is_reported(tmp_path: Path) -> None:
    # test double: discovery reads only stat and read from its input view.
    class View:
        files = {"cats/info.txt": b"From text", "mapping.csv": b"folder,name,description\ncats,From csv,d\n"}

        def read(self, key: str) -> bytes:
            return self.files[key]

        def stat(self, key: str) -> Any:
            return object() if key in self.files else None

    result = discover(
        View(),
        SourceInput("main", "/data/photos", "folder", "auto"),
        FolderRules.from_values(s3_values(tmp_path)),
        {"cats": 1},
    )
    assert result.concepts[0].keywords == ("From text",)
    assert "conflict" in str(result.report(Compare("NFC", True))).lower()


def test_disagreement_is_reported_when_csv_has_precedence(tmp_path: Path) -> None:
    class View:
        files = {"cats/info.txt": b"From text", "mapping.csv": b"folder,name,description\ncats,From csv,d\n"}

        def read(self, key: str) -> bytes:
            return self.files[key]

        def stat(self, key: str) -> Any:
            return object() if key in self.files else None

    values = s3_values(tmp_path)
    values["input"]["folder_mode"]["precedence"] = ["csv", "text_file", "folder_name"]
    result = discover(
        View(),
        SourceInput("main", "/data/photos", "folder", "auto"),
        FolderRules.from_values(values),
        {"cats": 1},
    )
    assert result.concepts[0].keywords == ("From csv",)
    assert "conflict" in str(result.report(Compare("NFC", True))).lower()


@pytest.mark.parametrize(("winner", "text_name"), [("csv", "cats"), ("csv", ""), ("text_file", "cats")])
def test_empty_winning_description_reports_conflict(tmp_path: Path, winner: str, text_name: str) -> None:
    text_desc, csv_desc = ("text description", "") if winner == "csv" else ("", "CSV description")

    class View:
        files = {
            "cats/info.txt": f"{text_name}\n{text_desc}".encode(),
            "mapping.csv": f"folder,name,description\ncats,cats,{csv_desc}\n".encode(),
        }

        def read(self, key: str) -> bytes:
            return self.files[key]

        def stat(self, key: str) -> Any:
            return object() if key in self.files else None

    values = s3_values(tmp_path)
    values["input"]["folder_mode"]["precedence"] = [
        winner,
        "text_file" if winner == "csv" else "csv",
        "folder_name",
    ]
    result = discover(
        View(),
        SourceInput("main", "/data/photos", "folder", "auto"),
        FolderRules.from_values(values),
        {"cats": 1},
    )
    assert "text_csv:conflict" in result.concepts[0].keyword_problems
