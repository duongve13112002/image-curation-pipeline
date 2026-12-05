"""T-APPLYSTOP (decision 523): `apply run` and `apply undo` stop on request with bounded waits, and a rerun finishes
from the journal. In-process tests stop with `cancel.request` from a labelled slow wrapper; the teardown-cutoff exit
(`os._exit` while a chunk is mid-copy) runs in a subprocess (`stop_child.py`)."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from apply_helpers import apply_settings, apply_values, make_world, snapshot
from test_apply_run import _expected_out, _expected_quarantine, _inputs

from curation import cancel
from curation.apply import ApplyConfigError, ApplySettings, drive, run_apply, run_undo
from curation.apply import execute as ex
from curation.apply import plan as plan_mod
from curation.apply import undo as un
from curation.apply.drive import EXIT_STOPPED
from curation.apply.journal import INTENTS, SEGMENTS, UNDO, read_records, unfinished

_HERE = Path(__file__).resolve().parent
_SRC = _HERE.parents[1] / "src"
CHILD_TIMEOUT_S = 120  # test-only bound on the child process
PAUSE_S = 0.2  # test-only: keeps the first chunk running while the coordinator sees the stop

DELETE = object()


def test_guard_does_not_exit_when_chunk_settles_during_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    release, entered, reader_entered = threading.Event(), threading.Event(), threading.Event()
    exits: list[list[int]] = []
    original = drive._Pool.unsettled
    snapshots = 0

    def snapshot(pool: Any) -> list[int]:
        # TEST DOUBLE: settle the chunk exactly while the guard takes its snapshot.
        nonlocal snapshots
        if threading.current_thread().name == "race-deadline":
            snapshots += 1
            if snapshots == 2:
                release.set()
                limit = time.monotonic() + 2
                while not all(f.done() for f in pool.running) and time.monotonic() < limit:
                    time.sleep(0.001)
        return original(pool)

    def exit_double(self: Any, indexes: list[int], failure: Any) -> None:
        exits.append(indexes)
        raise SystemExit

    monkeypatch.setattr(drive._Pool, "unsettled", snapshot)
    monkeypatch.setattr(drive._Cutoff, "exit", exit_double)

    def work(_: int) -> int:
        entered.set()
        assert reader_entered.wait(2)
        cancel.request("test")
        assert release.wait(3)
        return 1

    def chunks() -> Any:
        yield 1
        assert entered.wait(2)
        reader_entered.set()
        assert release.wait(3)

    with cancel.scope():
        result = drive.run_chunks(
            "race", chunks(), work, lambda *_: None, workers=2, teardown_s=0.05, on_cutoff=lambda *_: None
        )
    assert result.stopped
    assert exits == []


def _temps(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.name.endswith((".part", ".tomb", ".capture"))]


def _stopping(real: Any) -> Any:
    """TEST DOUBLE wrapper: the first call requests a stop, then lets the real operation run slowly."""
    calls: list[int] = []

    def wrapped(*args: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            cancel.request("test: stop during the first chunk")
            time.sleep(PAUSE_S)
        return real(*args)

    return wrapped


# --- configuration -----------------------------------------------------------------------------------------------


def test_the_teardown_budget_is_read_from_the_profile(root: Path) -> None:
    assert apply_settings(root, **{"apply.teardown_timeout_s": 2.5}).teardown_timeout_s == 2.5
    assert apply_settings(root, **{"apply.teardown_timeout_s": 7}).teardown_timeout_s == 7.0


@pytest.mark.parametrize("bad", [0, -1, math.nan, math.inf, "10", True, None, DELETE])
def test_a_bad_or_missing_teardown_budget_is_refused(root: Path, bad: object) -> None:
    values = apply_values(root)
    if bad is DELETE:
        del values["apply"]["teardown_timeout_s"]
    else:
        values["apply"]["teardown_timeout_s"] = bad
    with pytest.raises(ApplyConfigError, match="apply.teardown_timeout_s"):
        ApplySettings.from_values(values, project_root=root)


# --- stop on request: running chunks settle, the journal is complete, a rerun finishes ---------------------------


def test_a_stopped_run_journals_every_started_chunk_and_a_rerun_finishes(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(root)
    settings = apply_settings(root, **{"apply.mode": "move", "apply.workers": 1, "apply.chunk_ops": 1})
    monkeypatch.setattr(ex, "_do_op", _stopping(ex._do_op))
    with cancel.scope():
        stopped = run_apply(w.store, settings, execute=True)
    assert stopped.stopped and stopped.counts["done"] == 1, stopped.text()
    directory = stopped.directory
    assert not unfinished(directory, INTENTS, SEGMENTS)  # every intent has its outcome
    report = json.loads((directory / ex.STOP_REPORT).read_text("utf-8"))
    assert report["reason"] == "stop_requested" and report["unsettled_chunks"] == 0
    assert not (directory / "execute_report.json").exists() and not _temps(root)
    monkeypatch.undo()
    finished = run_apply(w.store, settings, execute=True)
    assert not finished.stopped and not finished.problems, finished.text()
    assert finished.counts["done_earlier"] == 1 and finished.counts["done"] == 8
    assert snapshot(root / "out") == _expected_out(root)
    assert snapshot(root / "quar") == _expected_quarantine(root, finished.plan.apply_run_id)
    assert not (directory / ex.STOP_REPORT).exists() and (directory / "execute_report.json").exists()


def test_a_stopped_undo_journals_every_started_chunk_and_a_rerun_finishes(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(root)
    before = _inputs(root)
    settings = apply_settings(root, **{"apply.workers": 1, "apply.chunk_ops": 1})
    plan_id = run_apply(w.store, settings, execute=True).plan.plan_id
    monkeypatch.setattr(un, "_restore", _stopping(un._restore))
    with cancel.scope():
        stopped = run_undo(settings, plan_id, execute=True)
    assert stopped.stopped and stopped.counts["done"] == 1, stopped.text()
    directory = stopped.directory
    assert not unfinished(directory, f"{UNDO}/{INTENTS}", f"{UNDO}/{SEGMENTS}")
    report = json.loads((directory / un.UNDO_STOP_REPORT).read_text("utf-8"))
    assert report["reason"] == "stop_requested" and report["operations"]["done"] == 1
    assert not (directory / "undo_report.json").exists() and not _temps(root)
    monkeypatch.undo()
    finished = run_undo(settings, plan_id, execute=True)
    assert not finished.stopped and not finished.problems, finished.text()
    assert finished.counts == {"done_earlier": 1, "done": 2, "conflict": 0, "failed": 0}
    assert _inputs(root) == before and snapshot(root / "quar") == {}
    assert not (directory / un.UNDO_STOP_REPORT).exists()


def test_without_a_stop_the_pool_runs_every_chunk(root: Path) -> None:
    w = make_world(root)
    with cancel.scope():
        result = run_apply(
            w.store, apply_settings(root, **{"apply.workers": 2, "apply.chunk_ops": 1}), execute=True
        )
    assert not result.stopped and result.counts["done"] == 9 and not result.problems


def test_a_failing_chunk_is_raised_after_the_running_chunks_settle(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(root)
    settings = apply_settings(root, **{"apply.workers": 2, "apply.chunk_ops": 1})
    real = ex._run_chunk
    calls: list[int] = []

    def failing(ops: Any, s: Any, d: Path) -> Any:  # TEST DOUBLE: the second chunk's journal write fails
        calls.append(1)
        if len(calls) == 2:
            raise OSError("test: journal write failed")
        return real(ops, s, d)

    monkeypatch.setattr(ex, "_run_chunk", failing)
    with pytest.raises(OSError, match="journal write failed"):
        run_apply(w.store, settings, execute=True)
    assert len(calls) < 9  # submission stopped at the failure (only chunks already in flight ran)
    monkeypatch.undo()
    result = run_apply(w.store, settings, execute=True)
    assert result.counts["done_earlier"] + result.counts["done"] == 9 and not result.problems


# --- teardown cutoff: the process ends itself while a chunk is mid-copy; the journal lets a rerun finish ----------


def _child(
    root: Path, command: str, values: dict[str, Any], *extra: str, timeout: float = CHILD_TIMEOUT_S
) -> tuple[int, str, Path]:
    cfg, progress = root / f"{command}-values.json", root / f"{command}-progress.txt"
    cfg.write_text(json.dumps(values), "utf-8")
    env = dict(os.environ, PYTHONPATH=str(_SRC), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    cmd = [sys.executable, "-X", "faulthandler", "-B", str(_HERE / "stop_child.py")]
    proc = subprocess.Popen(
        [*cmd, str(root), str(cfg), str(progress), command, *extra],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        _, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        err = b"child timed out: the hard exit did not happen"
    finally:
        if proc.poll() is None:
            proc.kill()  # by the PID of the process this test started
            proc.communicate(timeout=60)
    return proc.returncode, err.decode("utf-8", "replace")[-2000:], progress


def test_a_run_past_its_teardown_budget_ends_the_process_and_a_rerun_reconciles(root: Path) -> None:
    w = make_world(root)
    values = apply_values(root, **{"apply.workers": 1, "apply.chunk_ops": 2, "apply.teardown_timeout_s": 0.5})
    started = time.monotonic()
    code, err, progress = _child(root, "run", values)
    assert code == EXIT_STOPPED, err
    assert time.monotonic() - started < CHILD_TIMEOUT_S / 2  # ended by the budget, not by the hang
    part = Path(progress.read_text("utf-8"))
    assert part.exists() and part.name.endswith(".part")  # the half copy, under an intent-named temporary
    settings = ApplySettings.from_values(values, project_root=root)
    directory = next(p for p in settings.journal.iterdir() if p.is_dir())
    assert unfinished(directory, INTENTS, SEGMENTS)  # the mid-copy chunk has an intent and no outcome
    report = json.loads((directory / ex.STOP_REPORT).read_text("utf-8"))
    assert report["reason"] == "teardown_cutoff" and report["unsettled_chunks"] == 1
    result = run_apply(w.store, settings, execute=True)
    assert not result.stopped and not result.problems, result.text()
    assert not part.exists() and not _temps(root)
    assert not unfinished(directory, INTENTS, SEGMENTS)
    assert any(r["detail"] == "interrupted_attempt_reconciled" for r in read_records(directory / SEGMENTS))
    assert snapshot(root / "out") == _expected_out(root)
    assert snapshot(root / "quar") == _expected_quarantine(root, result.plan.apply_run_id)


def test_an_undo_past_its_teardown_budget_ends_the_process_and_a_rerun_reconciles(root: Path) -> None:
    w = make_world(root)
    before = _inputs(root)
    values = apply_values(root, **{"apply.workers": 1, "apply.chunk_ops": 1, "apply.teardown_timeout_s": 0.5})
    settings = ApplySettings.from_values(values, project_root=root)
    plan_id = run_apply(w.store, settings, execute=True).plan.plan_id
    code, err, progress = _child(root, "undo", values, plan_id)
    assert code == EXIT_STOPPED, err
    part = Path(progress.read_text("utf-8"))
    assert part.exists() and part.name.endswith(".part")
    directory = next(p for p in settings.journal.iterdir() if p.is_dir())
    assert unfinished(directory, f"{UNDO}/{INTENTS}", f"{UNDO}/{SEGMENTS}")
    report = json.loads((directory / un.UNDO_STOP_REPORT).read_text("utf-8"))
    assert report["reason"] == "teardown_cutoff" and report["unsettled_chunks"] == 1
    finished = run_undo(settings, plan_id, execute=True)
    assert not finished.stopped and not finished.problems, finished.text()
    assert not part.exists() and not _temps(root)
    assert _inputs(root) == before and snapshot(root / "quar") == {}


# --- fix round 1 (Review 1) ----------------------------------------------------------------------------------------

FAST_CHILD_S = 40  # test-only: a hard exit takes about two budgets of 0.5 s plus start-up; a hang ends here


@pytest.mark.parametrize("mode", ["run-report-raises", "run-report-hangs"])
def test_a_failing_or_stalled_cutoff_report_still_ends_the_process_holding_the_lock(
    root: Path, mode: str
) -> None:
    """R1-1: the stop report raising (ENOSPC) or stalling must neither release the real journal lock while the
    copier writes (the child probes it and exits 98 if it is free) nor keep the process alive past the bound."""
    w = make_world(root)
    values = apply_values(root, **{"apply.workers": 1, "apply.chunk_ops": 2, "apply.teardown_timeout_s": 0.5})
    code, err, _ = _child(root, mode, values, timeout=FAST_CHILD_S)
    assert code == EXIT_STOPPED, (code, err)
    if mode == "run-report-raises":
        assert "stop report not written" in err and "no space left" in err
    settings = ApplySettings.from_values(values, project_root=root)
    result = run_apply(w.store, settings, execute=True)  # the lock is free again and the rerun reconciles
    assert not result.stopped and not result.problems, result.text()
    assert snapshot(root / "out") == _expected_out(root) and not _temps(root)


@pytest.mark.parametrize("workers", ["1", "2"])
def test_a_blocked_chunk_reader_cannot_bypass_the_teardown_cutoff(root: Path, workers: str) -> None:
    """R1-2: with one worker the reader is not entered while the pool is full; with two the coordinator is stuck in
    the reader and the deadline guard ends the process at the budget, naming the unsettled chunk."""
    code, err, progress = _child(root, "drive", {}, workers, timeout=FAST_CHILD_S)
    assert code == EXIT_STOPPED, (code, err)
    assert json.loads(progress.read_text("utf-8")) == {"unsettled": [0]}


def test_a_failed_chunk_after_a_stop_is_a_resumable_stop_with_the_failure(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R1-3: a stop and a chunk failure together are a stop (exit 3, stop report naming the failure), not a
    refusal; without a stop the failure is still raised (`test_a_failing_chunk_is_raised_...`)."""
    w = make_world(root)
    settings = apply_settings(root, **{"apply.workers": 1, "apply.chunk_ops": 1})

    def failing(ops: Any, s: Any, d: Path) -> Any:  # TEST DOUBLE: stop, then the chunk's journal write fails
        cancel.request("test: stop")
        raise OSError("test: segment write failed")

    monkeypatch.setattr(ex, "_run_chunk", failing)
    with cancel.scope():
        stopped = run_apply(w.store, settings, execute=True)
    assert stopped.stopped and stopped.failure is not None and "segment write failed" in stopped.failure
    assert "segment write failed" in stopped.text()
    report = json.loads((stopped.directory / ex.STOP_REPORT).read_text("utf-8"))
    assert report["reason"] == "stop_requested" and "segment write failed" in report["failure"]
    monkeypatch.undo()
    finished = run_apply(w.store, settings, execute=True)
    assert not finished.stopped and not finished.problems and finished.failure is None
    assert not (stopped.directory / ex.STOP_REPORT).exists()


def test_a_dry_undo_stopped_while_listing_restores_is_cancelled(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R1-4: dry-run undo honours a stop recorded during the restore enumeration (exit 3, not a dry-run result)."""
    w = make_world(root)
    settings = apply_settings(root)
    plan_id = run_apply(w.store, settings, execute=True).plan.plan_id
    real = un.read_records

    def stopping(*args: Any) -> Any:  # TEST DOUBLE: Ctrl+C while the restores are listed
        cancel.request("test: stop while listing restores")
        return real(*args)

    monkeypatch.setattr(un, "read_records", stopping)
    with cancel.scope(), pytest.raises(cancel.Cancelled):
        run_undo(settings, plan_id)


def test_the_tag_pass_of_planning_stops_at_its_next_row(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """R1-4: the first planning pass (tag folders) has a safe point per row: one row is read after the stop."""
    w = make_world(root)
    real = plan_mod._manifest_rows
    read: list[int] = []

    def stopping(*args: Any) -> Any:  # TEST DOUBLE: Ctrl+C at the first manifest row
        for row in real(*args):
            read.append(1)
            cancel.request("test: stop in the tag pass")
            yield row

    monkeypatch.setattr(plan_mod, "_manifest_rows", stopping)
    with cancel.scope(), pytest.raises(cancel.Cancelled):
        run_apply(w.store, apply_settings(root))
    assert len(read) == 1


def test_a_stop_after_the_last_planned_row_publishes_no_dry_run_plan(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R1-4: a stop recorded after the last row of the second pass (a short final batch) publishes nothing."""
    w = make_world(root)
    settings = apply_settings(root, **{"apply.chunk_ops": 100})  # one short batch
    real = plan_mod._final_rows

    def stopping(*args: Any) -> Any:  # TEST DOUBLE: Ctrl+C right after the last planned row
        yield from real(*args)
        cancel.request("test: stop after the last row")

    monkeypatch.setattr(plan_mod, "_final_rows", stopping)
    with cancel.scope(), pytest.raises(cancel.Cancelled):
        run_apply(w.store, settings)
    assert not list(settings.journal.rglob("plan*.json")) and not list(settings.journal.rglob("*.parquet"))


def test_the_pending_scan_has_a_safe_point(root: Path) -> None:
    """R1-2: the chunk reader stops at its next plan row once a stop is recorded (many done rows cannot delay it)."""
    w = make_world(root)
    settings = apply_settings(root)
    plan = run_apply(w.store, settings).plan
    with cancel.scope():
        cancel.request("test: stop before the scan")
        with pytest.raises(cancel.Cancelled):
            next(ex._pending_chunks(plan, settings, set(), set()))
