"""The materializer never writes under its read-only source root."""

import pytest

from curation.embedding_eval.aigc_materialize import MaterializeConfig


def test_input_and_output_roots_cannot_overlap() -> None:
    raw = {
        "input_root": "data/raw",
        "output_root": "data/raw/out",
        "provenance_file": "provenance.json",
        "max_member_bytes": 1000,
        "max_image_bytes": 10000,
        "max_archive_members": 10,
        "max_parquet_rows": 10,
        "max_pixels": 1000,
        "parquet_batch_rows": 2,
        "workers": 1,
        "deadline_seconds": 30,
        "termination_budget_seconds": 5,
        "seed": 1,
        "dev_fraction": 0.2,
        "test_fraction": 0.2,
        "heldout_family": "b",
        "sources": [
            {"file": "a.zip", "kind": "zip", "family": "a", "source_id": "a"},
            {"file": "b.parquet", "kind": "parquet", "family": "b", "source_id": "b"},
        ],
    }
    with pytest.raises(ValueError, match="overlap"):
        MaterializeConfig.from_dict(raw)
