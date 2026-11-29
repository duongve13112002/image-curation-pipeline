"""T-VLMCAL fix round 2 (re-review 1): a chunk an older S7 wrote without an identity part a consumer needs is never counted
as done. P2-1: a chunk of the current stage hash and digest without the `request` part is re-committed under the current
parts with 0 sends, so the fit's request check passes after one rerun. P3-2: the fit reads only the chunks below the
extent of the latest run. P3-3: a rerun that sends nothing builds no client, so it needs no key file. LABELLED DOUBLES:
the S7 client never sends (`NoSend`), answers are stored by hand, `Storage.shard_writer` is wrapped to write a round-0
shaped chunk; 0 VLM calls."""

from __future__ import annotations

import contextlib
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from s7s_helpers import S7Inputs, s7s_bind, s7s_write_calibration, uncertain
from test_vlmcal_fix1 import _NO_SEND, _answer_all, _base, _doc, _reader, _store

from curation.concepts.inputs import read_listed_table
from curation.decision import DecisionInputError
from curation.fit.cal_inputs import _check_request, _vlm_calls
from curation.fit.errors import FitInputError
from curation.router.inputs import digest_parts
from curation.storage import Storage
from curation.vlm.chunk_sets import ROUTING_PART, chunk_extent_shard, chunk_shard_id
from curation.vlm.client import VlmClient
from curation.vlm.stage import request_identity, run_adjudication
from curation.vlm.stage_calibration import PART_CALIBRATION, PART_REQUEST, PART_USE, use_digest
from curation.vlm.stage_settings import StageSettings
from curation.vlm.stage_tables import CALLS_FILE

STAGE = "vlm_calls"


def _round0_writer(monkeypatch: pytest.MonkeyPatch, s: StageSettings) -> Any:
    """TEST DOUBLE: S7 as round-0 code wrote it: no extent state, chunk parts without `request`."""
    original = Storage.shard_writer
    extent = chunk_extent_shard(s.chunk_set)

    def writer(self: Storage, stage: str, shard: str, stage_hash: str, digest: str, parts: Any = None) -> Any:
        if shard == extent:
            return contextlib.nullcontext()
        kept = None if parts is None else {k: v for k, v in parts.items() if k != PART_REQUEST}
        return original(self, stage, shard, stage_hash, digest, kept)

    monkeypatch.setattr(Storage, "shard_writer", writer)
    return original


def test_a_chunk_without_the_request_part_is_rebuilt_with_no_send(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P2-1 (the re-review's probe sequence): the legacy chunk is refused by the fit and by S8 with the `route` remedy; one
    rerun (0 sends) re-commits it under every current part with the same rows; the next rerun resumes it."""
    doc = _doc(_base(root), [0.0, 0.1])
    s = s7s_bind(_base(root), doc)
    store = _store(root)
    try:
        s7s_write_calibration(store, doc)
        inputs = S7Inputs(uncertain(1), images={})
        _answer_all(store, s, inputs)
        original = _round0_writer(monkeypatch, s)
        run_adjudication(store, s, inputs, client=_NO_SEND)
        monkeypatch.setattr(Storage, "shard_writer", original)
        chunk0 = chunk_shard_id(s.chunk_set, 0)
        old = store.read_state(STAGE, chunk0)
        assert old is not None and PART_REQUEST not in (old.parts() or {})
        rows = read_listed_table(store, old, CALLS_FILE).to_pylist()
        with pytest.raises(FitInputError, match="routing extent is missing"):
            _vlm_calls(store, "run", None)
        with pytest.raises(FitInputError, match="unrecorded"):
            _check_request(store, "run", None, request_identity(s.vlm))
        with pytest.raises(DecisionInputError, match="no extent record"):
            _reader(store, s).vlm_rows()
        again = run_adjudication(store, s, inputs, client=_NO_SEND)
        assert again.n_sent == 0 and again.n_asked == 0
        assert [c.status for c in again.chunks] == ["done"]
        new = store.read_state(STAGE, chunk0)
        assert new is not None and new.attempt_id != old.attempt_id
        assert new.parts() == {
            PART_CALIBRATION: doc["sha256"],
            PART_USE: use_digest(s.binding.use),
            PART_REQUEST: request_identity(s.vlm),
            ROUTING_PART: digest_parts(inputs.routing()[1]),
        }
        _check_request(store, "run", None, request_identity(s.vlm))
        assert _vlm_calls(store, "run", None) == rows  # the same rows, under the current parts
        assert len(_reader(store, s).vlm_rows()) == 1
        third = run_adjudication(store, s, inputs, client=_NO_SEND)
        assert [c.status for c in third.chunks] == ["resumed"]
        assert store.read_state(STAGE, chunk0).attempt_id == new.attempt_id  # type: ignore[union-attr]
    finally:
        store.close()


def test_the_fit_reads_only_the_chunks_of_the_latest_runs_extent(root: Path) -> None:
    """P3-2: two chunks under revision A, then one chunk under revision B; the old chunk 1 lies past B's extent, so the
    fit reads one row and B's request check passes (it pooled or refused chunk 1 before)."""
    s1 = replace(_base(root), chunk_requests=1)
    name, backend = next(iter(s1.vlm.backends.items()))
    s2 = replace(
        s1, vlm=replace(s1.vlm, backends={**s1.vlm.backends, name: replace(backend, model_revision="rev-b")})
    )
    doc_a, doc_b = _doc(s1, [0.0, 0.1]), _doc(s2, [0.0, 0.1])
    a, b = s7s_bind(s1, doc_a), s7s_bind(s2, doc_b)
    assert request_identity(a.vlm) != request_identity(b.vlm)
    store = _store(root)
    try:
        long, short = S7Inputs(uncertain(2), images={}), S7Inputs(uncertain(1), images={})
        _answer_all(store, a, long)
        s7s_write_calibration(store, doc_a)
        run_adjudication(store, a, long, client=_NO_SEND)
        assert len(_vlm_calls(store, "run", None)) == 2
        _answer_all(store, b, short)
        s7s_write_calibration(store, doc_b)
        assert run_adjudication(store, b, short, client=_NO_SEND).n_sent == 0
        # A's chunk 1 is still there
        assert store.read_state(STAGE, chunk_shard_id(b.chunk_set, 1)) is not None
        assert len(_vlm_calls(store, "run", None)) == 1
        _check_request(store, "run", None, request_identity(b.vlm))
        with pytest.raises(FitInputError, match="relabel those answers"):
            _check_request(store, "run", None, request_identity(a.vlm))
    finally:
        store.close()


def test_a_rerun_that_sends_nothing_reads_no_key_file(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """P3-3: a backend names a key file that does not exist (the test's own root, never the project's `.secrets/`); with
    every answer stored, S7 with its own client finishes with 0 sends; a queue with an unanswered request still builds the
    client, which refuses the missing key before any send. TEST DOUBLE: `VlmClient.dispatch` refuses any send."""
    doc = _doc(_base(root), [0.0, 0.1])
    base = _base(root)
    name, backend = next(iter(base.vlm.backends.items()))
    keyed = replace(
        base,
        vlm=replace(
            base.vlm,
            backends={**base.vlm.backends, name: replace(backend, api_key_file=".secrets/absent.key")},
        ),
    )
    s = s7s_bind(keyed, doc)

    def refuse(self: VlmClient, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a send was attempted")

    monkeypatch.setattr(VlmClient, "dispatch", refuse)
    store = _store(root)
    try:
        s7s_write_calibration(store, doc)
        inputs = S7Inputs(uncertain(1), images={})
        _answer_all(store, s, inputs)
        summary = run_adjudication(store, s, inputs)
        assert summary.n_sent == 0 and [c.status for c in summary.chunks] == ["done"]
        assert [c.status for c in run_adjudication(store, s, inputs).chunks] == ["resumed"]
        with pytest.raises(Exception, match="absent.key|key file") as caught:
            run_adjudication(store, s, S7Inputs(uncertain(2), images={}))
        assert "a send was attempted" not in str(caught.value)
    finally:
        store.close()


def test_a_rerun_that_sends_nothing_still_refuses_a_refused_request_setting(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P3-3: building no client must not skip the pure request checks (`check_requests`): a role whose output schema
    does not exist is refused although every answer is stored. TEST DOUBLE: `VlmClient.dispatch` refuses any send."""
    base = _base(root)
    role = base.vlm.roles["scorer"]
    unknown = replace(role, output={**role.output, "schema_id": "absent_schema.v0"})
    broken = replace(base, vlm=replace(base.vlm, roles={**base.vlm.roles, "scorer": unknown}))
    doc = _doc(broken, [0.0, 0.1])
    s = s7s_bind(broken, doc)

    def refuse(self: VlmClient, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a send was attempted")

    monkeypatch.setattr(VlmClient, "dispatch", refuse)
    store = _store(root)
    try:
        s7s_write_calibration(store, doc)
        inputs = S7Inputs(uncertain(1), images={})
        _answer_all(store, s, inputs)
        with pytest.raises(Exception, match="absent_schema") as caught:
            run_adjudication(store, s, inputs)
        assert "a send was attempted" not in str(caught.value)
        assert store.read_state(STAGE, chunk_shard_id(s.chunk_set, 0)) is None  # refused before any chunk
    finally:
        store.close()
