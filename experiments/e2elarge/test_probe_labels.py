"""T-032 probe labels: the pure row filter on hand-made label-table rows (TEST-ONLY values; no corpus is built)."""

from __future__ import annotations

import pyarrow as pa
import pytest

from .probe_labels import probe_rows


def _row(path: str, **kw: object) -> dict[str, object]:
    base: dict[str, object] = {
        "source_id": "s1",
        "source_mode": "folder",
        "relative_path_in_source": path,
        "split": "calibration",
        "fit_split": "dev",
        "folder_correct": True,
        "off_topic": False,
    }
    return base | kw


def test_keeps_only_calibration_folder_rows_with_an_answer() -> None:
    rows = [
        _row("a/1.jpg"),
        _row("a/2.jpg", folder_correct=False, off_topic=True, fit_split="test"),
        _row("a/3.jpg", split="held_out", fit_split=""),
        _row("a/4.jpg", source_mode="free_style"),
        _row("a/5.jpg", folder_correct=False),  # neither: a defect or an unknown label
        _row("a/6.jpg", fit_split=""),
    ]
    out, skipped = probe_rows(pa.Table.from_pylist(rows))
    assert out == [
        {"source_id": "s1", "relative_path": "a/1.jpg", "label": True, "split": "dev"},
        {"source_id": "s1", "relative_path": "a/2.jpg", "label": False, "split": "test"},
    ]
    assert dict(skipped) == {"held_out": 1, "free_style": 1, "no_folder_answer": 1, "no_fit_split": 1}


def test_refuses_a_duplicate_key() -> None:
    with pytest.raises(SystemExit, match="twice"):
        probe_rows(pa.Table.from_pylist([_row("a/1.jpg"), _row("a/1.jpg")]))
