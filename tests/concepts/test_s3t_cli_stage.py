"""T-023: the REAL concept tree through `run_tree_stage`, the runner the `tree` mode composes (`curation.cli.compose`),
and the run report of `outcome.from_tree`, on the tiny multi-language tree of `c_helpers` against the loopback
OpenAI-compatible VLM double of `tests/vlm/doubles.py` (a LABELLED TEST DOUBLE, never live evidence of a model). The
wiring of the mode through `python -m curation` is in `tests/cli/test_curate_tree_mode.py`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import curation.concepts.tree as tree_pkg
from c_helpers import Project, build_project
from curation.cli import outcome as oc
from curation.cli.compose import run_tree_stage
from curation.vlm import VlmClient
from s3t_helpers import Rig, labeler, make_rig, run_s3


@pytest.fixture
def rig(root: Path, make_double: Any, tmp_path_factory: pytest.TempPathFactory) -> Rig:
    p: Project = build_project(root)
    run_s3(p)
    return make_rig(p, make_double(labeler()), tmp_path_factory.mktemp("v"))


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


def test_budget_stop_is_not_run_then_the_rerun_resumes_and_an_unchanged_rerun_sends_nothing(
    rig: Rig, closes: list[int]
) -> None:
    # budget 7: the probe and block 1 (5 calls), then block 2 trips the budget and stays uncommitted
    stopped = oc.from_tree(run_tree_stage(rig.p.store, rig.inputs(budget=7), run_id="r1"))
    assert stopped.status == oc.NOT_RUN and "BudgetExhausted" in stopped.detail
    assert oc.exit_code([stopped]) == oc.EXIT_NOT_RUN and closes == [1]
    sent = rig.double.count
    assert 0 < sent <= 7

    resumed = run_tree_stage(rig.p.store, rig.inputs(budget=200), run_id="r2")
    rep = resumed.sources["main"]
    assert rep.stopped is None and rep.blocks_done_before == 1 and rep.blocks_ran == rep.n_blocks - 1
    done = oc.from_tree(resumed)
    assert done.status == oc.DONE and oc.exit_code([done]) == oc.EXIT_OK
    assert any(line.startswith("main: 7 concept(s)") and "1 committed before" in line for line in done.lines)
    assert any("role relation_labeler: backend main" in line for line in done.lines)  # decision 327
    after = rig.double.count
    assert after == sent + (rep.n_pairs - 5)  # no refund: the paid calls of the open block are paid again

    again = oc.from_tree(run_tree_stage(rig.p.store, rig.inputs(budget=200), run_id="r2"))
    assert rig.double.count == after  # unchanged rerun: zero requests
    assert again.status == oc.RESUMED and "0 request(s) sent" in again.detail and closes == [1, 1, 1]


def test_the_client_is_closed_when_the_stage_raises(
    rig: Rig, closes: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*a: Any, **k: Any) -> Any:
        raise RuntimeError("stage failed")

    monkeypatch.setattr(tree_pkg, "run_concept_tree", boom)
    with pytest.raises(RuntimeError, match="stage failed"):
        run_tree_stage(rig.p.store, rig.inputs(), run_id="r1")
    assert closes == [1] and rig.double.count == 0


def test_contradictions_are_counted_by_kind_in_the_report(rig: Rig) -> None:
    rep = run_tree_stage(rig.p.store, rig.inputs(), run_id="r1")
    src = rep.sources["main"]
    out = oc.from_tree(rep)
    kinds: dict[str, int] = {}
    for c in src.contradictions:
        kinds[c.kind] = kinds.get(c.kind, 0) + 1
    want = ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())) or "none"
    assert any(f"contradictions: {want};" in line for line in out.lines)
