"""T-FUP3 (R-040, R-031): the run summary shows committed rows and the seconds of this invocation per stage; a Ctrl-C ends the
run with every outcome so far and a non-zero exit; a run id a stage would refuse is refused at argument time. Stage run
functions are the labelled doubles of `cli_doubles.py`; the storage is the real one."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from hypothesis import given
from hypothesis import strategies as st

import curation.cli.compose as compose
from cli_doubles import Calls, make_runners
from cli_helpers import write_child
from curation.cli import main
from curation.cli import outcome as oc
from curation.cli import rows as rows_mod
from curation.cli.main import _parser
from curation.decision.errors import DecisionInputError
from curation.profile import load_profile
from curation.review.export import review_prefix
from curation.storage import Storage, StorageSettings
from curation.storage.keys import validate_component


def argv(root: Path, profile: Path, mode: str = "score") -> list[str]:
    return [mode, "--profile", str(profile), "--project-root", str(root), "--run-id", "r1"]


def _store(root: Path, profile: Path) -> Storage:
    config = load_profile(profile, project_root=root)
    return Storage.open(StorageSettings.from_config(config), root, "seed")


# ---- rows and elapsed time ----------------------------------------------------------------------------------------------
def test_the_summary_shows_committed_rows_and_the_elapsed_time_of_each_stage(
    root: Path, smoke: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = _store(root, smoke)
    try:
        for shard, n in (("s0", 3), ("s1", 4)):  # two committed decode shards of 3 and 4 rows
            with store.shard_writer("decode", shard, "h", "d") as w:
                w.write_parquet("t.parquet", pa.table({"x": list(range(n))}))
    finally:
        store.close()
    code = main(argv(root, smoke), runners=make_runners(Calls()))
    out = capsys.readouterr().out
    decode = out.split("S2 gpu_pass")[0]
    assert "committed rows 7 in 2 Parquet file(s) of 2 shard(s)" in decode
    assert "elapsed this invocation" in decode and " s" in decode
    assert (
        "committed rows 0 in 0 Parquet file(s) of 0 shard(s)" in out.split("S2 gpu_pass")[1]
    )  # no gpu_pass shard
    assert code in (0, 4)


def test_reference_shards_of_s2_are_counted_apart(
    root: Path, smoke: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-REFINFO B3 review (Gemini P3): S2 reference shards share the `gpu_pass` stage with the image shards; the S2
    line counts them apart. `reference_shards` is replaced by a TEST DOUBLE naming shard `r0` (its real source, the
    decode reference index, is covered by the S0 tests)."""
    store = _store(root, smoke)
    try:
        for shard, n in (("s0", 3), ("r0", 2)):
            with store.shard_writer("gpu_pass", shard, "h", "d") as w:
                w.write_parquet("t.parquet", pa.table({"x": list(range(n))}))
        monkeypatch.setattr(rows_mod, "reference_shards", lambda st, ids: frozenset({"r0"}))
        line = rows_mod.describe(store, ("gpu_pass",), ("main",))
        assert line == (
            "committed rows 3 in 1 Parquet file(s) of 1 shard(s); "
            "reference images: committed rows 2 in 1 Parquet file(s) of 1 shard(s)"
        )
        everything = rows_mod.describe(store, ("gpu_pass",))
        assert everything == "committed rows 5 in 2 Parquet file(s) of 2 shard(s)"
        monkeypatch.undo()
        # the real one: no reference index here
        assert rows_mod.reference_shards(store, ("main",)) == frozenset()
    finally:
        store.close()


def test_a_stage_with_several_phases_labels_the_line_with_all_phases(
    root: Path, smoke: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(argv(root, smoke), runners=make_runners(Calls()))
    assert "(S4 dedup, all phases) committed rows" in capsys.readouterr().out


def test_a_stage_that_never_started_has_neither_rows_nor_time(
    root: Path, smoke: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls(raises={"decode": RuntimeError("boom")})
    assert main(argv(root, smoke), runners=make_runners(calls)) == 3
    out = capsys.readouterr().out
    skipped = out.split("S2 gpu_pass: skipped")[1].split("S3 concepts")[0]
    assert "elapsed" not in skipped and "committed rows" not in skipped


def test_unreadable_rows_are_reported_unavailable_never_zero(
    root: Path, smoke: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*a: Any, **k: Any) -> Any:  # TEST DOUBLE: a footer that cannot be read
        raise OSError("footer unreadable")

    monkeypatch.setattr(rows_mod, "committed_rows", broken)
    code = main(argv(root, smoke), runners=make_runners(Calls()))
    out = capsys.readouterr().out
    assert "committed rows unavailable (OSError: footer unreadable)" in out
    assert code in (0, 4)  # a summary line never fails the run


def test_a_resumed_stage_reports_resumed_with_its_committed_rows(
    root: Path, smoke: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = _store(root, smoke)
    try:
        with store.shard_writer("decode", "s0", "h", "d") as w:
            w.write_parquet("t.parquet", pa.table({"x": [1, 2]}))
    finally:
        store.close()
    main(argv(root, smoke), runners=make_runners(Calls(resumed=True)))
    first = capsys.readouterr().out.split("S2 gpu_pass")[0]
    assert "S0/S1 decode: resumed" in first and "committed rows 2 in 1 Parquet file(s) of 1 shard(s)" in first


# ---- Ctrl-C --------------------------------------------------------------------------------------------------------------
def test_ctrl_c_in_a_sequential_run_keeps_every_outcome_and_exits_3(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = write_child(root, {"runtime.parallel_stages": False})
    calls = Calls(raises={"gpu_pass": KeyboardInterrupt()})  # TEST DOUBLE: the signal arrives inside S2
    assert main(argv(root, profile), runners=make_runners(calls)) == 3
    out = capsys.readouterr().out
    assert "S0/S1 decode: done" in out  # what finished before the signal is still reported
    assert "S2 gpu_pass: failed: interrupted" in out
    for later in ("S3 concepts", "S4 dedup", "S5 flags"):
        assert f"{later}: skipped" in out
    assert calls.names() == ["decode", "gpu_pass"]  # nothing started after the signal
    assert "exit 3" in out


def test_ctrl_c_before_a_later_step_in_the_wave_marks_only_the_running_step_failed(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = write_child(root, {"runtime.parallel_stages": False})
    calls = Calls(raises={"concepts": KeyboardInterrupt()})  # S3 is first of the S3/S4 wave
    assert main(argv(root, profile), runners=make_runners(calls)) == 3
    out = capsys.readouterr().out
    assert "S3 concepts: failed: interrupted" in out
    assert "S4 dedup: skipped: interrupted" in out  # it never started: not `failed`
    assert "dedup" not in calls.names()


def test_ctrl_c_in_a_parallel_wave_ends_the_run_and_reports_every_step(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = write_child(root, {"runtime.parallel_stages": True})
    calls = Calls(raises={"concepts": KeyboardInterrupt()})  # a stage thread that ends with the signal
    assert main(argv(root, profile), runners=make_runners(calls)) == 3
    out = capsys.readouterr().out
    assert "S3 concepts: failed: interrupted" in out
    assert "S5 flags: skipped: interrupted" in out  # the next wave never starts
    assert "exit 3" in out


class _Future:
    """TEST DOUBLE of a future whose first `result()` is interrupted by Ctrl-C in the main thread, as a real wait is."""

    interrupted_once = False  # one Ctrl-C per test, in the first wait

    def __init__(self, value: Any) -> None:
        self.value, self.first = value, not _Future.interrupted_once
        _Future.interrupted_once = True

    def result(self) -> Any:
        if self.first:
            self.first = False
            raise KeyboardInterrupt
        return self.value

    def done(self) -> bool:
        return True  # the stage ran inline in `submit`: nothing is left running for the store to wait on


class _Pool:
    """TEST DOUBLE of `ThreadPoolExecutor`: runs the stage inline; its futures are `_Future`."""

    def __init__(self, *a: Any, **k: Any) -> None:
        pass

    def submit(self, fn: Any, *args: Any) -> _Future:
        return _Future(fn(*args))

    def shutdown(self, **k: Any) -> None:
        pass


def test_the_first_ctrl_c_in_a_parallel_wave_waits_for_the_stages_then_stops_with_a_failed_outcome(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(compose, "ThreadPoolExecutor", _Pool)
    monkeypatch.setattr(_Future, "interrupted_once", False)
    profile = write_child(root, {"runtime.parallel_stages": True})
    calls = Calls()
    assert main(argv(root, profile), runners=make_runners(calls)) == 3
    captured = capsys.readouterr()
    assert "waiting for the running stages" in captured.err
    # the stages of the wave finished (their real outcome stays), the next wave did not start, the exit is non-zero
    assert "S3 concepts: done" in captured.out, captured.out
    assert "S4 center: done" in captured.out, captured.out
    assert "S5 flags: skipped: interrupted" in captured.out
    assert "run: failed: interrupted" in captured.out
    assert "flags" not in calls.names()


def test_run_steps_without_a_signal_is_unchanged() -> None:
    steps = [
        compose.Step("a", lambda: [oc.Outcome("a", oc.DONE)]),
        compose.Step("b", lambda: [oc.Outcome("b", oc.DONE)], ("a",)),
    ]
    timings: dict[str, float] = {}
    assert [o.stage for o in compose.execute(steps, parallel=False, timings=timings)] == ["a", "b"]
    assert set(timings) == {"a", "b"} and all(t >= 0 for t in timings.values())


# ---- the run id ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "bad",
    # the last four pass the character set but fail the storage layer's portable-name rule (review P3-3)
    ["../escape", "", ".hidden", "a/b", "a b", "a\\b", "a.", "CON", "nul.txt", "x" * 300],
)
def test_a_run_id_the_review_stages_refuse_is_refused_at_argument_time(
    bad: str, root: Path, smoke: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = Calls()
    with pytest.raises(SystemExit) as refused:
        main(
            ["score", "--profile", str(smoke), "--project-root", str(root), f"--run-id={bad}"],
            runners=make_runners(calls),
        )
    assert refused.value.code == 2 and calls.names() == []  # before any storage or stage
    assert "--run-id" in capsys.readouterr().err


@given(st.text(alphabet=st.sampled_from(list("ab9-_./\\ é\x00")) | st.characters(), max_size=8))
def test_the_command_line_accepts_a_run_id_exactly_when_review_prefix_does(text: str) -> None:
    try:
        review_prefix(text)
        accepted_by_review = True
    except DecisionInputError:
        accepted_by_review = False
    try:
        _parser().parse_args(["--profile", "p", "--project-root", "r", f"--run-id={text}"])
        accepted_by_cli = True
    except SystemExit:
        accepted_by_cli = False
    assert accepted_by_cli == accepted_by_review
    if accepted_by_cli:  # an id the command accepts is never refused later by `Storage.open`
        validate_component(text, what="run id")
