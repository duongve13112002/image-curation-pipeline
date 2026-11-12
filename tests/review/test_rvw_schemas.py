"""`review_batch.v0` and `agent_review.v0` (T-013c): the JSON Schemas are derived from the code the export and import already
have, so they fail here the day either side changes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from s8_helpers import jpeg, settings, values, world
from schema_helpers import row_schema

import curation.decode
from curation.decision import run_decisions
from curation.decision.verdicts import VERDICTS
from curation.review import BATCH_SCHEMA, ReviewSettings, export_review
from curation.review.export import read_parquet
from stage_helpers import open_store

SCHEMAS = Path(__file__).resolve().parents[2] / "contracts" / "schemas"
META = {"$schema", "$id", "title", "$comment"}


def load(name: str) -> dict[str, Any]:
    return dict(json.loads((SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8")))


@pytest.mark.parametrize("name", ["review_batch.v0", "agent_review.v0"])
def test_the_schema_is_valid_draft_2020_12_and_named_by_its_file(name: str) -> None:
    schema = load(name)
    jsonschema.Draft202012Validator.check_schema(schema)
    assert schema["$id"] == name and schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"


def test_review_batch_is_exactly_what_the_export_schema_implies() -> None:
    derived = row_schema(BATCH_SCHEMA)
    assert {k: v for k, v in load("review_batch.v0").items() if k not in META} == derived


def test_a_batch_row_the_export_writes_is_valid_and_a_stray_field_is_not(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda store, shard, offset: ("m.jpg", jpeg()))
    store, w = open_store(root), world()
    run_decisions(store, settings(), w, run_id="r1")
    export_review(store, settings(), ReviewSettings.from_values(values()), w, "run-a")
    rows = read_parquet(store, "review/run-a/batch-1.parquet").to_pylist()
    assert rows
    schema = load("review_batch.v0")
    for row in rows:
        jsonschema.validate(row, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**rows[0], "stray": 1}, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({k: v for k, v in rows[0].items() if k != "content_id"}, schema)


def test_the_verdict_values_of_the_answer_are_the_contracts() -> None:
    items = load("agent_review.v0")["properties"]["verdicts"]["items"]
    assert tuple(items["properties"]["verdict"]["enum"]) == VERDICTS
    assert set(items["required"]) == {"sheet_index", "verdict", "tags"}


def test_the_profile_names_the_answer_schema_the_runner_loads() -> None:
    assert values()["review"]["verdict_schema"] == load("agent_review.v0")["$id"]
