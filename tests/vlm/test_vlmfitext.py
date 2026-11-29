"""T-VLMFITEXT (T-VLMCAL re-review 2, P3-A): when the S7 extent exists, the fit reads the pool only if every chunk carries the
extent's stage hash and all `n` chunks the extent counts are committed. With no extent (a set written before extents) the
rows read are unchanged. Fix round 1 (F1, F1b): a pool with a `retryable` row is refused with or without an extent. LABELLED
DOUBLES: the S7 client never sends (`NoSend`), answers are stored by hand, a kill is `Storage.shard_writer` raising on one
commit (a call-budget stop leaves the same committed state); the budget-stop test uses the loopback HTTP double of
`doubles.py` (no network, no real model); 0 real VLM calls."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from s7s_helpers import OK, S7Inputs, calls, s7s_bind, s7s_write_calibration, settings_for, uncertain
from test_vlmcal_fix1 import _NO_SEND, _answer_all, _base, _doc, _store
from test_vlmcal_fix2 import _round0_writer

from curation.fit.cal_inputs import _check_request, _vlm_calls
from curation.fit.errors import FitInputError
from curation.storage import Storage
from curation.vlm.chunk_sets import chunk_extent_digest, chunk_extent_shard, chunk_shard_id
from curation.vlm.stage import request_identity, run_adjudication
from doubles import Double
from vlm_helpers import image_bytes

STAGE = "vlm_calls"


def test_completed_reroute_with_same_chunk_count_is_readable(root: Path) -> None:
    from test_vlmcal_fix1 import _reader

    s1 = replace(_base(root), chunk_requests=1)
    doc = _doc(s1, [0.0, 0.1])
    s = s7s_bind(s1, doc)
    store = _store(root)
    try:
        s7s_write_calibration(store, doc)
        a = S7Inputs(uncertain(2), images={}, digest="routing-A")
        b = S7Inputs([uncertain(1)[0], uncertain(1, start=2)[0]], images={}, digest="routing-B")
        _answer_all(store, s, S7Inputs(uncertain(3), images={}))
        run_adjudication(store, s, a, client=_NO_SEND)
        run_adjudication(store, s, b, client=_NO_SEND)
        assert len(_vlm_calls(store, "run", s.chunk_set)) == 2
        assert len(_reader(store, s)._chunk_states()) == 2
    finally:
        store.close()


@pytest.mark.parametrize("consumer", ["fit", "s8"])
def test_interrupted_reroute_rejects_old_chunks_in_fit_and_s8(
    root: Path, monkeypatch: pytest.MonkeyPatch, consumer: str
) -> None:
    from test_vlmcal_fix1 import _reader

    from curation.decision import DecisionInputError

    s1 = replace(_base(root), chunk_requests=1)
    doc = _doc(s1, [0.0, 0.1])
    s = s7s_bind(s1, doc)
    store = _store(root)
    try:
        s7s_write_calibration(store, doc)
        a = S7Inputs(uncertain(2), images={}, digest="routing-A")
        b = S7Inputs([uncertain(1)[0], uncertain(1, start=2)[0]], images={}, digest="routing-B")
        _answer_all(store, s, S7Inputs(uncertain(3), images={}))
        run_adjudication(store, s, a, client=_NO_SEND)
        original = Storage.shard_writer
        _kill_at(monkeypatch, chunk_shard_id(s.chunk_set, 1))
        with pytest.raises(KeyboardInterrupt):
            run_adjudication(store, s, b, client=_NO_SEND)
        monkeypatch.setattr(Storage, "shard_writer", original)
        if consumer == "fit":
            with pytest.raises(FitInputError, match="routing"):
                _vlm_calls(store, "run", s.chunk_set)
        else:
            with pytest.raises(
                DecisionInputError,
                match="stored answers are reused, no request is sent for them.*then decide",
            ):
                _reader(store, s).vlm_rows()
    finally:
        store.close()


def test_s8_refuses_extent_for_an_older_current_routing(root: Path) -> None:
    from test_vlmcal_fix1 import _reader

    from curation.decision import DecisionInputError

    s1 = replace(_base(root), chunk_requests=1)
    doc = _doc(s1, [0.0, 0.1])
    s = s7s_bind(s1, doc)
    store = _store(root)
    try:
        s7s_write_calibration(store, doc)
        inputs = S7Inputs(uncertain(1), images={}, digest="routing-A")
        _answer_all(store, s, inputs)
        run_adjudication(store, s, inputs, client=_NO_SEND)
        reader = _reader(store, s)
        reader._check_routing = True
        reader._routing = lambda: ([], "routing-B")
        with pytest.raises(
            DecisionInputError, match="stored answers are reused, no request is sent for them.*then decide"
        ):
            reader.vlm_rows()
    finally:
        store.close()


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


def test_a_set_with_no_extent_requires_rerun(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A legacy set has no routing identity; rebuilding reuses its stored answers."""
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
        with pytest.raises(FitInputError, match="routing extent is missing"):
            _vlm_calls(store, "run", None)
        run_adjudication(store, s, inputs, client=_NO_SEND)  # re-commits under the extent, 0 sends
        assert store.read_state(STAGE, chunk_extent_shard(s.chunk_set)) is not None
        assert len(_vlm_calls(store, "run", None)) == 2
    finally:
        store.close()


_UNREADABLE = r"(?i)run 'run'.*2 of 2 row.*retryable.*IMAGE_READ_FAILED x2.*run S7 to its end"


@pytest.mark.parametrize("budget", [1, 2])
def test_a_chunk_committed_on_a_budget_stop_is_refused_naming_its_retryable_rows(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], budget: int
) -> None:
    """F1 (review 2 probe 1): one chunk of 3 requests and a budget below it. S7 stops with the chunk committed under the
    extent's hash and its count (n=1), holding rows with no answer. The fit took them as a finished run (counted
    `no_raw_probability`). Budget 2: some rows answered, the rest retryable; budget 1: fewer answered, more retryable."""
    d = make_double(OK)
    inputs = S7Inputs(uncertain(3))
    over = {"vlm.stage.chunk_requests": 3}
    tight = settings_for(root, posix_store, d, budget=budget, over=over)
    run = run_adjudication(posix_store, tight, inputs)
    assert run.stopped == "BUDGET_EXHAUSTED"
    extent = posix_store.read_state(STAGE, chunk_extent_shard(tight.chunk_set))
    chunk0 = posix_store.read_state(STAGE, chunk_shard_id(tight.chunk_set, 0))
    assert extent is not None and chunk0 is not None and extent.stage_hash == chunk0.stage_hash
    assert extent.input_digest == chunk_extent_digest(
        1
    )  # the chunk is the whole extent: the count check passes
    held = calls(posix_store, tight.chunk_set)
    retryable = sum(r["retryable"] for r in held)
    assert len(held) == 3 and 0 < retryable < 4 and d.count == 3 - retryable
    pattern = (
        rf"(?i)run 'run'.*{retryable} of 3 row.*retryable.*BUDGET_EXHAUSTED x{retryable}.*run S7 to its end"
    )
    with pytest.raises(FitInputError, match=pattern):
        _vlm_calls(posix_store, "run", tight.chunk_set)
    # S7 runs to its end (stored answers are reused): the same reader returns every row, none retryable
    roomy = settings_for(root, posix_store, d, budget=50, over=over)
    assert run_adjudication(posix_store, roomy, inputs).stopped is None
    rows = _vlm_calls(posix_store, "run", roomy.chunk_set)
    assert len(rows) == 3 and not any(r["retryable"] for r in rows)


def test_a_run_with_no_stop_whose_originals_are_unreadable_is_refused(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """F1b (review 2 probe 2): no stop, 0 sends, every original unreadable: S7 commits a chunk of `IMAGE_READ_FAILED` rows
    (retryable) under an extent whose count and hash match. The fit accepted it; the refusal does not depend on a stop."""
    d = make_double(OK)
    s = settings_for(root, posix_store, d, over={"vlm.stage.chunk_requests": 2})
    inputs = S7Inputs(uncertain(2), images={})
    run = run_adjudication(posix_store, s, inputs)
    assert run.stopped is None and run.n_sent == 0 and d.count == 0
    assert posix_store.read_state(STAGE, chunk_extent_shard(s.chunk_set)) is not None
    with pytest.raises(FitInputError, match=_UNREADABLE):
        _vlm_calls(posix_store, "run", s.chunk_set)
    inputs.images.update({r.relative_path: image_bytes() for r in inputs.rows})  # the storage error is gone
    assert run_adjudication(posix_store, s, inputs).stopped is None
    assert len(_vlm_calls(posix_store, "run", s.chunk_set)) == 2


def test_a_set_with_no_extent_and_a_retryable_row_is_refused_too(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1b, the no-extent path: a set written before extents existed with retryable rows is refused the same way (the
    column is in every S7 chunk since the first commit); a finished set of that layout is still read (the test above)."""
    d = make_double(OK)
    s = settings_for(root, posix_store, d, over={"vlm.stage.chunk_requests": 2})
    original = _round0_writer(monkeypatch, s)
    run_adjudication(posix_store, s, S7Inputs(uncertain(2), images={}))
    monkeypatch.setattr(Storage, "shard_writer", original)
    assert posix_store.read_state(STAGE, chunk_extent_shard(s.chunk_set)) is None
    with pytest.raises(FitInputError, match=_UNREADABLE):
        _vlm_calls(posix_store, "run", s.chunk_set)
