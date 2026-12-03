"""F-022, R-029/R-031: a newer export must not strand an older interrupted apply tomb."""

import hashlib
import sys
from pathlib import Path

import pyarrow as pa
import pytest

from curation.apply import execute
from curation.apply.currency import CurrentExport
from curation.apply.errors import ApplyRefused
from curation.apply.journal import INTENT_SCHEMA, INTENTS, SEGMENTS, unfinished, write_segment
from curation.apply.recover import intent_of, new_attempt

TESTS = Path(__file__).resolve().parents[2]
for sub in ("stages", "decision", "export", "apply"):
    sys.path.insert(0, str(TESTS / sub))
from apply_helpers import apply_settings  # noqa: E402


def test_old_tomb_reconciled_after_export_rollover(tmp_path, monkeypatch):
    root = tmp_path / "p"
    (root / "in" / "a").mkdir(parents=True)
    (root / "in" / "f").mkdir(parents=True)
    source = root / "in" / "a" / "image.jpg"
    source.write_bytes(b"synthetic image")
    content = "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest()
    manifest = pa.table(
        {"relative_path": ["image.jpg"], "remove": [True], "tags": [[]], "content_id": [content]}
    )
    current = CurrentExport({"attempt_id": "old"}, {"a": manifest}, {"a": "sha256:manifest"})
    # test double: current export verification isolates the caller; plan, journals and filesystem are real.
    monkeypatch.setattr(execute, "check_current", lambda *a, **k: current)
    settings = apply_settings(root)
    old = execute.run_apply(None, settings)
    op = old.plan.ops[0]
    for sub in (INTENTS, SEGMENTS):
        (old.directory / sub).mkdir(parents=True, exist_ok=True)
    op.destinations[0].parent.mkdir(parents=True, exist_ok=True)
    op.destinations[0].write_bytes(source.read_bytes())
    attempt = new_attempt(op.op_id, op.destinations, source, removes_source=True)
    write_segment(old.directory / INTENTS, [intent_of(op.op_id, op.kind, source, attempt)], INTENT_SCHEMA)
    source.rename(attempt.tomb)
    current.latest = {"attempt_id": "new"}
    result = execute.run_apply(None, settings, execute=True)
    assert result.plan.plan_id != old.plan.plan_id
    assert not unfinished(old.directory), result.problems
    assert not attempt.tomb.exists()
    assert source.exists() or any(path.exists() for op in result.plan.ops for path in op.destinations)


def test_new_attempt_refuses_unresolved_old_tomb(tmp_path, monkeypatch):
    root = tmp_path / "p"
    source = root / "in" / "a" / "image.jpg"
    source.parent.mkdir(parents=True)
    (root / "in" / "f").mkdir(parents=True)
    source.write_bytes(b"original")
    manifest = pa.table(
        {"relative_path": ["image.jpg"], "remove": [True], "tags": [[]], "content_id": [None]}
    )
    current = CurrentExport({"attempt_id": "old"}, {"a": manifest}, {"a": "sha256:manifest"})
    monkeypatch.setattr(execute, "check_current", lambda *args, **kwargs: current)
    settings = apply_settings(root)
    old = execute.run_apply(None, settings)
    for sub in (INTENTS, SEGMENTS):
        (old.directory / sub).mkdir(parents=True, exist_ok=True)
    op = old.plan.ops[0]
    attempt = new_attempt(op.op_id, op.destinations, source, removes_source=True)
    write_segment(old.directory / INTENTS, [intent_of(op.op_id, op.kind, source, attempt)], INTENT_SCHEMA)
    source.rename(attempt.tomb)
    source.write_bytes(b"new owner")
    current.latest = {"attempt_id": "new"}
    with pytest.raises(ApplyRefused, match="unresolved recovery"):
        execute.run_apply(None, settings, execute=True)
    assert source.read_bytes() == b"new owner"
    assert attempt.tomb.read_bytes() == b"original"
