"""Canonical report fingerprints: retain structure while tolerating numeric roundoff."""

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq


def _normalize(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 7) + 0.0
    if isinstance(value, list):
        return [_normalize(item) for item in value]
    if isinstance(value, dict):
        return {key: _normalize(item) for key, item in value.items()}
    return value


def report_hash(path: Path) -> str:
    value: Any
    if path.suffix == ".parquet":
        table = pq.read_table(path)
        value = {"schema": str(table.schema), "rows": table.to_pylist()}
    elif path.suffix == ".json":
        value = json.loads(path.read_text(encoding="utf-8"))
    else:
        text = path.read_text(encoding="utf-8")
        # Keep identifiers and dotted versions intact while accepting units, ranges and punctuation.
        value = re.sub(
            r"(?<![\w.])(?<![A-Za-z]-)[+-]?(?:\d+\.\d+(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)(?!\.\d)(?!-[A-Za-z_])",
            lambda match: str(round(float(match.group()), 7) + 0.0),
            text,
        )
    canonical = json.dumps(_normalize(value), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
