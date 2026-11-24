"""T-VLMGATE fix round 1 (review F1 and its class; F2 is in `tests/vlm/test_vlmgate_stop.py`): a stop recorded where
no safe point used to follow, in `concept_context` and `tree`. Every stage runs for real with the client it owns, against the in-process transport
double `tests/vlm/inproc_transport.py` (a LABELLED TEST DOUBLE: no socket is bound or connected, never live evidence
of a model). Counted: requests sent, client closes, and the step outcome."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from inproc_transport import install
from test_ctxgen_stage import Rig, files, writer

import curation.concepts.context as context
import curation.concepts.tree.run as tree_run
from c_helpers import Project, build_project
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


def _interrupted(name: str, body: Any) -> oc.Outcome:
    """Run one step through the shared runner inside a command scope; return its outcome."""
    with cancel.scope():
        by_name = compose.run_steps([compose.Step(name, body)], parallel=False, teardown_s=5.0)
    (out,) = by_name[name]
    return out


def _context_step(rig: Rig, s: Any, vlm: Any) -> Any:
    """The body of the `concept_context` step as `score` composes it (`run_context_stage` owns the client)."""
    return lambda: [
        oc.from_context(compose.run_context_stage(rig.p.store, s, s.create_context, vlm, run_id="r1"))
    ]


def _stop_on_first(real: Any, why: str) -> Any:
    seen: list[int] = []

    def wrapped(*a: Any, **k: Any) -> Any:
        if not seen:
            seen.append(1)
            cancel.request(why)
        return real(*a, **k)

    return wrapped


# ---- concept_context ---------------------------------------------------------------------------------------------------
def test_context_a_stop_while_the_first_wave_is_prepared_sends_nothing(
    root: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch, closes: list[int]
) -> None:
    """Review F1: one block of two targets; the stop is recorded when the first request enters image preparation,
    after the block's own safe point. Neither request may be sent."""
    double = install(monkeypatch, writer())
    rig = Rig(build_project(root, files()), double, tmp_path_factory.mktemp("v"))
    s, vlm = rig.parts()
    monkeypatch.setattr(
        context, "_request", _stop_on_first(context._request, "test: Ctrl-C in image preparation")
    )
    out = _interrupted(compose.CONTEXT_STEP, _context_step(rig, s, vlm))
    assert out.status == oc.FAILED and out.detail.startswith(compose.INTERRUPTED)
    assert (double.count, closes) == (0, [1])


def test_context_a_stop_with_nothing_to_ask_is_still_the_interruption(
    root: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch, closes: list[int]
) -> None:
    """Class B2: a source with no target folder (every folder has its text or CSV row) returns without any block;
    a stop recorded while it is planned must not end as a successful step."""
    double = install(monkeypatch, writer())
    kept = {k: v for k, v in files().items() if not k.startswith(("x/", "zz/"))}
    rig = Rig(build_project(root, kept), double, tmp_path_factory.mktemp("v"))
    s, vlm = rig.parts()
    monkeypatch.setattr(
        context, "plan_source", _stop_on_first(context.plan_source, "test: Ctrl-C in planning")
    )
    out = _interrupted(compose.CONTEXT_STEP, _context_step(rig, s, vlm))
    assert out.status == oc.FAILED and out.detail.startswith(compose.INTERRUPTED)
    assert (double.count, closes) == (0, [1])


# ---- tree ----------------------------------------------------------------------------------------------------------------
@pytest.fixture
def tree_rig(root: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Any:
    double = install(monkeypatch, labeler())
    p: Project = build_project(root)
    run_s3(p)
    return make_rig(p, double, tmp_path_factory.mktemp("v")), double  # type: ignore[arg-type]


def test_tree_a_stop_while_the_proof_is_answered_sends_no_other_pair_of_the_block(
    tree_rig: Any, closes: list[int]
) -> None:
    """Class A6: the proof request is answered (a label), and the stop is recorded while it is: the rest of the
    block is a further wave and is not admitted."""
    rig, double = tree_rig
    first = labeler()

    def answer_then_stop(rec: Received) -> Reply:
        cancel.request("test: Ctrl-C while the proof is answered")
        return first(rec)

    double.handler = answer_then_stop
    with cancel.scope():
        with pytest.raises(cancel.Cancelled):
            run_tree_stage(rig.p.store, rig.inputs(budget=200), run_id="r1")
    assert (double.count, closes) == (1, [1])


def test_tree_a_stop_with_every_block_done_is_still_the_interruption(
    tree_rig: Any, closes: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Class B3: a rerun whose blocks are all committed passes no block safe point; a stop recorded while it reads
    its pairs must not end as a successful step, and nothing is asked again."""
    rig, double = tree_rig
    first = run_tree_stage(rig.p.store, rig.inputs(budget=200), run_id="r1").sources["main"]
    sent = double.count
    assert first.stopped is None and sent >= 1 and closes == [1]
    real = tree_run._ensure_pairs
    monkeypatch.setattr(tree_run, "_ensure_pairs", _stop_on_first(real, "test: Ctrl-C in the pairs read"))
    out = _interrupted(
        compose.TREE_STEP,
        lambda: [oc.from_tree(run_tree_stage(rig.p.store, rig.inputs(budget=200), run_id="r2"))],
    )
    assert out.status == oc.FAILED and out.detail.startswith(compose.INTERRUPTED)
    assert (double.count, closes) == (sent, [1, 1])
