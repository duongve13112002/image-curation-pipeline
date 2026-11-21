"""T-030 Part 1: timing evidence. Timing lives in one Parquet file per pass under `timings/<run_id>/<stage>/`, written
once at the end of the pass; no committed shard file (tables or meta) changes; the utilization sampler is owned,
started and stopped by the pass (CPU double for `nvidia-smi`, labelled test-only)."""

from __future__ import annotations

import io
import json
import subprocess
import threading
import time
from pathlib import Path
from typing import IO, Any, cast

import pyarrow.parquet as pq
import pytest

from curation import timing
from curation.gpu_pass import run as gp_run
from curation.gpu_pass.errors import GpuPassError
from curation.gpu_pass.settings import GpuPassConfigError, GpuPassSettings
from curation.storage import Storage
from curation.timing import (
    Meter,
    UtilizationSampler,
    collect,
    record_pass,
    report_lines,
    summarize,
    timing_doc,
)
from gp_doubles import FaultPlan, factory_for
from gp_helpers import IDLE_GPU, FixedProbe, ThreadLauncher, build_decoded, gp_values, settings_of

S2_MODEL_FIELDS = ("slots", "load_s", "forward_s", "batches", "items", "peak_vram_mb")


class FakeSmi:
    """test-only double of an `nvidia-smi -lms` process: yields scripted lines, records terminate/kill/wait."""

    def __init__(self, lines: list[str], *, hang: bool = False) -> None:
        self.stdout: IO[str] | None = io.StringIO("".join(lines))
        self.pid = 4242
        self.calls: list[str] = []
        self._alive = True
        self._hang = hang

    def poll(self) -> int | None:
        return None if self._alive else 0

    def terminate(self) -> None:
        self.calls.append("terminate")
        if not self._hang:
            self._alive = False

    def kill(self) -> None:
        self.calls.append("kill")
        self._alive = False

    def wait(self, timeout: float | None = None) -> int:
        self.calls.append("wait")
        if self._alive:
            raise subprocess.TimeoutExpired("nvidia-smi", timeout or 0)
        return 0


def _run(store: Storage, settings: GpuPassSettings, log: Path, **kw: Any) -> gp_run.PassReport:
    return gp_run.run_gpu_pass(
        store,
        settings,
        run_id="run-t",
        adapter_factory=factory_for(FaultPlan(str(log))),
        launcher=ThreadLauncher(),
        probe=FixedProbe(IDLE_GPU),
        sleep=lambda s: None,
        **kw,
    )


def _files(store: Storage, stage: str = "gpu_pass") -> dict[str, str]:
    """sha256 of every committed file (tables and meta files) of every committed shard of a stage."""
    out: dict[str, str] = {}
    for page in store.list_pages(f"registry/state/{stage}", shallow=True):
        for item in page.items:
            shard = item.key.rpartition("/")[2][: -len(".json")]
            state = store.read_state(stage, shard)
            assert state is not None
            for f in state.files:
                out[f"{shard}/{f.key.rpartition('/')[2]}"] = f.sha256
    return out


def _meta(store: Storage, stage: str, name: str) -> list[dict[str, Any]]:
    docs = []
    for page in store.list_pages(f"registry/state/{stage}", shallow=True):
        for item in page.items:
            state = store.read_state(stage, item.key.rpartition("/")[2][: -len(".json")])
            assert state is not None
            key = next(f.key for f in state.files if f.key.endswith(name))
            docs.append(json.loads(store.read_listed(state, key)))
    return docs


def _redo(store: Storage) -> None:
    """Delete the S2 state files so the next pass redoes every shard."""
    for page in store.list_pages("registry/state/gpu_pass", shallow=True):
        for item in page.items:
            store.backend.delete(item.key)


RUN = "run-t"  # the S2 pass's run id: its workers open their store with it


def _timing_keys(store: Storage, run_id: str | None, stage: str) -> list[str]:
    return [e.key for p in store.list_pages(f"timings/{run_id}/{stage}") for e in p.items]


def test_meter_sums_across_threads_and_timing_doc_refuses_an_unknown_phase() -> None:
    ticks = iter(range(100))
    meter = Meter(clock=lambda: float(next(ticks)))
    with meter.span("read_s"):
        pass
    threads = [threading.Thread(target=meter.add, args=("decode_s", 0.5)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert meter.get("read_s") == 1.0 and meter.get("decode_s") == 4.0 and meter.get("absent") == 0.0
    with pytest.raises(ValueError, match="unknown timing phases"):
        timing_doc(1.0, 1, {"gpu_busy_s": 1.0})


def test_sampler_parses_lines_counts_bad_ones_and_stops_by_handle() -> None:
    proc = FakeSmi(["0, 87, 1024\n", "[N/A], 1, 2\n", "1, 12, 2048\n"])
    sampler = UtilizationSampler("nvidia-smi", 0.25, [0, 1], popen=lambda argv: proc, clock=lambda: 7.0)
    assert sampler.argv()[1:] == [
        "--query-gpu=index,utilization.gpu,memory.used",
        "--format=csv,noheader,nounits",
        "--id=0,1",
        "-lms=250",
    ]
    sampler.start()
    assert sampler.pid == 4242
    sampler.stop()
    sampler.stop()  # idempotent
    assert proc.calls == ["terminate", "wait"]
    assert sampler.rows == [(7.0, 0, 87.0, 1024.0), (7.0, 1, 12.0, 2048.0)] and sampler.bad_lines == 1
    assert sampler.table().num_rows == 2


def test_sampler_that_ignores_terminate_is_killed() -> None:
    proc = FakeSmi([], hang=True)
    sampler = UtilizationSampler("nvidia-smi", 1.0, [0], popen=lambda argv: proc)
    sampler.start()
    sampler.stop()
    assert proc.calls == ["terminate", "wait", "kill", "wait"]


def test_profiling_sample_s_override_null_and_refusals(root: Path) -> None:
    assert settings_of(root).profiling_sample_s is None
    assert settings_of(root, **{"gpu_pass.profiling.sample_s": 0.25}).profiling_sample_s == 0.25
    for bad in (0, -1, "fast", True):
        with pytest.raises(GpuPassConfigError, match="gpu_pass.profiling.sample_s"):
            settings_of(root, **{"gpu_pass.profiling.sample_s": bad})
    values = gp_values(root)
    del values["gpu_pass"]["profiling"]["sample_s"]
    with pytest.raises(GpuPassConfigError, match="gpu_pass.profiling.sample_s is missing"):
        GpuPassSettings.from_values(values)
    values = gp_values(root)
    del values["gpu_pass"]["profiling"]
    with pytest.raises(GpuPassConfigError, match="gpu_pass.profiling is missing"):
        GpuPassSettings.from_values(values)


def test_committed_files_are_byte_identical_with_timing_off_and_on(root: Path, monkeypatch: Any) -> None:
    store, _, _ = build_decoded(root, 6)
    log = root / "events"
    log.mkdir()
    # timing off: no timing file is written (test-only patch of the S2 recorder) and the sampler is off
    monkeypatch.setattr(gp_run, "record_pass", lambda *a, **k: ("", ""))
    off = _run(store, settings_of(root), log)
    assert off.sampler_pid is None and off.sampler_key == "" and off.sampler_note == ""
    assert _timing_keys(store, RUN, "gpu_pass") == []
    files_off = _files(store)
    monkeypatch.undo()
    assert all("timing" not in d for d in _meta(store, "gpu_pass", "gpu_meta.json"))
    assert all("timing" not in d for d in _meta(store, "decode", "decode_meta.json"))

    # timing on (recorder and the sampler double), every shard redone: every committed byte, meta files included,
    # is identical, and the pass wrote one timing file holding every committed shard
    _redo(store)
    made: list[UtilizationSampler] = []

    def factory(interval: float, gpus: list[int]) -> UtilizationSampler:
        made.append(
            UtilizationSampler("nvidia-smi", interval, gpus, popen=lambda argv: FakeSmi(["0, 50, 10\n"]))
        )
        return made[-1]

    on = _run(store, settings_of(root, **{"gpu_pass.profiling.sample_s": 0.5}), log, sampler_factory=factory)
    assert _files(store) == files_off
    assert len(made) == 1 and made[0].devices == [0] and on.sampler_pid == 4242
    assert on.sampler_key.startswith("timings/run-t/gpu_util-gpu_pass-") and made[0]._proc is None
    assert _timing_keys(store, RUN, "gpu_pass") == [on.timing_key] and on.timing_note == ""
    decode_run = store.run_id  # S0/S1 ran earlier, in the helper's run
    assert decode_run is not None and decode_run != RUN
    assert len(_timing_keys(store, decode_run, "decode")) == 1  # one decode pass, one file

    table = collect(store, RUN)
    assert len([r for r in table.to_pylist() if r["model_id"] is None]) == len(on.shards)
    shard_rows = [r for r in table.to_pylist() if r["stage"] == "gpu_pass" and r["model_id"] is None]
    model_rows = [r for r in table.to_pylist() if r["stage"] == "gpu_pass" and r["model_id"] is not None]
    images = {d["images"] for d in _meta(store, "gpu_pass", "gpu_meta.json")}
    assert shard_rows and all(r["timing"] == "recorded" and r["wall_s"] > 0 for r in shard_rows)
    assert {r["items"] for r in shard_rows} == images
    for r in shard_rows:  # the phases fit inside the shard's wall time
        assert 0 <= r["read_s"] + r["write_s"] <= r["wall_s"] and r["decode_wait_s"] >= 0
    assert model_rows and all(
        r[f] is not None for r in model_rows for f in S2_MODEL_FIELDS if f != "peak_vram_mb"
    )
    assert sum(r["items"] for r in model_rows) > 0
    assert {r["stage"] for r in table.to_pylist()} == {"gpu_pass"}  # decode shards belong to the other run
    decode_rows = collect(store, decode_run).to_pylist()
    assert decode_rows and {r["stage"] for r in decode_rows} == {"decode"}
    assert all(r["read_wait_s"] is not None and r["decode_s"] is None for r in decode_rows)
    assert collect(store, "other-run").num_rows == 0  # every committed shard is timed by its own run

    key, lines = summarize(store, RUN)
    assert key == f"timings/{RUN}/timings.parquet"
    assert pq.read_table(io.BytesIO(store.backend.read(key))).num_rows == table.num_rows
    assert any(line.startswith("gpu_pass:") for line in lines)
    assert any("decode-bound share" in line for line in lines)
    assert not any(line.startswith("timing missing") for line in lines)
    assert report_lines(table, 0.5)[-1] == "non-representative content share: 0.500"


def test_a_missing_timing_file_is_reported_missing_and_a_failed_write_is_a_note(
    root: Path, monkeypatch: Any
) -> None:
    store, _, _ = build_decoded(root, 4)
    log = root / "events"
    log.mkdir()
    first = _run(store, settings_of(root), log)
    keys = _timing_keys(store, RUN, "gpu_pass")
    assert keys == [first.timing_key]
    store.backend.delete(keys[0])  # as after a crash before the end-of-pass timing write
    gone = sorted(s.shard_id for s in first.shards)
    table = collect(store, RUN)
    missing = [r for r in table.to_pylist() if r["timing"] == "missing"]
    assert [(r["stage"], r["shard_id"]) for r in missing] == [("gpu_pass", g) for g in gone]
    assert all(r["wall_s"] is None for r in missing)
    assert collect(store, "other-run").to_pylist() == missing  # timed in no run: missing for every run
    lines = summarize(store, RUN)[1]
    assert lines[0] == f"timing missing for {len(gone)} committed shard(s): " + ", ".join(
        f"gpu_pass/{g}" for g in gone
    )
    rerun = _run(store, settings_of(root), log)  # a missing timing file never makes a shard rerun
    assert rerun.shards == [] and set(gone) <= set(rerun.already_done)
    assert rerun.timing_key == "" and rerun.timing_note == ""  # nothing ran: nothing to write

    def refuse(*_: Any) -> None:
        raise OSError("disk full")

    entry = [(gone[0], "a" * 32, timing_doc(1.0, 1, {}))]
    monkeypatch.setattr(timing, "write_table", refuse)
    disk_full = "timing not recorded for 1 shard(s): OSError('disk full')"
    assert record_pass(store, "gpu_pass", entry) == ("", disk_full)
    monkeypatch.setattr(store, "run_id", None)
    assert record_pass(store, "gpu_pass", entry) == (
        "",
        "timing not recorded for 1 shard(s): the store was opened without a run id",
    )
    skipped = [(gone[0], None, None)]  # a skipped shard has no timing: nothing to write
    assert record_pass(store, "gpu_pass", skipped) == ("", "")


def test_sampler_is_stopped_when_the_pass_fails(root: Path, monkeypatch: Any) -> None:
    store, _, _ = build_decoded(root, 2)
    log = root / "events"
    log.mkdir()
    procs: list[FakeSmi] = []

    def factory(interval: float, gpus: list[int]) -> UtilizationSampler:
        procs.append(FakeSmi([]))
        return UtilizationSampler("nvidia-smi", interval, gpus, popen=lambda argv: procs[-1])

    def boom(*_: Any, **__: Any) -> None:
        raise RuntimeError("drive failed")

    monkeypatch.setattr(gp_run, "drive", boom)
    with pytest.raises(RuntimeError, match="drive failed"):
        _run(store, settings_of(root, **{"gpu_pass.profiling.sample_s": 1}), log, sampler_factory=factory)
    assert procs and procs[0].calls[0] == "terminate"


def test_sampler_never_starts_when_null_or_on_cpu(root: Path) -> None:
    store, _, _ = build_decoded(root, 2)
    log = root / "events"
    log.mkdir()

    def factory(interval: float, gpus: list[int]) -> UtilizationSampler:
        raise AssertionError("the sampler must not be created")

    assert _run(store, settings_of(root), log, sampler_factory=factory).sampler_pid is None
    for page in store.list_pages(
        "registry/state/gpu_pass", shallow=True
    ):  # redo, so the pass reaches the workers
        for item in page.items:
            store.backend.delete(item.key)
    cpu = settings_of(root, **{"gpu_pass.profiling.sample_s": 1, "gpu_pass.compute": "cpu"})
    report = _run(store, cpu, log, sampler_factory=factory)
    assert report.sampler_note == "gpu_pass.compute is cpu: no GPU to sample"


# ---- fix round 1 (Codex R1-R7, Gemini P3s): each test fails on c1cc5fb ----------------------------------------------
class SdkUploadError(Exception):
    """test-only stand-in for an object-store SDK error (boto3's S3UploadFailedError is not an OSError)."""


def test_r1_an_sdk_error_of_the_timing_write_is_a_note_never_an_exception(
    root: Path, monkeypatch: Any
) -> None:
    store, _, _ = build_decoded(root, 2)

    def refuse(*_: Any) -> None:
        raise SdkUploadError("test-only timing object PUT rejected")

    monkeypatch.setattr(timing, "write_table", refuse)
    entry = [("all", "a" * 32, timing_doc(1.0, 1, {}))]
    note = record_pass(store, "flags", entry)[1]
    rejected = "SdkUploadError('test-only timing object PUT rejected')"
    assert note == f"timing not recorded for 1 shard(s): {rejected}"
    monkeypatch.setattr(timing, "write_table", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):  # cancellation still propagates
        record_pass(store, "flags", entry)


TIMING_THREADS = {"timing-record", "gpu-util-sampler"}  # names of the threads the timing code ever started


def _timing_threads() -> list[str]:
    return [t.name for t in threading.enumerate() if t.name in TIMING_THREADS and t.is_alive()]


def test_r2_d2_a_slow_timing_write_is_outside_the_shard_timeout_and_ends_before_the_pass_returns(
    root: Path, monkeypatch: Any
) -> None:
    store, _, _ = build_decoded(root, 2)
    log = root / "events"
    log.mkdir()
    real = timing.write_table
    active: list[int] = [0]
    seen: list[int] = []

    def slow(store_: Storage, key: str, table: Any) -> None:
        active[0] += 1
        seen.append(active[0])
        try:
            if "/gpu_pass/" in key:
                time.sleep(2.5)  # test-only: longer than the shard timeout below
            real(store_, key, table)
        finally:
            active[0] -= 1

    monkeypatch.setattr(timing, "write_table", slow)
    settings = settings_of(root, **{"gpu_pass.shard_timeout_s": 2, "runtime.retry_limit": 0})
    report = _run(store, settings, log)
    assert not report.failed and not report.unfinished and report.shards
    assert report.timing_note == ""  # the one write finished
    assert active == [0] and max(seen) == 1  # no write outlives the pass, and writes never overlap
    assert _timing_keys(store, RUN, "gpu_pass") == [report.timing_key]
    assert _timing_threads() == []


def test_d1_a_timing_writer_failure_never_leaves_the_pass_waiting(root: Path, monkeypatch: Any) -> None:
    store, _, _ = build_decoded(root, 2)
    log = root / "events"
    log.mkdir()
    real_start = threading.Thread.start

    def start(self: threading.Thread) -> None:
        if self.name == "timing-record":  # the 9ce5444 writer thread: it cannot start
            raise RuntimeError("can't start new thread")
        real_start(self)

    def refuse(*_: Any) -> None:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", start)
    monkeypatch.setattr(timing, "write_table", refuse)
    box: list[Any] = []
    # test-only watchdog: on 9ce5444 the pass waits for an "idle" that never comes; the bound makes that a failure
    runner = threading.Thread(target=lambda: box.append(_run(store, settings_of(root), log)), daemon=True)
    runner.start()
    runner.join(60)
    assert not runner.is_alive() and box, "the pass kept waiting after a timing writer failure"
    report = box[0]
    assert not report.failed and report.shards
    n = len(report.shards)
    cause = 'RuntimeError("can\'t start new thread")'
    assert report.timing_note == f"timing not recorded for {n} shard(s): {cause}"


class InterruptingSmi(FakeSmi):
    """test-only: a spawned child whose stdout access is interrupted once, after the sampler set the handle and pid."""

    _interrupted: bool = False
    _stdout: IO[str] | None = None

    @property
    def stdout(self) -> IO[str] | None:
        if not self._interrupted:
            self._interrupted = True
            raise KeyboardInterrupt
        return self._stdout

    @stdout.setter
    def stdout(self, value: IO[str] | None) -> None:
        self._interrupted = False
        self._stdout = value


def test_d3_an_interrupted_sampler_start_still_reaps_the_child(root: Path) -> None:
    store, _, _ = build_decoded(root, 2)
    log = root / "events"
    log.mkdir()
    proc = InterruptingSmi([])
    on = settings_of(root, **{"gpu_pass.profiling.sample_s": 0.5})

    def make(interval_s: float, gpus: list[int]) -> UtilizationSampler:
        return UtilizationSampler("smi", interval_s, gpus, popen=lambda a: proc)

    with pytest.raises(KeyboardInterrupt):
        _run(store, on, log, sampler_factory=make)
    assert proc.calls[:2] == ["terminate", "wait"] and proc.poll() == 0  # stopped and reaped by the pass
    assert _timing_threads() == []


class UnstartableThread(threading.Thread):
    """test-only: the reader thread's own `start` is interrupted, so it never runs."""

    def start(self) -> None:
        raise KeyboardInterrupt


def test_d3_a_reader_interrupted_in_its_start_leaves_a_stoppable_sampler(monkeypatch: Any) -> None:
    proc = FakeSmi([])
    sampler = UtilizationSampler("nvidia-smi", 1.0, [0], popen=lambda argv: proc)
    monkeypatch.setattr("curation.timing.threading.Thread", UnstartableThread)
    with pytest.raises(KeyboardInterrupt):
        sampler.start()
    monkeypatch.undo()
    sampler.stop()  # never-started reader: nothing to join, no RuntimeError
    assert proc.calls == ["terminate", "wait"] and sampler._proc is None


def test_d4_a_failed_score_keeps_the_sampler_evidence(root: Path) -> None:
    from types import SimpleNamespace

    from curation.cli import compose
    from curation.cli import outcome as oc

    store, _, _ = build_decoded(root, 2)
    log = root / "events"
    log.mkdir()
    on = settings_of(root, **{"gpu_pass.profiling.sample_s": 0.5, "runtime.retry_limit": 0})
    procs: list[FakeSmi] = []

    def spawn(argv: list[str]) -> FakeSmi:
        procs.append(FakeSmi([]))
        return procs[-1]

    def gpu_pass(store_: Storage, gpu: GpuPassSettings, run_id: str, reference_rules: Any) -> Any:
        return gp_run.run_gpu_pass(
            store_,
            gpu,
            run_id=run_id,
            adapter_factory=factory_for(FaultPlan(str(log), raise_on_run=(1, 2, 3, 4))),
            launcher=ThreadLauncher(),
            probe=FixedProbe(IDLE_GPU),
            sleep=lambda s: None,
            sampler_factory=lambda i, g: UtilizationSampler("smi", i, g, popen=spawn),
        )

    # test-only: the one runner `_gpu_pass_step` calls
    runners = cast(Any, SimpleNamespace(gpu_pass=gpu_pass))
    out = compose._gpu_pass_step(runners, store, on, "run-t", ())
    assert [o.status for o in out] == [oc.FAILED]
    head = "GPU utilization sampler pid 4242: samples in timings/run-t/gpu_util-gpu_pass-"
    assert out[0].lines[0].startswith(head)
    assert procs and all(p.poll() == 0 for p in procs) and _timing_threads() == []


class InterruptedSmi(FakeSmi):
    """test-only: alive after terminate (as a POSIX child may be after SIGTERM); the graceful wait is interrupted."""

    def terminate(self) -> None:
        self.calls.append("terminate")

    def wait(self, timeout: float | None = None) -> int:
        self.calls.append("wait")
        if self._alive and self.calls.count("wait") == 1:
            raise KeyboardInterrupt
        if self._alive:
            raise subprocess.TimeoutExpired("nvidia-smi", timeout or 0)
        return 0


def test_r3_an_interrupt_in_the_graceful_wait_kills_and_reaps_then_propagates() -> None:
    proc = InterruptedSmi([])
    sampler = UtilizationSampler("nvidia-smi", 1.0, [0], popen=lambda argv: proc)
    sampler.start()
    with pytest.raises(KeyboardInterrupt):
        sampler.stop()
    assert proc.calls == ["terminate", "wait", "kill", "wait"] and proc.poll() == 0
    assert sampler._proc is None  # reaped: released only now

    alive = InterruptedSmi([])
    alive.kill = lambda: alive.calls.append("kill")  # type: ignore[method-assign]  # test-only: survives a kill
    keeper = UtilizationSampler("nvidia-smi", 1.0, [0], popen=lambda argv: alive)
    keeper.start()
    with pytest.raises(KeyboardInterrupt):
        keeper.stop()
    assert keeper._proc is alive  # not reaped: the handle is kept, so a later stop can end it


def test_r4_the_score_outcome_shows_the_sampler_pid_key_and_notes(root: Path) -> None:
    from curation.cli import outcome as oc

    store, _, _ = build_decoded(root, 2)
    log = root / "events"
    log.mkdir()
    on = settings_of(root, **{"gpu_pass.profiling.sample_s": 0.5})
    report = _run(
        store,
        on,
        log,
        sampler_factory=lambda i, g: UtilizationSampler("smi", i, g, popen=lambda a: FakeSmi([])),
    )
    lines = oc.from_gpu_pass(report).lines
    assert f"GPU utilization sampler pid 4242: samples in {report.sampler_key}" in lines
    assert pq.read_schema(io.BytesIO(store.backend.read(report.sampler_key))).metadata[b"pid"] == b"4242"
    _redo(store)
    missing = _run(store, on, log, sampler_factory=lambda i, g: None)
    assert oc.from_gpu_pass(missing).lines == (
        "warning: GPU utilization sampler: gpu_pass.profiling.sample_s is set but nvidia-smi was not found: no samples",
    )


def test_r5_an_interval_beyond_the_millisecond_range_is_refused_and_a_bad_launch_is_a_note(
    root: Path,
) -> None:
    from curation.sampler_limits import SAMPLE_S_MAX

    assert (
        settings_of(root, **{"gpu_pass.profiling.sample_s": SAMPLE_S_MAX}).profiling_sample_s == SAMPLE_S_MAX
    )
    assert UtilizationSampler("smi", SAMPLE_S_MAX, [0]).argv()[-1] == "-lms=2147483647"
    for bad in (SAMPLE_S_MAX + 0.001, 1e307):
        with pytest.raises(GpuPassConfigError, match="gpu_pass.profiling.sample_s must be <="):
            settings_of(root, **{"gpu_pass.profiling.sample_s": bad})
    spawned: list[list[str]] = []

    def spawn(argv: list[str]) -> FakeSmi:
        spawned.append(argv)
        return FakeSmi([])

    huge = UtilizationSampler("smi", 1e307, [0], popen=spawn)
    with pytest.raises(ValueError, match="is above"):
        huge.start()
    assert spawned == []  # refused before any process exists
    store, _, _ = build_decoded(root, 2)
    log = root / "events"
    log.mkdir()
    report = _run(
        store, settings_of(root, **{"gpu_pass.profiling.sample_s": 1}), log, sampler_factory=lambda i, g: huge
    )
    assert report.shards and report.sampler_note.startswith("the sampler did not start: ValueError")


class LateThread(threading.Thread):
    """test-only: the reader body runs only when `stop` joins it (a reader slower than a fast stop)."""

    def start(self) -> None:
        pass

    def join(self, timeout: float | None = None) -> None:
        self.run()


def test_r6_a_fast_stop_keeps_the_samples_and_an_early_exit_is_reported(root: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr("curation.timing.threading.Thread", LateThread)
    proc = FakeSmi(["0, 87, 1024\n"])
    sampler = UtilizationSampler("nvidia-smi", 1.0, [0], popen=lambda argv: proc, clock=lambda: 1.0)
    sampler.start()
    sampler.stop()
    monkeypatch.undo()
    assert sampler.rows == [(1.0, 0, 87.0, 1024.0)] and sampler.reader_error == ""

    gone = FakeSmi([])
    gone._alive = False
    gone.poll = lambda: 2  # type: ignore[method-assign]  # test-only: the child exited with code 2 before the stop
    store, _, _ = build_decoded(root, 2)
    log = root / "events"
    log.mkdir()
    early = UtilizationSampler("nvidia-smi", 1.0, [0], popen=lambda argv: gone)
    report = _run(
        store,
        settings_of(root, **{"gpu_pass.profiling.sample_s": 1}),
        log,
        sampler_factory=lambda i, g: early,
    )
    assert report.sampler_note == "the sampler exited before the pass ended (return code 2)"
    assert gone.calls == []  # an exited child is not terminated again


def test_r7_the_help_lists_the_timings_mode() -> None:
    from curation.cli.compose import MODES
    from curation.cli.main import _parser

    assert "timings" in MODES and "timings" in _parser().format_help()


# ---- fix round 3 (Codex E1-E3): each test fails on 99988bf ---------------------------------------------------------
def _committed(store: Storage, stage: str) -> int:
    return sum(1 for p in store.list_pages(f"registry/state/{stage}", shallow=True) for _ in p.items)


def test_e1_the_timing_write_runs_once_after_every_shard_of_the_pass_settled(
    root: Path, monkeypatch: Any
) -> None:
    store, _, _ = build_decoded(root, 6)
    log = root / "events"
    log.mkdir()
    real = timing.write_table
    committed_at_write: list[int] = []

    def watch(store_: Storage, key: str, table: Any) -> None:
        if "/gpu_pass/" in key:  # S2 timing: how many S2 shards had committed when it ran
            committed_at_write.append(_committed(store_, "gpu_pass"))
        real(store_, key, table)

    monkeypatch.setattr(timing, "write_table", watch)
    # the probe lists one GPU: one worker takes the shards in turn
    report = _run(store, settings_of(root), log)
    n = len(report.shards)
    assert n >= 2 and report.devices == [0]
    # no timing I/O between one shard's `done` and the next dispatch: one write, after the last commit
    assert committed_at_write == [n] and report.timing_key and report.timing_note == ""


class GrowingProbe:
    """test-only `nvidia-smi` probe: GPU 0 idle until `grown`, then 256 MiB above its baseline."""

    def __init__(self) -> None:
        self.grown = False

    def read(self) -> dict[int, Any]:
        from curation.gpu_pass.devices import VramReading

        return {0: VramReading(0, 256.0 if self.grown else 0.0, 8192.0)}


def _score_step(store: Storage, root: Path, log: Path, probe: Any, popen: Any) -> list[Any]:
    """S2 through the real `score` step (`compose._gpu_pass_step`) with test-only doubles."""
    from types import SimpleNamespace

    from curation.cli import compose

    def gpu_pass(store_: Storage, gpu: GpuPassSettings, run_id: str, reference_rules: Any) -> Any:
        return gp_run.run_gpu_pass(
            store_,
            gpu,
            run_id=run_id,
            adapter_factory=factory_for(FaultPlan(str(log))),
            launcher=ThreadLauncher(),
            probe=probe,
            sleep=lambda s: None,
            sampler_factory=lambda i, g: UtilizationSampler("smi", i, g, popen=popen),
        )

    on = settings_of(root, **{"gpu_pass.profiling.sample_s": 0.5})
    return compose._gpu_pass_step(cast(Any, SimpleNamespace(gpu_pass=gpu_pass)), store, on, RUN, ())


def test_e2_a_failed_post_pass_vram_check_keeps_the_sampler_evidence_in_score(root: Path) -> None:
    from curation.cli import outcome as oc

    store, _, _ = build_decoded(root, 2)
    log = root / "events"
    log.mkdir()
    probe = GrowingProbe()
    procs: list[FakeSmi] = []

    def spawn(argv: list[str]) -> FakeSmi:
        proc = FakeSmi([])
        real_terminate = proc.terminate

        def terminate() -> None:
            # the sampler stops after teardown, before the post-pass check: VRAM grows now
            probe.grown = True
            real_terminate()

        proc.terminate = terminate  # type: ignore[method-assign]
        procs.append(proc)
        return proc

    out = _score_step(store, root, log, probe, spawn)
    assert [o.status for o in out] == [oc.FAILED] and "+256 MiB" in out[0].detail  # the VRAM failure stays
    assert out[0].lines[0].startswith("GPU utilization sampler pid 4242: samples in timings/run-t/gpu_util-")
    assert _committed(store, "gpu_pass") > 0 and procs and procs[0].poll() == 0 and _timing_threads() == []


class UnkillableSmi(FakeSmi):
    """test-only: a child that ignores terminate and its first `kills_ignored` kills (None: every kill)."""

    def __init__(self, kills_ignored: int | None) -> None:
        super().__init__([])
        self.kills_ignored = kills_ignored

    def terminate(self) -> None:
        self.calls.append("terminate")

    def kill(self) -> None:
        self.calls.append("kill")
        if self.kills_ignored is not None and self.calls.count("kill") > self.kills_ignored:
            self._alive = False


def test_e3_a_sampler_alive_after_the_final_reap_fails_score_with_its_pid(root: Path) -> None:
    from curation.cli import outcome as oc
    from curation.timing import SAMPLER_STOP_TRIES

    store, _, _ = build_decoded(root, 2)
    log = root / "events"
    log.mkdir()
    stuck = UnkillableSmi(None)
    out = _score_step(store, root, log, FixedProbe(IDLE_GPU), lambda argv: stuck)
    assert [o.status for o in out] == [oc.FAILED] and oc.exit_code(out) == oc.EXIT_FAILED
    assert "lifecycle defect" in out[0].detail and "pid 4242" in out[0].detail
    assert "error: GPU utilization sampler pid 4242 is still running: stop it by that PID" in out[0].lines
    assert stuck.calls.count("terminate") == SAMPLER_STOP_TRIES  # bounded: never an endless retry
    assert _committed(store, "gpu_pass") > 0  # the committed shards stay
    _redo(store)  # the pass itself raises, carrying the PID in its report
    on = settings_of(root, **{"gpu_pass.profiling.sample_s": 0.5})
    again = UnkillableSmi(None)
    stuck_factory = lambda i, g: UtilizationSampler("smi", i, g, popen=lambda a: again)  # noqa: E731
    with pytest.raises(GpuPassError, match="lifecycle defect") as info:
        _run(store, on, log, sampler_factory=stuck_factory)
    assert info.value.report.sampler_alive_pid == 4242  # type: ignore[attr-defined]

    # a delayed reap (alive after terminate and two kills) is retried and ends with the child reaped, no defect
    _redo(store)
    late = UnkillableSmi(2)
    report = _run(
        store, on, log, sampler_factory=lambda i, g: UtilizationSampler("smi", i, g, popen=lambda argv: late)
    )
    assert late.poll() == 0 and report.sampler_alive_pid is None and report.sampler_key
    assert _timing_threads() == []
