"""T-030: S5 `flags` and `dedup_rep` write their timing files after the commit; a failed timing write (an object-store
SDK error, test-only double) leaves both phases done and committed, with a note."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from curation import timing
from curation.flags import run_s5
from curation.flags.tables import FLAGS_STAGE, REP_STAGE, rep_shard_id
from s5_helpers import S5Image, S5Memory, s5_inputs, s5_settings, s5_store


def _provider() -> S5Memory:
    images = [S5Image("hi", width=900, height=900), S5Image("lo", width=400, height=400)]
    return S5Memory(s5_inputs(images, clusters={"hi": "X", "lo": "X"}))


class SdkUploadError(Exception):
    """test-only stand-in for boto3's S3UploadFailedError (not an OSError)."""


def test_s5_records_both_timing_files_after_the_commit(root: Path) -> None:
    store = s5_store(root)
    summary = run_s5(store, s5_settings(root), provider=_provider())
    assert [(p.name, p.status) for p in summary.phases] == [("flags", "done"), ("dedup_rep", "done")]
    assert store.run_id is not None
    rows = timing.collect(store, store.run_id).to_pylist()
    assert sorted((r["stage"], r["timing"]) for r in rows) == sorted(
        [(FLAGS_STAGE, "recorded"), (REP_STAGE, "recorded")]
    )
    assert all(r["wall_s"] > 0 and r["compute_s"] is not None for r in rows)


def test_s5_an_sdk_error_of_the_timing_write_leaves_both_phases_done(root: Path, monkeypatch: Any) -> None:
    def refuse(*_: Any) -> None:
        raise SdkUploadError("test-only timing object PUT rejected")

    monkeypatch.setattr(timing, "write_table", refuse)
    store = s5_store(root)
    summary = run_s5(store, s5_settings(root), provider=_provider())
    assert [p.status for p in summary.phases] == ["done", "done"]
    note = "timing not recorded for 1 shard(s): SdkUploadError('test-only timing object PUT rejected')"
    assert all(p.lines[-1] == note for p in summary.phases)
    assert store.read_state(REP_STAGE, rep_shard_id()) is not None  # committed
    monkeypatch.undo()  # both committed shards are then listed with their timing missing
    assert store.run_id is not None
    missing = [r for r in timing.collect(store, store.run_id).to_pylist() if r["timing"] == "missing"]
    assert sorted(r["stage"] for r in missing) == sorted([FLAGS_STAGE, REP_STAGE])
