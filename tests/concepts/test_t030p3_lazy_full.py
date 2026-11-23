"""T-030 Part 3, steps (c) and (d): the lazy schedule through S3, S5, S6, the S7 queue, S8 and S9, against the eager
chain on the same tree (test E4), and the S7 routing check (R5).

The chain is the one of `test_rootfree_chain.py` (real stage readers and writers; LABELLED doubles: the S0-S2 tower
doubles of `c_helpers`, a hand-made S6 calibrator file and an S4 clustering). The S4 double here (`_merged`) puts two
contents in one cluster, so one content is NOT a representative: under lazy its late head is never run. The lazy side
runs the election, the late pass and `flags` in that order and hands S6 and S8 the hooks of `curation.flags.chain`
(the S4 currency check is a LABELLED double too: the committed double state)."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
import test_rootfree_chain as rc

import c_helpers
from curation.decision import DecisionNotRun, run_decisions
from curation.decision.inputs import StorageDecisionInputs, rebuild_queue
from curation.dedup.tables import CLUSTERS_FILE, CLUSTERS_SCHEMA, CLUSTERS_STAGE, EDGES_FILE, EDGES_SCHEMA
from curation.export import read_manifest, run_export
from curation.flags import FlagsSettings, chain, rep_hash, run_lazy_election, run_lazy_flags
from curation.flags.inputs import StorageFlagInputs
from curation.flags.tables import ALL_SHARD, FLAGS_FILE, FLAGS_STAGE, REP_FILE, REP_STAGE, rep_shard_id
from curation.gpu_pass.plan import LATE_STAGE
from curation.gpu_pass.run import run_late_pass
from curation.router import run_router
from curation.router.inputs import RouterInputError, StorageInputs
from curation.router.run import CurrentRoutingReader, RoutingReader, read_routing
from curation.storage import shard_id_for
from gp_doubles import FaultPlan
from gp_helpers import IDLE_GPU, FixedProbe, ThreadLauncher
from s5_helpers import s5_values

# test-only: `watermark_p` becomes the late slot
LATE_ACTION = {"filters.watermark.actions.watermark_obvious": "review"}


def _profile(mode: str) -> Any:
    def values(root: Path, **overrides: Any) -> dict[str, Any]:
        vals = s5_values(root, **LATE_ACTION, **overrides)
        vals["gpu_pass"]["schedule"] = {"mode": mode}
        vals["export"] = {"remove": {"flags": []}}  # read by the lazy partition
        return vals

    return values


def _merged(p: c_helpers.Project, fs: FlagsSettings) -> None:
    """LABELLED S4 DOUBLE: the two first contents (by id) are one cluster, every other content its own."""
    if p.store.read_state(CLUSTERS_STAGE, rc.S4_SHARD) is not None:
        return
    raw = StorageFlagInputs(p.store, fs).load()
    files = [int(n) for n in raw.occ_node]
    first, second = sorted(raw.content_ids)[:2]
    rows = [
        {
            "content_id": c,
            "cluster_id": first if c == second else c,
            "cluster_size": 2 if c in (first, second) else 1,
            "n_occurrences": files.count(i),
            "guard": "none",
            "embedding_status": "ok",
        }
        for i, c in enumerate(raw.content_ids)
    ]
    with p.store.shard_writer(CLUSTERS_STAGE, rc.S4_SHARD, "sha256:s4-test", "sha256:s4-merged") as w:
        w.write_parquet(CLUSTERS_FILE, pa.Table.from_pylist(rows, schema=CLUSTERS_SCHEMA))
        w.write_parquet(EDGES_FILE, EDGES_SCHEMA.empty_table())


class LazyRun:
    """The lazy chain on one project, step by step."""

    def __init__(self, p: c_helpers.Project) -> None:
        self.p = p
        self.fs = FlagsSettings.from_values(_profile("lazy")(p.root))
        self.hooks = chain.Hooks(p.store, self.fs, self.s4)
        self.rs = rc.s6_settings(**{"input.sources": [{"id": rc.SRC, "mode": "folder"}]})

    def s4(self) -> Any:
        """LABELLED S4 CURRENCY DOUBLE: the committed double state is current (the real check is `current_clusters`)."""
        state = self.p.store.read_state(CLUSTERS_STAGE, rc.S4_SHARD)
        assert state is not None
        return state

    def score(self) -> None:
        p = self.p
        rc.run(p)
        _merged(p, self.fs)
        run_lazy_election(p.store, self.fs, self.s4)
        self.late()
        run_lazy_flags(p.store, self.fs, self.s4)

    def late(self) -> Any:
        p = self.p
        wanted = chain.late_wanted(p.store, self.fs, self.s4)
        plan = FaultPlan(str(p.log_dir))
        return run_late_pass(
            p.store,
            p.gpu,
            wanted,
            run_id=rc.RUN,
            adapter_factory=c_helpers.factory_for(plan),
            launcher=ThreadLauncher(),
            probe=FixedProbe(IDLE_GPU),
            sleep=lambda s: None,
        )

    def router_inputs(self) -> StorageInputs:
        return StorageInputs(self.p.store, self.p.settings(), rep_hash(self.fs), election=self.hooks.election)

    def route(self) -> Any:
        rc._calibrator(self.p, self.rs)
        return run_router(self.p.store, self.rs, self.router_inputs(), relations=None)

    def decision_inputs(self) -> StorageDecisionInputs:
        return StorageDecisionInputs(
            self.p.store,
            [rc.SRC],
            self.p.settings(),
            chunk_set=None,
            rep_stage_hash=rep_hash(self.fs),
            lazy=self.hooks.decided,
            # as `cli.compose.decision_inputs`: the reader S7 uses, over the S6 inputs of the profile
            routing=lambda reader: CurrentRoutingReader(reader, self.p.store, self.rs, self.router_inputs()),
        )

    def decide(self) -> list[dict[str, Any]]:
        p = self.p
        dv = rc.values()
        dv["input"]["sources"] = [{"id": rc.SRC, "mode": "folder"}]
        ds = rc.settings(dv)
        di = self.decision_inputs()
        s8 = run_decisions(p.store, ds, di, run_id=rc.RUN)
        s9 = run_export(p.store, rc.export_settings(), ds, di, run_id=rc.RUN)
        path = p.root / "data" / "exports" / rc.RUN / rc.SRC / "manifest.parquet"
        assert path.exists(), (s8, s9)
        return list(read_manifest(path).to_pylist())


def _rows(store: Any, stage: str, shard: str, name: str) -> list[dict[str, Any]]:
    state = store.read_state(stage, shard)
    key = next(f.key for f in state.files if f.key.rpartition("/")[2] == name)
    return sorted(store.read_table(state, key).to_pylist(), key=repr)


@pytest.fixture
def both(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> tuple[LazyRun, Any, Any]:
    """(the lazy run after S9 with its manifest, the eager project, the eager chain) on the same tree."""
    monkeypatch.setattr(rc, "_singletons", _merged)
    base = tmp_path_factory.mktemp("c")
    monkeypatch.setattr(c_helpers, "gp_values", _profile("eager"))
    monkeypatch.setattr(rc, "s5_values", _profile("eager"))
    (base / "e").mkdir()
    eager_project = c_helpers.build_project(base / "e", rc._nested())
    request.addfinalizer(eager_project.store.close)
    eager = rc._chain(eager_project)
    monkeypatch.setattr(c_helpers, "gp_values", _profile("lazy"))
    (base / "l").mkdir()
    lazy_project = c_helpers.build_project(base / "l", rc._nested())
    request.addfinalizer(lazy_project.store.close)
    lazy = LazyRun(lazy_project)
    return lazy, eager_project, eager


def test_e4_decisions_and_the_manifest_of_a_lazy_run_equal_the_eager_ones(
    both: tuple[LazyRun, Any, Any],
) -> None:
    lazy, eager_project, eager = both
    lazy.score()
    lazy.route()
    manifest = lazy.decide()
    reps = _rows(lazy.p.store, REP_STAGE, rep_shard_id(), REP_FILE)
    assert reps == _rows(eager_project.store, REP_STAGE, rep_shard_id(), REP_FILE)
    others = {r["content_id"] for r in reps} - {r["content_id"] for r in reps if r["is_rep"]}
    assert len(others) == 1  # the fixture: one content is not a representative
    # the late pass scored the representatives' contents only
    assert [s.slot for s in lazy.p.gpu.late] == ["watermark_p"]
    late_rows: list[dict[str, Any]] = []
    for path in sorted(lazy.p.root.rglob(f"registry/state/{LATE_STAGE}/*.json")):
        late_rows += _rows(lazy.p.store, LATE_STAGE, path.name[: -len(".json")], "scores.parquet")
    assert {r["content_id"] for r in late_rows} == {r["content_id"] for r in reps if r["is_rep"]}
    # flags: equal on every representative content; the other content lacks only rows of the late filter
    shard = shard_id_for(FLAGS_STAGE, ALL_SHARD)
    lazy_flags = _rows(lazy.p.store, FLAGS_STAGE, shard, FLAGS_FILE)
    eager_flags = _rows(eager_project.store, FLAGS_STAGE, shard, FLAGS_FILE)
    missing = [r for r in eager_flags if r not in lazy_flags]
    assert [r for r in lazy_flags if r not in eager_flags] == []
    assert all(r["content_id"] in others and r["filter"] == "watermark" for r in missing)
    # routing, the S7 queue and the manifest: equal row for row apart from the columns that name an attempt or a run
    routing, queue = _routing(lazy)
    assert [rc._what(r) for r in routing] == [rc._what(r) for r in eager.routing]
    # the merged cluster's second folder is a candidate concept: one S7 request, the same one in both modes
    assert [_request(q) for q in queue] == [_request(q) for q in eager.queue] and len(queue) == 1
    lazy_manifest, eager_manifest = rc._by_path(manifest), rc._by_path(eager.manifest)
    assert sorted(lazy_manifest) == sorted(eager_manifest) and len(lazy_manifest) > 0
    for path, row in eager_manifest.items():
        assert rc._what(lazy_manifest[path]) == rc._what(row), path


def _routing(lazy: LazyRun) -> tuple[list[dict[str, Any]], list[Any]]:
    tables = read_routing(lazy.p.store, [rc.SRC])[0]
    return [r for t in tables for r in t.to_pylist()], rebuild_queue(4, rc.SCORER, rc.KEYWORD, True, tables)


def _request(q: Any) -> tuple[Any, ...]:
    return (q.cluster_id, q.concept_ordinal, q.keyword_index, q.prompt_id, q.role, q.priority)


def test_r4_r5_s6_and_s7_refuse_a_stale_election_and_stale_routing(both: tuple[LazyRun, Any, Any]) -> None:
    lazy, _, _ = both
    p = lazy.p
    rc.run(p)
    _merged(p, lazy.fs)
    with pytest.raises(RouterInputError, match="no committed shard"):
        lazy.route()  # S6 before the election commits
    lazy.score()
    lazy.route()

    def s7_reader() -> CurrentRoutingReader:
        return CurrentRoutingReader(RoutingReader(p.store, [rc.SRC]), p.store, lazy.rs, lazy.router_inputs())

    tables, _ = s7_reader()()
    assert sum(t.num_rows for t in tables) > 0
    # the election is made again (another attempt): the committed routing was made from the older one
    state = p.store.read_state(REP_STAGE, rep_shard_id())
    with p.store.shard_writer(REP_STAGE, state.shard, state.stage_hash, state.input_digest) as w:
        for f in state.files:
            w.write_bytes(f.key.rpartition("/")[2], p.store.read_listed(state, f.key))
    requests: list[Any] = []  # what an S7 request double would be handed: nothing, the reader refuses first
    with pytest.raises(RouterInputError, match="is not committed for the current representatives"):
        requests += s7_reader()()[0]
    assert requests == []
    # S8 decides nothing either: `flags` is the older commit now (R6), until `flags` and S6 run again
    dv = rc.values()
    dv["input"]["sources"] = [{"id": rc.SRC, "mode": "folder"}]
    s8 = run_decisions(p.store, rc.settings(dv), lazy.decision_inputs(), run_id=rc.RUN)
    assert s8.status == "not_run" and "L5 flags is not current" in s8.detail
    assert not list(p.root.rglob("exports/**/manifest.parquet"))
    run_lazy_flags(p.store, lazy.fs, lazy.s4)
    lazy.route()
    assert sum(t.num_rows for t in s7_reader()()[0]) > 0
    assert len(lazy.decide()) > 0


def _eager_s3(eager_project: Any) -> Any:
    """The S3 settings of the eager project: its `settings()` reads `c_helpers.gp_values` when called, which the `both`
    fixture leaves on the lazy profile."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(c_helpers, "gp_values", _profile("eager"))
        return eager_project.settings()


def _harness() -> Any:
    # T030_COMPARE_TOOL: a scratch copy of the tool (targeted mutation runs never edit the tool in place)
    default = Path(__file__).resolve().parents[2] / "tools" / "bench" / "compare_runs.py"
    path = Path(os.environ.get("T030_COMPARE_TOOL") or default)
    spec = importlib.util.spec_from_file_location("t030_compare_runs_full", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _decision_settings() -> Any:
    dv = rc.values()
    dv["input"]["sources"] = [{"id": rc.SRC, "mode": "folder"}]
    return rc.settings(dv)


def _arms(cr: Any, lazy: LazyRun, eager_project: Any, **kw: Any) -> tuple[Any, Any]:
    """The (eager, lazy) arms of the harness over the two chains, each with the `route` and `decide` readers its
    chain ran under (`cr.ArmB`; the harness composes the same ones from a profile, `compose_arm_b`). `concepts`: the
    S3 settings of each project (the fixture's S5 values carry no `concepts` block)."""
    e, lz = eager_project, lazy.p
    eager_fs = rc._flags(e)  # `rc.s5_values` is the eager profile of the `both` fixture
    eager_concepts = _eager_s3(e)
    assert eager_fs.gpu_pass.schedule_mode == "eager"

    def eager_s4() -> Any:  # LABELLED S4 CURRENCY DOUBLE, as `LazyRun.s4`
        state = e.store.read_state(CLUSTERS_STAGE, rc.S4_SHARD)
        assert state is not None
        return state

    eager_b = cr.ArmB(
        # the harness binds the eager arm's routing too: an eager S6 plans the same shards, with no election hook
        routing=CurrentRoutingReader(
            RoutingReader(e.store, [rc.SRC]),
            e.store,
            lazy.rs,
            StorageInputs(e.store, eager_concepts, rep_hash(eager_fs)),
        ),
        inputs=StorageDecisionInputs(
            e.store, [rc.SRC], eager_concepts, chunk_set=None, rep_stage_hash=rep_hash(eager_fs)
        ),
        settings=_decision_settings(),
        export=rc.export_settings(),
    )
    lazy_b = cr.ArmB(
        routing=CurrentRoutingReader(
            RoutingReader(lz.store, [rc.SRC]), lz.store, lazy.rs, lazy.router_inputs()
        ),
        inputs=lazy.decision_inputs(),
        settings=_decision_settings(),
        export=rc.export_settings(),
    )
    a = cr.Arm(
        "eager",
        e.store,
        _profile("eager")(e.root),
        s4=eager_s4,
        concepts=eager_concepts,
        decide=eager_b,
        **kw,
    )
    b = cr.Arm(
        "lazy", lz.store, _profile("lazy")(lz.root), s4=lazy.s4, concepts=lz.settings(), decide=lazy_b, **kw
    )
    return a, b


def test_item6_arm_b_of_the_b2_harness_on_the_two_chains(both: tuple[LazyRun, Any, Any]) -> None:
    """The B2 harness (`tools/bench/compare_runs.py`) with `arm_b`: routing, decisions, the review queue and the
    manifests of the eager and the lazy chain are equal; unequal routing makes E4 inconclusive, never a pass."""
    lazy, eager_project, _ = both
    lazy.score()
    lazy.route()
    lazy.decide()
    cr = _harness()

    def arms(**kw: Any) -> tuple[Any, Any]:
        return _arms(cr, lazy, eager_project, **kw)

    a, b = arms(run_id=rc.RUN)
    report = cr.compare(a, b, arm_b=True, examples=3)
    checks = report["checks"]
    got = {name: check["result"] for name, check in checks.items()}
    text = json.dumps(checks, indent=1, default=str)
    assert got == {**dict.fromkeys(got, "pass"), "E5b": "fail"}, text
    assert report["verdict"] == {"score_tables": "pass", "decisions": "fail"}  # E5b: no config hash was given
    assert checks["E4a"]["a_keys"] == checks["E4a"]["b_keys"] > 0 and checks["E4c"]["a_keys"] > 0
    assert checks["E4_precondition"]["routing"]["a_keys"] > 0
    # the S7 queue was never asked in this fixture
    assert checks["E4_precondition"]["vlm_calls"]["a_keys"] == 0
    assert checks["E5b"]["a_decisions.parquet_run_id"] == 0 and checks["E5b"]["b_manifest_run_id"] == 0
    assert checks["E5b"]["a_decisions.parquet_config_hash"] == "not_run"
    # another run id than the rows carry: E5b counts every decision row, and the committed manifests are another run's
    a, b = arms(run_id="run-other")
    checks = cr.compare(a, b, arm_b=True, examples=3)["checks"]
    assert checks["E5b"]["result"] == "fail" and checks["E4c"]["result"] == "fail"
    assert checks["E5b"]["a_decisions.parquet_run_id"] == checks["E4a"]["a_keys"] > 0
    assert "built by run 'r1', not 'run-other'" in checks["E5b"]["b_manifest_error"]
    # no `route` and `decide` readers: nothing is read from a listing instead, every arm B check fails
    e, lz = eager_project, lazy.p
    bare = [
        cr.Arm("eager", e.store, _profile("eager")(e.root), s4=a.s4, concepts=_eager_s3(e), run_id=rc.RUN),
        cr.Arm(
            "lazy", lz.store, _profile("lazy")(lz.root), s4=lazy.s4, concepts=lz.settings(), run_id=rc.RUN
        ),
    ]
    report = cr.compare(bare[0], bare[1], arm_b=True, examples=3)
    assert report["verdict"] == {"score_tables": "pass", "decisions": "fail"}
    assert all("no `route` and `decide` readers" in str(report["checks"][n]) for n in cr.ARM_B_CHECKS)
    # unequal routing (IN-MEMORY EDIT of the rows one arm read): the decision checks are inconclusive
    a, b = arms(run_id=rc.RUN)
    b.__dict__["routing_rows"] = b.routing_rows[1:]
    report = cr.compare(a, b, arm_b=True, examples=3)
    assert report["checks"]["E4_precondition"]["result"] == "fail"
    assert report["checks"]["E4_precondition"]["routing"]["only_a"] == 1
    for name in ("E4a", "E4b", "E4c"):
        check = report["checks"][name]
        assert check["result"] == "inconclusive" and check["measured"] == "pass"
    assert report["verdict"]["decisions"] == "inconclusive"


# ---- fix round 1 after code review 1: P3C1, P3C2 (routing bound to the chain), P3C4 (harness provenance) ----------
STALE_ROUTING = "is not committed for the current representatives"


def _singletons(lazy: LazyRun) -> None:
    """LABELLED S4 DOUBLE: every content its own cluster (one representative more than `_merged`)."""
    p = lazy.p
    state = lazy.s4()
    rows = _rows(p.store, CLUSTERS_STAGE, state.shard, CLUSTERS_FILE)
    for row in rows:
        row.update(cluster_id=row["content_id"], cluster_size=1)
    with p.store.shard_writer(CLUSTERS_STAGE, state.shard, state.stage_hash, "sha256:s4-singletons") as w:
        w.write_parquet(CLUSTERS_FILE, pa.Table.from_pylist(rows, schema=CLUSTERS_SCHEMA))
        w.write_parquet(EDGES_FILE, EDGES_SCHEMA.empty_table())


def _recommit(
    store: Any, state: Any, *, stage_hash: str | None = None, input_digest: str | None = None
) -> None:
    """The same file bytes committed again under another stage hash or input digest (a stale state)."""
    with store.shard_writer(
        state.stage, state.shard, stage_hash or state.stage_hash, input_digest or state.input_digest
    ) as w:
        # each file under its name below the attempt folder: an S9 shard holds `<source>/manifest.parquet`
        for f in state.files:
            w.write_bytes(f.key.split(f"/{state.attempt_id}/", 1)[1], store.read_listed(state, f.key))


def test_p3c1_s8_s9_and_the_s8_digest_refuse_a_routing_made_from_an_older_election(
    both: tuple[LazyRun, Any, Any],
) -> None:
    lazy, _, _ = both
    p = lazy.p
    ds = _decision_settings()
    lazy.score()
    # S6 never ran (no calibrator, no index): the currency check cannot pass, S8 is `not_run`, nothing raises
    assert run_decisions(p.store, ds, lazy.decision_inputs(), run_id=rc.RUN).status == "not_run"
    lazy.route()
    before = chain.validate(p.store, lazy.fs, lazy.s4, chain.L5)
    _singletons(lazy)
    run_lazy_election(p.store, lazy.fs, lazy.s4)
    lazy.late()
    run_lazy_flags(p.store, lazy.fs, lazy.s4)
    # L0 to L5 are current: only the routing is older
    now = chain.validate(p.store, lazy.fs, lazy.s4, chain.L5)
    assert (len(before.wanted), len(now.wanted)) == (4, 5)
    # the digest S8, the review export and the apply check bind, and the tables S8 decides on
    for read in (lambda r: r.global_digest(), lambda r: r.routing()):
        with pytest.raises(DecisionNotRun, match=STALE_ROUTING):
            read(lazy.decision_inputs())
    s8 = run_decisions(p.store, ds, lazy.decision_inputs(), run_id=rc.RUN)
    assert s8.status == "not_run" and STALE_ROUTING in s8.detail and "python -m curation route" in s8.detail
    s9 = run_export(p.store, rc.export_settings(), ds, lazy.decision_inputs(), run_id=rc.RUN)
    assert s9.status == "not_run"
    assert not list(p.root.rglob("exports/**/manifest.parquet"))
    lazy.route()
    assert len(lazy.decide()) == 5


def test_p3c2_s7_and_s8_refuse_the_older_index_when_s6_stopped_before_its_index(
    both: tuple[LazyRun, Any, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.decode import DecodeSettings
    from curation.router import run as router_run
    from stage_helpers import profile_values, run_inline

    lazy, _, _ = both
    p = lazy.p
    lazy.score()
    lazy.route()
    old = router_run.plan_routing(p.store, lazy.rs, lazy.router_inputs(), None)
    old_rows = sum(t.num_rows for t in RoutingReader(p.store, [rc.SRC])()[0])
    # the same contents and concepts under new paths and a shard size of 1: every image listing shard changes
    for path in sorted((p.root / "in").rglob("*.jpg")):
        if path.parent.name != "reference":
            path.rename(path.with_name("renamed-" + path.name))
    values = profile_values(p.root, p.root / "in")
    values["runtime"]["shard_size"] = 1
    run_inline(p.store, DecodeSettings.from_values(values))
    plan = FaultPlan(str(p.log_dir))
    c_helpers.run_pass(
        p.store, p.gpu, plan, factory=c_helpers.factory_for(plan), reference_rules=p.settings().rules
    )
    rc.run(p)
    _singletons(lazy)
    run_lazy_election(p.store, lazy.fs, lazy.s4)
    new = router_run.plan_routing(p.store, lazy.rs, lazy.router_inputs(), None)
    assert (len(old.jobs), len(new.jobs)) == (2, 5)
    assert not {j[2] for j in old.jobs} & {j[2] for j in new.jobs}

    def no_index(*args: Any) -> None:
        raise OSError("LABELLED FAULT: the index write fails")

    with monkeypatch.context() as patch:
        patch.setattr(router_run, "write_index", no_index)
        with pytest.raises(OSError, match="LABELLED FAULT"):
            lazy.route()

    def s7() -> tuple[list[pa.Table], str]:
        return CurrentRoutingReader(
            RoutingReader(p.store, [rc.SRC]), p.store, lazy.rs, lazy.router_inputs()
        )()

    # the 5 new shards are committed and pass the guard; the committed index still lists the 2 old ones
    assert len(router_run.routing_current(p.store, lazy.rs, lazy.router_inputs()).shards) == 5
    refusal = r"lists 2 routing shard\(s\) of another S6 run, not the 5 committed"
    with pytest.raises(RouterInputError, match=refusal):
        s7()  # S7 builds no request from the 4 rows of the older index
    with pytest.raises(DecisionNotRun, match=refusal):
        lazy.decision_inputs().routing()
    lazy.route()  # resumes the 5 shards and writes the index
    assert (old_rows, sum(t.num_rows for t in s7()[0])) == (4, 5)
    assert sum(t.num_rows for t in lazy.decision_inputs().routing()) == 5


def test_p3c4_the_harness_fails_a_stale_s3_shard_and_an_eager_s5_made_from_other_inputs(
    both: tuple[LazyRun, Any, Any],
) -> None:
    from curation.concepts import ConceptsStale, open_chain

    lazy, eager, _ = both
    lazy.score()
    cr = _harness()

    def eager_s4() -> Any:  # LABELLED S4 CURRENCY DOUBLE, as `LazyRun.s4`
        return eager.store.read_state(CLUSTERS_STAGE, rc.S4_SHARD)

    def checks() -> tuple[dict[str, Any], str]:
        a = cr.Arm(
            "eager", eager.store, _profile("eager")(eager.root), s4=eager_s4, concepts=_eager_s3(eager)
        )
        b = cr.Arm(
            "lazy", lazy.p.store, _profile("lazy")(lazy.p.root), s4=lazy.s4, concepts=lazy.p.settings()
        )
        report = cr.compare(a, b, arm_b=False, examples=2)
        return report["checks"], report["verdict"]["score_tables"]

    found, verdict = checks()
    assert verdict == "pass", json.dumps(
        {k: v for k, v in found.items() if v["result"] != "pass"}, default=str
    )
    assert found["E5a"]["a"]["s3_score_shards"] == found["E5a"]["b"]["s3_score_shards"] == 2
    assert found["E0"]["tables"][cr.CONCEPT_FILE]["a_keys"] > 0
    # S4: the rows E0 compares are those of the state the S4 currency check returns, never an empty table
    s4_rows = len(_rows(lazy.p.store, CLUSTERS_STAGE, lazy.s4().shard, CLUSTERS_FILE))
    s4_table = found["E0"]["tables"][CLUSTERS_FILE]
    assert s4_table["a_keys"] == s4_table["b_keys"] == s4_rows > 0
    assert found["E5a"]["a"]["rows_with_another_stage_hash"][cr.CONCEPT_FILE] == 0
    # lazy S3: one score shard committed again under a foreign stage hash, table bytes unchanged
    old = open_chain(lazy.p.store, lazy.p.settings(), rc.SRC).scores[0]
    _recommit(lazy.p.store, old, stage_hash="sha256:other-profile")
    with pytest.raises(ConceptsStale):
        open_chain(lazy.p.store, lazy.p.settings(), rc.SRC)
    found, verdict = checks()
    assert verdict == "fail" and found["E5a"]["a"]["result"] == "pass"
    assert found["E0"]["result"] == "fail" and "ConceptsStale" in found["E0"]["error"]
    problems = found["E5a"]["b"]["problems"]
    assert found["E5a"]["b"]["result"] == "fail" and len(problems) == 1, problems
    assert problems[0].startswith(cr.CONCEPT_STAGE)
    # eager S5: the election, then `flags`, committed again under their own stage hash for other inputs
    for stage, shard in ((REP_STAGE, rep_shard_id()), (FLAGS_STAGE, shard_id_for(FLAGS_STAGE, ALL_SHARD))):
        state = eager.store.read_state(stage, shard)
        _recommit(eager.store, state, input_digest="sha256:other-inputs")
        problems = checks()[0]["E5a"]["a"]["problems"]
        assert len(problems) == 1 and "other inputs" in problems[0], problems
        _recommit(eager.store, state)  # the stored digest again, so the next stage is the only stale one


# ---- fix round 2 after re-review 1: P3R1-1 (arm B of the harness reads through the production readers) ----------
def _default_of(field: pa.Field) -> Any:
    """A non-null value of the field's type (the synthetic row below needs no meaning, only the schema)."""
    kind = field.type
    if pa.types.is_string(kind) or pa.types.is_large_string(kind):
        return "synthetic"
    if pa.types.is_boolean(kind):
        return False
    if pa.types.is_integer(kind):
        return 0
    if pa.types.is_floating(kind):
        return 0.5
    if pa.types.is_list(kind) or pa.types.is_large_list(kind):
        return []
    return None


def test_p3r1_1_arm_b_refuses_stale_s6_s8_and_s9_states_and_reads_only_the_configured_chunk_set(
    both: tuple[LazyRun, Any, Any],
) -> None:
    """Re-review 1, finding P3R1-1: the three shapes the harness certified on `8d21440` (a stale S6 shard, a stale S8
    shard, a `vlm_calls` chunk of another set), a stale S9 shard, an altered published manifest and the binding of
    the eager arm's routing."""
    from curation.decision.run import committed_shards
    from curation.export.run import SHARD as EXPORT_SHARD
    from curation.export.run import STAGE as EXPORT_STAGE
    from curation.router.run import routing_current
    from curation.router.tables import STAGE as ROUTER_STAGE
    from curation.vlm.chunk_sets import chunk_shard_id
    from curation.vlm.stage_tables import CALLS_FILE, CALLS_SCHEMA
    from curation.vlm.stage_tables import STAGE as VLM_STAGE

    lazy, eager_project, _ = both
    p = lazy.p
    lazy.score()
    lazy.route()
    lazy.decide()
    cr = _harness()
    ds = _decision_settings()

    def report() -> tuple[dict[str, Any], dict[str, str]]:
        a, b = _arms(cr, lazy, eager_project, run_id=rc.RUN, config_hash=ds.config_hash)
        out = cr.compare(a, b, arm_b=True, examples=2)
        return out["checks"], out["verdict"]

    def results(checks: dict[str, Any]) -> dict[str, str]:
        return {name: checks[name]["result"] for name in cr.ARM_B_CHECKS}

    passing = dict.fromkeys(cr.ARM_B_CHECKS, "pass")
    failing = dict.fromkeys(cr.ARM_B_CHECKS, "fail")
    checks, verdict = report()
    text = json.dumps({k: v for k, v in checks.items() if v["result"] != "pass"}, default=str)
    assert verdict == {"score_tables": "pass", "decisions": "pass"}, text
    routing = checks["E4_precondition"]["routing"]
    assert routing["a_keys"] == routing["b_keys"] == 4
    assert checks["E4a"]["a_keys"] == checks["E4a"]["b_keys"] == 5 and checks["E4c"]["a_keys"] == 5

    # shape 1: the first validated lazy S6 shard committed again, same bytes, for other inputs
    current = routing_current(p.store, lazy.rs, lazy.router_inputs())
    _recommit(
        p.store, p.store.read_state(ROUTER_STAGE, current.shards[0][1]), input_digest="sha256:stale-inputs"
    )
    with pytest.raises(RouterInputError, match=STALE_ROUTING):
        CurrentRoutingReader(RoutingReader(p.store, [rc.SRC]), p.store, lazy.rs, lazy.router_inputs())()
    checks, verdict = report()
    # a refusal fails: it is never inconclusive
    assert verdict == {"score_tables": "pass", "decisions": "fail"}
    error = checks["E4_precondition"]["error"]
    assert "RouterInputError" in error and STALE_ROUTING in error
    assert results(checks) == failing  # S8 reads through the same routing, so E4a to E5b refuse too
    lazy.route()
    lazy.decide()
    checks, verdict = report()
    assert verdict["decisions"] == "pass" and results(checks) == passing

    # shape 2: the first lazy `decisions` shard committed again, same bytes, for other inputs
    shards = committed_shards(p.store, ds, lazy.decision_inputs())
    assert len(shards) == 2
    _recommit(p.store, shards[0][1], input_digest="sha256:stale-inputs")
    with pytest.raises(DecisionNotRun, match="has no current `decisions` shard"):
        committed_shards(p.store, ds, lazy.decision_inputs())
    checks, verdict = report()
    assert verdict == {"score_tables": "pass", "decisions": "fail"}
    assert results(checks) == {**failing, "E4_precondition": "pass"}
    assert "DecisionNotRun" in checks["E4a"]["error"] and "DecisionNotRun" in checks["E4b"]["error"]
    assert "DecisionNotRun" in checks["E5b"]["b_decisions.parquet_error"]
    assert "DecisionNotRun" in checks["E5b"]["b_manifest_error"]
    assert checks["E5b"]["a_decisions.parquet_run_id"] == 0  # the other arm is still counted
    lazy.decide()
    checks, verdict = report()
    assert verdict["decisions"] == "pass" and results(checks) == passing

    # shape 3: one LABELLED SYNTHETIC `vlm_calls` row in chunk 0 of ANOTHER chunk set (no VLM request ran)
    row = {field.name: _default_of(field) for field in CALLS_SCHEMA}
    with p.store.shard_writer(VLM_STAGE, chunk_shard_id("other-set", 0), "sha256:other", "sha256:other") as w:
        w.write_parquet(CALLS_FILE, pa.Table.from_pylist([row], schema=CALLS_SCHEMA))
    assert lazy.decision_inputs().vlm_rows() == []  # S8 reads the unnamed set
    checks, verdict = report()
    assert verdict["decisions"] == "pass" and results(checks) == passing
    calls = checks["E4_precondition"]["vlm_calls"]
    assert calls["a_keys"] == calls["b_keys"] == 0

    # S9: the committed export shard made again for other inputs, then an altered published manifest
    export = p.store.read_state(EXPORT_STAGE, EXPORT_SHARD)
    _recommit(p.store, export, input_digest="sha256:stale-inputs")
    checks, verdict = report()
    assert results(checks) == {**passing, "E4c": "fail", "E5b": "fail"} and verdict["decisions"] == "fail"
    assert "no S9 shard is committed for the current decisions" in checks["E4c"]["error"]
    assert checks["E5b"]["b_decisions.parquet_run_id"] == 0
    lazy.decide()
    checks, verdict = report()
    assert verdict["decisions"] == "pass" and results(checks) == passing
    latest = json.loads(p.store.backend.read("exports/latest.json"))
    published_report = p.root / "data" / latest["report"]
    report_bytes = published_report.read_bytes()
    published_report.write_bytes(report_bytes[:-1] + bytes([report_bytes[-1] ^ 1]))
    checks, verdict = report()
    assert checks["E4c"]["result"] == "fail" and verdict["decisions"] == "fail"
    published_report.write_bytes(report_bytes)
    assert report()[1]["decisions"] == "pass"
    manifest = p.root / "data" / "exports" / rc.RUN / rc.SRC / "manifest.parquet"
    data = manifest.read_bytes()
    manifest.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))  # same size, one bit changed in place
    checks, verdict = report()
    assert results(checks) == {**passing, "E4c": "fail", "E5b": "fail"}
    assert "is not the manifest the committed S9 shard lists" in checks["E4c"]["error"]
    manifest.write_bytes(data)
    assert report()[1]["decisions"] == "pass"
    # the S9 shard committed again for the SAME inputs (another attempt): `latest.json` still publishes the older one
    _recommit(p.store, p.store.read_state(EXPORT_STAGE, EXPORT_SHARD))
    checks, verdict = report()
    assert results(checks) == {**passing, "E4c": "fail", "E5b": "fail"}
    assert "does not publish the committed S9 shard" in checks["E4c"]["error"]
    lazy.decide()  # S9 resumes on the new attempt and publishes it again
    assert report()[1]["decisions"] == "pass"

    # the eager arm's routing is bound too: its first routing shard committed again for other inputs is refused by
    # the currency check (an unbound eager reader would name the index entry instead)
    a, _ = _arms(cr, lazy, eager_project, run_id=rc.RUN)
    e = eager_project
    first = routing_current(e.store, lazy.rs, a.decide.routing._inputs).shards[0][1]
    _recommit(e.store, e.store.read_state(ROUTER_STAGE, first), input_digest="sha256:stale-inputs")
    with pytest.raises(RouterInputError, match=STALE_ROUTING):
        _ = a.routing_rows
    checks, verdict = report()
    assert verdict["decisions"] == "fail" and STALE_ROUTING in checks["E4_precondition"]["error"]
