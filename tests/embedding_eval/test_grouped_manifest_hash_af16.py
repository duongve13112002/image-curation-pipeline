"""F-087: decision 657 requires the report hash to identify the actual grouped pilot manifest."""

import hashlib
from pathlib import Path

import pyarrow as pa
import pytest

from curation.embedding_eval import aigc_driver as driver
from curation.embedding_eval.aigc_config import PilotConfig, PilotModel


def test_report_hash_is_of_evaluated_groups(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original = pa.Table.from_pylist(
        [dict(source_id="s", relative_path="a", group="old", family="f", role="ai")]
    )
    grouped = pa.Table.from_pylist(
        [dict(source_id="s", relative_path="a", group="new", family="f", role="ai")]
    )
    features = pa.Table.from_pylist(
        [dict(source_id="s", relative_path="a", content_id="c", model_id="tower", vector=[1.0])]
    )
    config = PilotConfig(
        (PilotModel("m", "tower", "p"),),
        1,
        1,
        "f",
        0.2,
        0.2,
        0.01,
        0.95,
        0.1,
        0.5,
        1.0,
        10,
        0.001,
        "runs/t021p",
    )
    # test double: fitting is irrelevant to the report writer's manifest identity.
    monkeypatch.setattr(
        driver, "evaluate_population", lambda rows, cfg: {"evaluated_groups": [r.group for r in rows]}
    )
    result = driver.run_models(tmp_path, config, original, {"m": features}, grouped_manifests={"m": grouped})
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, grouped.schema) as writer:
        writer.write_table(grouped)
    assert result["m"]["manifest_arrow_sha256"] == hashlib.sha256(sink.getvalue().to_pybytes()).hexdigest()
    assert result["m"]["evaluated_groups"] == ["new"]
    assert result["m"]["embedding_duplicates"]["identities"] == []
