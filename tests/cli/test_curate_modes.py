"""`python -m curation <mode>` on a fixture project: composition, refusal by mode, `not_run`, failure, resume, concurrency. The
stage run functions are labelled doubles (`cli_doubles`); the profile loader, the stage settings and the storage layer are real."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from cli_doubles import Calls, make_runners
from cli_helpers import write_child, write_ready
from curation.cli import main
from curation.decision import DecisionNotRun, DecisionSettings
from curation.review import ReviewSettings


def run(
    root: Path,
    mode: str,
    profile: Path,
    calls: Calls,
    capsys: pytest.CaptureFixture[str],
    run_id: str = "run-1",
    over: dict[str, Callable[..., Any]] | None = None,
) -> tuple[int, str, str]:
    argv = [mode, "--profile", str(profile), "--project-root", str(root), "--run-id", run_id]
    code = main(argv, runners=make_runners(calls, **(over or {})))
    cap = capsys.readouterr()
    return code, cap.out, cap.err


# ---- score ------------------------------------------------------------------------------------------------------------
def test_score_runs_s0_to_s5_and_shows_unfitted_dedup_as_not_run(
    smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    code, out, err = run(root, "score", smoke, calls, capsys)
    assert err == ""
    assert sorted(calls.names()) == sorted(["decode", "gpu_pass", "concepts", "dedup", "flags"])
    assert (
        calls.names()[:2] == ["decode", "gpu_pass"] and calls.names()[-1] == "flags"
    )  # S5 after S4, S2 after S0/S1
    assert "S4 clusters: not_run: thresholds unfitted" in out
    assert "S5 dedup_rep: not_run: the S4 clusters phase has not committed" in out
    assert (
        "S5 flags: done" in out and "blur not_run: fit_from_gt threshold" in out
    )  # a filter without a fitted value
    assert code == 4 and "curate score: exit 4" in out  # `not_run` is neither success nor failure


def test_score_passes_each_stage_its_own_settings_and_the_run_id(
    smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    run(root, "score", smoke, calls, capsys, run_id="my-run")
    store, settings = calls.args_of("decode")
    assert (
        settings.shard_size == 200 and settings.cpu_workers >= 1
    )  # the dev example's value, read by the stage's own loader
    gpu_kwargs = next(k for n, _, k in calls.log if n == "gpu_pass")
    # T-REFINFO B3: S2 gets the profile's folder-mode rules (the reference jobs) next to the run id
    assert gpu_kwargs["run_id"] == "my-run"
    assert gpu_kwargs["reference_rules"].folder_mode.reference.enabled is True
    assert next(k for n, _, k in calls.log if n == "concepts") == {"run_id": "my-run"}
    assert store.project_root == root.resolve()


def test_score_resume_reports_every_stage_as_resumed(
    smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls(resumed=True)
    code, out, _ = run(root, "score", smoke, calls, capsys)
    for line in (
        "S0/S1 decode: resumed",
        "S2 gpu_pass: resumed",
        "S3 concepts: resumed",
        "S4 center: resumed",
        "S5 flags: resumed",
    ):
        assert line in out
    assert "done" not in out.replace("not_run", "")  # nothing is claimed as redone
    assert code == 4  # the unfitted clusters phase is still `not_run`


def test_a_filter_that_could_not_run_makes_a_finished_stage_exit_four(
    smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from curation.dedup.run import DedupSummary
    from curation.dedup.run import PhaseResult as DedupPhase
    from curation.flags.run import PhaseResult as FlagsPhase
    from curation.flags.run import S5Summary

    over = {
        "dedup": lambda *a, **k: DedupSummary([DedupPhase("clusters", "done")]),
        "flags": lambda *a, **k: S5Summary(
            [FlagsPhase("flags", "done", lines=("blur not_run: no fitted threshold",), counts={"not_run": 1})]
        ),
    }
    code, out, _ = run(root, "score", smoke, Calls(), capsys, over=over)
    assert "S5 flags: done" in out and "blur not_run: no fitted threshold" in out
    assert code == 4  # the stage finished, but a filter inside it did not run: not a success


def test_score_exit_zero_when_nothing_is_not_run(
    smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from curation.dedup.run import DedupSummary
    from curation.dedup.run import PhaseResult as DedupPhase
    from curation.flags.run import PhaseResult as FlagsPhase
    from curation.flags.run import S5Summary

    calls = Calls()
    over = {
        "dedup": lambda *a, **k: DedupSummary([DedupPhase("clusters", "done")]),
        "flags": lambda *a, **k: S5Summary([FlagsPhase("flags", "done", counts={"not_run": 0})]),
    }
    code, out, _ = run(root, "score", smoke, calls, capsys, over=over)
    assert code == 0 and "every stage done or resumed" in out


def test_score_refuses_its_own_sentinel_and_names_the_key(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = write_child(root, {"dedup.candidate_search.k": "fit_from_bench"})
    calls = Calls()
    code, out, err = run(root, "score", profile, calls, capsys)
    assert code == 1 and "dedup.candidate_search.k" in err and "S4" in err
    assert calls.log == [] and not (root / "data").exists()  # nothing ran and no data root was created


@pytest.mark.parametrize(
    ("mode", "keys"),
    [
        ("route", ["router.calibrator.kind", "router.candidate_p_min"]),
        ("decide", ["filters.blur.threshold", "integrity.min_side_px", "decision.vlm_absent_p_max"]),
        # its own keys (`RX`) and the S8 keys of `decide`, which `DecisionSettings` reads for it
        (
            "review-export",
            ["review.batch_size", "review.cross_family_check_fraction", "filters.blur.threshold"],
        ),
        ("review-import", ["filters.blur.threshold"]),
    ],
)
def test_later_modes_refuse_the_smoke_profile_naming_their_sentinel_keys(
    mode: str, keys: list[str], smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    code, _, err = run(root, mode, smoke, calls, capsys)
    assert code == 1 and calls.log == []
    for key in keys:
        assert key in err
    if mode in ("route", "decide"):
        for key in ("router.present_p_min", "router.absent_p_max", "router.absent_proto_cos_max"):
            assert key not in err


def test_a_mode_does_not_refuse_sentinels_of_keys_it_does_not_read(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # the smoke profile holds `router.*` and `filters.*` sentinels: `score` reads neither (those thresholds are tolerated)
    smoke = write_child(root, {})
    calls = Calls()
    code, out, err = run(root, "score", smoke, calls, capsys)
    assert "router.present_p_min" not in err and code in (0, 4)
    # `review-import` reads the S8 keys, not the contact-sheet keys: a sentinel there does not refuse it
    ready = write_child(root, {"review.batch_size": "fit_from_pilot"}, "r2.yaml")
    code, _, err = run(root, "review-import", ready, Calls(), capsys)
    assert "review.batch_size" not in err


# ---- route, decide, review (profile with every value: the state after `fit`) --------------------------------------------
def test_route_runs_s6_then_s7_with_the_stages_own_settings(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    code, out, err = run(root, "route", ready, calls, capsys)
    assert err == "" and calls.names() == ["router", "adjudication"]
    assert "S6 router: done" in out and "warning: relations_absent" in out and "S7 vlm: done" in out
    assert code == 0


def test_route_s7_stop_is_not_run_with_its_reason(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from curation.vlm.stage import ChunkResult, StageSummary

    over = {
        "adjudication": lambda *a, **k: StageSummary(
            "h", [ChunkResult("vlm/0", "done", 2)], 9, "call budget spent", 3, {}, 2
        )
    }
    code, out, _ = run(root, "route", ready, Calls(), capsys, over=over)
    assert "S7 vlm: not_run: stopped: call budget spent; 3 chunk(s) not run" in out and code == 4


def test_decide_runs_s8_then_s9_and_not_run_keeps_its_reason(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from curation.decision.run import DecideSummary
    from curation.export.run import ExportSummary

    calls = Calls()
    code, out, _ = run(root, "decide", ready, calls, capsys)
    assert calls.names() == ["decisions", "export"] and code == 0 and "S9 export: done" in out
    over = {
        "decisions": lambda *a, **k: DecideSummary("not_run", "the `flags` stage has not committed"),
        "export": lambda *a, **k: ExportSummary("not_run", "no current `decisions` shard"),
    }
    code, out, _ = run(root, "decide", ready, Calls(), capsys, over=over)
    assert (
        "S8 decisions: not_run: the `flags` stage has not committed" in out
        and "S9 export: not_run" in out
        and code == 4
    )


def test_review_export_and_import_call_the_existing_functions_with_their_settings(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    code, out, _ = run(root, "review-export", ready, calls, capsys, run_id="rv")
    assert code == 0 and "1 batch file(s) written, 5 item(s) sent" in out
    store, dsettings, rsettings, inputs, run_id = calls.args_of("review_export")
    assert (
        isinstance(dsettings, DecisionSettings) and isinstance(rsettings, ReviewSettings) and run_id == "rv"
    )
    calls = Calls()
    code, out, _ = run(root, "review-import", ready, calls, capsys, run_id="rv")
    assert code == 0 and "review-import: done: 1 verdict file(s), 5 row(s), 5 new or changed" in out
    assert calls.args_of("review_import")[-1] == "rv"


def test_review_export_without_current_decisions_is_not_run(
    ready: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls(
        raises={
            "review_export": DecisionNotRun(
                "decode shard s0 has no current `decisions` shard: run `decide` first"
            )
        }
    )
    code, out, _ = run(root, "review-export", ready, calls, capsys)
    assert "review-export: not_run: decode shard s0 has no current `decisions` shard" in out and code == 4


# ---- failure ------------------------------------------------------------------------------------------------------------
def test_a_failed_stage_skips_what_needs_it_and_beats_not_run(
    smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls(raises={"gpu_pass": RuntimeError("worker died\nsecond line")})
    code, out, _ = run(root, "score", smoke, calls, capsys)
    assert calls.names() == ["decode", "gpu_pass"]  # S3, S4, S5 never started
    assert "S2 gpu_pass: failed: RuntimeError: worker died" in out and "second line" not in out
    assert (
        "S3 concepts: skipped: S2 gpu_pass did not finish" in out
        and "S5 flags: skipped: S4 dedup did not finish" in out
    )
    assert code == 3


def test_s3_failure_does_not_stop_the_stages_that_do_not_read_it(
    smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls(raises={"concepts": RuntimeError("1 task(s) failed")})
    code, out, _ = run(root, "score", smoke, calls, capsys)
    assert {"dedup", "flags"} <= set(calls.names())
    assert "S3 concepts: failed" in out and "S5 flags: done" in out and code == 3


def test_the_store_is_closed_after_a_failure_and_a_close_error_is_reported(
    smoke: Path, root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.storage import Storage

    closed: list[str] = []
    real_close = Storage.close

    def close(self: Storage, run_id: str | None = None) -> None:
        closed.append(str(run_id))
        real_close(self, run_id)
        raise OSError("disk went away")

    monkeypatch.setattr(Storage, "close", close)
    calls = Calls(raises={"decode": RuntimeError("boom")})
    code, out, _ = run(root, "score", smoke, calls, capsys)
    assert closed == ["run-1"]
    assert (
        "S0/S1 decode: failed" in out
        and "storage close: failed: OSError: disk went away" in out
        and code == 3
    )


def test_a_settings_refusal_before_any_data_names_the_key(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # `vlm.budget_calls.main` holds the sentinel `ask_user`, which S7 reads: the profile loader accepts it at `route` only if
    # the user answered; with the budget unanswered S7's own settings refuse, and no data root is created
    profile = write_ready(root, {"vlm.budget_calls.main": "ask_user"}, "nobudget.yaml")
    calls = Calls()
    code, _, err = run(root, "route", profile, calls, capsys)
    assert code == 1 and "vlm.budget_calls" in err and calls.log == [] and not (root / "data").exists()


# ---- concurrency ------------------------------------------------------------------------------------------------------
def _gate_doubles(calls: Calls, gate: threading.Barrier | None, overlap: list[int]) -> dict[str, Any]:
    from curation.concepts.run import ConceptsReport
    from curation.dedup.run import DedupSummary
    from curation.dedup.run import PhaseResult as DedupPhase

    inside = [0]
    lock = threading.Lock()

    def enter(name: str, result: Any) -> Any:
        def fn(*a: Any, **k: Any) -> Any:
            calls.hit(name, a, k)
            with lock:
                inside[0] += 1
                overlap.append(inside[0])
            if gate is not None:
                gate.wait(
                    timeout=10
                )  # both stages must be in flight at once, or the barrier breaks and the stage fails
            else:
                time.sleep(
                    0.2
                )  # long enough that a concurrent neighbour would be seen inside at the same time
            with lock:
                inside[0] -= 1
            return result

        return fn

    return {
        "concepts": enter("concepts", ConceptsReport()),
        "dedup": enter("dedup", DedupSummary([DedupPhase("clusters", "done")])),
    }


def test_s3_and_s4_run_together_when_parallel_stages_is_true(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = write_child(root, {"runtime.parallel_stages": True})
    overlap: list[int] = []
    calls = Calls()
    code, out, _ = run(
        root, "score", profile, calls, capsys, over=_gate_doubles(calls, threading.Barrier(2), overlap)
    )
    assert max(overlap) == 2 and "failed" not in out  # a barrier timeout would have made a stage fail
    assert code in (0, 4)


def test_s3_and_s4_run_one_after_the_other_when_parallel_stages_is_false(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = write_child(root, {"runtime.parallel_stages": False})
    overlap: list[int] = []
    calls = Calls()
    code, out, _ = run(root, "score", profile, calls, capsys, over=_gate_doubles(calls, None, overlap))
    assert max(overlap) == 1 and "failed" not in out and code in (0, 4)


# ---- the command line -------------------------------------------------------------------------------------------------
def test_command_line_refusals(smoke: Path, root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ok = ["--profile", str(smoke), "--project-root", str(root), "--run-id", "r"]
    with pytest.raises(SystemExit) as unknown:
        main(["frobnicate", *ok])
    assert unknown.value.code == 2
    with pytest.raises(SystemExit) as no_run_id:
        main(["score", "--profile", str(smoke), "--project-root", str(root)])
    assert no_run_id.value.code == 2
    capsys.readouterr()
    assert main(["apply", *ok]) == 2  # a separate script, never a mode
    assert "apply script" in capsys.readouterr().err
    assert (
        main(["score", "--profile", str(root / "missing.yaml"), "--project-root", str(root), "--run-id", "r"])
        == 1
    )
    assert "cannot read the profile file" in capsys.readouterr().err
    assert (
        main(["score", "--profile", str(smoke), "--project-root", str(root / "no-such-dir"), "--run-id", "r"])
        == 1
    )
    capsys.readouterr()
    with pytest.raises(
        SystemExit
    ) as bad_id:  # T-FUP3: a run id a stage would refuse is refused at argument time (exit 2)
        main(
            ["score", "--profile", str(smoke), "--project-root", str(root), "--run-id", "../escape"],
            runners=make_runners(Calls()),
        )
    assert bad_id.value.code == 2
    assert "--run-id" in capsys.readouterr().err


@pytest.mark.parametrize(("fit_code", "expected"), [(0, 0), (2, 1)])
def test_fit_is_passed_through_to_the_existing_entry(
    fit_code: int, expected: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []

    def fit_main(argv: list[str] | None = None) -> int:  # LABELLED DOUBLE of curation.fit.__main__.main
        seen.append(list(argv or []))
        return fit_code

    monkeypatch.setattr("curation.fit.__main__.main", fit_main)
    assert main(["fit", "--profile", "p.yaml", "--run-id", "x", "--scenario", "s1"]) == expected
    assert seen == [["--profile", "p.yaml", "--run-id", "x", "--scenario", "s1"]]
