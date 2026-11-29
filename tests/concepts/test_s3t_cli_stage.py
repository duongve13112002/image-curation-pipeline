"""T-023: the REAL concept tree through `run_tree_stage`, the runner the `tree` mode composes (`curation.cli.compose`),
and the run report of `outcome.from_tree`, on the tiny multi-language tree of `c_helpers` against the loopback
OpenAI-compatible VLM double of `tests/vlm/doubles.py` (a LABELLED TEST DOUBLE, never live evidence of a model). The
wiring of the mode through `python -m curation` is in `tests/cli/test_curate_tree_mode.py`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import curation.concepts.tree as tree_pkg
import curation.concepts.tree.run as tree_run
from c_helpers import Project, build_project
from curation import cancel
from curation.cli import compose
from curation.cli import outcome as oc
from curation.cli.compose import run_tree_stage
from curation.concepts import compute
from curation.concepts.tree import TreeInputs
from curation.concepts.tree.plan import pairs_stage_hash, relations_stage_hash
from curation.concepts.tree.reader import locate
from curation.concepts.tree.relations import STAGE_RELATIONS
from curation.profile.sentinels import Sentinel
from curation.vlm import VlmClient, VlmSettings
from curation.vlm.client import check_requests
from doubles import Reply
from s3t_helpers import Rig, labeler, make_rig, run_s3, tree_settings
from vlm_helpers import dict_config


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


def test_a_stop_recorded_after_a_block_admits_no_further_block_and_reports_the_interruption(
    rig: Rig, closes: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1 (fix round 1): a cooperative stop recorded when the first block commits. The block in flight finished and
    stays committed; no request of the next block (nor of a proof) is admitted; the client is closed; the step
    reports the shared interruption; the rerun resumes at the second block."""
    real_commit = compute.commit_shard  # the name tree_run imports; patched there by attribute name below
    commits: list[str] = []

    def commit_then_stop(store: Any, stage: str, shard: str, *a: Any, **k: Any) -> Any:
        out = real_commit(store, stage, shard, *a, **k)
        if stage == STAGE_RELATIONS:
            commits.append(shard)
            cancel.request("test: Ctrl-C after the first block")
        return out

    monkeypatch.setattr(tree_run, "commit_shard", commit_then_stop)
    inputs = rig.inputs(budget=200)
    step = compose.Step(
        compose.TREE_STEP, lambda: [oc.from_tree(run_tree_stage(rig.p.store, inputs, run_id="r1"))]
    )
    with cancel.scope():
        by_name = compose.run_steps([step], parallel=False, teardown_s=5.0)
    (out,) = by_name[compose.TREE_STEP]
    assert out.status == oc.FAILED and out.detail.startswith(compose.INTERRUPTED)
    assert len(commits) == 1 and closes == [1]
    assert rig.double.count == 5  # the probe and the rest of block 1 (pair_block 5); block 2 never asked
    monkeypatch.setattr(tree_run, "commit_shard", real_commit)
    rep = run_tree_stage(rig.p.store, rig.inputs(budget=200), run_id="r2").sources["main"]
    assert rep.stopped is None and rep.blocks_done_before == 1 and rep.blocks_ran == rep.n_blocks - 1
    assert rig.double.count == 5 + (rep.n_pairs - 5)  # the committed block is not asked again


def test_a_stop_during_the_proof_admits_no_further_proof_request(rig: Rig, closes: list[int]) -> None:
    """F1: every proof request is a spend boundary. The first request is rejected (a held failure, so the proof would
    ask another pair) and the stop is recorded while it is answered: no second request is sent."""

    def reject_then_stop(rec: Any) -> Reply:
        cancel.request("test: Ctrl-C during the proof")
        return Reply(400, {"error": {"message": "prompt rejected"}})

    rig.double.default = reject_then_stop
    with cancel.scope():
        with pytest.raises(cancel.Cancelled):
            run_tree_stage(rig.p.store, rig.inputs(budget=200), run_id="r1")
    assert rig.double.count == 1 and closes == [1]


def test_a_stop_before_the_run_sends_nothing(rig: Rig, closes: list[int]) -> None:
    with cancel.scope():
        cancel.request("test: Ctrl-C before the run")
        with pytest.raises(cancel.Cancelled):
            run_tree_stage(rig.p.store, rig.inputs(budget=200), run_id="r1")
    assert rig.double.count == 0 and closes == [1]


def test_the_tolerated_health_and_reference_sentinels_change_no_tree_identity(rig: Rig) -> None:
    """F4: through the production lookup (`locate` -> `prepare_source`) the tolerated fit sentinels are parsed (to
    None) and hashed in S3's own health and reference views, but the tree's text, concept, pair and relation
    identities are those of the fitted profile, so S3 stays current and the run reuses every committed block."""
    fitted = rig.inputs(budget=200)
    first = run_tree_stage(rig.p.store, fitted, run_id="r1").sources["main"]
    sent = rig.double.count
    rig.s3_overrides = {
        "concepts.health.min_coherence": Sentinel("fit_from_gt"),
        "concepts.references.outlier_z": Sentinel("fit_from_reference_outliers"),
    }
    unfitted = rig.inputs(budget=200)
    assert unfitted.settings.health.min_coherence is None and unfitted.settings.references.outlier_z is None
    source = fitted.settings.sources[0]
    a, b = locate(rig.p.store, fitted, source), locate(rig.p.store, unfitted, source)
    assert a.prep.hashes.health != b.prep.hashes.health  # S3's own health view does see the sentinel
    for got in (a, b):  # the committed S3 shards the tree reads, and the digest of its concept texts
        assert (got.text.attempt_id, got.concepts.attempt_id, got.digest) == (
            a.text.attempt_id,
            a.concepts.attempt_id,
            a.digest,
        )
    assert relations_stage_hash(fitted) == relations_stage_hash(unfitted)
    assert pairs_stage_hash(fitted.settings, fitted.tree, a.n_concepts) == pairs_stage_hash(
        unfitted.settings, unfitted.tree, b.n_concepts
    )
    again = run_tree_stage(rig.p.store, unfitted, run_id="r2").sources["main"]
    assert again.blocks_done_before == first.n_blocks and again.pairs_done_before and rig.double.count == sent


def test_contradictions_are_counted_by_kind_in_the_report(rig: Rig) -> None:
    rep = run_tree_stage(rig.p.store, rig.inputs(), run_id="r1")
    src = rep.sources["main"]
    out = oc.from_tree(rep)
    kinds: dict[str, int] = {}
    for c in src.contradictions:
        kinds[c.kind] = kinds.get(c.kind, 0) + 1
    want = ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())) or "none"
    assert any(f"contradictions: {want};" in line for line in out.lines)


def test_tree_run_without_image_keys_passes_check_requests_and_matches_full_profile(rig: Rig) -> None:
    """Decision 606: a text-only tree run with every image-only VLM key absent passes `check_requests`, labels
    every pair through the labelled loopback double, and commits blocks that a profile holding concrete image keys
    reuses unchanged with zero requests."""
    cfg = dict_config(rig.vlm_root, urls={"main": rig.double.url}, budgets={"main": 200})
    for path in (
        "vlm.image_max_side",
        "vlm.image_resample",
        "vlm.image_memo_bytes",
        "integrity.max_image_pixels",
        "vlm.backends.main.accepted_image_formats",
        "vlm.backends.main.max_request_image_bytes",
    ):
        cfg.delete(path)
    vlm = VlmSettings.from_config(cfg, rig.vlm_root, ("relation_labeler",))
    no_img = TreeInputs.build(rig.p.settings(), tree_settings(), vlm)
    check_requests(no_img.vlm)

    first = run_tree_stage(rig.p.store, no_img, run_id="r-no-img").sources["main"]
    assert first.stopped is None and first.n_pairs > 0
    assert first.n_labelled == first.n_pairs and first.n_unlabelled == 0
    sent = rig.double.count
    assert sent == first.n_pairs

    full = rig.inputs(budget=200)
    assert relations_stage_hash(no_img) == relations_stage_hash(full)
    with (
        VlmClient(no_img.vlm, rig.p.store, sleep=lambda s: None) as c1,
        VlmClient(full.vlm, rig.p.store, sleep=lambda s: None) as c2,
    ):
        assert c1._shape(no_img.role, no_img.backend) == c2._shape(full.role, full.backend)  # noqa: SLF001

    again = run_tree_stage(rig.p.store, full, run_id="r-full").sources["main"]
    assert again.stopped is None and again.blocks_done_before == first.n_blocks and again.blocks_ran == 0
    assert rig.double.count == sent
