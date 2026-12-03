"""Decision 675: resolve after family filtering with complete provenance."""

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from curation.ground_truth.errors import SameFamilyError, SilverError
from curation.ground_truth.keyword_agent_labels import (
    KEYWORD_LABELS_SCHEMA,
    KeywordLabels,
    keyword_labels_for_scorer,
    keyword_labels_of_families,
)


def answer(name: str, value: str) -> dict[str, Any]:
    return {
        "agent": name,
        "model": name,
        "family": name,
        "value": value,
        "effort": "low",
        "prompt_id": "p",
        "prompt_hash": "hash",
    }


def excluded() -> dict[str, Any]:
    return {
        "source_id": "s",
        "relative_path": "a.png",
        "content_id": "sha256:a",
        "split": "dev",
        "keyword_index": 0,
        "keyword": "cat",
        "keyword_run_id": "run",
        "batch_id": "batch",
        "sheet_index": 0,
        "sheet_file": "sheet.png",
        "schema_id": "schema",
        "reason": "judges_disagree",
        "answers": [answer("a", "visible"), answer("b", "not_visible")],
    }


def test_minimum_applies_after_family_filter() -> None:
    labels = KeywordLabels("run", [], [excluded()], {"min_judges": 2})
    with pytest.raises(SameFamilyError):
        keyword_labels_for_scorer(labels, "b", {"a": "a", "b": "b"})


def test_recovered_row_retains_all_provenance(tmp_path: Path) -> None:
    labels = KeywordLabels("run", [], [excluded()], {"min_judges": 1})
    rows = keyword_labels_of_families(labels, {"a"}, {"a": "a", "b": "b"})
    table = pa.Table.from_pylist(rows, schema=KEYWORD_LABELS_SCHEMA)
    table.validate(full=True)
    pq.write_table(table, tmp_path / "labels.parquet")
    assert table.to_pylist()[0]["judges"][0]["prompt_hash"] == "hash"
    assert table.to_pylist()[0]["batch_id"] == "batch"


def test_two_surviving_families_meet_original_minimum(tmp_path: Path) -> None:
    row = excluded()
    row["answers"].append(answer("c", "visible"))
    labels = KeywordLabels("run", [], [row], {"min_judges": 2})
    rows = keyword_labels_for_scorer(labels, "b", {"a": "a", "b": "b", "c": "c"})
    table = pa.Table.from_pylist(rows, schema=KEYWORD_LABELS_SCHEMA)
    pq.write_table(table, tmp_path / "labels.parquet")
    assert {judge["family"] for judge in rows[0]["judges"]} == {"a", "c"}


def test_missing_recorded_minimum_refused() -> None:
    with pytest.raises(SilverError, match="min_judges"):
        keyword_labels_of_families(KeywordLabels("run", [], [], {}), {"a"}, {})
