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
from curation.vlm.chunk_sets import ROUTING_PART, chunk_extent_digest, chunk_extent_shard
from curation.vlm.stage_tables import STAGE


def _row(call_id: str) -> dict[str, Any]:
    """The columns the reader looks at: every real S7 chunk row has `retryable` (T-VLMFITEXT fix round 1); a final row has none."""
    return {"call_id": call_id, "reason": None, "retryable": False}


class ChunkStore:
    """TEST DOUBLE: `read_state(STAGE, shard)` for chunks 0..n-1, each with a stage hash and its call rows."""

    def __init__(
        self,
        chunks: list[tuple[str, list[str]]],
        sets: dict[str, list[tuple[str, list[str]]]] | None = None,
        markers: tuple[str, ...] = (),
    ) -> None:
        """`chunks` are the unnamed `vlm/N` layout; `sets` maps a chunk set name to its `vlm/<name>/N` chunks; `markers`
        names the sets whose marker state (`vlm/<name>/set`, written out here, T-VLMFITP3) is committed."""
        self.states = {
            shard_id_for("vlm", str(i)): SimpleNamespace(
                stage_hash=h, calls=[_row(c) for c in ids], parts=lambda: {ROUTING_PART: "routing"}
            )
            for i, (h, ids) in enumerate(chunks)
        }
        if chunks:
            self.states[chunk_extent_shard(None)] = SimpleNamespace(
                stage_hash=chunks[0][0],
                input_digest=chunk_extent_digest(len(chunks)),
                parts=lambda: {ROUTING_PART: "routing"},
            )
        for name, named in (sets or {}).items():
            for i, (h, ids) in enumerate(named):
                self.states[shard_id_for("vlm", name, str(i))] = SimpleNamespace(
                    stage_hash=h, calls=[_row(c) for c in ids], parts=lambda: {ROUTING_PART: "routing"}
                )
            if named:
                self.states[chunk_extent_shard(name)] = SimpleNamespace(
                    stage_hash=named[0][0],
                    input_digest=chunk_extent_digest(len(named)),
                    parts=lambda: {ROUTING_PART: "routing"},
                )
        for name in markers:
            self.states[shard_id_for("vlm", name, "set")] = SimpleNamespace(stage_hash="sha256:m", calls=[])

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


def test_each_chunk_set_of_one_data_root_is_read_apart_and_never_mixed() -> None:
    """T-VLMFITID: three source runs in one data root, one set each; the unnamed layout is a run of its own. The ids are
    written out here (`shard_id_for("vlm", name, i)`), not taken from the reader's helper."""
    store = ChunkStore(
        [("sha256:u", ["u0"])],
        {
            "sc-a": [("sha256:aa", ["a0", "a1"]), ("sha256:aa", ["a2"])],
            "sc-b": [("sha256:bb", ["b0"])],  # another stage hash than set a: fine, they are two runs
        },
    )
    assert [r["call_id"] for r in _vlm_calls(store, "a", "sc-a")] == ["a0", "a1", "a2"]
    assert [r["call_id"] for r in _vlm_calls(store, "b", "sc-b")] == ["b0"]
    assert [r["call_id"] for r in _vlm_calls(store, "u", None)] == ["u0"]
    assert [r["call_id"] for r in _vlm_calls(store, "default")] == ["u0"]  # no set given: the unnamed layout


def test_a_set_without_chunks_is_refused_naming_the_run_even_when_another_set_has_some() -> None:
    store = ChunkStore([("sha256:u", ["u0"])], {"sc-a": [("sha256:aa", ["a0"])]})
    with pytest.raises(FitInputError, match=r"run 'c'.*no committed chunk"):
        _vlm_calls(store, "c", "sc-c")


def test_a_set_with_a_marker_and_no_chunk_0_says_s7_stopped_before_its_first_chunk() -> None:
    """T-VLMFITP3 (F2): the marker tells that S7 ran under the name; the refusal says so, apart from a wrong name."""
    store = ChunkStore([], markers=("sc-a",))
    with pytest.raises(FitInputError, match=r"run 'a'.*'sc-a' has its marker but no committed chunk 0"):
        _vlm_calls(store, "a", "sc-a")
    with pytest.raises(FitInputError, match=r"run 'b'.*'sc-b' has no marker and no committed chunk"):
        _vlm_calls(store, "b", "sc-b")
    # a set written before markers existed (chunks, no marker) is read as before
    assert [
        r["call_id"] for r in _vlm_calls(ChunkStore([], {"old": [("sha256:o", ["o0"])]}), "o", "old")
    ] == ["o0"]
    # the marker alone never makes chunks appear, and the unnamed layout keeps its old message
    with pytest.raises(FitInputError, match=r"run 'u'.*no committed chunk; run the collection"):
        _vlm_calls(ChunkStore([], markers=("sc-a",)), "u")


def test_one_sets_stage_hash_and_call_id_checks_ignore_the_other_sets() -> None:
    store = ChunkStore(
        [("sha256:u", ["x"])],
        {"sc-a": [("sha256:aa", ["x"])], "sc-b": [("sha256:bb", ["x"]), ("sha256:bb", ["x"])]},
    )
    assert len(_vlm_calls(store, "a", "sc-a")) == 1  # the same call id in another set is not a repeat
    with pytest.raises(FitInputError, match=r"1 call id\(s\) appear in more than one chunk"):
        _vlm_calls(store, "b", "sc-b")  # a repeat inside one set still is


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
