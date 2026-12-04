"""F-018: R-031 converter must refuse uncommitted S0 and S2 orphan files."""

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from experiments.aesthetic.pipeline_vectors import _convert_unchecked


def test_orphan_tables_are_not_used(tmp_path: Path) -> None:
    directory = tmp_path / "attempt"
    directory.mkdir()
    pq.write_table(
        pa.Table.from_pylist([dict(source_id="src", relative_path="a.jpg", content_id="c", status="ok")]),
        directory / "index.parquet",
    )
    schema = pa.schema(
        [
            ("content_id", pa.string()),
            ("model_id", pa.string()),
            ("vector", pa.list_(pa.float16(), 2)),
            ("stage_hash", pa.string()),
        ]
    )
    pq.write_table(
        pa.Table.from_pylist(
            [dict(content_id="c", model_id="m", vector=[1.0, 0.0], stage_hash="h")], schema=schema
        ),
        directory / "embedding.parquet",
    )
    rows = [dict(identity="a", relative_path="a.jpg", score=1.0, split="train")]
    with pytest.raises(ValueError):
        _convert_unchecked(tmp_path, "src", "m", rows)
