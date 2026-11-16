"""T-VLMKINDS: the collection run the VLM fit reads (`cal_inputs._vlm_calls`) is one run: chunks of two stage hashes or a call id
twice are refused, never pooled. LABELLED DOUBLE: a store that holds committed chunk states in memory; no stage ran."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.fit.cal_inputs import _vlm_calls
from curation.fit.errors import FitInputError
from curation.storage.keys import shard_id_for
from curation.vlm.stage_tables import STAGE


class ChunkStore:
    """TEST DOUBLE: `read_state(STAGE, shard)` for chunks 0..n-1, each with a stage hash and its call rows."""

    def __init__(self, chunks: list[tuple[str, list[str]]]) -> None:
        self.states = {
            shard_id_for("vlm", str(i)): SimpleNamespace(stage_hash=h, calls=[{"call_id": c} for c in ids])
            for i, (h, ids) in enumerate(chunks)
        }

    def read_state(self, stage: str, shard: str) -> Any:
        assert stage == STAGE
        return self.states.get(shard)


class _Table:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    def to_pylist(self) -> list[dict[str, Any]]:
        return self.rows


@pytest.fixture(autouse=True)
def _tables(monkeypatch: pytest.MonkeyPatch) -> None:
    import curation.concepts.inputs as inputs

    monkeypatch.setattr(inputs, "read_listed_table", lambda store, state, name: _Table(state.calls))


def test_one_run_is_read_in_chunk_order() -> None:
    store = ChunkStore([("sha256:aa", ["c0", "c1"]), ("sha256:aa", ["c2"])])
    assert [r["call_id"] for r in _vlm_calls(store, "main")] == ["c0", "c1", "c2"]


def test_no_chunk_is_refused_naming_the_run() -> None:
    with pytest.raises(FitInputError, match=r"run 'one_source'.*no committed chunk"):
        _vlm_calls(ChunkStore([]), "one_source")


def test_chunks_of_two_stage_hashes_are_refused_naming_both_counts() -> None:
    """The old failure mode: a newer, shorter run in the same data root leaves the older run's tail chunks readable."""
    store = ChunkStore(
        [("sha256:new" + "0" * 9, ["n0"]), ("sha256:old" + "0" * 9, ["o1"]), ("sha256:old" + "0" * 9, ["o2"])]
    )
    with pytest.raises(FitInputError, match=r"run 'main'.*3 chunks hold 2 stage hashes.*x1.*x2"):
        _vlm_calls(store, "main")


def test_a_call_id_in_two_chunks_is_refused_even_with_one_stage_hash() -> None:
    store = ChunkStore([("sha256:aa", ["c0", "c1"]), ("sha256:aa", ["c1"])])
    with pytest.raises(FitInputError, match=r"1 call id\(s\) appear in more than one chunk"):
        _vlm_calls(store, "main")


@given(st.lists(st.sampled_from(["sha256:a", "sha256:b", "sha256:c"]), min_size=1, max_size=8))
def test_property_a_run_is_accepted_exactly_when_all_its_chunks_share_one_stage_hash(
    hashes: list[str],
) -> None:
    store = ChunkStore([(h, [f"call-{i}"]) for i, h in enumerate(hashes)])
    if len(set(hashes)) == 1:
        assert len(_vlm_calls(store, "r")) == len(hashes)
    else:
        with pytest.raises(FitInputError, match="stage hashes"):
            _vlm_calls(store, "r")
