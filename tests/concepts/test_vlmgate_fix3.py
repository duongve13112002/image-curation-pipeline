"""T-VLMGATE fix round 3 (re-review 2 F5, F6): the step-level stop rule of a VLM step (`compose.VLM_STEPS`) is
decided at the step's completion cutoff, the last action before its body publishes completion (`teardown.Body`
`ended`), and covers every outcome that is not a failure, the partial `not_run` included. A stop recorded after
the cutoff keeps the step's outcome and counts at the run level. `concept_context` runs for real with the client
its step owns, against the in-process transport double `tests/vlm/inproc_transport.py` (a LABELLED TEST DOUBLE: no
socket is bound or connected, never live evidence of a model). Counted: requests sent, client closes, outcomes."""

from __future__ import annotations

import threading
import time
import types
from pathlib import Path
from typing import Any

import pytest
from inproc_transport import install
from test_ctxgen_stage import Rig, files, writer
from test_vlmgate_fix1 import _context_step, _interrupted
from test_vlmgate_fix2 import S7_STEP, _stop_on_close, _stopped_then

from c_helpers import build_project
from curation import cancel
from curation.cli import compose
from curation.cli import outcome as oc
from curation.vlm import VlmClient


@pytest.fixture
def closes(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Counts `VlmClient.close` calls (the real close still runs)."""
    seen: list[int] = []
    real = VlmClient.close

    def close(self: VlmClient) -> None:
        seen.append(1)
        real(self)

    monkeypatch.setattr(VlmClient, "close", close)
    return seen


def _is_interruption(out: oc.Outcome) -> bool:
    return out.status == oc.FAILED and out.detail.startswith(compose.INTERRUPTED)


@pytest.mark.parametrize("name", [S7_STEP, compose.CONTEXT_STEP, compose.TREE_STEP])
def test_a_vlm_step_that_returns_not_run_after_a_stop_is_the_interruption(name: str) -> None:
    """F5 class: a partial return (`not_run`, a spent budget or a backend stop) is not a failure of its own."""
    assert _is_interruption(_interrupted(name, _stopped_then(oc.NOT_RUN, name)))


def test_a_non_vlm_step_that_returns_not_run_after_a_stop_keeps_it() -> None:
    assert _interrupted("S5 flags", _stopped_then(oc.NOT_RUN, "S5 flags")).status == oc.NOT_RUN


# ---- F5: a stop during the owned client's close of a budget-limited run -------------------------------------------
def test_context_a_stop_during_the_close_of_a_budget_limited_run_is_the_interruption(
    root: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch, closes: list[int]
) -> None:
    double = install(monkeypatch, writer())
    rig = Rig(build_project(root, files()), double, tmp_path_factory.mktemp("v"))
    real_close = double.close
    _stop_on_close(double)
    # two targets, one call: the first block commits, then `not_run`
    s, vlm = rig.parts(max_calls=1, block_folders=1)
    out = _interrupted(compose.CONTEXT_STEP, _context_step(rig, s, vlm))
    assert _is_interruption(out), (out.status, out.detail)
    assert (double.count, closes) == (1, [1])
    double.close = real_close
    s, vlm = rig.parts(max_calls=5, block_folders=1)
    again = _interrupted(compose.CONTEXT_STEP, _context_step(rig, s, vlm))
    # the paid block was committed: the resume asks only the second target
    assert (again.status, double.count, closes) == (oc.DONE, 2, [1, 1])


# ---- F6: a stop during the step's final bookkeeping, before completion is published ---------------------------------
def _stop_in_the_timing_sample(monkeypatch: pytest.MonkeyPatch, body: Any) -> tuple[Any, dict[str, Any]]:
    """Wrap `body`; once it returned, the next `time.monotonic()` that `compose` reads on the body's thread (the
    step's timing sample) records a stop and the `outstanding()` lines of that moment. `compose.time` is a copy of
    the module namespace, so `cancel` and every other reader keep the real clock."""
    seen: dict[str, Any] = {"thread": None, "listed": None}

    def wrapped() -> Any:
        out = body()
        seen["thread"] = threading.get_ident()
        return out

    def monotonic() -> float:
        if seen["listed"] is None and seen["thread"] == threading.get_ident():
            cancel.request("test: Ctrl-C during the step's timing sample")
            seen["listed"] = cancel.outstanding()
        return time.monotonic()

    clock = types.SimpleNamespace(**{k: getattr(time, k) for k in dir(time) if not k.startswith("__")})
    clock.monotonic = monotonic
    monkeypatch.setattr(compose, "time", clock)
    return wrapped, seen


def test_context_a_stop_during_the_timing_sample_is_the_interruption(
    root: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch, closes: list[int]
) -> None:
    double = install(monkeypatch, writer())
    rig = Rig(build_project(root, files()), double, tmp_path_factory.mktemp("v"))
    s, vlm = rig.parts()
    body, seen = _stop_in_the_timing_sample(monkeypatch, _context_step(rig, s, vlm))
    out = _interrupted(compose.CONTEXT_STEP, body)
    # the step had not published completion
    assert f"step not ended: {compose.CONTEXT_STEP}" in seen["listed"]
    assert _is_interruption(out), (out.status, out.detail)
    assert (double.count, closes) == (2, [1])
    again = _interrupted(compose.CONTEXT_STEP, _context_step(rig, s, vlm))
    assert (again.status, double.count) == (oc.RESUMED, 2)


# ---- control: a stop after the completion cutoff ----------------------------------------------------------------------
def test_context_a_stop_after_completion_keeps_done_and_stops_the_run(
    root: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch, closes: list[int]
) -> None:
    """The completed wave: the step published completion, then the stop is recorded before the next wave. The step
    keeps `done`, the next step is not started, the run is `failed: interrupted`, a resume sends nothing."""
    double = install(monkeypatch, writer())
    rig = Rig(build_project(root, files()), double, tmp_path_factory.mktemp("v"))
    s, vlm = rig.parts()
    real_wave = compose._run_wave
    listed: list[list[str]] = []

    def wave(*a: Any, **k: Any) -> bool:
        stopped = real_wave(*a, **k)
        if not listed:
            cancel.request("test: Ctrl-C after the step published completion")
            listed.append(cancel.outstanding())
        return stopped

    monkeypatch.setattr(compose, "_run_wave", wave)
    later: list[int] = []
    steps = [
        compose.Step(compose.CONTEXT_STEP, _context_step(rig, s, vlm)),
        compose.Step("S5 flags", lambda: later.append(1) or [oc.Outcome("S5 flags", oc.DONE, "")]),
    ]
    with cancel.scope():
        by_name = compose.run_steps(steps, parallel=False, teardown_s=5.0)
    assert not any(line.startswith("step not ended") for line in listed[0])
    assert by_name[compose.CONTEXT_STEP][0].status == oc.DONE
    assert by_name["S5 flags"][0].status == oc.SKIPPED and later == []
    assert _is_interruption(by_name[compose.RUN_KEY][0])
    assert (double.count, closes) == (2, [1])
    monkeypatch.setattr(compose, "_run_wave", real_wave)
    again = _interrupted(compose.CONTEXT_STEP, _context_step(rig, s, vlm))
    assert (again.status, double.count) == (oc.RESUMED, 2)
