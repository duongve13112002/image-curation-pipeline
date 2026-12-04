"""The published decision schema accepts rows written with the S8 Arrow schema."""

import json
import sys
from pathlib import Path

import jsonschema
import pytest

from curation.decision import DecisionSettings, run_decisions
from curation.decision.run import shard_id
from curation.decision.tables import DECISIONS_FILE, STAGE


def test_published_schema_accepts_s8_decision_row(tmp_path_factory: pytest.TempPathFactory) -> None:
    tests = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(tests / "decision"), str(tests / "stages")]
    from s8_helpers import STAGE_INPUT, values, world

    from stage_helpers import open_store

    store, inputs = open_store(tmp_path_factory.mktemp("d")), world()
    settings = DecisionSettings.from_values(
        values(), config_hash="sha256:" + "a" * 64, stage_input=STAGE_INPUT
    )
    run_decisions(store, settings, inputs, run_id="run")
    rows = []
    for ref in inputs.shards():
        state = store.read_state(STAGE, shard_id(ref))
        assert state is not None  # every shard was just written by run_decisions
        key = next(f.key for f in state.files if f.key.endswith(DECISIONS_FILE))
        rows.extend(store.read_table(state, key).to_pylist())
    row = next(row for row in rows if row["outcome"] == "non_image")
    root = Path(__file__).resolve().parents[2]
    schema = json.loads((root / "contracts/schemas/decision.v0.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(row, schema)
    row["flags"] = ["metadata_invalid"]
    jsonschema.validate(row, schema)
    row["flags"] = ["metadata_invalid_unknown"]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(row, schema)
