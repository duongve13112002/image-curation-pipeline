"""T-030 Part 3, step (c): what the composition root builds under `gpu_pass.schedule.mode: lazy` (R3, R5, R7, R13) and
the experiment entry that refuses it (R17). The stage functions are the LABELLED doubles of `cli_doubles`; the eager
chain is asserted unchanged next to the lazy one."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest

from cli_doubles import Calls, make_runners
from cli_helpers import write_ready
from curation.cli import compose, main
from curation.flags import chain
from curation.flags.tables import FLAGS_STAGE, REP_STAGE
from curation.gpu_pass.plan import LATE_STAGE
from curation.profile import load_profile
from curation.router.run import CurrentRoutingReader, RoutingReader

LAZY = {"gpu_pass.schedule.mode": "lazy"}


class _NoState:
    """LABELLED test double: a store with no committed state. T-AF-09 (F-055): composing the S8 reader asks whether a
    concept-tree pairs shard is committed, so a bare `object()` no longer stands in for the store."""

    def read_state(self, stage: str, shard: str) -> None:
        return None


@pytest.fixture
def lazy(root: Path) -> Path:
    return write_ready(root, LAZY, "lazy.yaml")


def _steps(profile: Path, root: Path) -> dict[str, compose.Step]:
    config = load_profile(profile, project_root=root)
    built = compose._score(config, root, "run-1", compose.default_runners())(object())
    return {s.name: s for s in built}


def test_r13_the_eager_score_chain_is_unchanged_and_the_lazy_one_splits_s5(
    root: Path, ready: Path, lazy: Path
) -> None:
    eager_steps, lazy_steps = _steps(ready, root), _steps(lazy, root)
    head = ["S0/S1 decode", "S2 gpu_pass", "S3 concepts", "S4 dedup"]
    assert [n for n in eager_steps if n != compose.CONTEXT_STEP] == [*head, "S5 flags"]
    assert eager_steps["S5 flags"].needs == ("S4 dedup",)
    assert eager_steps["S5 flags"].stages == (FLAGS_STAGE, REP_STAGE)
    assert [n for n in lazy_steps if n != compose.CONTEXT_STEP] == [
        *head,
        "S5 election",
        "S2 gpu_pass_late",
        "S5 flags",
    ]
    assert (compose.ELECTION_STEP, compose.LATE_STEP) == ("S5 election", "S2 gpu_pass_late")
    assert chain.LINK_STEPS[chain.L3] == compose.ELECTION_STEP
    assert chain.LINK_STEPS[chain.L4] == compose.LATE_STEP
    got = {n: (s.needs, s.stages) for n, s in lazy_steps.items()}
    assert got["S5 election"] == (("S4 dedup",), (REP_STAGE,))
    assert got["S2 gpu_pass_late"] == (("S5 election", "S3 concepts"), (LATE_STAGE,))
    assert got["S5 flags"] == (("S2 gpu_pass_late",), (FLAGS_STAGE,))
    for name in head:  # the steps before S5 are the same in both modes
        assert (lazy_steps[name].needs, lazy_steps[name].stages) == (
            eager_steps[name].needs,
            eager_steps[name].stages,
        )


def test_the_default_runners_carry_the_three_lazy_stage_functions() -> None:
    from curation.flags import run_lazy_election, run_lazy_flags
    from curation.gpu_pass.run import run_late_pass

    r = compose.default_runners()
    assert (r.election, r.gpu_pass_late, r.lazy_flags) == (run_lazy_election, run_late_pass, run_lazy_flags)


def test_r3_a_lazy_score_refuses_the_late_pass_before_its_runner_while_the_election_is_not_current(
    root: Path, lazy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()

    def double(name: str) -> Any:
        def run(*a: Any, **k: Any) -> Any:
            calls.hit(name, a, k)
            from curation.flags.run import PhaseResult

            return PhaseResult("dedup_rep" if name == "election" else "flags", "done")

        return run

    runners = make_runners(
        calls,
        election=double("election"),
        gpu_pass_late=double("gpu_pass_late"),
        lazy_flags=double("lazy_flags"),
    )
    argv = ["score", "--profile", str(lazy), "--project-root", str(root), "--run-id", "run-1"]
    code = main(argv, runners=runners)
    out = capsys.readouterr().out
    names = [name for name, _, _ in calls.log]
    # the doubles commit nothing, so the chain has no early shard: the late step fails on the chain check, its runner
    # (the model loads) is never called, and `flags`, which needs it, is skipped
    assert "election" in names and "gpu_pass_late" not in names and "lazy_flags" not in names
    assert "flags" not in names  # the eager S5 runner is not part of a lazy chain
    assert code != 0 and "S2 gpu_pass_late" in out and "L0 the early S2 shards" in out


def test_r4_r5_route_hands_s6_the_election_hook_and_s7_the_routing_check_only_under_lazy(
    root: Path, ready: Path, lazy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def built(profile: Path) -> tuple[Any, Any]:
        calls = Calls()
        argv = ["route", "--profile", str(profile), "--project-root", str(root), "--run-id", "run-1"]
        main(argv, runners=make_runners(calls))
        capsys.readouterr()
        s7_inputs = calls.args_of("adjudication")[2]
        readers = [v for v in vars(s7_inputs).values() if isinstance(v, RoutingReader | CurrentRoutingReader)]
        assert len(readers) == 1
        return calls.args_of("router")[2], readers[0]

    s6, s7 = built(ready)
    # T-AF-09 (F-062): eager S6 also checks S5 freshness before reading `dedup_rep`, through a plain function (no
    # chain hook); S7 keeps the plain routing reader
    assert s6._election is not None and not hasattr(s6._election, "__self__")
    assert isinstance(s7, RoutingReader)
    s6, s7 = built(lazy)
    assert s6._election is not None and s6._election.__self__.__class__ is chain.Hooks
    assert isinstance(s7, CurrentRoutingReader) and s7._inputs is s6


def test_r6_r7_the_decision_reader_of_decide_review_and_apply_gets_the_hook_only_under_lazy(
    root: Path, ready: Path, lazy: Path
) -> None:
    def reader(profile: Path) -> Any:
        config = load_profile(profile, project_root=root)
        ds, concepts = compose._decision_parts(config)
        return compose.decision_inputs(_NoState(), config, ds, concepts)

    eager = reader(ready)
    assert eager._lazy is None and isinstance(eager._routing, RoutingReader)
    assert compose.lazy_hooks(object(), load_profile(ready, project_root=root)) is None
    bound = reader(lazy)
    hook = bound._lazy
    assert hook is not None and hook.__func__ is chain.Hooks.decided
    # fix round 1 (P3C1): S8 reads the routing through the reader S7 uses, over S6 inputs with the election hook
    routing = bound._routing
    assert isinstance(routing, CurrentRoutingReader) and isinstance(routing._reader, RoutingReader)
    assert routing._reader.source_ids == tuple(bound.source_ids)
    s6_inputs: Any = routing._inputs
    assert s6_inputs._election.__self__.__class__ is chain.Hooks


def test_the_timing_schedule_is_the_mode_of_the_profile_and_not_verified_on_a_root_with_no_s2_shard(
    root: Path, ready: Path, lazy: Path
) -> None:
    from curation.storage import Storage, StorageSettings

    main_mod = importlib.import_module("curation.cli.main")
    for profile, mode in ((ready, "eager"), (lazy, "lazy")):
        config = load_profile(profile, project_root=root)
        store = Storage.open(StorageSettings.from_config(config), root, "run-1")
        try:
            got = main_mod._schedule(store, config)
        finally:
            store.close("run-1")
        assert (got.mode, got.verified) == (mode, False) and got.why != ""


def test_r17_the_e2elarge_score_export_refuses_a_lazy_profile_and_names_the_key(
    root: Path, lazy: Path
) -> None:
    run_score = importlib.import_module("experiments.e2elarge.run_score")
    spec_error = importlib.import_module("experiments.e2elarge.spec").SpecError
    with pytest.raises(spec_error, match="gpu_pass.schedule.mode is 'lazy'"):
        run_score.refuse_lazy(load_profile(lazy, project_root=root).values)
    ready = write_ready(root)
    run_score.refuse_lazy(load_profile(ready, project_root=root).values)  # eager: accepted
    with pytest.raises(spec_error, match="gpu_pass.schedule.mode"):
        run_score.export_run(lazy, root, None, root / "out.json", "run-1")
    assert not (root / "out.json").exists()


def test_p3r1_1_the_b2_harness_composes_the_readers_of_route_and_decide_with_a_bound_routing_in_both_modes(
    root: Path, ready: Path, lazy: Path
) -> None:
    """Fix round 2 (re-review 1, P3R1-1): `tools/bench/compare_runs.py` reads S6 to S9 through the readers the
    commands compose; the routing reader is bound to the current S6 plan under eager too (harness evidence only:
    the eager S8 reader stays the plain one)."""
    import importlib.util
    import os
    import sys

    from curation.export import ExportSettings

    default = Path(__file__).resolve().parents[2] / "tools" / "bench" / "compare_runs.py"
    spec = importlib.util.spec_from_file_location(
        "t030_compare_runs_compose", Path(os.environ.get("T030_COMPARE_TOOL") or default)
    )
    assert spec is not None and spec.loader is not None
    cr = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = cr
    spec.loader.exec_module(cr)
    store: Any = _NoState()
    for profile, lazy_mode in ((ready, False), (lazy, True)):
        config = load_profile(profile, project_root=root)
        ds, concepts = compose.decision_parts(config)
        arm_b = cr.compose_arm_b(store, config, root)
        routing = arm_b.routing
        assert isinstance(routing, CurrentRoutingReader) and routing._store is store
        assert routing._reader.source_ids == tuple(concepts.gpu.source_ids)
        s6_inputs: Any = routing._inputs
        assert (s6_inputs._election is not None) is lazy_mode
        assert arm_b.inputs.chunk_set == ds.chunk_set and arm_b.inputs.store is store
        assert isinstance(arm_b.inputs._routing, CurrentRoutingReader if lazy_mode else RoutingReader)
        assert arm_b.settings.stage_hash == ds.stage_hash
        assert arm_b.export.stage_hash == ExportSettings.from_config(config, root).stage_hash
        assert callable(arm_b.adopted)
