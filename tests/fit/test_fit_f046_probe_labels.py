"""F-046 / R-004: refuse duplicate/conflicting occurrences after NFC normalization."""

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from curation.fit.inputs import files_by_occurrence
from curation.fit.probe import read_labels


def test_conflicting_normalized_occurrences_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "labels.parquet"
    pq.write_table(
        pa.table(
            {
                "source_id": ["s", "s"],
                "relative_path": ["café/a.jpg", "cafe\u0301/a.jpg"],
                "label": [True, False],
                "split": ["dev", "test"],
            }
        ),
        path,
    )
    with pytest.raises((ValueError, SystemExit)):
        read_labels(path)


def test_identical_normalized_duplicate_occurrence_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "dup.parquet"
    pq.write_table(
        pa.table(
            {
                "source_id": ["s", "s"],
                "relative_path": ["café/a.jpg", "cafe\u0301/a.jpg"],
                "label": [True, True],
                "split": ["dev", "dev"],
            }
        ),
        path,
    )
    with pytest.raises(SystemExit, match="duplicate occurrence"):
        read_labels(path)


def test_files_by_occurrence_retains_distinct_nfc_and_nfd_paths() -> None:
    got = files_by_occurrence(
        [
            {"source_id": "s", "relative_path": "café/a.jpg", "content_id": "c1"},
            {"source_id": "s", "relative_path": "cafe\u0301/a.jpg", "content_id": "c2"},
        ]
    )
    assert got == {
        ("s", "café/a.jpg"): {"source_id": "s", "relative_path": "café/a.jpg", "content_id": "c1"},
        ("s", "cafe\u0301/a.jpg"): {
            "source_id": "s",
            "relative_path": "cafe\u0301/a.jpg",
            "content_id": "c2",
        },
    }
