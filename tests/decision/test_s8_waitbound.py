"""Decision 739 process custody and byte-for-byte S8 differential tests."""

from __future__ import annotations

import io
import json
import os
import sys
from dataclasses import replace
from functools import partial
from pathlib import Path
from threading import Event
from time import monotonic
from typing import Any

import pyarrow.parquet as pq
import pytest
from s8_helpers import settings, world

from curation import cancel
from curation.decision import run
from curation.decision.tables import COUNTS_FILE, DECISIONS_FILE, QUEUE_FILE, STAGE
from curation.gpu_pass import stdio
from curation.storage import scratch
from stage_helpers import open_store


def _hold_file(marker: Path, held: Path, *_args: Any) -> Any:
    """Labelled worker double: hold a real handle until the parent's kill arrives."""
    with held.open("xb") as file:
        scratch._lock_shared(file.fileno())
        marker.write_text(str(os.getpid()), encoding="ascii")
        Event().wait(30)
    raise AssertionError("the test worker was never stopped")


@pytest.mark.parametrize("replay", [False, True], ids=["decide", "replay"])
def test_stuck_shard_releases_pid_handle_lease_and_index_at_return(
    root: Path, monkeypatch: pytest.MonkeyPatch, replay: bool
) -> None:
    store = open_store(root)
    inputs = world()
    inputs.store = store
    marker, held = root / "pid", root / "held"
    closed: list[bool] = []
    children: list[cancel.Child] = []
    original_close = run._ClusterIndex.close
    original_start = stdio.start

    def close(index: run._ClusterIndex) -> None:
        original_close(index)
        closed.append(index.table is None)

    def track(*args: Any) -> stdio.Process:
        record = args[-1].record
        children.append(record)
        return original_start(*args)

    monkeypatch.setattr(stdio, "start", track)
    monkeypatch.setattr(run, "decide_shard", partial(_hold_file, marker, held))
    monkeypatch.setattr(run._ClusterIndex, "close", close)
    configured = replace(settings(), workers=1, timeout_s=6.0, teardown_timeout_s=0.5)
    stage = "S8 decision replay" if replay else "S8 decisions"
    try:
        before = monotonic()
        with pytest.raises(TimeoutError, match=rf"{stage} timed out; unfinished: {inputs.refs[0].shard_id}"):
            if replay:
                run.replay_decisions(configured, inputs, {"base": None})
            else:
                run.run_decisions(store, configured, inputs, run_id="waitbound")
        assert monotonic() - before < 10
        assert len(children) == 1
        child = children[0]
        assert child.pid == int(marker.read_text(encoding="ascii"))
        assert child.code is not None and not child.handle.is_alive()
        if sys.platform != "win32":
            with held.open("rb") as file:
                assert scratch._try_lock_exclusive(file.fileno())
        held.unlink()  # On Windows this is refused while the worker holds the file.
        assert (store._leases, closed) == (0, [True])
        assert all(store.read_state(STAGE, run.shard_id(ref)) is None for ref in inputs.refs)
    finally:
        store.close()


def test_decision_and_replay_pool_match_serial_bytes(root: Path) -> None:
    store = open_store(root)
    inputs, configured = world(), settings()
    ctx, _, _ = run.bound_context(configured, inputs, "bytes")
    assert ctx is not None
    try:
        run.run_decisions(store, configured, inputs, run_id="bytes")
        replay = run.replay_decisions(configured, inputs, {"base": configured.probe}, run_id="bytes")
        parts = []
        for ref in inputs.shards():
            decisions, queue, counts = run.decide_shard(inputs.shard(ref), ref.source_id, ctx)
            parts.append(decisions)
            state = store.read_state(STAGE, run.shard_id(ref))
            assert state is not None
            expected = {COUNTS_FILE: json.dumps(counts, sort_keys=True, indent=1).encode("ascii")}
            for name, table in ((DECISIONS_FILE, decisions), (QUEUE_FILE, queue)):
                buf = io.BytesIO()
                pq.write_table(table, buf)
                expected[name] = buf.getvalue()
            assert {
                f.key.rsplit("/", 1)[-1]: store.read_listed(state, f.key) for f in state.files
            } == expected
        import pyarrow as pa

        serial, pooled = io.BytesIO(), io.BytesIO()
        pq.write_table(pa.concat_tables(parts), serial)
        pq.write_table(replay["base"], pooled)
        assert serial.getvalue() == pooled.getvalue()
    finally:
        ctx.clusters.close()
        store.close()
