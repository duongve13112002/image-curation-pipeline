"""T-030 Part 3, step (d): the lazy schedule end to end on the synthetic fixture, against its eager twin.

`t030p3_fixture.Lazy` runs the real S0/S1, S2 (LABELLED model doubles, thread workers), S4, the lazy election, the late
pass and the lazy `flags` on one tree; `eager_twin` runs the eager chain on the same tree and filter values. The tree
holds 10 contents in 3 shards, 2 of them not a representative (asserted first, so no comparison below is vacuous), and
the override `watermark_obvious: review` makes `watermark_p` the one late slot.

E1 the election equals the eager one; E2 the early and `possible_dup` flag rows are equal everywhere, the late rows
are equal on the representatives' contents and absent elsewhere; E3 the scores; E5 the control without a late slot;
then the failure cases (a failed late shard, a late pass stopped between two commits, a moved representative). E4
(decisions and the manifest) is `tests/concepts/test_t030p3_lazy_full.py`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import t030p3_fixture as fx

from curation.flags import FlagsSettings, chain, run_s5
from curation.flags.run import early_filters
from curation.flags.tables import ALL_SHARD, FLAGS_FILE, FLAGS_STAGE, REP_FILE, REP_STAGE, rep_shard_id
from curation.gpu_pass import run as gpu_run
from curation.gpu_pass.passes import late_spec
from curation.gpu_pass.plan import LATE_STAGE, STAGE
from curation.gpu_pass.tables import SCORES_FILE
from curation.storage import shard_id_for
from gp_doubles import FaultPlan
from gp_helpers import ThreadLauncher

REJECT = {"filters.watermark.actions.watermark_obvious": "reject"}  # then no slot is late (partition rule R3)


def _rows(store: Any, stage: str, shard: str, name: str) -> list[dict[str, Any]]:
    state = store.read_state(stage, shard)
    assert state is not None, (stage, shard)
    key = next(f.key for f in state.files if f.key.rpartition("/")[2] == name)
    return list(store.read_table(state, key).to_pylist())


def _reps(store: Any) -> list[dict[str, Any]]:
    return sorted(_rows(store, REP_STAGE, rep_shard_id(), REP_FILE), key=repr)


def _flags(store: Any) -> list[dict[str, Any]]:
    return sorted(_rows(store, FLAGS_STAGE, shard_id_for(FLAGS_STAGE, ALL_SHARD), FLAGS_FILE), key=repr)


def _scores(root: Path, store: Any, stage: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for path in sorted(root.rglob(f"registry/state/{stage}/*.json")):
        out += _rows(store, stage, path.name[: -len(".json")], SCORES_FILE)
    return out


def _values(rows: list[dict[str, Any]]) -> dict[tuple[str, str], tuple[float, Any]]:
    return {(r["content_id"], r["signal"]): (r["value"], r["extra"]) for r in rows}


def _late_attempts(lz: fx.Lazy) -> dict[str, str]:
    return {
        p.name[: -len(".json")]: lz.store.read_state(LATE_STAGE, p.name[: -len(".json")]).attempt_id
        for p in sorted(lz.root.rglob(f"registry/state/{LATE_STAGE}/*.json"))
    }


@pytest.fixture
def pair(root: Path, request: pytest.FixtureRequest) -> tuple[fx.Lazy, Any]:
    """The lazy root and the store of its eager twin."""
    lz = fx.Lazy(root / "l").run_all()
    request.addfinalizer(lz.store.close)
    eager, _ = fx.eager_twin(root / "e")
    request.addfinalizer(eager.close)
    return lz, eager


def test_the_fixture_has_non_representative_contents_and_one_late_slot(pair: tuple[fx.Lazy, Any]) -> None:
    lz, _ = pair
    reps = _reps(lz.store)
    contents = {r["content_id"] for r in reps}
    wanted = {r["content_id"] for r in reps if r["is_rep"]}
    # 11 files, 1 exact copy, 2 near-duplicate pairs
    assert (len(reps), len(contents), len(wanted)) == (11, 10, 8)
    assert [s.slot for s in lz.gpu.late] == ["watermark_p"]
    assert chain.validate(lz.store, lz.flags_settings, lz.s4, chain.L5).wanted == tuple(sorted(wanted))


def test_e1_the_lazy_election_equals_the_eager_one(pair: tuple[fx.Lazy, Any]) -> None:
    lz, eager = pair
    assert _reps(lz.store) == _reps(eager)


def test_e2_flag_rows_differ_only_by_the_late_rows_of_non_representative_contents(
    pair: tuple[fx.Lazy, Any],
) -> None:
    lz, eager = pair
    wanted = {r["content_id"] for r in _reps(lz.store) if r["is_rep"]}
    early = set(early_filters(lz.flags_settings))
    late_filters = {n for n, f in lz.flags_settings.filters.items() if f.enabled} - early
    assert late_filters == {"watermark"}
    lazy_rows, eager_rows = _flags(lz.store), _flags(eager)

    def split(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        return (
            [r for r in rows if r["filter"] not in late_filters],
            [r for r in rows if r["filter"] in late_filters],
        )

    (lazy_early, lazy_late), (eager_early, eager_late) = split(lazy_rows), split(eager_rows)
    assert lazy_early == eager_early and len(lazy_early) > 0
    assert lazy_late == [r for r in eager_late if r["content_id"] in wanted]
    assert not [r for r in lazy_late if r["content_id"] not in wanted]
    # not vacuous: the eager run has late rows on both sides of the selection
    assert lazy_late and len(eager_late) > len(lazy_late)


def test_e3_scores_are_equal_and_the_late_signal_is_scored_once_per_representative_content(
    pair: tuple[fx.Lazy, Any],
) -> None:
    lz, eager = pair
    wanted = {r["content_id"] for r in _reps(lz.store) if r["is_rep"]}
    late_signals = chain.late_signals(lz.gpu)
    early_rows, late_rows = _scores(lz.root, lz.store, STAGE), _scores(lz.root, lz.store, LATE_STAGE)
    eager_values = _values(_scores(lz.root.parent / "e", eager, STAGE))
    assert {r["signal"] for r in early_rows}.isdisjoint(late_signals)
    assert {r["signal"] for r in late_rows} == late_signals == {"watermark_p"}
    # nothing but the representatives' contents; a content two shards hold is scored in both, as the eager pass does
    assert {r["content_id"] for r in late_rows} == wanted
    eager_late = [
        r
        for r in _scores(lz.root.parent / "e", eager, STAGE)
        if r["signal"] in late_signals and r["content_id"] in wanted
    ]
    assert (len(late_rows), len(eager_late)) == (9, 9)  # 8 contents, the exact copy lies in 2 shards
    assert _values(early_rows) == {k: v for k, v in eager_values.items() if k[1] not in late_signals}
    assert _values(late_rows) == {
        k: v for k, v in eager_values.items() if k[1] in late_signals and k[0] in wanted
    }
    skipped = {k for k in eager_values if k[1] in late_signals and k[0] not in wanted}
    assert len(skipped) == 2  # the head runs that lazy mode saves on this tree


def test_e5_without_a_late_slot_lazy_equals_eager_on_every_row_and_no_late_worker_starts(root: Path) -> None:
    lz = fx.Lazy(root / "l", **REJECT)
    assert lz.gpu.late == ()
    lz.decode_early()
    lz.dedup()
    lz.election()
    launcher = ThreadLauncher()
    report = lz.late(launcher=launcher)
    assert launcher.started == [] and len(report.empty) == 3 and not report.shards
    lz.flags()
    eager, _ = fx.eager_twin(root / "e", **REJECT)
    assert _reps(lz.store) == _reps(eager) and _flags(lz.store) == _flags(eager)
    assert _values(_scores(lz.root, lz.store, STAGE)) == _values(_scores(root / "e", eager, STAGE))
    assert _scores(lz.root, lz.store, LATE_STAGE) == []


def test_e2_possible_dup_rows_are_equal_when_the_copies_fall_in_the_band_instead_of_a_cluster(
    root: Path,
) -> None:
    # test-only cut: no hash distance clusters the re-encoded copies, so they are `possible_dup` pairs (the S5 band)
    apart = {"dedup.near_dup.phash_hamming_max": 0, "dedup.near_dup.start.phash_hamming_max": 0}
    lz = fx.Lazy(root / "l", **apart).run_all()
    eager, _ = fx.eager_twin(root / "e", **apart)
    lazy_rows, eager_rows = _flags(lz.store), _flags(eager)
    dup = [r for r in lazy_rows if r["flag"] == "possible_dup"]
    assert dup and dup == [r for r in eager_rows if r["flag"] == "possible_dup"]
    # every content is its own representative here: nothing is skipped, so every row is equal
    assert lazy_rows == eager_rows and _reps(lz.store) == _reps(eager)


# ---- failure cases ----------------------------------------------------------------------------------------------
def test_a_failed_late_pass_leaves_flags_not_run_and_the_next_run_finishes(root: Path) -> None:
    lz = fx.Lazy(root)
    lz.decode_early()
    lz.dedup()
    lz.election()
    model = lz.gpu.late[0].model.model_id
    with pytest.raises(Exception) as err:  # noqa: PT011 - the pass's own failure type is asserted below
        lz.late(plan=FaultPlan(str(root / "ev"), fail_load=(model,), fail_model=model))
    report = getattr(err.value, "report", None)
    assert report is not None and report.failed
    assert _late_attempts(lz) == {}
    summary = run_s5(lz.store, lz.flags_settings, s4=lz.s4)
    assert [(p.name, p.status) for p in summary.phases] == [("dedup_rep", "resumed"), ("flags", "not_run")]
    assert lz.store.read_state(FLAGS_STAGE, shard_id_for(FLAGS_STAGE, ALL_SHARD)) is None
    assert len(lz.late().shards) == 3
    assert lz.flags().status == "done"


def test_a_late_pass_stopped_between_two_commits_resumes_at_the_first_unfinished_shard(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lz = fx.Lazy(root)
    lz.decode_early()
    lz.dedup()
    lz.election()
    name = late_spec(lz.gpu).safe_point
    seen: list[str] = []

    def stop_after_the_first_commit(point: str) -> None:
        seen.append(point)
        if len(_late_attempts(lz)) == 1:
            raise KeyboardInterrupt

    monkeypatch.setattr(gpu_run, "safe_point", stop_after_the_first_commit)
    with pytest.raises(KeyboardInterrupt):
        lz.late(launcher=ThreadLauncher(), plan=FaultPlan(str(root / "ev")))
    assert set(seen) == {name}
    first = _late_attempts(lz)
    assert 1 <= len(first) < 3
    with pytest.raises(chain.ChainStale) as err:
        lz.flags()
    assert err.value.link == chain.L4
    monkeypatch.setattr(gpu_run, "safe_point", lambda point: None)
    report = lz.late()
    assert sorted(report.already_done) == sorted(first)
    assert len(report.shards) == 3 - len(first)
    after = _late_attempts(lz)
    assert len(after) == 3 and all(after[s] == a for s, a in first.items())
    assert lz.flags().status == "done"


def test_a_moved_representative_reruns_only_the_late_shards_whose_selection_changed(root: Path) -> None:
    lz = fx.Lazy(root).run_all()
    before = chain.validate(lz.store, lz.flags_settings, lz.s4, chain.L5)
    assert before.late is not None and before.wanted is not None
    first = _late_attempts(lz)
    # another representative order: the same early shards and S4, another election
    order = list(reversed(lz.flags_settings.representative_order))
    moved = fx.Lazy(root, **{"dedup.representative_order": order})
    moved.store = lz.store
    assert moved.election().status == "done"
    wanted = chain.late_wanted(moved.store, moved.flags_settings, moved.s4)
    assert wanted != before.wanted and len(wanted) == len(before.wanted)
    changed = {
        job.shard_id
        for (job, _), new in zip(before.late, _late_jobs(moved, wanted), strict=True)
        if job.input_digest != new.input_digest
    }
    assert 0 < len(changed) < 3
    report = moved.late()
    assert {s.shard_id for s in report.shards} == changed
    after = _late_attempts(moved)
    assert {s for s in after if after[s] != first[s]} == changed
    assert moved.flags().status == "done"
    late_rows = _scores(root, moved.store, LATE_STAGE)
    assert {r["content_id"] for r in late_rows} == set(wanted)


def _late_jobs(lz: fx.Lazy, wanted: Any) -> list[Any]:
    from curation.gpu_pass.plan import plan_late_jobs

    return list(plan_late_jobs(lz.store, lz.gpu, wanted))


def test_the_lazy_and_the_eager_profile_of_the_fixture_differ_only_in_the_schedule_mode(root: Path) -> None:
    lazy = fx.values(root, "lazy")
    overrides: dict[str, Any] = {"filters.watermark.actions.watermark_obvious": fx.LATE_OVERRIDE}
    eager = fx.values(root, **overrides)
    assert lazy["gpu_pass"]["schedule"] == {"mode": "lazy"}
    assert eager["gpu_pass"]["schedule"] == {"mode": "eager"}
    lazy["gpu_pass"]["schedule"] = eager["gpu_pass"]["schedule"]
    lazy.pop("export")  # read by the lazy partition only (`export.remove.flags`)
    assert lazy == eager
    assert FlagsSettings.from_values(eager).gpu_pass.late == ()
