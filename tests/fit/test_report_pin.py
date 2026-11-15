"""The normalized pin ignores small float noise but detects report changes."""

import json
import math
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from report_pin import report_hash


@pytest.mark.parametrize("suffix", ["json", "md", "parquet"])
def test_report_fingerprint_detects_material_change(tmp_path: Path, suffix: str) -> None:
    path = tmp_path / f"report.{suffix}"

    def write(value: str) -> None:
        if suffix == "parquet":
            pq.write_table(pa.table({"value": [float(value)]}), path)
        elif suffix == "json":
            path.write_text('{"value": ' + value + "}", encoding="utf-8")
        else:
            path.write_text("value: " + value, encoding="utf-8")

    write("0.123456701")
    original = report_hash(path)
    write("0.123456702")
    assert report_hash(path) == original
    write("0.1235")
    assert report_hash(path) != original


@pytest.mark.parametrize("suffix", ["json", "md", "parquet"])
@pytest.mark.parametrize("dtype", [pa.float32(), pa.float64()])
def test_numeric_boundaries(tmp_path: Path, suffix: str, dtype: pa.DataType) -> None:
    path = tmp_path / f"report.{suffix}"

    def fingerprint(value: float) -> str:
        if suffix == "parquet":
            pq.write_table(pa.table({"value": pa.array([value], type=dtype)}), path)
        elif suffix == "json":
            path.write_text(json.dumps({"value": value}), encoding="utf-8")
        else:
            path.write_text(
                f"value: {value:.8f}" if math.isfinite(value) else f"value: {value}", encoding="utf-8"
            )
        return report_hash(path)

    assert fingerprint(0.0) == fingerprint(-1e-12)
    halfway = 0.12500005
    represented = pa.scalar(halfway, type=dtype).as_py() if suffix == "parquet" else halfway
    assert fingerprint(halfway) == fingerprint(round(represented, 7))
    assert fingerprint(0.125) == fingerprint(0.12500001)
    assert fingerprint(0.125) != fingerprint(0.12501)
    assert fingerprint(float("nan")) == fingerprint(float("nan"))
    assert fingerprint(float("inf")) != fingerprint(float("-inf"))


def test_markdown_identifiers_and_negative_zero(tmp_path: Path) -> None:
    path = tmp_path / "report.md"
    path.write_text("ece: 0.0; R-004.5 and item2.0", encoding="utf-8")
    original = report_hash(path)
    path.write_text("ece: -0.00000001; R-004.5 and item2.0", encoding="utf-8")
    assert report_hash(path) == original
    path.write_text("ece: 0.0; R-4.5 and item2.0", encoding="utf-8")
    assert report_hash(path) != original
    path.write_text("ece: 0.0; R-004.5 and item2.00", encoding="utf-8")
    assert report_hash(path) != original
    path.write_text("release 4.50-tag", encoding="utf-8")
    original = report_hash(path)
    path.write_text("release 4.5-tag", encoding="utf-8")
    assert report_hash(path) != original


@pytest.mark.parametrize(
    "pattern",
    [
        "threshold {}.",
        "latency {}ms",
        "range {}-0.3",
        "range 0.1-{}",
        "rate {}%",
        "interval ({}) [{}]",
        "| metric | {} |",
        "positive +{}",
        "negative -{}",
        "scientific {}e-3",
    ],
)
def test_markdown_numeric_contexts(tmp_path: Path, pattern: str) -> None:
    path = tmp_path / "report.md"

    def fingerprint(value: str) -> str:
        path.write_text(pattern.replace("{}", value), encoding="utf-8")
        return report_hash(path)

    assert fingerprint("0.12500000") == fingerprint("0.12500001")
    assert fingerprint("0.12500000") != fingerprint("0.12600000")


def test_markdown_exponent_and_identifier_boundaries(tmp_path: Path) -> None:
    path = tmp_path / "report.md"
    path.write_text("value -1e-12, R-004.5, T-022, release 1.20.3", encoding="utf-8")
    original = report_hash(path)
    path.write_text("value 0.0, R-004.5, T-022, release 1.20.3", encoding="utf-8")
    assert report_hash(path) == original
    for text in (
        "R-4.5, T-022, release 1.20.3",
        "R-004.5, T-023, release 1.20.3",
        "R-004.5, T-022, release 1.2.3",
    ):
        path.write_text("value 0.0, " + text, encoding="utf-8")
        assert report_hash(path) != original


def test_json_keys_strings_and_identifiers_are_preserved(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    path.write_text('{"ece": 0.0, "id": "R-004.5"}', encoding="utf-8")
    original = report_hash(path)
    path.write_text('{"ece": -1e-12, "id": "R-004.5"}', encoding="utf-8")
    assert report_hash(path) == original
    path.write_text('{"other": 0.0, "id": "R-004.5"}', encoding="utf-8")
    assert report_hash(path) != original
    path.write_text('{"ece": 0.0, "id": "R-4.5"}', encoding="utf-8")
    assert report_hash(path) != original


def test_parquet_schema_and_string_changes_are_detected(tmp_path: Path) -> None:
    path = tmp_path / "report.parquet"

    def fingerprint(dtype: pa.DataType, name: str, label: str) -> str:
        pq.write_table(pa.table({name: pa.array([0.0], type=dtype), "id": [label]}), path)
        return report_hash(path)

    original = fingerprint(pa.float32(), "value", "R-004.5")
    assert fingerprint(pa.float64(), "value", "R-004.5") != original
    assert fingerprint(pa.float32(), "other", "R-004.5") != original
    assert fingerprint(pa.float32(), "value", "R-4.5") != original


def test_report_file_mapping_detects_missing_and_extra_files(tmp_path: Path) -> None:
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    first.write_text('{"value": 0.0}', encoding="utf-8")
    second.write_text('{"value": 1.0}', encoding="utf-8")
    expected = {path.name: report_hash(path) for path in (first, second)}
    assert {first.name: report_hash(first)} != expected
    assert {**expected, "extra.json": report_hash(first)} != expected
