"""Decision 375 (T-R001): `review-export` sends an unconfirmed agent reject (queue status `second_judge`) to another judge,
barring the agents that already judged it through the batch's `exclude_agents` (the column the runner and the import
enforce, R-007). Test-only values; the thumbnail reader is a labelled test double, as in test_rvw_export."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from s8_helpers import jpeg, set_in, settings, values, world
from test_rvw_import import judged, put, stored
from test_s8_stage import verdict

import curation.decode
from curation.decision import run_decisions
from curation.review import ReviewSettings, export_review, import_verdicts
from curation.review.export import read_parquet
from stage_helpers import open_store


@pytest.fixture(autouse=True)
def thumbnails(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST DOUBLE of `curation.decode.read_thumbnail`."""
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda store, shard, offset: ("m.jpg", jpeg()))


def _vals() -> dict[str, Any]:
    return set_in(values(), "review.monitor_sample_max", 0)  # no monitoring item: only the queue's own items


def _reject(agent: str) -> dict[str, Any]:
    return {**verdict("dogs/2.jpg", "reject"), "agent": agent, "run_id": f"r-{agent}"}


def test_an_unconfirmed_reject_goes_to_a_second_judge_that_excludes_the_first(root: Path) -> None:
    store, w = open_store(root), world()
    w.verdict_rows = [_reject("judge-1")]
    d, rs = settings(_vals()), ReviewSettings.from_values(_vals())
    run_decisions(store, d, w, run_id="r1")
    report = export_review(store, d, rs, w, "run-a")
    assert (report.items, report.second_judge_items) == (2, 1)
    # the second-judge item has a batch of its own, first, barring the agent that already judged it
    first = read_parquet(store, "review/run-a/batch-1.parquet").to_pylist()
    assert [r["occurrence_id"]["relative_path"] for r in first] == ["dogs/2.jpg"]
    assert first[0]["exclude_agents"] == ["judge-1"] and first[0]["monitor_sample"] is False
    other = read_parquet(store, "review/run-a/batch-2.parquet").to_pylist()
    assert [r["occurrence_id"]["relative_path"] for r in other] == ["free/2.jpg"] and other[0][
        "exclude_agents"
    ] == []
    # an unanswered batch holds it: a rerun sends nothing, never the item twice
    again = export_review(store, d, rs, w, "run-a")
    assert again.written == [] and again.second_judge_items == 0


def test_the_second_judges_reject_confirms_it_and_nothing_more_is_sent(root: Path) -> None:
    store, w = open_store(root), world()
    w.verdict_rows = [_reject("judge-1")]
    d, rs = settings(_vals()), ReviewSettings.from_values(_vals())
    run_decisions(store, d, w, run_id="r1")
    export_review(store, d, rs, w, "run-a")
    w.verdict_rows = [_reject("judge-1"), _reject("judge-2")]
    w.digest = "g1+second"  # StorageDecisionInputs binds the agent_reviews attempt into the global digest
    run_decisions(store, d, w, run_id="r2")
    more = export_review(store, d, rs, w, "run-a")
    assert more.second_judge_items == 0  # confirmed: no queue row is left for dogs/2.jpg


def test_user_only_answer_counts_as_answered_for_second_judge(root: Path) -> None:
    store, w = open_store(root), world()
    vals = set_in(set_in(_vals(), "decision.user_reject_final", False), "review.user_path.folder", "owner")
    d, rs = settings(vals), ReviewSettings.from_values(vals)
    run_decisions(store, d, w, run_id="r1")
    export_review(store, d, rs, w, "run-a")
    put(
        store,
        "review/run-a/owner/verdicts-1.parquet",
        [judged("dogs/2.jpg", "reject", source="user", agent=None)],
    )
    import_verdicts(store, d, rs, w, "run-a")
    w.verdict_rows, w.digest = stored(store), "g1+user"
    run_decisions(store, d, w, run_id="r2")
    again = export_review(store, d, rs, w, "run-a")
    assert again.second_judge_items == 1
    (item,) = read_parquet(store, "review/run-a/batch-2.parquet").to_pylist()
    assert item["occurrence_id"]["relative_path"] == "dogs/2.jpg"
    assert item["exclude_agents"] == []


def test_a_second_judge_that_kept_it_gets_it_again_without_the_agents_that_judged(root: Path) -> None:
    """An answered batch is not an end: a reject plus a keep is still unconfirmed, so a third judge is asked, never one of
    the two that already judged."""
    from curation.review.export import _put

    store, w = open_store(root), world()
    w.verdict_rows = [_reject("judge-1")]
    d, rs = settings(_vals()), ReviewSettings.from_values(_vals())
    run_decisions(store, d, w, run_id="r1")
    export_review(store, d, rs, w, "run-a")
    # TEST DOUBLE: the export reads only the existence of `verdicts-<n>.parquet` to know the batch was answered
    _put(store, "review/run-a/verdicts-1.parquet", b"answered")
    keep = {**verdict("dogs/2.jpg", "keep", ["dog"]), "agent": "judge-2", "run_id": "r-judge-2"}
    w.verdict_rows = [_reject("judge-1"), keep]
    w.digest = "g1+second"
    run_decisions(store, d, w, run_id="r2")
    again = export_review(store, d, rs, w, "run-a")
    assert again.second_judge_items == 1
    rows = read_parquet(store, "review/run-a/batch-3.parquet").to_pylist()
    assert [r["occurrence_id"]["relative_path"] for r in rows] == ["dogs/2.jpg"]
    assert rows[0]["exclude_agents"] == ["judge-1", "judge-2"]
