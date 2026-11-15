"""The normalized pin ignores small float noise but detects report changes."""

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
