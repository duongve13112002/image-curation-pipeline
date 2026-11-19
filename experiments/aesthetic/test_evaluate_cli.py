import hashlib
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from experiments.aesthetic.evaluate_cli import evaluate_profile


def test_evaluate_profile_binds_scores_and_refuses_missing_provenance(tmp_path: Path) -> None:
    (tmp_path / "evidence" / "aesthetic").mkdir(parents=True)
    source, profile_path = tmp_path / "scores.parquet", tmp_path / "profile.json"
    profile_path.write_text("{}", encoding="utf-8")
    rows = [
        {"identity": "a", "human": 1.0, "predicted": 2.0, "group": "x"},
        {"identity": "b", "human": 2.0, "predicted": 3.0, "group": "x"},
    ]
    run = {
        "candidate": "fixture",
        "leak": "unknown",
        "leak_source": "fixture",
        "elapsed_seconds": 1.0,
        "peak_vram_bytes": 0,
        "profile_sha256": hashlib.sha256(profile_path.read_bytes()).hexdigest(),
        "artifact_sha256": {"model:m": "a" * 64},
        "input_sha256": "b" * 64,
        "parse_failures": 0,
        "unscored_images": 0,
        "warnings": [],
    }
    table = pa.Table.from_pylist(rows).replace_schema_metadata({b"aesthetic_run": json.dumps(run).encode()})
    pq.write_table(table, source)
    dataset = tmp_path / "dataset.parquet"  # the scored rows must be test rows of the dataset (AF-2)
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "identity": r["identity"],
                    "relative_path": f"{r['identity']}.jpg",
                    "score": r["human"],
                    "group": "x",
                    "split": "test",
                }
                for r in rows
            ]
        ),
        dataset,
    )
    profile: dict[str, Any] = {
        "paths": {
            "score_table": source,
            "dataset_table": dataset,
            "evidence_report": tmp_path / "evidence/aesthetic/out.json",
        },
        "download": {"chunk_bytes": 19},
        "metrics": {"human_low_cut": 1.0, "flag_cut": 2.0},
        "artifacts": [{"category": "model", "id": "m", "sha256": "a" * 64}],
    }
    output = evaluate_profile(profile, tmp_path, profile_path)
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["scored_count"] == 2 and report["artifact_sha256"] == {"model:m": "a" * 64}
    output.unlink()
    bad_run = dict(run, unscored_images=1)
    pq.write_table(table.replace_schema_metadata({b"aesthetic_run": json.dumps(bad_run).encode()}), source)
    with pytest.raises(ValueError, match="counters"):
        evaluate_profile(profile, tmp_path, profile_path)
    pq.write_table(table, source)
    profile_path.write_text('{"changed":true}', encoding="utf-8")
    with pytest.raises(ValueError, match="lineage"):
        evaluate_profile(profile, tmp_path, profile_path)
    profile_path.write_text("{}", encoding="utf-8")
    profile["artifacts"][0]["sha256"] = "c" * 64
    with pytest.raises(ValueError, match="lineage"):
        evaluate_profile(profile, tmp_path, profile_path)
    pq.write_table(table.replace_schema_metadata({}), source)
    with pytest.raises(ValueError, match="provenance"):
        evaluate_profile(profile, tmp_path, profile_path)
    pq.write_table(table, source)
    profile["artifacts"][0]["sha256"] = "a" * 64
    other = pa.Table.from_pylist(  # the same rows, but the dataset calls them tune rows: refused (AF-2)
        [
            {
                "identity": r["identity"],
                "relative_path": "p",
                "score": r["human"],
                "group": "x",
                "split": "tune",
            }
            for r in rows
        ]
    )
    pq.write_table(other, dataset)
    with pytest.raises(ValueError, match="not all in the test split"):
        evaluate_profile(profile, tmp_path, profile_path)
