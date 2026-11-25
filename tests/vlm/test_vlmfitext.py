"""T-VLMFITEXT (T-VLMCAL re-review 2, P3-A): when the S7 extent exists, the fit reads the pool only if every chunk carries the
extent's stage hash and all `n` chunks the extent counts are committed. With no extent (a set written before extents) the
rows read are unchanged. LABELLED DOUBLES: the S7 client never sends (`NoSend`), answers are stored by hand, a kill is
`Storage.shard_writer` raising on one commit (a call-budget stop leaves the same committed state); 0 VLM calls."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from s7s_helpers import S7Inputs, s7s_bind, s7s_write_calibration, uncertain
from test_vlmcal_fix1 import _NO_SEND, _answer_all, _base, _doc, _store
from test_vlmcal_fix2 import _round0_writer

from curation.fit.cal_inputs import _check_request, _vlm_calls
from curation.fit.errors import FitInputError
from curation.storage import Storage
from curation.vlm.chunk_sets import chunk_extent_shard, chunk_shard_id
from curation.vlm.stage import request_identity, run_adjudication

STAGE = "vlm_calls"


def _kill_at(monkeypatch: pytest.MonkeyPatch, shard: str) -> None:
    original = Storage.shard_writer

    def stop(self: Storage, stage: str, name: str, *args: Any) -> Any:
        if name == shard:
            raise KeyboardInterrupt("killed before the chunk commit")
        return original(self, stage, name, *args)

    monkeypatch.setattr(Storage, "shard_writer", stop)


def test_a_pool_of_an_earlier_run_under_a_newer_extent_is_refused(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run A (hash H1) commits 2 chunks. Run B (a calibration-group field moved: another stage hash, the same request
    identity) commits its marker and extent (n=2, H2) and stops before chunk 0. Chunks 0..1 are all A's, one hash."""
    s1 = replace(_base(root), chunk_requests=1)
    doc = _doc(s1, [0.0, 0.1])
    a = s7s_bind(s1, doc)
    b = replace(a, calibration_kinds={**a.calibration_kinds, "own": "candidate"})
    store = _store(root)
    try:
        s7s_write_calibration(store, doc)
        inputs = S7Inputs(uncertain(2), images={})
        _answer_all(store, a, inputs)
        run_adjudication(store, a, inputs, client=_NO_SEND)
        original = Storage.shard_writer
        _kill_at(monkeypatch, chunk_shard_id(b.chunk_set, 0))
        with pytest.raises(KeyboardInterrupt):
            run_adjudication(store, b, inputs, client=_NO_SEND)
        monkeypatch.setattr(Storage, "shard_writer", original)
        extent = store.read_state(STAGE, chunk_extent_shard(b.chunk_set))
        chunk0 = store.read_state(STAGE, chunk_shard_id(a.chunk_set, 0))
        assert extent is not None and chunk0 is not None and extent.stage_hash != chunk0.stage_hash
        # the request check alone cannot tell the two runs apart
        assert request_identity(a.vlm) == request_identity(b.vlm)
        _check_request(store, "run", None, request_identity(b.vlm))
        with pytest.raises(FitInputError, match=r"(?i)run 'run'.*stage hash.*run S7 to its end"):
            _vlm_calls(store, "run", None)
    finally:
        store.close()


def test_a_run_stopped_inside_its_queue_is_refused_naming_the_chunks_read(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One run, 2 chunks in its extent, killed at the commit of chunk 1 (a call-budget stop is the same state): chunk 0 is
    committed under the extent's hash, chunk 1 is absent. The fit read 1 chunk of 2 and kept it silently before."""
    s = replace(_base(root), chunk_requests=1)
    doc = _doc(s, [0.0, 0.1])
    s = s7s_bind(s, doc)
    store = _store(root)
    try:
        s7s_write_calibration(store, doc)
        inputs = S7Inputs(uncertain(2), images={})
        _answer_all(store, s, inputs)
        original = Storage.shard_writer
        _kill_at(monkeypatch, chunk_shard_id(s.chunk_set, 1))
        with pytest.raises(KeyboardInterrupt):
            run_adjudication(store, s, inputs, client=_NO_SEND)
        monkeypatch.setattr(Storage, "shard_writer", original)
        assert store.read_state(STAGE, chunk_shard_id(s.chunk_set, 0)) is not None
        assert store.read_state(STAGE, chunk_shard_id(s.chunk_set, 1)) is None
        with pytest.raises(FitInputError, match=r"(?i)run 'run'.*only 1 chunk.*run S7 to its end"):
            _vlm_calls(store, "run", None)
        # the run finishes: the same reader now returns both chunks' rows
        run_adjudication(store, s, inputs, client=_NO_SEND)
        assert len(_vlm_calls(store, "run", None)) == 2
    finally:
        store.close()


def test_a_set_with_no_extent_reads_the_same_rows_as_before(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No extent (written before extents existed): the chunks are read until one is missing and nothing is refused; the
    rows equal those of the finished run read through its extent."""
    s = replace(_base(root), chunk_requests=1)
    doc = _doc(s, [0.0, 0.1])
    s = s7s_bind(s, doc)
    store = _store(root)
    try:
        s7s_write_calibration(store, doc)
        inputs = S7Inputs(uncertain(2), images={})
        _answer_all(store, s, inputs)
        original = _round0_writer(monkeypatch, s)
        run_adjudication(store, s, inputs, client=_NO_SEND)
        monkeypatch.setattr(Storage, "shard_writer", original)
        assert store.read_state(STAGE, chunk_extent_shard(s.chunk_set)) is None
        legacy = _vlm_calls(store, "run", None)
        assert len(legacy) == 2
        run_adjudication(store, s, inputs, client=_NO_SEND)  # re-commits under the extent, 0 sends
        assert store.read_state(STAGE, chunk_extent_shard(s.chunk_set)) is not None
        assert _vlm_calls(store, "run", None) == legacy
    finally:
        store.close()
