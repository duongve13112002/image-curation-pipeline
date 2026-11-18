from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from experiments.aesthetic.datasets import read_aadb


def test_synthetic_normalized_aadb_reader(tmp_path: Path) -> None:
    path = tmp_path / "labels.parquet"
    rows = [{"identity": "a.jpg", "score": 0.7, "attributes": ["contrast"], "split": "test"}]
    pq.write_table(pa.Table.from_pylist(rows), path)
    assert read_aadb(path)[0].themes == ("contrast",)
    pq.write_table(pa.Table.from_pylist(rows * 2), path)
    with pytest.raises(ValueError, match="identities"):
        read_aadb(path)
