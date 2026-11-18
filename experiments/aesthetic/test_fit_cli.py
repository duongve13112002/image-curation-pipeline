from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

pytest.importorskip("torch")  # the head fit trains with torch, absent from the CPU CI profile

from experiments.aesthetic.fit_cli import fit_profile_head


def test_fit_profile_head_cpu_fixture_and_refusal(tmp_path: Path) -> None:
    source, target, profile_path = (
        tmp_path / "input.parquet",
        tmp_path / "head.parquet",
        tmp_path / "profile.json",
    )
    profile_path.write_text("{}", encoding="utf-8")
    rows = [
        {"identity": "a", "split": "train", "score": 1.0, "embedding": [1.0, 0.0]},
        {"identity": "b", "split": "train", "score": 2.0, "embedding": [0.0, 1.0]},
        {"identity": "c", "split": "tune", "score": 1.5, "embedding": [0.5, 0.5]},
    ]
    pq.write_table(pa.Table.from_pylist(rows), source)
    profile = {
        "paths": {"embedding_table": source, "head_artifact": target},
        "head": {"seed": 4, "epochs": 3, "learning_rate": 0.1, "batch_size": 2},
        "runtime": {"device": "cpu"},
        "download": {"chunk_bytes": 32},
    }
    assert fit_profile_head(profile, profile_path) == target
    result = pq.read_table(target).to_pylist()[0]
    assert result["seed"] == 4 and len(result["weights"]) == 2 and len(result["embedding_sha256"]) == 64
    with pytest.raises(FileExistsError):
        fit_profile_head(profile, profile_path)
    rows.append(rows[0])
    pq.write_table(pa.Table.from_pylist(rows), source)
    with pytest.raises(ValueError, match="unique"):
        fit_profile_head(profile, profile_path)
