"""The two stages over a labelled in-memory input provider: resume, `not_run` while a cut point is a sentinel, and a changed
`flags` table that changes the representative and makes `dedup_rep` stale (decision 138). Test values only."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from curation.flags import FlagsStale, S5Summary, flags_hash, rep_hash, run_dedup_rep, run_flags, run_s5
from curation.flags.tables import (
    FLAGS_FILE,
    FLAGS_REPORT_FILE,
    FLAGS_SCHEMA,
    FLAGS_STAGE,
    REP_FILE,
    REP_SCHEMA,
    REP_STAGE,
)
from curation.profile.enums import AI_MARKS
from curation.storage import Storage, shard_id_for
from s5_helpers import UNFITTED, S5Image, S5Memory, s5_inputs, s5_settings, s5_store, s5_unfitted_settings


def state_of(store: Storage, stage: str) -> Any:
    state = store.read_state(stage, shard_id_for(stage, "all"))
    assert state is not None, stage
    return state


def rows_of(store: Storage, stage: str, name: str) -> list[dict[str, Any]]:
    state = state_of(store, stage)
    key = next(f.key for f in state.files if f.key.endswith("/" + name))
    return list(store.read_table(state, key).to_pylist())


def corpus() -> list[S5Image]:
    """`hi` is the larger image of cluster X; `watermarked` is flagged `reject` while its score is 0.95."""
    return [
        S5Image("hi", width=900, height=900, watermark=0.95),
        S5Image("lo", width=400, height=400, watermark=0.1),
        S5Image("solo", width=300, height=300, watermark=0.0),
    ]


CLUSTERS = {"hi": "X", "lo": "X", "solo": "solo"}


def provider(**kw: Any) -> S5Memory:
    return S5Memory(s5_inputs(corpus(), clusters=CLUSTERS), **kw)


def rep_paths(store: Storage) -> dict[str, str]:
    return {
        r["cluster_id"].removeprefix("sha256:"): r["rep_occurrence_id"]["relative_path"]
        for r in rows_of(store, REP_STAGE, REP_FILE)
    }


def test_s5_stage_writes_the_tables_then_resumes_without_reading_the_inputs_again(root: Path) -> None:
    settings = s5_settings(root)
    src = provider()
    summary = run_s5(s5_store(root), settings, provider=src)
    assert [(p.name, p.status) for p in summary.phases] == [("flags", "done"), ("dedup_rep", "done")]
    store = s5_store(root)
    flags = rows_of(store, FLAGS_STAGE, FLAGS_FILE)
    assert [(r["content_id"], r["flag"], r["action"]) for r in flags] == [
        ("sha256:hi", "watermark_obvious", "reject")
    ]
    assert len(rows_of(store, REP_STAGE, REP_FILE)) == 3  # one row per occurrence
    assert src.loads == 2
    again = run_s5(s5_store(root), settings, provider=src)
    assert [p.status for p in again.phases] == ["resumed", "resumed"] and src.loads == 2
    assert (
        again.phases[0].counts == summary.phases[0].counts
        and again.phases[1].counts == summary.phases[1].counts
    )


def test_s5_a_resumed_run_reports_no_filter_as_ran(root: Path) -> None:
    """T-FUP3 (demo finding 5, R-031): nothing ran on a resume, so a filter that ran when the table was computed is
    `resumed` now; a filter that was `not_run` or `disabled` stays as stored; the flag count stays visible."""
    settings = s5_settings(root)
    first = run_s5(s5_store(root), settings, provider=provider())
    ran_then = [line for line in first.phases[0].lines if " ran" in line]
    assert ran_then, "the fixture must have at least one filter that ran"
    again = run_s5(s5_store(root), settings, provider=provider())
    assert [p.status for p in again.phases] == ["resumed", "resumed"]
    lines = again.phases[0].lines
    assert lines and not [x for x in lines if " ran" in x], lines
    stored = json.loads(
        s5_store(root).read_listed(
            state_of(s5_store(root), FLAGS_STAGE),
            next(
                f.key
                for f in state_of(s5_store(root), FLAGS_STAGE).files
                if f.key.endswith(FLAGS_REPORT_FILE)
            ),
        )
    )
    for name, o in stored["filters"].items():
        line = next(x for x in lines if x.startswith(f"{name} "))
        if o["status"] == "ran":
            assert line.startswith(f"{name} resumed") and f"({o['flags']} flags)" in line
        else:
            assert line.startswith(
                f"{name} {o['status']}"
            )  # not_run and disabled are not turned into `resumed`
    # a changed cut point recomputes: the lines say `ran` again, never `resumed`
    later = s5_settings(
        root,
        **{
            "filters.watermark.slight_min": 0.96,
            "filters.watermark.medium_min": 0.97,
            "filters.watermark.obvious_min": 0.99,
        },
    )
    redone = run_s5(s5_store(root), later, provider=provider())
    assert redone.phases[0].status == "done"
    assert any(" ran" in x for x in redone.phases[0].lines)
    assert not any(" resumed" in x for x in redone.phases[0].lines)


def test_s5_the_representative_prefers_a_member_that_is_not_rejected(root: Path) -> None:
    run_s5(s5_store(root), s5_settings(root), provider=provider())
    paths = rep_paths(s5_store(root))
    assert paths["X"] == "lo.jpg" and paths["solo"] == "solo.jpg"  # `hi` carries a reject-action flag


def test_eager_s8_refuses_representatives_from_an_older_profile(root: Path) -> None:
    from curation.decision import DecisionNotRun, StorageDecisionInputs
    from curation.flags.run import eager_s5_current

    store, src = s5_store(root), provider()
    old = s5_settings(root)
    new = s5_settings(
        root,
        **{
            "filters.watermark.slight_min": 0.96,
            "filters.watermark.medium_min": 0.97,
            "filters.watermark.obvious_min": 0.99,
        },
    )
    try:
        run_s5(store, old, provider=src)
        reader = StorageDecisionInputs(
            store,
            [],
            None,  # type: ignore[arg-type]
            chunk_set=None,
            rep_stage_hash=rep_hash(new),
            eager=lambda: eager_s5_current(store, new, provider=src),
        )
        with pytest.raises(DecisionNotRun):
            reader.clusters()
    finally:
        store.close()


def test_eager_s8_refuses_flags_from_an_older_profile(root: Path) -> None:
    from curation.decision import DecisionNotRun, StorageDecisionInputs
    from curation.flags.run import eager_s5_current

    store, src = s5_store(root), provider()
    old = s5_settings(root)
    new = s5_settings(
        root,
        **{
            "filters.watermark.slight_min": 0.96,
            "filters.watermark.medium_min": 0.97,
            "filters.watermark.obvious_min": 0.99,
        },
    )
    try:
        run_s5(store, old, provider=src)
        assert flags_hash(old) != flags_hash(new) and rep_hash(old) == rep_hash(new)
        reader = StorageDecisionInputs(
            store,
            [],
            None,  # type: ignore[arg-type]  # no concept access in this fixture
            chunk_set=None,
            rep_stage_hash=rep_hash(new),
            eager=lambda: eager_s5_current(store, new, provider=src),
        )
        with pytest.raises(DecisionNotRun, match="flags"):
            reader.flags()
        run_s5(store, new, provider=src)
        assert reader.flags().num_rows == 0
    finally:
        store.close()


def test_s5_a_changed_flags_table_changes_the_representative_and_makes_the_stage_stale(root: Path) -> None:
    store, src = s5_store(root), provider()
    run_s5(store, s5_settings(root), provider=src)
    first = state_of(store, REP_STAGE)
    assert rep_paths(s5_store(root))["X"] == "lo.jpg"
    # fitting the watermark cut points higher: 0.95 is no longer a flag, so the larger image is the representative
    later = s5_settings(
        root,
        **{
            "filters.watermark.slight_min": 0.96,
            "filters.watermark.medium_min": 0.97,
            "filters.watermark.obvious_min": 0.99,
        },
    )
    summary = run_s5(s5_store(root), later, provider=src)
    assert [p.status for p in summary.phases] == ["done", "done"]  # flags recomputed, so dedup_rep is stale
    assert rep_paths(s5_store(root))["X"] == "hi.jpg"
    second = state_of(s5_store(root), REP_STAGE)
    assert second.input_digest != first.input_digest and second.attempt_id != first.attempt_id
    # no change at all: both resume
    assert [p.status for p in run_s5(s5_store(root), later, provider=src).phases] == ["resumed", "resumed"]


def test_s5_a_flags_rerun_with_the_same_result_still_marks_the_representative_stale(root: Path) -> None:
    """The digest binds the flags COMMIT (its attempt), as decided: later stages never see a mixed pair of tables."""
    src = provider()
    run_s5(s5_store(root), s5_settings(root), provider=src)
    before = state_of(s5_store(root), REP_STAGE).attempt_id
    summary = run_s5(
        s5_store(root, resume=False), s5_settings(root), provider=src
    )  # resume off: everything reruns
    assert [p.status for p in summary.phases] == ["done", "done"]
    assert state_of(s5_store(root), REP_STAGE).attempt_id != before


def test_s5_changed_inputs_or_a_new_s4_attempt_rerun_the_stages(root: Path) -> None:
    settings, src = s5_settings(root), provider()
    run_s5(s5_store(root), settings, provider=src)
    src.replace(src.inputs, "sha256:test-inputs-2")  # S1/S2 tables recommitted
    assert [p.status for p in run_s5(s5_store(root), settings, provider=src).phases] == ["done", "done"]
    src.replace(src.inputs, "sha256:test-inputs-2", clusters_attempt="s4-attempt-2")
    # the input digest of the real provider holds the S4 attempt; this double keeps the two apart on purpose
    summary = run_s5(s5_store(root), settings, provider=src)
    assert [p.status for p in summary.phases] == ["resumed", "done"]


def test_s5_a_profile_change_reruns_only_the_stage_that_reads_it(root: Path) -> None:
    src = provider()
    run_s5(s5_store(root), s5_settings(root), provider=src)
    order = s5_settings(root, **{"dedup.representative_order": ["resolution"]})
    assert flags_hash(order) == flags_hash(s5_settings(root)) and rep_hash(order) != rep_hash(
        s5_settings(root)
    )
    assert [p.status for p in run_s5(s5_store(root), order, provider=src).phases] == ["resumed", "done"]
    cut = s5_settings(root, **{"filters.min_side.flag_below": 99})
    assert flags_hash(cut) != flags_hash(s5_settings(root)) and rep_hash(cut) == rep_hash(s5_settings(root))
    assert [p.status for p in run_s5(s5_store(root), cut, provider=src).phases][0] == "done"


@pytest.mark.parametrize(
    "override",
    [
        {"filters.aspect.flag_above": 2.0},
        {"filters.nsfw.reject_requires_two_models": False},
        {"filters.watermark.actions.watermark_obvious": "review"},
        *({f"filters.ai_metadata.actions.{mark}": "reject"} for mark in AI_MARKS),
        {"dedup.possible_dup_action": "review"},
        {"dedup.possible_dup_band": {"phash_hamming_max": 1, "sscd_cosine_min": 0.99}},
        {"filters.blur.signals": ["iqa"]},
        {"filters.blur.enabled": False},
        {"features.phash_bits": 256},  # T-FUP-B: the band is bounded by it, so it is a read key of S5
    ],
    ids=lambda o: next(iter(o)),
)
def test_s5_every_key_flags_reads_changes_its_stage_hash(root: Path, override: dict[str, Any]) -> None:
    assert flags_hash(s5_settings(root, **override)) != flags_hash(s5_settings(root))


def test_s5_while_cut_points_are_sentinels_the_stage_commits_what_can_run_and_lists_the_rest(
    root: Path,
) -> None:
    settings = s5_unfitted_settings(root)
    images = [S5Image("hi", ai_meta=("png_parameters",)), S5Image("lo")]
    src = S5Memory(s5_inputs(images, clusters={"hi": "X", "lo": "X"}))
    summary = run_s5(s5_store(root), settings, provider=src)
    assert [p.status for p in summary.phases] == ["done", "done"]
    text = summary.text()
    assert "min_side not_run: not fitted: filters.min_side.flag_below" in text
    assert "nsfw not_run: not fitted: filters.nsfw.level_map" in text
    assert "possible_dup not_run: not fitted: dedup.possible_dup_band" in text
    assert "ai_metadata ran" in text and "aesthetic disabled" in text
    store = s5_store(root)
    assert [(r["content_id"], r["flag"]) for r in rows_of(store, FLAGS_STAGE, FLAGS_FILE)] == [
        ("sha256:hi", "ai_metadata_png_parameters")
    ]
    report = json.loads(
        store.read_listed(
            state_of(store, FLAGS_STAGE),
            next(f.key for f in state_of(store, FLAGS_STAGE).files if f.key.endswith(FLAGS_REPORT_FILE)),
        )
    )
    assert report["filters"]["min_side"] == {
        "flags": 0,
        "notes": {},
        "reason": "not fitted: filters.min_side.flag_below",
        "status": "not_run",
    }
    assert report["counts"]["not_run"] >= 8
    # fitting one filter later changes flags, hence the representative stage reruns on the new table
    fitted = s5_settings(root, **{**UNFITTED, "filters.min_side.flag_below": 5000})
    again = run_s5(s5_store(root), fitted, provider=src)
    assert [p.status for p in again.phases] == ["done", "done"]
    assert "min_side ran (2 flags)" in again.text()  # both 640 x 480 images are below 5000 pixels


def test_s5_without_s4_clusters_flags_commits_and_the_representative_stage_is_not_run(root: Path) -> None:
    src = S5Memory(s5_inputs(corpus(), clusters=None), clusters_attempt=None)
    summary = run_s5(s5_store(root), s5_settings(root), provider=src)
    assert [(p.name, p.status) for p in summary.phases] == [("flags", "done"), ("dedup_rep", "not_run")]
    assert "S4 clusters phase has not committed" in summary.text() and isinstance(summary, S5Summary)
    assert summary.not_run == [summary.phases[1]]
    assert "possible_dup not_run" in summary.text()


def test_s5_the_representative_stage_needs_a_committed_and_current_flags_table(root: Path) -> None:
    settings, src = s5_settings(root), provider()
    first = run_dedup_rep(s5_store(root), settings, provider=src)
    assert (first.status, first.detail) == ("not_run", "the `flags` stage has not committed")
    run_flags(s5_store(root), settings, provider=src)
    assert run_dedup_rep(s5_store(root), settings, provider=src).status == "done"
    other = s5_settings(root, **{"filters.min_side.flag_below": 77})
    with pytest.raises(FlagsStale, match="run S5 flags first"):
        run_dedup_rep(s5_store(root), other, provider=src)  # flags was made under another profile
    src.replace(src.inputs, "sha256:other-inputs")
    with pytest.raises(FlagsStale, match="run S5 flags first"):
        run_dedup_rep(s5_store(root), settings, provider=src)  # flags was made from other tables


def test_s5_the_tables_have_the_contract_columns_and_are_reproducible(root: Path) -> None:
    settings = s5_settings(root)
    run_s5(s5_store(root), settings, provider=provider())
    store = s5_store(root)
    flag_table = store.read_table(
        state_of(store, FLAGS_STAGE),
        next(f.key for f in state_of(store, FLAGS_STAGE).files if f.key.endswith(FLAGS_FILE)),
    )
    rep_table = store.read_table(
        state_of(store, REP_STAGE),
        next(f.key for f in state_of(store, REP_STAGE).files if f.key.endswith(REP_FILE)),
    )
    assert flag_table.schema.equals(FLAGS_SCHEMA) and rep_table.schema.equals(REP_SCHEMA)
    other = root.parent / "g"  # short: the Windows path limit applies to the shard keys
    other.mkdir()
    run_s5(s5_store(other), s5_settings(other), provider=provider())
    again = s5_store(other)
    assert rows_of(again, FLAGS_STAGE, FLAGS_FILE) == flag_table.to_pylist()
    assert rows_of(again, REP_STAGE, REP_FILE) == rep_table.to_pylist()


def test_s5_two_writers_on_one_shard_both_commit_and_the_state_file_names_the_current_attempt(
    root: Path,
) -> None:
    """Decision 92: no lock decides correctness; two runs race, each commits its own attempt, the later state wins and
    is complete, and the next run finds it valid."""
    settings, src = s5_settings(root), provider()
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(run_flags, s5_store(root), settings, provider=src) for _ in range(2)]
        results = [f.result() for f in futures]
    assert {r.status for r in results} <= {"done", "resumed"}
    assert run_flags(s5_store(root), settings, provider=src).status == "resumed"
    assert [r["flag"] for r in rows_of(s5_store(root), FLAGS_STAGE, FLAGS_FILE)] == ["watermark_obvious"]
