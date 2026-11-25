"""T-VLMCAL fix round 1 (reviews 1): every consumer of S7 output, of the calibration file, of a fitted cut or of an artifact
name checks the one identity that produced it. F1/G1 and F6: S8 reads only the chunks of the latest S7 run, each under the
stage hash the profile's S7 settings give; F2: the fit refuses rows asked under another request identity; F3: profile load
pairs a VLM cut with the digest it stands on (F4, F5, G2: `tests/fit/test_vlmcal_fix1_fit.py`). LABELLED DOUBLES: the
S7 client never sends (`NoSend`), answers are stored by hand; 0 VLM calls."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from s7s_helpers import (
    S7Inputs,
    s7s_bind,
    s7s_calibration_doc,
    s7s_config,
    s7s_write_calibration,
    uncertain,
)

from curation.decision import DecisionInputError, StorageDecisionInputs
from curation.decision.bind import bind_routes
from curation.fit.cal_inputs import _check_request
from curation.fit.errors import FitInputError
from curation.profile.rules import _fitted_record_problems
from curation.router.artifact import body_sha256
from curation.storage import Storage
from curation.vlm.chunk_sets import chunk_extent_shard, chunk_shard_id
from curation.vlm.stage import (
    ask_key_of,
    build_queue,
    expected_stage_hash,
    request_identity,
    run_adjudication,
)
from curation.vlm.stage_answers import Answer, AnswerStore
from curation.vlm.stage_settings import StageSettings
from storage_helpers import settings_of, storage_values


class NoSend:
    """TEST DOUBLE: a client that fails on any request (every answer must come from the store)."""

    def dispatch(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("cache miss: sending disabled")


_NO_SEND: Any = NoSend()  # stands in for `VlmClient` (only `dispatch` is ever reached)


def _base(root: Path) -> StageSettings:
    s = StageSettings.from_config(s7s_config(root, budget=0), root)
    return replace(s, calibration_kinds={k: k for k in ("own", "candidate", "keyword")})


def _doc(s: StageSettings, candidate_y: list[float]) -> dict[str, Any]:
    doc = s7s_calibration_doc(s)
    for entry in doc["entries"]:
        if entry["key"]["request_kind"] == "candidate":
            entry["y"] = candidate_y
    doc["sha256"] = body_sha256(doc)
    return doc


def _store(root: Path) -> Storage:
    data = root / "d"  # the short project root (`root` fixture): Windows refuses keys past 259 characters
    data.mkdir()
    return Storage.open(
        settings_of(storage_values(data, backend="posix")), data, "fix1", sleep=lambda s: None
    )


def _answer_all(store: Storage, s: StageSettings, inputs: S7Inputs) -> None:
    tables, _ = inputs.routing()
    out = []
    for item in build_queue(s, tables):
        info = inputs.concept(item.concept_source_id, item.concept_ordinal)
        backend = s.vlm.backends[s.vlm.roles[item.role].backend]
        out.append(
            Answer(
                ask_key_of(s, item, info),
                "ok",
                1,
                provider=backend.provider,
                model_id=backend.model_id,
                scoring_mode="score_first_token",
                p_a=0.05,
                p_b=0.1,
                p_c=0.7,
                p_d=0.15,
            )
        )
    AnswerStore(store).put(out)


def _reader(store: Storage, s: StageSettings) -> StorageDecisionInputs:
    return StorageDecisionInputs(
        store,
        ["dataset"],
        cast(Any, None),
        chunk_set=s.chunk_set,
        rep_stage_hash="unused",
        vlm_binding=s.binding,
        vlm_stage_hash=lambda: expected_stage_hash(s),
    )


def _p(reader: StorageDecisionInputs, tables: Any, s: StageSettings) -> float:
    rows = reader.vlm_rows()
    _, counts = bind_routes(
        tables,
        rows,
        max_calls=s.max_calls_per_cluster,
        scorer_prompt=s.vlm.roles["scorer"].prompt_id,
        keyword_prompt=s.vlm.roles["keyword_scorer"].prompt_id,
        keyword_auto_accept=s.keyword_auto_accept,
    )
    assert counts["answered"] == 1
    return float(rows[0]["p_present"])


def test_s8_refuses_a_chunk_of_another_s7_stage_identity_until_route_rebuilds_it(root: Path) -> None:
    """F1/G1 (Codex probe sequence): the file digest is unchanged, only the calibration group of `own` moves; S8 refuses
    the old chunk (it held 0.85 on the old map) and, after `route` (0 sends), reads the current probability."""
    doc = _doc(_base(root), [0.0, 0.1])
    a = s7s_bind(_base(root), doc)
    b = replace(a, calibration_kinds={**a.calibration_kinds, "own": "candidate"})
    assert a.binding == b.binding and expected_stage_hash(a) != expected_stage_hash(b)
    store = _store(root)
    try:
        s7s_write_calibration(store, doc)
        inputs = S7Inputs(uncertain(1), images={})
        tables, _ = inputs.routing()
        _answer_all(store, a, inputs)
        first = run_adjudication(store, a, inputs, client=_NO_SEND)
        assert first.stage_hash == expected_stage_hash(a)  # the helper is S7's own hash for the profile
        assert _p(_reader(store, a), tables, a) > 0.8
        with pytest.raises(DecisionInputError, match=r"stage hash .* Run `route` again"):
            _reader(store, b).vlm_rows()
        second = run_adjudication(store, b, inputs, client=_NO_SEND)
        assert second.n_sent == 0
        assert _p(_reader(store, b), tables, b) < 0.1
    finally:
        store.close()


def test_a_shorter_reroute_bounds_s8_to_the_latest_extent(root: Path) -> None:
    """F6: two chunks under file A, a reroute of one chunk under file B; the old chunk 1 lies past the extent and is
    never read (it was refused before), and the empty set is still readable."""
    s1 = replace(_base(root), chunk_requests=1)
    doc_a, doc_b = _doc(s1, [0.0, 0.9]), _doc(s1, [0.0, 0.1])
    a, b = s7s_bind(s1, doc_a), s7s_bind(s1, doc_b)
    store = _store(root)
    try:
        assert _reader(store, a).vlm_rows() == []  # nothing committed: nothing to bind
        long, short = S7Inputs(uncertain(2), images={}), S7Inputs(uncertain(1), images={})
        _answer_all(store, a, long)
        s7s_write_calibration(store, doc_a)
        run_adjudication(store, a, long, client=_NO_SEND)
        assert len(_reader(store, a).vlm_rows()) == 2
        s7s_write_calibration(store, doc_b)
        assert run_adjudication(store, b, short, client=_NO_SEND).n_sent == 0
        assert len(_reader(store, b).vlm_rows()) == 1
        with pytest.raises(DecisionInputError, match="latest S7 run"):
            _reader(store, a).vlm_rows()  # A's profile is no longer the one the latest run used
    finally:
        store.close()


def test_s8_refuses_a_chunk_the_latest_run_stopped_before_rebuilding(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1/G1: the latest run (calibration group of `own` moved) commits its extent and stops before rebuilding chunk 0
    (a kill; a budget stop leaves the same state): the extent is this profile's, chunk 0 is still the old run's, and S8
    refuses it by its own stage hash. TEST DOUBLE: `Storage.shard_writer` raises on the chunk commit."""
    doc = _doc(_base(root), [0.0, 0.1])
    a = s7s_bind(_base(root), doc)
    b = replace(a, calibration_kinds={**a.calibration_kinds, "own": "candidate"})
    store = _store(root)
    try:
        s7s_write_calibration(store, doc)
        inputs = S7Inputs(uncertain(1), images={})
        _answer_all(store, a, inputs)
        run_adjudication(store, a, inputs, client=_NO_SEND)
        original = Storage.shard_writer
        chunk0 = chunk_shard_id(b.chunk_set, 0)

        def stop_at_chunk(self: Storage, stage: str, shard: str, *args: Any) -> Any:
            if shard == chunk0:
                raise KeyboardInterrupt("killed before the chunk commit")
            return original(self, stage, shard, *args)

        monkeypatch.setattr(Storage, "shard_writer", stop_at_chunk)
        with pytest.raises(KeyboardInterrupt):
            run_adjudication(store, b, inputs, client=_NO_SEND)
        monkeypatch.setattr(Storage, "shard_writer", original)
        extent = store.read_state("vlm_calls", chunk_extent_shard(b.chunk_set))
        assert extent is not None and extent.stage_hash == expected_stage_hash(b)  # the latest run's extent
        with pytest.raises(DecisionInputError, match=r"index 0\) was committed under stage hash"):
            _reader(store, b).vlm_rows()
    finally:
        store.close()


def test_the_fit_refuses_rows_asked_under_another_request_identity(root: Path) -> None:
    """F2: the key takes revision and image size from the profile; a run asked under another revision or image size is
    refused, the same identity passes, and a chunk without the record is refused with the rebuild remedy."""
    s = s7s_bind(_base(root), _doc(_base(root), [0.0, 0.1]))
    store = _store(root)
    try:
        s7s_write_calibration(store, _doc(_base(root), [0.0, 0.1]))
        inputs = S7Inputs(uncertain(1), images={})
        _answer_all(store, s, inputs)
        run_adjudication(store, s, inputs, client=_NO_SEND)
        _check_request(store, "run", None, request_identity(s.vlm))
        name, backend = next(iter(s.vlm.backends.items()))
        revised = replace(
            s.vlm, backends={**s.vlm.backends, name: replace(backend, model_revision="rev-other")}
        )
        resized = replace(s.vlm, image_max_side=(s.vlm.image_max_side or 512) * 2)
        for other in (revised, resized):
            assert request_identity(other) != request_identity(s.vlm)
            with pytest.raises(FitInputError, match="relabel those answers"):
                _check_request(store, "run", None, request_identity(other))
    finally:
        store.close()
    with pytest.raises(FitInputError, match="unrecorded"):
        _check_request(_LegacyChunk0(), "old", None, request_identity(s.vlm))


class _LegacyChunk0:
    """TEST DOUBLE: a store whose only S7 state is chunk 0 without hash parts (a chunk written before fix round 1)."""

    def read_state(self, stage: str, shard: str) -> Any:
        from curation.vlm.chunk_sets import chunk_shard_id

        return SimpleNamespace(parts=lambda: None) if shard == chunk_shard_id(None, 0) else None


@pytest.mark.parametrize("cited_is_bound", [True, False])
def test_profile_load_pairs_a_vlm_cut_with_the_digest_it_stands_on(
    tmp_path: Path, cited_is_bound: bool
) -> None:
    """F3: a cut bound to fit A's record while the digest is fit B's is a load problem; the cut's own record citing the
    bound digest is none. A sentinel digest (collect) checks nothing. Red on 1929d4d6: `.tmp/T-VLMCAL/logs/rb3.log`."""
    bound, other = "sha256:" + "b" * 64, "sha256:" + "a" * 64
    record = tmp_path / "fit_result.json"
    record.write_text(
        json.dumps(
            {
                "origin": "dev",
                "values": {"decision.vlm_present_p_min": 0.7},
                "info": {"calibrator_artifacts": {"vlm_fitted.json": bound if cited_is_bound else other}},
            }
        ),
        encoding="utf-8",
    )
    v: dict[str, Any] = {
        "vlm": {"stage": {"calibration_artifact": "vlm_fitted.json", "calibration_sha256": bound}},
        "decision": {"vlm_present_p_min": 0.7},
    }
    problems = _fitted_record_problems(v, "dev", ["decision.vlm_present_p_min"], record)
    assert any("never stands on another" in p for p in problems) is (not cited_is_bound)
    v["vlm"]["stage"]["calibration_sha256"] = object()  # a sentinel: nothing is consumed, nothing checked
    assert not any(
        "never stands on another" in p
        for p in _fitted_record_problems(v, "dev", ["decision.vlm_present_p_min"], record)
    )
