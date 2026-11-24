"""T-VLMGATE fix round 2 (re-review F3, F4 and their class): a step during which a stop was recorded never reports
`done` or `resumed` (the step-level rule of `compose._stage_result`), and no further source is planned after a stop.
`concept_context` and `tree` run for real with the client their step owns, against the in-process transport double
`tests/vlm/inproc_transport.py` (a LABELLED TEST DOUBLE: no socket is bound or connected, never live evidence of a
model). Counted: requests sent, client closes, the sources that entered planning, and the step outcome."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from inproc_transport import install
from test_ctxgen_stage import Rig, files, writer
from test_vlmgate_fix1 import _context_step, _interrupted

import curation.concepts.context as context
import curation.concepts.tree.run as tree_run
from c_helpers import build_project, tree_files
from curation import cancel
from curation.cli import compose
from curation.cli import outcome as oc
from curation.cli.compose import run_tree_stage
from curation.vlm import VlmClient
from doubles import Received, Reply
from s3t_helpers import labeler, make_rig, run_s3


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


def _stop_on_close(double: Any) -> None:
    """The transport's close records a stop, then closes: every request has already been answered."""
    real = double.close

    def close() -> None:
        cancel.request("test: Ctrl-C while the owned client closes")
        real()

    double.close = close


def _succeeded(out: oc.Outcome) -> bool:
    return out.status in (oc.DONE, oc.RESUMED)


# ---- the step-level rule (run-level, no stage) ---------------------------------------------------------------------
S7_STEP = "S7 vlm"  # the run-report label of S7 (`compose.VLM_STEP`; a literal so the old modules load too)


def _stopped_then(status: str, name: str) -> Any:
    def body() -> list[oc.Outcome]:
        cancel.request("test: Ctrl-C after the stage's last safe point")
        return [oc.Outcome(name, status, "")]

    return body


@pytest.mark.parametrize("status", [oc.DONE, oc.RESUMED])
@pytest.mark.parametrize("name", [S7_STEP, compose.CONTEXT_STEP, compose.TREE_STEP])
def test_a_vlm_step_that_returns_success_after_a_stop_is_the_interruption(status: str, name: str) -> None:
    """R1: the stop is recorded inside the only step, after any stage safe point; the step reports the interruption."""
    out = _interrupted(name, _stopped_then(status, name))
    assert out.status == oc.FAILED and out.detail.startswith(compose.INTERRUPTED)


def test_a_step_without_a_vlm_client_keeps_the_run_level_rule() -> None:
    """Not a VLM step: its `done` stays (the run itself is still `failed: interrupted`, `docs/execution.md`)."""
    with cancel.scope():
        by_name = compose.run_steps(
            [compose.Step("S5 flags", _stopped_then(oc.DONE, "S5 flags"))], parallel=False, teardown_s=5.0
        )
    assert by_name["S5 flags"][0].status == oc.DONE


def test_a_failure_returned_or_raised_after_a_stop_keeps_its_own_outcome() -> None:
    """An earlier real failure is not replaced by the interruption."""
    name = S7_STEP

    def returned() -> list[oc.Outcome]:
        cancel.request("test")
        return [oc.Outcome(name, oc.FAILED, "the stage's own failure")]

    def mixed() -> list[oc.Outcome]:  # a step with several outcomes, one of them a failure
        cancel.request("test")
        return [oc.Outcome(name, oc.DONE, ""), oc.Outcome(name, oc.FAILED, "one part failed")]

    def raised() -> list[oc.Outcome]:
        cancel.request("test")
        raise OSError("test: a real read failure")

    assert _interrupted(name, returned).detail == "the stage's own failure"
    with cancel.scope():
        both = compose.run_steps([compose.Step(name, mixed)], parallel=False, teardown_s=5.0)[name]
    assert [(o.status, o.detail) for o in both] == [(oc.DONE, ""), (oc.FAILED, "one part failed")]
    out = _interrupted(name, raised)
    assert out.status == oc.FAILED and "a real read failure" in out.detail


def test_a_step_without_a_stop_keeps_its_outcome() -> None:
    out = _interrupted("x", lambda: [oc.Outcome("x", oc.DONE, "fine")])
    assert (out.status, out.detail) == (oc.DONE, "fine")


# ---- F3: a stop recorded while the owned client closes ---------------------------------------------------------------
def test_context_a_stop_during_the_owned_client_close_is_the_interruption(
    root: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch, closes: list[int]
) -> None:
    double = install(monkeypatch, writer())
    rig = Rig(build_project(root, files()), double, tmp_path_factory.mktemp("v"))
    s, vlm = rig.parts()
    _stop_on_close(double)
    out = _interrupted(compose.CONTEXT_STEP, _context_step(rig, s, vlm))
    assert out.status == oc.FAILED and out.detail.startswith(compose.INTERRUPTED)
    assert (double.count, closes) == (2, [1])
    # the rerun closes normally: the paid rows were committed, nothing is asked again
    double.close = lambda: None
    again = _interrupted(compose.CONTEXT_STEP, _context_step(rig, s, vlm))
    assert _succeeded(again) and (double.count, closes) == (2, [1, 1])


@pytest.fixture
def tree_rig(root: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Any:
    double = install(monkeypatch, labeler())
    p = build_project(root)
    run_s3(p)
    return make_rig(p, double, tmp_path_factory.mktemp("v")), double


def test_tree_a_stop_during_the_owned_client_close_is_the_interruption(
    tree_rig: Any, closes: list[int]
) -> None:
    rig, double = tree_rig
    _stop_on_close(double)
    out = _interrupted(
        compose.TREE_STEP,
        lambda: [oc.from_tree(run_tree_stage(rig.p.store, rig.inputs(budget=200), run_id="r1"))],
    )
    assert out.status == oc.FAILED and out.detail.startswith(compose.INTERRUPTED)
    sent = double.count
    assert sent >= 1 and closes == [1]
    double.close = lambda: None
    again = _interrupted(
        compose.TREE_STEP,
        lambda: [oc.from_tree(run_tree_stage(rig.p.store, rig.inputs(budget=200), run_id="r2"))],
    )
    assert _succeeded(again) and (double.count, closes) == (sent, [1, 1])


# ---- F4 and its tree member: no further source is planned after a stop ----------------------------------------------
def _entered(monkeypatch: pytest.MonkeyPatch, module: Any, name: str, source_of: Any) -> list[str]:
    """Records the source of every call of `module.name`; the source `second` fails as a planning read would."""
    seen: list[str] = []
    real = getattr(module, name)

    def wrapped(*a: Any, **k: Any) -> Any:
        sid = source_of(*a)
        seen.append(sid)
        if sid == "second" and cancel.requested():
            raise OSError("test: second source storage read failed")
        return real(*a, **k)

    monkeypatch.setattr(module, name, wrapped)
    return seen


def test_context_a_stop_in_the_last_block_of_a_source_plans_no_further_source(
    root: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch, closes: list[int]
) -> None:
    """Review F4: the first source's one block is answered and committed; the stop was recorded from its reply."""
    first = writer()

    def answer_then_stop(rec: Received) -> Reply:
        cancel.request("test: Ctrl-C during the last block of the first source")
        return first(rec)

    double = install(monkeypatch, answer_then_stop)
    rig = Rig(
        build_project(root, files(), extra_sources={"second": files()}), double, tmp_path_factory.mktemp("v")
    )
    s, vlm = rig.parts()
    seen = _entered(monkeypatch, context, "plan_source", lambda _store, _s, _ctx, source: source.id)
    out = _interrupted(compose.CONTEXT_STEP, _context_step(rig, s, vlm))
    assert out.status == oc.FAILED and out.detail.startswith(compose.INTERRUPTED)
    assert (seen, double.count, closes) == (["main"], 2, [1])
    # a rerun without a stop: the first source's block was committed with both paid answers and is not asked again;
    # only the second source's two targets are sent
    double.handler = writer()
    again = _interrupted(compose.CONTEXT_STEP, _context_step(rig, s, vlm))
    assert _succeeded(again) and (seen, double.count) == (["main", "main", "second"], 4)


def test_tree_a_stop_after_the_first_source_plans_no_further_source(
    root: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch, closes: list[int]
) -> None:
    """Class P2: the stop is recorded once the first source's review step returned (after its last safe point); the
    second source's pairs are never built."""
    double = install(monkeypatch, labeler())
    p = build_project(root, None, extra_sources={"second": tree_files()})
    run_s3(p)
    rig = make_rig(p, double, tmp_path_factory.mktemp("v"))
    real_review = tree_run._contradictions_and_review

    def review_then_stop(*a: Any, **k: Any) -> Any:
        result = real_review(*a, **k)
        cancel.request("test: Ctrl-C after the first source")
        return result

    monkeypatch.setattr(tree_run, "_contradictions_and_review", review_then_stop)
    seen = _entered(monkeypatch, tree_run, "_ensure_pairs", lambda _store, _inputs, src, _rep: src.source_id)
    out = _interrupted(
        compose.TREE_STEP,
        lambda: [oc.from_tree(run_tree_stage(rig.p.store, rig.inputs(budget=200), run_id="r1"))],
    )
    assert out.status == oc.FAILED and out.detail.startswith(compose.INTERRUPTED)
    assert seen == ["main"] and double.count >= 1 and closes == [1]
