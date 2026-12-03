"""T-032 D1 build (decisions 514, 528; R-006, R-031): tests (a) and (c) of `tasks/active/T-032.md` "### 3. Recommended: D1".

(a) An S7 own call whose calibration key has the field set of the fitted entries stored in `runs/t032p3/c-cal` is bound
`ok` with a calibrated `p_present` (the Step 0 root cause, `CALIBRATION_MISSING`, closed on main by T-VLMCAL).
(c) The S7 rebind of a chunk an older S7 wrote (no extent, no `request` part) under a profile whose call budget is 0, with
the stage's own client, sends nothing and writes no budget-ledger object.
LABELLED DOUBLES: answers are stored by hand (`_answer_all`), `Storage.shard_writer` is wrapped to write the round-0 chunk,
`VlmClient.dispatch` refuses any send; 0 VLM calls."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from s7s_helpers import S7Inputs, s7s_bind, s7s_write_calibration, uncertain
from test_vlmcal_fix1 import _NO_SEND, _answer_all, _base, _doc, _p, _reader, _store
from test_vlmcal_fix2 import _round0_writer

from curation.fit.cal_inputs import _vlm_calls
from curation.storage import Storage
from curation.vlm.client import VlmClient
from curation.vlm.stage import run_adjudication

# artifact-bound: the key fields of every entry of the c-cal fitted map (`vlm_calibration_fitted.json`, read on
# 2026-11-26); the values there name the configured VLM and stay out of the repository (R-006)
C_CAL_KEY_FIELDS = frozenset(
    {
        "image_max_side",
        "image_source",
        "model_id",
        "model_revision",
        "prompt_id",
        "provider",
        "request_kind",
        "scoring_mode",
    }
)


def test_a_an_own_call_keyed_like_the_c_cal_entries_is_bound_ok_with_a_probability(root: Path) -> None:
    """(a) Regression guard: passes on `a5398a0a` before any D1 change (T-VLMCAL closed the binding)."""
    base = _base(root)
    doc = _doc(base, [0.0, 0.1])
    own = [e for e in doc["entries"] if e["key"]["request_kind"] == "own"]
    # The synthetic v2 map adds request identity; the historical c-cal remains v1 and needs refitting.
    assert own and all(set(e["key"]) == C_CAL_KEY_FIELDS | {"request_identity"} for e in doc["entries"])
    s = s7s_bind(base, doc)
    store = _store(root)
    try:
        s7s_write_calibration(store, doc)
        inputs = S7Inputs(uncertain(1), images={})
        _answer_all(store, s, inputs)
        assert run_adjudication(store, s, inputs, client=_NO_SEND).n_sent == 0
        rows = _vlm_calls(store, "run", None)
        assert [(r["status"], r["reason"]) for r in rows] == [("ok", None)]
        assert rows[0]["p_present"] is not None
        tables, _ = inputs.routing()
        assert _p(_reader(store, s), tables, s) == rows[0]["p_present"]
    finally:
        store.close()


def _ledger_files(data: Path, folder: str) -> list[Path]:
    top = data / folder
    return sorted(p for p in top.rglob("*") if p.is_file()) if top.exists() else []


def test_c_the_s7_rebind_of_a_legacy_chunk_on_budget_zero_writes_no_request(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(c) The c-cal migration step (one `route` rerun before `decide` or a refit): budget 0, the stage builds its own
    client; the ledger holds the same objects (none) before and after, and the rows come back calibrated."""
    doc = _doc(_base(root), [0.0, 0.1])
    s = s7s_bind(_base(root), doc)
    assert [b.budget for b in s.vlm.backends.values()] == [0] * len(s.vlm.backends)  # the profile budget is 0

    def refuse(self: VlmClient, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a send was attempted")

    store = _store(root)
    try:
        s7s_write_calibration(store, doc)
        inputs = S7Inputs(uncertain(2), images={})
        _answer_all(store, s, inputs)
        original = _round0_writer(monkeypatch, s)
        run_adjudication(store, s, inputs, client=_NO_SEND)
        monkeypatch.setattr(Storage, "shard_writer", original)
        monkeypatch.setattr(VlmClient, "dispatch", refuse)
        before = _ledger_files(root / "d", s.vlm.ledger_folder)
        summary = run_adjudication(store, s, inputs)  # the stage's own client, as `route` runs it
        assert summary.n_sent == 0 and summary.n_asked == 0
        assert [c.status for c in summary.chunks] == ["done"]
        assert _ledger_files(root / "d", s.vlm.ledger_folder) == before == []
        rows = _vlm_calls(store, "run", None)
        assert len(rows) == 2 and all(r["status"] == "ok" and r["p_present"] is not None for r in rows)
    finally:
        store.close()
