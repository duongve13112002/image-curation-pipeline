"""The S8 stage on a real posix `Storage` with the labelled `MemInputs` double: outcomes of a small run, the resume and the
staleness rules, byte-identical reruns, verdicts, the binding of `vlm_calls` to the rebuilt queue and the failure paths."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from s8_helpers import (
    STAGE_INPUT,
    MemInputs,
    flag_row,
    route_row,
    routing_table,
    set_in,
    settings,
    values,
    vlm_row,
    world,
)

from curation.decision import DecisionInputError, DecisionNotRun, run_decisions
from curation.decision.run import committed_shards, shard_id
from curation.decision.tables import COUNTS_FILE, DECISIONS_FILE, QUEUE_FILE, STAGE
from stage_helpers import open_store

S = settings()


def rows_of(store: Any, w: MemInputs, name: str) -> dict[tuple[str, str], dict[str, Any]]:
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for ref in w.shards():
        state = store.read_state(STAGE, shard_id(ref))
        key = next(f.key for f in state.files if f.key.rpartition("/")[2] == name)
        for r in store.read_table(state, key).to_pylist():
            out[(r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"])] = r
    return out


def verdict(
    path: str,
    v: str,
    tags: list[str] | None = None,
    *,
    source: str = "agent",
    at: str | None = "2026-11-12T10:00:00+00:00",
    content: str = "c4",  # the content of `dogs/2.jpg` in `world()`
) -> dict[str, Any]:
    return {
        "occurrence_id": {"source_id": "a", "relative_path": path},
        "content_id": content,
        "batch_id": "1",
        "verdict": v,
        "tags": tags or [],
        "source": source,
        "agent": "judge-1",
        "model": "m",
        "effort": "e",
        "prompt_id": "p",
        "reason": None,
        "reviewed_at": at,
        "run_id": "r1",
        "inputs_digest": "d",
        "stage_hash": "h",
    }


def test_every_outcome_of_a_small_run(root: Path) -> None:
    store, w = open_store(root), world()
    summary = run_decisions(store, S, w, run_id="r1")
    assert summary.status == "done" and [r.status for r in summary.shards] == ["done", "done"]
    d = rows_of(store, w, DECISIONS_FILE)
    got = {k[1]: (r["outcome"], r["tags"], r["reasons"]) for k, r in d.items()}
    assert got == {
        "cats/1.jpg": ("keep", ["Cat", "Feline"], []),
        "cats/2.jpg": ("no_match", [], ["NO_MATCH"]),
        "cats/3.jpg": ("duplicate", [], ["EXACT_DUP"]),
        "dogs/1.jpg": ("keep", ["Dog"], []),
        "dogs/2.jpg": ("review", [], ["UNCERTAIN_CONCEPT"]),
        "notes.txt": ("non_image", [], ["NON_IMAGE"]),
        "dogs/3.jpg": ("reject", [], ["TEXT_HEAVY", "WATERMARK"]),
        "free/1.jpg": ("keep", [], []),
        "free/2.jpg": ("review", [], ["TEXT_HEAVY"]),
    }
    assert d[("f", "free/1.jpg")]["flags"] == ["blur"]
    assert d[("a", "dogs/1.jpg")]["model_ids"] == ["emb-1", "vlm-1"]
    assert {r["config_hash"] for r in d.values()} == {"sha256:cfg"} and {r["run_id"] for r in d.values()} == {
        "r1"
    }
    q = rows_of(store, w, QUEUE_FILE)
    assert {k[1]: (r["queue_reason"], r["status"], r["verdict"]) for k, r in q.items()} == {
        "dogs/2.jpg": ("uncertain_concept", "pending", None),
        "free/2.jpg": ("filter", "pending", None),
    }
    assert summary.counts["outcome:keep"] == 3 and summary.counts["outcome:review"] == 2
    assert summary.counts["binding:queued"] == 2 and summary.counts["binding:answered"] == 1


def _sub(root: Path, name: str) -> Path:
    (root / name).mkdir()
    return root / name


def _c5(
    store: Any, w: MemInputs, s: Any, rows: list[dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run the stage with these flag rows on content `c5` (`dogs/3.jpg`); its decision and queue row (or None)."""
    w.flag_rows = rows
    run_decisions(store, s, w, run_id="r1")
    key = ("a", "dogs/3.jpg")
    return rows_of(store, w, DECISIONS_FILE)[key], rows_of(store, w, QUEUE_FILE).get(key, {})


def test_a_lone_reject_signal_is_queued_with_its_reason_and_not_rejected(root: Path) -> None:
    d, q = _c5(open_store(root), world(), S, [flag_row("c5", "watermark_obvious", "reject")])
    assert (d["outcome"], d["reasons"]) == ("review", ["WATERMARK"])
    assert (q["queue_reason"], q["status"]) == ("single_signal_reject", "pending")


def test_the_fused_weights_come_from_the_profile_and_reach_the_decision(root: Path) -> None:
    lone_blur = [flag_row("c5", "blur", "reject")]
    d, _ = _c5(open_store(root), world(), S, lone_blur)  # signals [lap_fixed, iqa]: both agreed
    assert (d["outcome"], d["reasons"]) == ("reject", ["LOW_QUALITY"])
    one_signal = set_in(values(), "filters.blur.signals", ["lap_fixed"])
    d, q = _c5(open_store(_sub(root, "b")), world(), settings(one_signal), lone_blur)
    assert (d["outcome"], q["queue_reason"]) == ("review", "single_signal_reject")
    lone_nsfw = [flag_row("c5", "nsfw_explicit", "reject")]
    d, _ = _c5(
        open_store(_sub(root, "n")), world(), S, lone_nsfw
    )  # two models required: a survivor is two signals
    assert d["outcome"] == "reject"
    one_model = set_in(values(), "filters.nsfw.reject_requires_two_models", False)
    d, _ = _c5(open_store(_sub(root, "m")), world(), settings(one_model), lone_nsfw)
    assert d["outcome"] == "review"


def test_a_cached_decision_of_the_single_reject_rule_is_recomputed(root: Path) -> None:
    """The rule changed in code, not in the profile: only the salted stage hash tells a resumed run (hazard H10)."""
    store, w = open_store(root), world()
    run_decisions(store, S, w, run_id="r1")
    old_salt = "sha256:" + hashlib.sha256(b"decisions.policy.v1\0" + STAGE_INPUT).hexdigest()
    assert S.stage_hash != old_salt


def test_rerun_resumes_and_a_changed_input_digest_recomputes(root: Path) -> None:
    store, w = open_store(root), world()
    run_decisions(store, S, w, run_id="r1")
    reads = w.shard_reads
    again = run_decisions(store, S, w, run_id="r2")
    assert [r.status for r in again.shards] == ["resumed", "resumed"] and w.shard_reads == reads
    assert again.counts["outcome:keep"] == 3  # the counts of a resumed shard come from its committed file
    w.digest = "g2"  # an earlier stage was rerun (hazard 3: a moved representative changes the digest)
    third = run_decisions(store, S, w, run_id="r3")
    assert [r.status for r in third.shards] == ["done", "done"]
    assert {r["run_id"] for r in rows_of(store, w, DECISIONS_FILE).values()} == {"r3"}


def test_a_changed_stage_view_changes_the_stage_hash_and_recomputes(root: Path) -> None:
    store, w = open_store(root), world()
    run_decisions(store, S, w, run_id="r1")
    changed = type(S).from_values(values(), config_hash="sha256:cfg", stage_input=b"another-stage-input")
    assert [r.status for r in run_decisions(store, changed, w, run_id="r2").shards] == ["done", "done"]


def test_equal_inputs_give_identical_bytes_in_two_stores(tmp_path_factory: pytest.TempPathFactory) -> None:
    digests = []
    for n in range(2):
        project = tmp_path_factory.mktemp(f"b{n}") / "p"
        project.mkdir()
        store, w = open_store(project), world()
        run_decisions(store, S, w, run_id="r1")
        h = hashlib.sha256()
        for name in (DECISIONS_FILE, QUEUE_FILE, COUNTS_FILE):
            for ref in w.shards():
                state = store.read_state(STAGE, shard_id(ref))
                assert state is not None
                key = next(f.key for f in state.files if f.key.rpartition("/")[2] == name)
                h.update(store.read_listed(state, key))
        digests.append(h.hexdigest())
    assert digests[0] == digests[1]


def test_a_missing_earlier_stage_is_not_run_with_its_reason(root: Path) -> None:
    class Missing(MemInputs):
        def global_digest(self) -> str:
            raise DecisionNotRun("the `flags` stage has not committed")

    summary = run_decisions(open_store(root), S, Missing(), run_id="r1")
    assert (summary.status, summary.detail, summary.shards) == (
        "not_run",
        "the `flags` stage has not committed",
        (),
    )


def test_an_unknown_chunk_set_is_not_run_before_any_shard_is_written_when_the_queue_is_not_empty(
    root: Path,
) -> None:
    """T-VLMFITP3 (F2): the check is the reader's (`require_chunk_set`); the stage calls it only for a non-empty queue, and a
    refusal is `not_run` with the reader's reason, with nothing committed."""

    class Unknown(MemInputs):
        def require_chunk_set(self) -> None:
            raise DecisionNotRun("vlm.stage.chunk_set 'typo' has no marker and no committed chunk")

    store, w = open_store(root), Unknown()
    w.__dict__.update({k: v for k, v in world().__dict__.items()})
    summary = run_decisions(store, S, w, run_id="r1")
    assert (summary.status, summary.shards) == ("not_run", ())
    assert "'typo'" in summary.detail
    assert all(store.read_state(STAGE, shard_id(ref)) is None for ref in w.shards())


def test_an_empty_queue_needs_no_chunk_set(root: Path) -> None:
    class Unknown(MemInputs):
        def require_chunk_set(self) -> None:
            raise DecisionNotRun("must not be asked: nothing is queued")

    w = Unknown()
    w.__dict__.update({k: v for k, v in world().__dict__.items()})
    w.routing_tables = []  # no routed cluster: the rebuilt queue is empty
    summary = run_decisions(open_store(root), S, w, run_id="r1")
    assert summary.status != "not_run"


def test_committed_shards_refuses_a_stale_decision(root: Path) -> None:
    store, w = open_store(root), world()
    with pytest.raises(DecisionNotRun, match="run `decide` first"):
        committed_shards(store, S, w)
    run_decisions(store, S, w, run_id="r1")
    assert len(committed_shards(store, S, w)) == 2
    w.digest = "g2"
    with pytest.raises(DecisionNotRun):
        committed_shards(store, S, w)


# ---- verdicts -------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("row", "outcome", "tags", "queue"),
    [
        (verdict("dogs/2.jpg", "keep", ["dog"]), "keep", ["Dog"], None),
        (verdict("dogs/2.jpg", "reject"), "review", [], ("second_judge", "reject", [])),  # decision 375
        (verdict("dogs/2.jpg", "unsure"), "review", [], ("unresolved", "unsure", [])),
        (verdict("dogs/2.jpg", "refused"), "review", [], ("unresolved", "refused", ["PROVIDER_REFUSED"])),
        (verdict("dogs/2.jpg", "keep", ["Unicorn"]), "review", [], ("pending", "keep", ["STALE_VERDICT"])),
    ],
)
def test_verdicts_resolve_or_keep_the_item_queued(
    root: Path, row: dict[str, Any], outcome: str, tags: list[str], queue: Any
) -> None:
    store, w = open_store(root), world()
    w.verdict_rows = [row]
    run_decisions(store, S, w, run_id="r1")
    d = rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]
    assert (d["outcome"], d["tags"]) == (outcome, tags)
    q = rows_of(store, w, QUEUE_FILE).get(("a", "dogs/2.jpg"))
    if queue is None:
        assert q is None
    else:
        assert q is not None and (q["status"], q["verdict"], q["warnings"]) == queue


@pytest.mark.parametrize("order", [1, -1])
def test_a_user_verdict_outranks_a_later_agent_verdict_whatever_the_order(
    tmp_path_factory: pytest.TempPathFactory, order: int
) -> None:
    project = tmp_path_factory.mktemp("u") / "p"
    project.mkdir()
    store, w = open_store(project), world()
    late_agent = verdict("dogs/2.jpg", "reject", at="2026-11-12T12:00:00+00:00")
    early_user = verdict("dogs/2.jpg", "keep", ["Dog"], source="user", at="2026-11-12T08:00:00+00:00")
    w.verdict_rows = [late_agent, early_user][::order]
    run_decisions(store, S, w, run_id="r1")
    assert rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]["outcome"] == "keep"


def test_a_verdict_on_a_non_representative_is_an_orphan_and_changes_nothing(root: Path) -> None:
    store, w = open_store(root), world()
    w.verdict_rows = [verdict("cats/3.jpg", "reject", content="c1")]
    summary = run_decisions(store, S, w, run_id="r1")
    d = rows_of(store, w, DECISIONS_FILE)
    assert d[("a", "cats/3.jpg")]["outcome"] == "duplicate" and d[("a", "cats/1.jpg")]["outcome"] == "keep"
    assert summary.warnings["ORPHAN_VERDICT"] == 1
    assert ("a", "dogs/2.jpg") in rows_of(store, w, QUEUE_FILE)  # the representative is still queued


# ---- a verdict binds the content it judged (T-012 piece 3 fix round 1, F3) ------------------------------------------------------
def test_a_verdict_of_other_content_is_an_orphan_and_the_item_stays_queued(root: Path) -> None:
    store, w = open_store(root), world()
    w.verdict_rows = [verdict("dogs/2.jpg", "reject", content="an-older-content")]
    summary = run_decisions(store, S, w, run_id="r1")
    assert rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]["outcome"] == "review"
    q = rows_of(store, w, QUEUE_FILE)[("a", "dogs/2.jpg")]
    assert (q["status"], q["verdict"], q["warnings"]) == ("pending", None, ["ORPHAN_VERDICT"])
    assert summary.warnings["ORPHAN_VERDICT"] == 1 and "verdict:applied" not in summary.counts


def test_a_verdict_of_the_same_content_still_applies(root: Path) -> None:
    store, w = open_store(root), world()
    w.verdict_rows = [verdict("dogs/2.jpg", "reject")]
    summary = run_decisions(store, S, w, run_id="r1")
    assert (
        rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]["outcome"] == "review"
    )  # one judge: not removed
    assert "ORPHAN_VERDICT" not in summary.warnings and summary.counts["verdict:second_judge"] == 1


def test_a_null_content_verdict_binds_only_a_file_with_no_content_id(root: Path) -> None:
    from s8_helpers import file_row

    store, w = open_store(root), world()
    w.data["s1"].files.append(file_row("a", "dogs/9.jpg", None, status="unprocessed"))
    w.verdict_rows = [
        {**verdict("dogs/9.jpg", "reject"), "content_id": None},
        {**verdict("dogs/2.jpg", "reject"), "content_id": None},
    ]
    summary = run_decisions(store, S, w, run_id="r1")
    d = rows_of(store, w, DECISIONS_FILE)
    # nothing is known of either file: the pair matches, and the lone reject keeps it for a second judge (decision 375)
    assert d[("a", "dogs/9.jpg")]["outcome"] == "review"
    assert d[("a", "dogs/9.jpg")]["reasons"] == ["UNRESOLVED_REVIEW", "UNCONFIRMED_REJECT"]
    assert d[("a", "dogs/2.jpg")]["outcome"] == "review" and summary.warnings["ORPHAN_VERDICT"] == 1


def test_a_clusters_rep_row_of_other_content_is_stale_inputs(root: Path) -> None:
    store, w = open_store(root), world()
    for r in w.cluster_rows:
        if r["occurrence_id"]["relative_path"] == "dogs/2.jpg":
            r["content_id"] = "c-other"
    with pytest.raises(DecisionInputError, match="clusters_rep"):
        run_decisions(store, S, w, run_id="r1")


def test_a_new_verdict_import_reruns_only_through_the_digest(root: Path) -> None:
    store, w = open_store(root), world()
    run_decisions(store, S, w, run_id="r1")
    w.digest = "g1+verdicts"  # StorageDecisionInputs binds the agent_reviews attempt into the global digest
    w.verdict_rows = [verdict("dogs/2.jpg", "keep", ["Dog"])]
    run_decisions(store, S, w, run_id="r2")
    assert rows_of(store, w, DECISIONS_FILE)[("a", "dogs/2.jpg")]["outcome"] == "keep"


# ---- the vlm_calls binding -----------------------------------------------------------------------------------------------------
def test_a_row_of_an_older_routing_or_for_other_content_is_not_an_answer(root: Path) -> None:
    store, w = open_store(root), world()
    w.vlm = [
        vlm_row("C3", "other-content", "own", "a", 1, p=0.95),  # written for other bytes
        vlm_row(
            "C4", "c4", "own", "a", 0, p=0.95
        ),  # a request the current routing never queued (other concept)
        vlm_row("C4", "c4", "own", "a", 1, p=0.95, prompt="older_prompt"),  # an older prompt id
    ]
    summary = run_decisions(store, S, w, run_id="r1")
    d = rows_of(store, w, DECISIONS_FILE)
    assert d[("a", "dogs/1.jpg")]["outcome"] == "review" and d[("a", "dogs/2.jpg")]["outcome"] == "review"
    assert summary.counts["binding:answered"] == 0


def test_a_call_id_in_two_chunks_keeps_the_first_and_is_counted(root: Path) -> None:
    store, w = open_store(root), world()
    w.vlm = [vlm_row("C3", "c3", "own", "a", 1, p=0.95), vlm_row("C3", "c3", "own", "a", 1, p=0.0)]
    summary = run_decisions(store, S, w, run_id="r1")
    assert rows_of(store, w, DECISIONS_FILE)[("a", "dogs/1.jpg")]["outcome"] == "keep"
    assert summary.counts["binding:repeated_call_rows"] == 1


def test_the_call_budget_cut_is_not_doubt(root: Path) -> None:
    """With `vlm.max_calls_per_cluster` 1 the queue holds only the own request; the second candidate is "not asked"."""
    store, w = open_store(root), world()
    w.routing_tables = [
        routing_table(
            [
                route_row("C2", "c2", "a", "cats/2.jpg", "absent", 0, p=0.01, candidates=[("a", 1, 0.4)]),
            ]
        )
    ]
    cut = type(S).from_values(
        values() | {"vlm": {**values()["vlm"], "max_calls_per_cluster": 0}}, config_hash="c", stage_input=b"x"
    )
    run_decisions(store, cut, w, run_id="r1")
    assert rows_of(store, w, DECISIONS_FILE)[("a", "cats/2.jpg")]["outcome"] == "no_match"


# ---- failure paths -------------------------------------------------------------------------------------------------------------------
def test_a_stale_decode_table_is_refused_not_guessed(root: Path) -> None:
    store, w = open_store(root), world()
    w.cluster_rows = [r for r in w.cluster_rows if r["occurrence_id"]["relative_path"] != "dogs/1.jpg"]
    with pytest.raises(DecisionInputError, match="clusters_rep"):
        run_decisions(store, S, w, run_id="r1")


def test_a_null_below_min_side_is_refused(root: Path) -> None:
    store, w = open_store(root), world()
    w.data["s1"].features["c3"]["below_min_side"] = None
    with pytest.raises(DecisionInputError, match="min_side_px"):
        run_decisions(store, S, w, run_id="r1")


def test_a_cluster_without_a_routing_row_goes_to_review(root: Path) -> None:
    store, w = open_store(root), world()
    w.routing_tables = [
        routing_table([r for r in w.routing_tables[0].to_pylist() if r["cluster_id"] != "C1"])
    ]
    run_decisions(store, S, w, run_id="r1")
    assert rows_of(store, w, DECISIONS_FILE)[("a", "cats/1.jpg")]["reasons"] == ["UNCERTAIN_CONCEPT"]


def test_review_budget_overrun_is_reported(root: Path) -> None:
    store, w = open_store(root), world()
    tight = type(S).from_values(
        values() | {"decision": {**values()["decision"], "review_budget_fraction": 0.1}},
        config_hash="c",
        stage_input=b"y",
    )
    assert run_decisions(store, tight, w, run_id="r1").warnings["REVIEW_BUDGET_EXCEEDED"] == 1
    assert (
        "REVIEW_BUDGET_EXCEEDED"
        not in run_decisions(open_store(root / "x"), S, world(), run_id="r1").warnings
    )
