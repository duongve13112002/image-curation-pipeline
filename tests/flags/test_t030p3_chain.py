"""T-030 Part 3, step (c): the freshness chain of `gpu_pass.schedule.mode: lazy` (`curation.flags.chain`) and the S5
split, on the synthetic fixture (`t030p3_fixture.Lazy`: real S0/S1, S2 with the LABELLED model doubles, real S4, S5).

One refusal per link (L0 the early shards, L1-L2 S4, L3 the election, L4 the late shards, L5 `flags`), the states a
stage reads being replaced under it, a root of the other schedule mode, the lazy hash keys, the one-signal-one-pass
guard and a property test of L0 against the early pass's own resume predicate. The S6 and S8 hooks are tested here at
the reader (`_rep_state`, `_state`); the chain through S6 to S9 is `tests/concepts/test_t030p3_lazy_full.py`."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

import pyarrow as pa
import pytest
import t030p3_fixture as fx
from hypothesis import given
from hypothesis import strategies as st

from curation.decision import DecisionNotRun
from curation.decision.inputs import DecisionInputError, StorageDecisionInputs
from curation.dedup import DedupSettings, current_clusters
from curation.flags import FlagsSettings, chain, run_s5
from curation.flags.errors import FlagsInputError
from curation.flags.run import flags_hash, rep_hash
from curation.flags.tables import ALL_SHARD, FLAGS_STAGE, REP_STAGE, rep_shard_id
from curation.gpu_pass import plan_jobs
from curation.gpu_pass.errors import GpuPassStale
from curation.gpu_pass.passes import early_spec, late_spec
from curation.gpu_pass.plan import LATE_STAGE, STAGE
from curation.gpu_pass.reader import _committed, check_current
from curation.gpu_pass.tables import SCORES_FILE
from curation.profile.sentinels import Sentinel
from curation.router.inputs import RouterInputError, StorageInputs
from curation.storage import shard_id_for
from gp_helpers import ThreadLauncher

OTHER_HASH = "sha256:" + "0" * 64  # test-only: a stage hash no profile produces
OTHER_DIGEST = "sha256:" + "1" * 64  # test-only: an input digest no plan produces
KEEP: Any = object()
LATE_ROWS = {"filters.watermark.actions.watermark_obvious": fx.LATE_OVERRIDE}


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    project = tmp_path_factory.mktemp("g") / "p"  # short: Windows refuses keys past 259 characters
    project.mkdir()
    return project


def recommit(
    store: Any,
    state: Any,
    *,
    stage_hash: str | None = None,
    input_digest: str | None = None,
    parts: Any = KEEP,
    tables: dict[str, pa.Table] | None = None,
) -> Any:
    """Commit the files of `state` again as a new attempt (what a redo of the stage does), optionally under another
    stage hash, input digest or hash parts, or with another table under a file name."""
    if parts is KEEP:
        parts = None if state.hash_parts is None else dict(state.hash_parts)
    with store.shard_writer(
        state.stage, state.shard, stage_hash or state.stage_hash, input_digest or state.input_digest, parts
    ) as w:
        for f in state.files:
            name = f.key.rpartition("/")[2]
            if tables is not None and name in tables:
                w.write_parquet(name, tables[name])
            else:
                w.write_bytes(name, store.read_listed(state, f.key))
    return w.result


def refused(
    lz: fx.Lazy, through: int, settings: FlagsSettings | None = None, s4: Any = None
) -> chain.ChainStale:
    with pytest.raises(chain.ChainStale) as err:
        chain.validate(lz.store, settings or lz.flags_settings, s4 or lz.s4, through)
    return err.value


def current(lz: fx.Lazy, through: int = chain.L5) -> chain.Snapshot:
    return chain.validate(lz.store, lz.flags_settings, lz.s4, through)


def first_early(lz: fx.Lazy) -> Any:
    return chain.early_pins(lz.store, lz.gpu, lz.flags_settings.source_ids)[0].early[0][1]


# ---- the clean chain --------------------------------------------------------------------------------------------
def test_a_clean_lazy_root_is_current_through_every_link_and_both_s5_phases_resume(root: Path) -> None:
    lz = fx.Lazy(root).run_all()
    snap = current(lz)
    assert snap.election is not None and snap.flags is not None and snap.late is not None
    assert snap.wanted is not None
    # the fixture: 10 contents, 2 of them not a representative; 3 image shards
    assert (len(snap.wanted), len(snap.late), len(snap.sources[0].early)) == (8, 3, 3)
    assert [lz.election().status, lz.flags().status] == ["resumed", "resumed"]
    assert [p.status for p in run_s5(lz.store, lz.flags_settings, s4=lz.s4).phases] == ["resumed", "resumed"]
    assert current(lz).same_attempts(snap)
    for through in (chain.L2, chain.L3, chain.L4):
        assert current(lz, through).attempts()[: len(snap.sources[0].early) + 3] == snap.attempts()[:6]
    with pytest.raises(ValueError, match="unknown chain link"):
        current(lz, chain.L0)  # L0 alone is `early_pins`: a Snapshot always pins the S4 clusters too


def test_the_chain_is_refused_under_an_eager_profile(root: Path) -> None:
    lz = fx.Lazy(root).run_all()
    eager = FlagsSettings.from_values(fx.values(root, **LATE_ROWS))
    with pytest.raises(FlagsInputError, match="only under gpu_pass.schedule.mode: lazy"):
        chain.validate(lz.store, eager, lz.s4, chain.L5)


# ---- one refusal per link ---------------------------------------------------------------------------------------
def test_l0_an_early_shard_of_another_profile_is_the_first_refusal_at_every_depth(root: Path) -> None:
    lz = fx.Lazy(root).run_all()
    recommit(lz.store, first_early(lz), stage_hash=OTHER_HASH, parts=None)
    for through in (chain.L2, chain.L3, chain.L4, chain.L5):
        err = refused(lz, through)
        assert err.link == chain.L0 and "stage_hash_mismatch" in err.why
        assert "'S2 gpu_pass'" in str(err)
    with pytest.raises(chain.ChainStale):
        chain.early_pins(lz.store, lz.gpu, lz.flags_settings.source_ids)
    with pytest.raises(chain.ChainStale):
        lz.election()


def test_a_redone_early_shard_makes_the_election_stale_and_the_chain_recovers_in_order(root: Path) -> None:
    lz = fx.Lazy(root).run_all()
    before = current(lz)
    recommit(lz.store, first_early(lz))  # the same hash and digest, a new attempt
    chain.early_pins(lz.store, lz.gpu, lz.flags_settings.source_ids)  # L0 itself is current
    # S4 read the old attempt (its input digest binds the early attempts): the first stale link is S4, then the election
    assert refused(lz, chain.L5).link == chain.L2
    with pytest.raises(chain.ChainStale):
        lz.election()
    lz.dedup()
    err = refused(lz, chain.L5)
    assert err.link == chain.L3 and "other early shards or other S4 clusters" in err.why
    summary = run_s5(lz.store, lz.flags_settings, s4=lz.s4)
    # the election is made again; the representatives did not move, so the late shards stay and `flags` is rewritten
    assert [(p.name, p.status) for p in summary.phases] == [("dedup_rep", "done"), ("flags", "done")]
    after = current(lz)
    assert after.wanted == before.wanted and after.late == before.late
    assert after.election != before.election and after.flags != before.flags


def test_l2_another_s4_cut_or_an_unfitted_s4_with_an_old_cluster_commit_is_refused(root: Path) -> None:
    lz = fx.Lazy(root).run_all()
    moved = DedupSettings.from_values(fx.values(root, "lazy", **{"dedup.near_dup.sscd_cosine_min": 0.95}))
    unfit = DedupSettings.from_values(
        fx.values(root, "lazy", **{"dedup.near_dup.sscd_cosine_min": Sentinel("fit_from_audit")})
    )
    for settings, text in ((moved, "dedup_"), (unfit, "unfitted")):
        err = refused(lz, chain.L5, s4=lambda settings=settings: current_clusters(lz.store, settings))
        assert err.link == chain.L2 and text in err.why
        assert "'S4 dedup'" in str(err)
    assert current(lz).flags is not None  # the profile that made the root still reads it


def test_l3_a_missing_election_or_one_under_another_representative_order_is_refused(root: Path) -> None:
    lz = fx.Lazy(root)
    lz.decode_early()
    lz.dedup()
    assert current(lz, chain.L2).election is None
    err = refused(lz, chain.L3)
    assert err.link == chain.L3 and "no election" in err.why
    lz.election()
    order = list(lz.flags_settings.representative_order)
    order[-2], order[-1] = order[-1], order[-2]
    moved = FlagsSettings.from_values(fx.values(root, "lazy", **{"dedup.representative_order": order}))
    err = refused(lz, chain.L3, settings=moved)
    assert err.link == chain.L3 and "another profile" in err.why
    assert "'S5 election'" in str(err)


def test_l4_a_missing_or_stale_late_shard_is_refused_and_flags_is_not_run(root: Path) -> None:
    lz = fx.Lazy(root)
    lz.decode_early()
    lz.dedup()
    summary = run_s5(lz.store, lz.flags_settings, s4=lz.s4)
    assert [(p.name, p.status) for p in summary.phases] == [("dedup_rep", "done"), ("flags", "not_run")]
    assert "gpu_pass_late" in summary.phases[1].detail
    err = refused(lz, chain.L4)
    assert err.link == chain.L4 and "no late state" in err.why
    assert lz.store.read_state(FLAGS_STAGE, shard_id_for(FLAGS_STAGE, ALL_SHARD)) is None
    lz.late()
    late = current(lz, chain.L4).late
    assert late is not None
    recommit(lz.store, late[0][1], input_digest=OTHER_DIGEST)
    err = refused(lz, chain.L5)
    assert err.link == chain.L4 and "other representatives" in err.why
    recommit(lz.store, late[0][1], stage_hash=OTHER_HASH, parts=None)
    err = refused(lz, chain.L5)
    assert err.link == chain.L4 and "another late model" in err.why
    assert "'S2 gpu_pass_late'" in str(err)


def test_l5_a_missing_flags_table_or_one_made_from_older_late_shards_is_refused(root: Path) -> None:
    lz = fx.Lazy(root)
    lz.decode_early()
    lz.dedup()
    lz.election()
    lz.late()
    err = refused(lz, chain.L5)
    assert err.link == chain.L5 and "no `flags` table" in err.why
    assert lz.flags().status == "done"
    snap = current(lz)
    assert snap.late is not None
    recommit(lz.store, snap.late[0][1])  # the late shard is redone: `flags` is now the older commit
    err = refused(lz, chain.L5)
    assert err.link == chain.L5 and "another election or other shards" in err.why
    assert "'S5 flags'" in str(err)
    assert lz.flags().status == "done" and current(lz).flags != snap.flags


# ---- a state replaced under a running stage ---------------------------------------------------------------------
def _replace_during_load(monkeypatch: pytest.MonkeyPatch, lz: fx.Lazy, pick: Any) -> None:
    """TEST DOUBLE of a concurrent writer: the picked state is committed again while the stage reads its inputs."""
    original = chain.PinnedInputs.load

    def load(self: Any) -> Any:
        recommit(lz.store, pick())
        return original(self)

    monkeypatch.setattr(chain.PinnedInputs, "load", load)


def test_an_input_replaced_while_the_election_reads_is_refused_and_nothing_is_written(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lz = fx.Lazy(root)
    lz.decode_early()
    lz.dedup()
    # the S4 clusters committed again (still current, another attempt): the second validation sees another snapshot
    _replace_during_load(monkeypatch, lz, lz.s4)
    with pytest.raises(FlagsInputError, match="replaced while this stage read it"):
        lz.election()
    assert lz.store.read_state(REP_STAGE, rep_shard_id()) is None
    monkeypatch.undo()
    # an early shard redone under the reads: S4 is stale by then, the second validation names it
    _replace_during_load(monkeypatch, lz, lambda: first_early(lz))
    with pytest.raises(chain.ChainStale) as err:
        lz.election()
    assert err.value.link == chain.L2 and lz.store.read_state(REP_STAGE, rep_shard_id()) is None
    monkeypatch.undo()
    lz.dedup()
    assert lz.election().status == "done"


def test_a_late_shard_replaced_while_flags_reads_is_refused_and_nothing_is_written(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lz = fx.Lazy(root)
    lz.decode_early()
    lz.dedup()
    lz.election()
    lz.late()

    def a_late_state() -> Any:
        late = current(lz, chain.L4).late
        assert late is not None
        return late[0][1]

    _replace_during_load(monkeypatch, lz, a_late_state)
    with pytest.raises(FlagsInputError, match="replaced while this stage read it"):
        lz.flags()
    assert lz.store.read_state(FLAGS_STAGE, shard_id_for(FLAGS_STAGE, ALL_SHARD)) is None
    monkeypatch.undo()
    assert lz.flags().status == "done"


# ---- a root of the other schedule mode --------------------------------------------------------------------------
def test_a_lazy_root_under_an_eager_profile_and_the_reverse_are_stale_never_mixed(root: Path) -> None:
    lz = fx.Lazy(root / "lazy").run_all()
    eager_gpu = FlagsSettings.from_values(fx.values(root / "lazy", **LATE_ROWS)).gpu_pass
    source = lz.flags_settings.source_ids[0]
    with pytest.raises(GpuPassStale, match="stage_hash_mismatch"):
        check_current(lz.store, eager_gpu, source)  # R1: the eager reader refuses the early-only shards
    store, _ = fx.eager_twin(root / "eager")
    twin = fx.Lazy(root / "eager")
    with pytest.raises(GpuPassStale, match="stage_hash_mismatch"):
        check_current(store, twin.gpu, source)  # R2: the lazy reader refuses the eager shards
    twin.store = store
    with pytest.raises(chain.ChainStale) as err:
        twin.election()
    assert err.value.link == chain.L0


def test_the_lazy_keys_move_the_election_the_flags_and_both_pass_hashes(root: Path) -> None:
    # (that the eager hashes equal the ones before the key existed is `test_t030p3_eager_identity.py`)
    lazy = FlagsSettings.from_values(fx.values(root, "lazy"))
    eager = FlagsSettings.from_values(fx.values(root, **LATE_ROWS))
    assert rep_hash(lazy) != rep_hash(eager) and flags_hash(lazy) != flags_hash(eager)
    early, late = early_spec(lazy.gpu_pass), late_spec(lazy.gpu_pass)
    assert (early.stage, late.stage) == (STAGE, LATE_STAGE)
    assert len({early.stage_hash, late.stage_hash, early_spec(eager.gpu_pass).stage_hash}) == 3
    # the election binds the filters it used: another early filter set is another election
    assert [s.slot for s in lazy.gpu_pass.late] == ["watermark_p"]
    all_early = FlagsSettings.from_values(
        fx.values(root, "lazy", **{"filters.watermark.actions.watermark_obvious": "reject"})
    )
    assert all_early.gpu_pass.late == () and rep_hash(all_early) != rep_hash(lazy)


def test_i8_a_shard_holding_a_signal_of_the_other_pass_is_refused(root: Path) -> None:
    lz = fx.Lazy(root).run_all()
    snap = current(lz)
    assert snap.late is not None
    early = snap.sources[0].early[0][1]
    late = next(state for _, state in snap.late if lz.store.read_table(state, _key(state)).num_rows)
    both = pa.concat_tables([lz.store.read_table(early, _key(early)), lz.store.read_table(late, _key(late))])
    recommit(lz.store, early, tables={SCORES_FILE: both})
    lz.dedup()  # S4 reads the embeddings of the new attempt, so the chain is current up to the election's own read
    with pytest.raises(FlagsInputError, match="of the other pass"):
        lz.election()
    assert lz.store.read_state(REP_STAGE, rep_shard_id()) == snap.election  # nothing was written


def _key(state: Any) -> str:
    return next(f.key for f in state.files if f.key.rpartition("/")[2] == SCORES_FILE)


# ---- the readers after S5 (R3, R4, R6, R9) ----------------------------------------------------------------------
def test_r3_the_late_pass_is_refused_before_any_worker_starts_while_the_election_is_missing(
    root: Path,
) -> None:
    lz = fx.Lazy(root)
    lz.decode_early()
    lz.dedup()
    launcher = ThreadLauncher()
    with pytest.raises(chain.ChainStale) as err:
        lz.late(launcher=launcher)
    assert err.value.link == chain.L3 and launcher.started == []
    assert not list(root.rglob(f"registry/state/{LATE_STAGE}/*.json"))


def test_r4_s6_reads_the_election_only_when_the_chain_is_current_through_it(root: Path) -> None:
    lz = fx.Lazy(root)
    lz.decode_early()
    lz.dedup()
    hooks = chain.Hooks(lz.store, lz.flags_settings, lz.s4)

    def reader(election: Any = hooks.election) -> StorageInputs:
        return StorageInputs(lz.store, cast(Any, None), rep_hash(lz.flags_settings), election=election)

    with pytest.raises(RouterInputError, match="no committed shard"):
        reader()._rep_state()
    lz.election()
    state = reader()._rep_state()  # routed before the late pass: S6 needs the election only
    assert state == lz.store.read_state(REP_STAGE, rep_shard_id())
    recommit(lz.store, first_early(lz))
    with pytest.raises(RouterInputError, match="lazy schedule: L1-L2 S4 .* is not current"):
        reader()._rep_state()  # the committed election rests on an early attempt that was redone
    lz.dedup()
    with pytest.raises(RouterInputError, match="lazy schedule: L3 the election .* is not current"):
        reader()._rep_state()
    lz.election()
    older = state
    with pytest.raises(RouterInputError, match="attempt"):
        reader(lambda: older)._rep_state()  # the hook's election is not the committed attempt


def test_r6_r9_s8_reads_flags_and_the_election_only_when_the_whole_chain_is_current(root: Path) -> None:
    lz = fx.Lazy(root).run_all()
    hooks = chain.Hooks(lz.store, lz.flags_settings, lz.s4)

    def reader(lazy: Any = hooks.decided) -> StorageDecisionInputs:
        return StorageDecisionInputs(
            lz.store,
            lz.flags_settings.source_ids,
            cast(Any, None),
            chunk_set=None,
            rep_stage_hash=rep_hash(lz.flags_settings),
            lazy=lazy,
            routing=lambda routing_reader: routing_reader,  # LABELLED pass-through: no routing is read here
        )

    with pytest.raises(DecisionInputError, match="given together"):
        # a lazy reader without the current-routing binding would read any committed index (review finding P3C1)
        StorageDecisionInputs(
            lz.store, ["s"], cast(Any, None), chunk_set=None, rep_stage_hash="sha256:x", lazy=hooks.decided
        )

    snap = current(lz)
    assert reader()._state(FLAGS_STAGE, ALL_SHARD, "flags") == snap.flags
    assert reader()._rep_state() == snap.election
    assert snap.election is not None and snap.flags is not None
    moved = recommit(lz.store, snap.election)  # the election moved; `flags` is the older commit
    for read in (lambda r: r._state(FLAGS_STAGE, ALL_SHARD, "flags"), lambda r: r._rep_state()):
        with pytest.raises(DecisionNotRun, match="L5 flags"):
            read(reader())
    # a hook answering with other attempts than the committed ones: refused, never decided on
    stale = (snap.election, snap.flags)
    with pytest.raises(DecisionInputError, match="changed while it was checked"):
        reader(lambda: stale)._rep_state()
    with pytest.raises(DecisionInputError, match="changed while it was checked"):
        reader(lambda: (moved, moved))._state(FLAGS_STAGE, ALL_SHARD, "flags")
    assert lz.flags().status == "done"
    assert reader()._rep_state() == moved


# ---- property: L0 is the early pass's own resume predicate ------------------------------------------------------
@contextmanager
def early_store(root: Path) -> Iterator[fx.Lazy]:
    """One early-pass root, its store closed on exit (a store held in a module global kept its eight pool threads alive
    to the end of the session, which the moto fixture's thread check then reported: T-TESTHYG H2)."""
    lz = fx.Lazy(root)
    lz.decode_early()
    try:
        yield lz
    finally:
        lz.store.close()


@pytest.fixture
def early_root(root: Path) -> Iterator[fx.Lazy]:
    # a function-scoped fixture runs once per test, not once per Hypothesis example
    with early_store(root) as lz:
        yield lz


def test_the_early_store_context_closes_its_pools(root: Path) -> None:
    with early_store(root) as lz:
        pools = (lz.store.read_pool, lz.store.write_pool)
        assert not any(pool._state.stopped for pool in pools)
    assert all(pool._state.stopped for pool in pools)


@given(actions=st.lists(st.sampled_from(["keep", "hash", "digest"]), min_size=3, max_size=3))
def test_property_l0_agrees_with_the_resume_predicate_of_the_early_pass(
    early_root: fx.Lazy, actions: list[str]
) -> None:
    # one store for every example: each example recommits every shard, so none depends on the example before it
    lz = early_root
    spec = early_spec(lz.gpu)
    source = lz.flags_settings.source_ids[0]
    jobs = plan_jobs(lz.store, lz.gpu, [source])
    assert len(jobs) == len(actions)
    for job, action in zip(jobs, actions, strict=True):
        state = lz.store.read_state(STAGE, job.shard_id)
        recommit(
            lz.store,
            state,
            stage_hash=OTHER_HASH if action == "hash" else spec.stage_hash,
            input_digest=OTHER_DIGEST if action == "digest" else job.input_digest,
            parts=None if action == "hash" else dict(spec.parts),
        )
    expected: list[str | None] = []
    for job in jobs:
        try:
            expected.append(_committed(lz.store, job, spec.stage_hash, source, spec.adopt).attempt_id)
        except GpuPassStale:
            expected.append(None)
    assert (None in expected) == any(a != "keep" for a in actions)
    if None in expected:
        with pytest.raises(chain.ChainStale) as err:
            chain.early_pins(lz.store, lz.gpu, [source])
        assert err.value.link == chain.L0
    else:
        pins = chain.early_pins(lz.store, lz.gpu, [source])
        assert [state.attempt_id for _, state in pins[0].early] == expected
