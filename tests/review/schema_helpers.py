"""TEST-ONLY helpers of the review tests: the JSON Schema a Parquet row schema implies, so `review_batch.v0` is checked
against `BATCH_SCHEMA` and never drifts from the export (T-013c)."""

from __future__ import annotations

from typing import Any

import pyarrow as pa


def json_type(t: pa.DataType) -> dict[str, Any]:
    """The JSON Schema of one Arrow type (the subset the review tables use)."""
    if pa.types.is_string(t):
        return {"type": "string"}
    if pa.types.is_integer(t):
        return {"type": "integer"}
    if pa.types.is_floating(t):
        return {"type": "number"}
    if pa.types.is_boolean(t):
        return {"type": "boolean"}
    if pa.types.is_list(t):
        return {"type": "array", "items": field_schema(t.value_field)}
    if pa.types.is_struct(t):
        return row_schema(pa.schema(list(t)))
    raise AssertionError(f"no JSON type for {t}")


def field_schema(f: pa.Field) -> dict[str, Any]:
    schema = json_type(f.type)
    if f.nullable:
        schema = {**schema, "type": [schema["type"], "null"]}
    return schema


def row_schema(schema: pa.Schema) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [f.name for f in schema],
        "properties": {f.name: field_schema(f) for f in schema},
    }
