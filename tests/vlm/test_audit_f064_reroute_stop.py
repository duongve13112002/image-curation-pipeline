"""F-064: a budget stop after rerouting keeps chunk and extent identities consistent."""

from pathlib import Path
from typing import cast

import pytest
from inproc_transport import install
from s7s_helpers import OK, S7Inputs, calls, settings_for, uncertain

from curation.storage import Storage
from curation.vlm.chunk_sets import chunk_extent_shard, chunk_shard_id
from curation.vlm.stage import run_adjudication
from curation.vlm.stage_tables import STAGE
from doubles import Double


def test_budget_stop_after_reroute(root: Path, posix_store: Storage, monkeypatch: pytest.MonkeyPatch) -> None:
    store = posix_store
    transport = install(monkeypatch, OK)  # in-process transport double
    settings = settings_for(
        root, store, cast(Double, transport), budget=2, over={"vlm.stage.chunk_requests": 2}
    )
    run_adjudication(store, settings, S7Inputs(uncertain(2), digest="route-a"))
    assert transport.count == 2
    stopped = run_adjudication(store, settings, S7Inputs(uncertain(2, start=1), digest="route-b"))
    assert stopped.stopped == "BUDGET_EXHAUSTED"
    extent = store.read_state(STAGE, chunk_extent_shard(None))
    assert extent is not None
    chunk = store.read_state(STAGE, chunk_shard_id(None, 0))
    assert chunk is not None
    assert chunk.stage_hash == extent.stage_hash
    assert (chunk.parts() or {}).get("routing") == (extent.parts() or {}).get("routing")
    rows = calls(store)
    assert len(rows) == 2
    assert sum(row["retryable"] for row in rows) == 1
    assert {row["cluster_id"] for row in rows} == {"c01", "c02"}
