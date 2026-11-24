"""T-VLMGATE (decision 466): the cooperative stop (`curation.cancel`) at every `concept_context` spend boundary, through
`run_context_stage` (the runner `score` composes, which owns the client) and the REAL stage, against the loopback
OpenAI-compatible double of `tests/vlm/doubles.py` (a LABELLED TEST DOUBLE, never live evidence of a model). The block
in flight finishes and commits its paid answers, no further block or wave is admitted, the client is closed, and the
step reports the shared interruption."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from test_ctxgen_stage import Rig, files, writer

import curation.concepts.context as context
from c_helpers import build_project
from curation import cancel
from curation.cli import compose
from curation.cli import outcome as oc
from curation.vlm import VlmClient
from doubles import Received, Reply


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


def _stop_first(inner: Any) -> Any:
    def handle(rec: Received) -> Reply:
        cancel.request("test: Ctrl-C while the first request is answered")
        return inner(rec)

    return handle


def test_a_stop_after_a_block_admits_no_further_block_and_reports_the_interruption(
    root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory, closes: list[int]
) -> None:
    """C1: two targets, one per block; the stop is recorded while the first block is answered. The first block
    commits, the second is never asked; the rerun reuses the first block and asks only the second."""
    rig = Rig(build_project(root, files()), make_double(_stop_first(writer())), tmp_path_factory.mktemp("v"))
    s, vlm = rig.parts(block_folders=1)
    step = compose.Step(
        compose.CONTEXT_STEP,
        lambda: [
            oc.from_context(compose.run_context_stage(rig.p.store, s, s.create_context, vlm, run_id="r1"))
        ],
    )
    with cancel.scope():
        by_name = compose.run_steps([step], parallel=False, teardown_s=5.0)
    (out,) = by_name[compose.CONTEXT_STEP]
    assert out.status == oc.FAILED and out.detail.startswith(compose.INTERRUPTED)
    assert (rig.double.count, closes) == (1, [1])
    rig.double.default = writer()
    rep = rig.run(block_folders=1).sources["main"]
    assert rep.stopped is None and rep.blocks_done_before == 1 and rep.blocks_ran == 1
    assert rig.double.count == 2  # the committed block is not asked again


def test_a_stop_before_the_first_block_sends_nothing(
    root: Path,
    make_double: Any,
    tmp_path_factory: pytest.TempPathFactory,
    closes: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """C1: the block's safe point admits no block, so not even its images are prepared."""
    rig = Rig(build_project(root, files()), make_double(writer()), tmp_path_factory.mktemp("v"))
    s, vlm = rig.parts()
    prepared: list[int] = []
    real_request = context._request

    def counting_request(*a: Any, **k: Any) -> Any:
        prepared.append(1)
        return real_request(*a, **k)

    monkeypatch.setattr(context, "_request", counting_request)
    with cancel.scope():
        cancel.request("test: Ctrl-C before the stage")
        with pytest.raises(cancel.Cancelled):
            compose.run_context_stage(rig.p.store, s, s.create_context, vlm, run_id="r1")
    assert (rig.double.count, closes, prepared) == (0, [1], [])


def test_a_stop_after_a_paid_wave_admits_no_further_wave_and_keeps_the_paid_answers(
    root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory, closes: list[int]
) -> None:
    """C2: one block of two targets whose answers fail (re-asked once, `failed_reasks` 1); the stop is recorded while
    the first wave is answered. Both requests of that wave were in flight and are paid; the re-ask wave is never
    sent; the block commits the paid failures, so the rerun re-asks them without asking the first wave again."""
    # a keyword holding the separator cannot round-trip: a re-askable failure
    bad = writer(lambda f: [f"a|{f}"])
    rig = Rig(build_project(root, files()), make_double(_stop_first(bad)), tmp_path_factory.mktemp("v"))
    s, vlm = rig.parts(failed_reasks=1)
    with cancel.scope():
        with pytest.raises(cancel.Cancelled):
            compose.run_context_stage(rig.p.store, s, s.create_context, vlm, run_id="r1")
    assert (rig.double.count, closes) == (2, [1])
    rig.double.default = bad
    rep = rig.run(failed_reasks=1).sources["main"]
    # the rerun sends only the re-ask wave the stop withheld: the committed paid rows carry their re-ask count
    assert rep.n_failed == 2 and rig.double.count == 4
