"""F-072, R-002: quarantine paths must be safe on supported target filesystems."""

import sys
from pathlib import Path

import pyarrow as pa

from curation.apply.currency import CurrentExport
from curation.apply.naming import safe_name
from curation.apply.plan import build_plan

for sub in ("stages", "decision", "export", "profile", "apply"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / sub))
from apply_helpers import apply_settings  # noqa: E402


def test_quarantine_names_are_portable(tmp_path):
    rows = [{"relative_path": "dir?/what?.jpg", "remove": True, "tags": [], "content_id": None}]
    current = CurrentExport({"attempt_id": "a"}, {"a": pa.Table.from_pylist(rows)}, {"a": "hash"})
    plan = build_plan(apply_settings(tmp_path), current)
    destination = plan.ops[0].destinations[0]
    for component in destination.relative_to(tmp_path / "quar").parts:
        safe = safe_name(component, "_")
        assert safe.problem is None and safe.name == component


def test_quarantine_skips_component_that_expands_beyond_portable_limit(tmp_path):
    rows = [{"relative_path": "?" * 130, "remove": True, "tags": [], "content_id": None}]
    current = CurrentExport({"attempt_id": "a"}, {"a": pa.Table.from_pylist(rows)}, {"a": "hash"})
    plan = build_plan(apply_settings(tmp_path, **{"apply.unsafe_char_replacement": "--"}), current)
    assert plan.ops[0].kind == "skip"
    assert plan.ops[0].note == "quarantine_name_unsafe"
    assert not plan.ops[0].destinations
