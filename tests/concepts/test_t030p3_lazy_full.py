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
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
import test_rootfree_chain as rc

import c_helpers
from curation.decision import run_decisions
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
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> tuple[LazyRun, Any, Any]:
    """(the lazy run after S9 with its manifest, the eager project, the eager chain) on the same tree."""
    monkeypatch.setattr(rc, "_singletons", _merged)
    base = tmp_path_factory.mktemp("c")
    monkeypatch.setattr(c_helpers, "gp_values", _profile("eager"))
    monkeypatch.setattr(rc, "s5_values", _profile("eager"))
    (base / "e").mkdir()
    eager_project = c_helpers.build_project(base / "e", rc._nested())
    eager = rc._chain(eager_project)
    monkeypatch.setattr(c_helpers, "gp_values", _profile("lazy"))
    (base / "l").mkdir()
    lazy = LazyRun(c_helpers.build_project(base / "l", rc._nested()))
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


def _harness() -> Any:
    path = Path(__file__).resolve().parents[2] / "tools" / "bench" / "compare_runs.py"
    spec = importlib.util.spec_from_file_location("t030_compare_runs_full", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_item6_arm_b_of_the_b2_harness_on_the_two_chains(both: tuple[LazyRun, Any, Any]) -> None:
    """The B2 harness (`tools/bench/compare_runs.py`) with `arm_b`: routing, decisions, the review queue and the
    manifests of the eager and the lazy chain are equal; unequal routing makes E4 inconclusive, never a pass."""
    lazy, eager_project, _ = both
    lazy.score()
    lazy.route()
    lazy.decide()
    cr = _harness()

    def eager_s4() -> Any:  # LABELLED S4 CURRENCY DOUBLE, as `LazyRun.s4`
        state = eager_project.store.read_state(CLUSTERS_STAGE, rc.S4_SHARD)
        assert state is not None
        return state

    def arms(**kw: Any) -> tuple[Any, Any]:
        a = cr.Arm("eager", eager_project.store, _profile("eager")(eager_project.root), s4=eager_s4, **kw)
        return a, cr.Arm("lazy", lazy.p.store, _profile("lazy")(lazy.p.root), s4=lazy.s4, **kw)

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
    # another run id than the rows carry: E5b counts every decision row, and no manifest is found for E4c
    a, b = arms(run_id="run-other")
    checks = cr.compare(a, b, arm_b=True, examples=3)["checks"]
    assert checks["E5b"]["result"] == "fail" and checks["E4c"]["result"] == "fail"
    # unequal routing (IN-MEMORY EDIT of the rows one arm read): the decision checks are inconclusive
    a, b = arms(run_id=rc.RUN)
    real = b.stage_rows
    b.stage_rows = lambda stage, name: real(stage, name)[1:] if name == cr.ROUTING_FILE else real(stage, name)
    report = cr.compare(a, b, arm_b=True, examples=3)
    assert report["checks"]["E4_precondition"]["result"] == "fail"
    assert report["checks"]["E4_precondition"]["routing"]["only_a"] == 1
    for name in ("E4a", "E4b", "E4c"):
        check = report["checks"][name]
        assert check["result"] == "inconclusive" and check["measured"] == "pass"
    assert report["verdict"]["decisions"] == "inconclusive"
