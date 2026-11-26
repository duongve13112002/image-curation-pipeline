"""T-030 Part 1: timing evidence. Timing lives in one Parquet file per pass under `timings/<run_id>/<stage>/`, written
once at the end of the pass; no committed shard file (tables or meta) changes; the utilization sampler is owned,
started and stopped by the pass (CPU double for `nvidia-smi`, labelled test-only)."""

from __future__ import annotations

import io
import json
import subprocess
import threading
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import IO, Any, cast

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from curation import timing
from curation.gpu_pass import run as gp_run
from curation.gpu_pass.errors import GpuPassError
from curation.gpu_pass.settings import GpuPassConfigError, GpuPassSettings
from curation.storage import Storage
from curation.timing import (
    Meter,
    Schedule,
    UtilizationSampler,
    collect,
    record_pass,
    report_lines,
    summarize,
    timing_doc,
)
from gp_doubles import FaultPlan, factory_for
from gp_helpers import IDLE_GPU, FixedProbe, ThreadLauncher, build_decoded, gp_values, settings_of


@pytest.fixture
def decoded_store(root: Path, request: pytest.FixtureRequest) -> Callable[[int], Storage]:
    def make(count: int) -> Storage:
        store, _, _ = build_decoded(root, count)
        request.addfinalizer(store.close)
        return store

    return make


EAGER = Schedule("eager", True)  # the schedule of the profiles these tests run (`gp_values`: eager)

S2_MODEL_FIELDS = ("slots", "load_s", "forward_s", "batches", "items", "peak_vram_mb")


class FakeSmi:
    """test-only double of an `nvidia-smi -lms` process: yields scripted lines, records terminate/kill/wait."""

    def __init__(self, lines: list[str], *, hang: bool = False) -> None:
        self.stdout: IO[str] | None = io.StringIO("".join(lines))
        self.pid = 4242
        self.calls: list[str] = []
        self._alive = True
        self._exited = threading.Event()
        self._hang = hang

    def poll(self) -> int | None:
        return None if self._alive else 0

    def terminate(self) -> None:
        self.calls.append("terminate")
        if not self._hang:
            self._alive = False
            self._exited.set()

    def kill(self) -> None:
        self.calls.append("kill")
        self._alive = False
        self._exited.set()

    def wait(self, timeout: float | None = None) -> int:
        self.calls.append("wait")
        if not self._exited.wait(timeout):
            raise subprocess.TimeoutExpired("nvidia-smi", timeout or 0)
        code = self.poll()
        assert code is not None
        return code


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
    sampler = UtilizationSampler(
        "nvidia-smi", 0.25, [0, 1], popen=lambda argv: proc, clock=lambda: 7.0, teardown_timeout_s=0.5
    )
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
    assert sorted(proc.calls) == ["kill", "wait"]
    assert sampler.rows == [(7.0, 0, 87.0, 1024.0), (7.0, 1, 12.0, 2048.0)] and sampler.bad_lines == 1
    assert sampler.table().num_rows == 2


def test_sampler_that_ignores_terminate_is_killed() -> None:
    proc = FakeSmi([], hang=True)
    sampler = UtilizationSampler("nvidia-smi", 1.0, [0], popen=lambda argv: proc, teardown_timeout_s=0.5)
    sampler.start()
    sampler.stop()
    assert sorted(proc.calls) == ["kill", "wait"]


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


def test_committed_files_are_byte_identical_with_timing_off_and_on(
    root: Path, decoded_store: Callable[[int], Storage], monkeypatch: Any
) -> None:
    store = decoded_store(6)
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
            UtilizationSampler(
                "nvidia-smi",
                interval,
                gpus,
                popen=lambda argv: FakeSmi(["0, 50, 10\n"]),
                teardown_timeout_s=0.5,
            )
        )
        return made[-1]

    on = _run(store, settings_of(root, **{"gpu_pass.profiling.sample_s": 0.5}), log, sampler_factory=factory)
    assert _files(store) == files_off
    assert len(made) == 1 and made[0].devices == [0] and on.sampler_pid == 4242
    assert on.sampler_key.startswith("timings/run-t/gpu_util-gpu_pass-") and not made[0].owned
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

    key, lines = summarize(store, RUN, EAGER)
    assert key == f"timings/{RUN}/timings.parquet"
    assert pq.read_table(io.BytesIO(store.backend.read(key))).num_rows == table.num_rows
    assert any(line.startswith("gpu_pass:") for line in lines)
    assert any("decode-bound share" in line for line in lines)
    assert not any(line.startswith("timing missing") for line in lines)
    assert report_lines(table, 0.5, schedule=EAGER)[-1] == "non-representative content share: 0.500"
    assert lines[0] == "schedule mode: eager (profile), verified"


def test_a_missing_timing_file_is_reported_missing_and_a_failed_write_is_a_note(
    root: Path, decoded_store: Callable[[int], Storage], monkeypatch: Any
) -> None:
    store = decoded_store(4)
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
    lines = summarize(store, RUN, EAGER)[1][1:]  # after the schedule line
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


def test_sampler_is_stopped_when_the_pass_fails(
    root: Path, decoded_store: Callable[[int], Storage], monkeypatch: Any
) -> None:
    store = decoded_store(2)
    log = root / "events"
    log.mkdir()
    procs: list[FakeSmi] = []

    def factory(interval: float, gpus: list[int]) -> UtilizationSampler:
        procs.append(FakeSmi([]))
        return UtilizationSampler(
            "nvidia-smi", interval, gpus, popen=lambda argv: procs[-1], teardown_timeout_s=0.5
        )

    def boom(*_: Any, **__: Any) -> None:
        raise RuntimeError("drive failed")

    monkeypatch.setattr(gp_run, "drive", boom)
    with pytest.raises(RuntimeError, match="drive failed"):
        _run(store, settings_of(root, **{"gpu_pass.profiling.sample_s": 1}), log, sampler_factory=factory)
    assert procs and sorted(procs[0].calls) == ["kill", "wait"]


def test_sampler_never_starts_when_null_or_on_cpu(
    root: Path, decoded_store: Callable[[int], Storage]
) -> None:
    store = decoded_store(2)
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
    root: Path, decoded_store: Callable[[int], Storage], monkeypatch: Any
) -> None:
    store = decoded_store(2)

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
    root: Path, decoded_store: Callable[[int], Storage], monkeypatch: Any
) -> None:
    store = decoded_store(2)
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


def test_d1_a_timing_writer_failure_never_leaves_the_pass_waiting(
    root: Path, decoded_store: Callable[[int], Storage], monkeypatch: Any
) -> None:
    store = decoded_store(2)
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


def test_d3_an_interrupted_sampler_start_still_reaps_the_child(
    root: Path, decoded_store: Callable[[int], Storage]
) -> None:
    store = decoded_store(2)
    log = root / "events"
    log.mkdir()
    proc = InterruptingSmi([])
    on = settings_of(root, **{"gpu_pass.profiling.sample_s": 0.5})

    def make(interval_s: float, gpus: list[int]) -> UtilizationSampler:
        return UtilizationSampler("smi", interval_s, gpus, popen=lambda a: proc, teardown_timeout_s=0.5)

    with pytest.raises(KeyboardInterrupt):
        _run(store, on, log, sampler_factory=make)
    assert sorted(proc.calls) == ["kill", "wait"] and proc.poll() == 0  # stopped and reaped by the pass
    assert _timing_threads() == []


class UnstartableThread(threading.Thread):
    """test-only: the reader thread cannot be started, so it never runs."""

    def start(self) -> None:
        raise RuntimeError("can't start new thread")


def test_d3_a_reader_that_cannot_start_leaves_a_stoppable_sampler(monkeypatch: Any) -> None:
    # T-030 extra round 2: the reader is a completion record (`teardown.Body`); a start that raised an `Exception`
    # leaves it settled (the thread never ran), so the stop releases the sampler without waiting for a reader
    proc = FakeSmi([])
    sampler = UtilizationSampler("nvidia-smi", 1.0, [0], popen=lambda argv: proc, teardown_timeout_s=0.5)
    import _thread

    from curation.external import ExternalCommand

    original = _thread.start_new_thread

    def start(target: Any, args: Any) -> int:
        if getattr(target, "__func__", None) is ExternalCommand._consume:
            raise RuntimeError("can't start new thread")
        return original(target, args)

    monkeypatch.setattr(_thread, "start_new_thread", start)
    with pytest.raises(OSError, match="can't start new thread"):
        sampler.start()
    monkeypatch.undo()
    assert not sampler.reader_alive
    sampler.stop()  # never-started reader: nothing to wait for
    assert sorted(proc.calls) == ["kill", "wait"] and not sampler.owned


def test_d4_a_failed_score_keeps_the_sampler_evidence(
    root: Path, decoded_store: Callable[[int], Storage]
) -> None:
    from types import SimpleNamespace

    from curation.cli import compose
    from curation.cli import outcome as oc

    store = decoded_store(2)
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
            sampler_factory=lambda i, g: UtilizationSampler("smi", i, g, popen=spawn, teardown_timeout_s=0.5),
        )

    # test-only: the one runner `_gpu_pass_step` calls
    runners = cast(Any, SimpleNamespace(gpu_pass=gpu_pass))
    out = compose._gpu_pass_step(runners, store, on, "run-t", ())
    assert [o.status for o in out] == [oc.FAILED]
    head = "GPU utilization sampler pid 4242: samples in timings/run-t/gpu_util-gpu_pass-"
    assert out[0].lines[0].startswith(head)
    assert procs and all(p.poll() == 0 for p in procs) and _timing_threads() == []


class InterruptedSmi(FakeSmi):
    """The status observation is interrupted after the signal was issued."""

    def kill(self) -> None:
        super().kill()

    def wait(self, timeout: float | None = None) -> int:
        self.calls.append("wait")
        assert self._exited.wait(5)
        raise KeyboardInterrupt


def test_r3_an_interrupt_in_the_graceful_wait_kills_and_reaps_then_propagates() -> None:
    proc = InterruptedSmi([])
    sampler = UtilizationSampler("nvidia-smi", 1.0, [0], popen=lambda argv: proc, teardown_timeout_s=0.5)
    sampler.start()
    with pytest.raises(KeyboardInterrupt):
        sampler.stop()
    assert sorted(proc.calls) == ["kill", "wait"] and proc.poll() == 0
    assert not sampler.owned  # reaped: released only now

    alive = InterruptedSmi([])

    def ignore_kill() -> None:
        alive.calls.append("kill")
        alive._exited.set()  # release the faulted wait; the independent poll still sees no exit

    alive.kill = ignore_kill  # type: ignore[method-assign]
    keeper = UtilizationSampler("nvidia-smi", 1.0, [0], popen=lambda argv: alive, teardown_timeout_s=0.5)
    keeper.start()
    with pytest.raises(KeyboardInterrupt):
        keeper.stop()
    assert keeper.owned and keeper.abandoned is not None and keeper.abandoned.code is None


def test_r4_the_score_outcome_shows_the_sampler_pid_key_and_notes(
    root: Path, decoded_store: Callable[[int], Storage]
) -> None:
    from curation.cli import outcome as oc

    store = decoded_store(2)
    log = root / "events"
    log.mkdir()
    on = settings_of(root, **{"gpu_pass.profiling.sample_s": 0.5})
    report = _run(
        store,
        on,
        log,
        sampler_factory=lambda i, g: UtilizationSampler(
            "smi", i, g, popen=lambda a: FakeSmi([]), teardown_timeout_s=0.5
        ),
    )
    lines = oc.from_gpu_pass(report).lines
    assert f"GPU utilization sampler pid 4242: samples in {report.sampler_key}" in lines
    assert pq.read_schema(io.BytesIO(store.backend.read(report.sampler_key))).metadata[b"pid"] == b"4242"
    _redo(store)
    missing = _run(store, on, log, sampler_factory=lambda i, g: None)
    # T-GPUSTART: the evidence-only durations line is asserted in test_gpustart; the sampler lines are the subject here
    assert tuple(ln for ln in oc.from_gpu_pass(missing).lines if not ln.startswith("worker lifecycle")) == (
        "warning: GPU utilization sampler: gpu_pass.profiling.sample_s is set but nvidia-smi was not found: no samples",
    )


def test_r5_an_interval_beyond_the_millisecond_range_is_refused_and_a_bad_launch_is_a_note(
    root: Path,
    decoded_store: Callable[[int], Storage],
) -> None:
    from curation.sampler_limits import SAMPLE_S_MAX

    assert (
        settings_of(root, **{"gpu_pass.profiling.sample_s": SAMPLE_S_MAX}).profiling_sample_s == SAMPLE_S_MAX
    )
    assert (
        UtilizationSampler("smi", SAMPLE_S_MAX, [0], teardown_timeout_s=0.5).argv()[-1] == "-lms=2147483647"
    )
    for bad in (SAMPLE_S_MAX + 0.001, 1e307):
        with pytest.raises(GpuPassConfigError, match="gpu_pass.profiling.sample_s must be <="):
            settings_of(root, **{"gpu_pass.profiling.sample_s": bad})
    spawned: list[list[str]] = []

    def spawn(argv: list[str]) -> FakeSmi:
        spawned.append(argv)
        return FakeSmi([])

    huge = UtilizationSampler("smi", 1e307, [0], popen=spawn, teardown_timeout_s=0.5)
    with pytest.raises(ValueError, match="is above"):
        huge.start()
    assert spawned == []  # refused before any process exists
    store = decoded_store(2)
    log = root / "events"
    log.mkdir()
    report = _run(
        store, settings_of(root, **{"gpu_pass.profiling.sample_s": 1}), log, sampler_factory=lambda i, g: huge
    )
    assert report.shards and report.sampler_note.startswith("the sampler did not start: ValueError")


class LateThread(threading.Thread):
    """test-only: the reader body runs only once the child was told to stop (a reader slower than a fast stop)."""

    gate = threading.Event()

    def run(self) -> None:
        LateThread.gate.wait(30)
        super().run()


def test_r6_a_fast_stop_keeps_the_samples_and_an_early_exit_is_reported(
    root: Path, decoded_store: Callable[[int], Storage], monkeypatch: Any
) -> None:
    LateThread.gate.clear()
    from curation.external import ExternalCommand

    consume = ExternalCommand._consume

    def held(self: ExternalCommand, *args: Any) -> None:
        assert LateThread.gate.wait(5)
        consume(self, *args)

    monkeypatch.setattr(ExternalCommand, "_consume", held)
    proc = FakeSmi(["0, 87, 1024\n"])
    told = proc.kill

    def terminate() -> None:
        told()
        LateThread.gate.set()  # only now does the reader first run: `stop` waits for its completion record

    proc.kill = terminate  # type: ignore[method-assign]
    sampler = UtilizationSampler(
        "nvidia-smi", 1.0, [0], popen=lambda argv: proc, clock=lambda: 1.0, teardown_timeout_s=0.5
    )
    sampler.start()
    sampler.stop()
    monkeypatch.undo()
    assert sampler.rows == [(1.0, 0, 87.0, 1024.0)] and sampler.reader_error == ""

    gone = FakeSmi([])
    gone._alive = False
    gone._exited.set()
    gone.poll = lambda: 2  # type: ignore[method-assign]  # test-only: the child exited with code 2 before the stop
    store = decoded_store(2)
    log = root / "events"
    log.mkdir()
    early = UtilizationSampler("nvidia-smi", 1.0, [0], popen=lambda argv: gone, teardown_timeout_s=0.5)
    report = _run(
        store,
        settings_of(root, **{"gpu_pass.profiling.sample_s": 1}),
        log,
        sampler_factory=lambda i, g: early,
    )
    assert report.sampler_note == "the sampler exited before the pass ended (return code 2)"
    assert gone.calls == ["wait"]  # one independent status observation, zero signals


def test_r7_the_help_lists_the_timings_mode() -> None:
    from curation.cli.compose import MODES
    from curation.cli.main import _parser

    assert "timings" in MODES and "timings" in _parser().format_help()


# ---- fix round 3 (Codex E1-E3): each test fails on 99988bf ---------------------------------------------------------
def _committed(store: Storage, stage: str) -> int:
    return sum(1 for p in store.list_pages(f"registry/state/{stage}", shallow=True) for _ in p.items)


def test_e1_the_timing_write_runs_once_after_every_shard_of_the_pass_settled(
    root: Path, decoded_store: Callable[[int], Storage], monkeypatch: Any
) -> None:
    store = decoded_store(6)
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

    # test-only: how long one read may run once started (`NvidiaSmiProbe.allowance_s`, T-GPUSTART fix round 1 D2-2);
    # the read at the poll deadline needs it like the real probe's query timeout
    allowance_s = 1.0

    def __init__(self) -> None:
        self.grown = False

    def read(self) -> dict[int, Any]:
        from curation.gpu_pass.devices import VramReading

        return {0: VramReading(0, 256.0 if self.grown else 0.0, 8192.0)}


def _score_step(
    store: Storage, root: Path, log: Path, probe: Any, popen: Any, launcher: Any = None
) -> list[Any]:
    """S2 through the real `score` step (`compose._gpu_pass_step`) with test-only doubles."""
    from types import SimpleNamespace

    from curation.cli import compose

    def gpu_pass(store_: Storage, gpu: GpuPassSettings, run_id: str, reference_rules: Any) -> Any:
        return gp_run.run_gpu_pass(
            store_,
            gpu,
            run_id=run_id,
            adapter_factory=factory_for(FaultPlan(str(log))),
            launcher=launcher or ThreadLauncher(),
            probe=probe,
            sleep=lambda s: None,
            sampler_factory=lambda i, g: UtilizationSampler("smi", i, g, popen=popen, teardown_timeout_s=0.5),
        )

    on = settings_of(root, **{"gpu_pass.profiling.sample_s": 0.5})
    return compose._gpu_pass_step(cast(Any, SimpleNamespace(gpu_pass=gpu_pass)), store, on, RUN, ())


def test_e2_a_failed_post_pass_vram_check_keeps_the_sampler_evidence_in_score(
    root: Path, decoded_store: Callable[[int], Storage]
) -> None:
    from curation.cli import outcome as oc

    store = decoded_store(2)
    log = root / "events"
    log.mkdir()
    probe = GrowingProbe()
    procs: list[FakeSmi] = []

    def spawn(argv: list[str]) -> FakeSmi:
        proc = FakeSmi([])
        real_terminate = proc.kill

        def terminate() -> None:
            # the sampler stops after teardown, before the post-pass check: VRAM grows now
            probe.grown = True
            real_terminate()

        proc.kill = terminate  # type: ignore[method-assign]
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
            self._exited.set()


def test_e3_a_sampler_alive_after_the_final_reap_fails_score_with_its_pid(
    root: Path, decoded_store: Callable[[int], Storage]
) -> None:
    from curation.cli import outcome as oc

    store = decoded_store(2)
    log = root / "events"
    log.mkdir()
    stuck = UnkillableSmi(None)
    out = _score_step(store, root, log, FixedProbe(IDLE_GPU), lambda argv: stuck)
    assert [o.status for o in out] == [oc.FAILED] and oc.exit_code(out) == oc.EXIT_FAILED
    assert "lifecycle defect" in out[0].detail and "pid 4242" in out[0].detail
    assert "error: GPU utilization sampler pid 4242 is still running: stop it by that PID" in out[0].lines
    assert stuck.calls.count("kill") == 1 and "terminate" not in stuck.calls
    stuck._exited.set()
    assert _committed(store, "gpu_pass") > 0  # the committed shards stay
    _redo(store)  # the pass itself raises, carrying the PID in its report
    on = settings_of(root, **{"gpu_pass.profiling.sample_s": 0.5})
    again = UnkillableSmi(None)

    def stuck_factory(i: float, g: list[int]) -> UtilizationSampler:
        return UtilizationSampler("smi", i, g, popen=lambda a: again, teardown_timeout_s=0.5)

    with pytest.raises(GpuPassError, match="lifecycle defect") as info:
        _run(store, on, log, sampler_factory=stuck_factory)
    assert info.value.report.sampler_alive_pid == 4242  # type: ignore[attr-defined]

    # a delayed reap (alive after terminate and two kills) is retried and ends with the child reaped, no defect
    _redo(store)
    again._exited.set()
    late = UnkillableSmi(0)
    report = _run(
        store,
        on,
        log,
        sampler_factory=lambda i, g: UtilizationSampler(
            "smi", i, g, popen=lambda argv: late, teardown_timeout_s=0.5
        ),
    )
    assert late.poll() == 0 and report.sampler_alive_pid is None and report.sampler_key
    assert _timing_threads() == []


# ---- extra round 1: review 4 (F1-F3) and the design verdict (D1-D3) --------------------------------------------------
ALIVE_LINE = "error: GPU utilization sampler pid 4242 is still running: stop it by that PID"


class LateSmi(FakeSmi):
    """test-only (review 4 F1): kill never works, terminate works from call `reaped_at` on (None: never), and the
    first graceful wait is interrupted."""

    def __init__(self, reaped_at: int | None) -> None:
        super().__init__([])
        self.reaped_at = reaped_at

    def kill(self) -> None:
        self.calls.append("kill")
        self._alive = self.reaped_at is None
        self._exited.set()

    def wait(self, timeout: float | None = None) -> int:
        assert self._exited.wait(5)
        raise KeyboardInterrupt


class FailingLauncher(ThreadLauncher):
    """test-only: no worker can start: an ordinary primary error of the pass that is not a `GpuPassError`."""

    def start(self, args: Any, jobs: Any, results: Any) -> Any:
        raise OSError("spawn failed")


def _score_run(
    store: Storage, root: Path, log: Path, probe: Any, popen: Any, launcher: Any = None
) -> dict[str, list[Any]]:
    """S2 as a step of the real `compose.run_steps` (serial: S2 is a one-step wave of the `score` graph), followed by
    a step that needs it."""
    from curation.cli import compose
    from curation.cli import outcome as oc

    steps = [
        compose.Step("S2 gpu_pass", lambda: _score_step(store, root, log, probe, popen, launcher)),
        compose.Step("after", lambda: [oc.Outcome("after", oc.DONE)], ("S2 gpu_pass",)),
    ]
    return compose.run_steps(steps, parallel=False)


@pytest.mark.parametrize("reaped_at", [2, None])
def test_f1_an_interrupt_in_the_first_reap_spends_the_remaining_stop_and_score_keeps_the_pid(
    root: Path, decoded_store: Callable[[int], Storage], reaped_at: int | None
) -> None:
    from curation.cli import outcome as oc

    store = decoded_store(2)
    log = root / "events"
    log.mkdir()
    smi = LateSmi(reaped_at)
    by_name = _score_run(store, root, log, FixedProbe(IDLE_GPU), lambda argv: smi)
    out = by_name["S2 gpu_pass"]
    assert [o.status for o in out] == [oc.FAILED] and out[0].detail == "interrupted: KeyboardInterrupt"
    assert by_name["after"][0].status == oc.SKIPPED  # the run stops: the held interrupt is never swallowed
    assert smi.calls.count("kill") == 1 and "terminate" not in smi.calls
    if reaped_at is None:  # still alive after the bound: the PID reaches the interrupted outcome
        assert ALIVE_LINE in out[0].lines and smi.poll() is None
    else:
        assert ALIVE_LINE not in out[0].lines and smi.poll() == 0
        assert out[0].lines[0].startswith("GPU utilization sampler pid 4242: samples in timings/run-t/")
    assert _committed(store, "gpu_pass") > 0 and _timing_threads() == []


def _patch_writers(monkeypatch: Any, marker: str, patch: Any) -> list[str]:
    """test-only: `patch(writer)` changes the real writer of every evidence key that holds `marker`; the keys."""
    real_open = Storage.open_writer
    keys: list[str] = []

    def open_writer(self: Storage, key: str) -> Any:
        writer = real_open(self, key)
        if key.startswith("timings/") and marker in key:
            keys.append(key)
            patch(writer)
        return writer

    monkeypatch.setattr(Storage, "open_writer", open_writer)
    return keys


def _interrupted_after_write(writer: Any) -> None:
    """The real write lands its bytes, then Ctrl-C arrives before the commit (review 4 F2)."""
    real_write = writer.write

    def write(data: bytes) -> int:
        real_write(data)
        raise KeyboardInterrupt

    writer.write = write


@pytest.mark.parametrize("marker", ["/gpu_pass/", "/gpu_util-"])
def test_f2_an_interrupted_evidence_write_never_skips_the_vram_check(
    root: Path, decoded_store: Callable[[int], Storage], monkeypatch: Any, marker: str
) -> None:
    from curation.gpu_pass import devices

    store = decoded_store(4)
    log = root / "events"
    log.mkdir()
    checks: list[int] = []
    real_check = devices.check_returned

    def counted(*args: Any, **kwargs: Any) -> Any:
        checks.append(1)
        return real_check(*args, **kwargs)

    monkeypatch.setattr(devices, "check_returned", counted)
    keys = _patch_writers(monkeypatch, marker, _interrupted_after_write)
    smi = FakeSmi([])
    on = settings_of(root, **{"gpu_pass.profiling.sample_s": 0.5})
    popen = lambda argv: smi  # noqa: E731
    with pytest.raises(KeyboardInterrupt) as info:
        _run(
            store,
            on,
            log,
            sampler_factory=lambda i, g: UtilizationSampler("smi", i, g, popen=popen, teardown_timeout_s=0.5),
        )
    report = info.value.report  # type: ignore[attr-defined]
    assert checks == [1] and len(keys) == 1  # the configured check ran, before the optional write
    assert report.after and report.vram_error == "" and smi.poll() == 0 and _timing_threads() == []
    assert _committed(store, "gpu_pass") > 0  # the shards stay committed
    if marker == "/gpu_pass/":  # the timing write: nothing published, the shards read as missing
        assert report.timing_key == "" and "interrupted" in report.timing_note and report.sampler_key
        missing = [r for r in collect(store, RUN).to_pylist() if r["timing"] == "missing"]
        assert len(missing) == len(report.shards) > 0
    else:  # the samples write: the later optional write still ran
        assert report.sampler_key == "" and "interrupted" in report.sampler_note and report.timing_key
    monkeypatch.undo()
    assert _run(store, settings_of(root), log).shards == []  # nothing reruns


def test_f3_an_unreadable_timing_file_is_reported_by_key_and_the_summary_still_prints(
    root: Path, decoded_store: Callable[[int], Storage], monkeypatch: Any
) -> None:
    store = decoded_store(2)
    log = root / "events"
    log.mkdir()
    real = timing.write_table

    def refuse(store_: Storage, key: str, table: Any) -> None:
        if "/gpu_pass/" in key:
            raise OSError("disk full")
        real(store_, key, table)

    monkeypatch.setattr(timing, "write_table", refuse)
    first = _run(store, settings_of(root), log)
    monkeypatch.undo()
    assert first.timing_key == "" and first.shards
    before = summarize(store, RUN, EAGER)[1]
    assert before[0].startswith("schedule mode: ") and before[1].startswith("timing missing for ")

    def put(key: str, data: bytes) -> None:
        writer = store.open_writer(key)
        writer.write(data)
        writer.commit()

    # the reviewer's file: an old per-shard sidecar of an obsolete attempt, malformed: never opened
    stale = f"timings/historical/gpu_pass/{first.shards[0].shard_id}-{'b' * 32}.parquet"
    put(stale, b"not parquet")
    assert summarize(store, RUN, EAGER)[1] == before
    # a malformed pass file of another run and a pass file of this run with another schema: reported, by key
    torn = f"timings/historical/gpu_pass/{'c' * 32}.parquet"
    put(torn, b"not parquet")
    sink = io.BytesIO()
    pq.write_table(pa.table({"stage": ["gpu_pass"]}), sink)
    other = f"timings/{RUN}/gpu_pass/{'d' * 32}.parquet"
    put(other, sink.getvalue())
    key, lines = summarize(store, RUN, EAGER)
    head = "warning: timing file unreadable, skipped: "
    warned = [line for line in lines if line.startswith(head)]
    assert sorted(line[len(head) :].split(": ")[0] for line in warned) == sorted([torn, other])
    # the warnings follow the schedule line; the summary is otherwise unchanged
    assert lines[0] == before[0] and lines[1 : 1 + len(warned)] == warned
    assert lines[1 + len(warned) :] == before[1:]
    assert stale not in "\n".join(lines)
    rows = pq.read_table(io.BytesIO(store.backend.read(key))).to_pylist()
    assert rows and all(r["timing"] == "missing" for r in rows if r["stage"] == "gpu_pass")


class StubHandle:
    """test-only worker handle: dies on `dies_on` (None: never); its first `interrupted_joins` joins are interrupted."""

    def __init__(self, pid: int, dies_on: str | None, interrupted_joins: int = 0) -> None:
        self.pid = pid
        self.alive = True
        self.dies_on = dies_on
        self.signalled = threading.Event()
        self.interrupted_joins = interrupted_joins
        self.calls: list[str] = []

    def is_alive(self) -> bool:
        return self.alive

    def join(self, timeout: float | None = None) -> None:
        self.calls.append("join")
        assert self.signalled.wait(3)
        if self.interrupted_joins:
            self.interrupted_joins -= 1
            raise KeyboardInterrupt

    def terminate(self) -> None:
        self.calls.append("terminate")
        self.alive = self.alive and self.dies_on != "terminate"

    def kill(self) -> None:
        self.calls.append("kill")
        self.alive = self.alive and self.dies_on != "kill"
        self.signalled.set()


def test_d1_an_interrupted_worker_join_never_skips_another_worker_and_a_live_worker_gates_timing(
    root: Path,
    decoded_store: Callable[[int], Storage],
) -> None:
    from curation.cli import outcome as oc

    store = decoded_store(2)
    from types import SimpleNamespace

    from curation.gpu_pass.channel import ResultChannel
    from curation.gpu_pass.custody import WorkerLane

    first = StubHandle(11, "kill", interrupted_joins=1)
    second = StubHandle(12, None)
    third = StubHandle(13, "kill")
    handles = [first, second, third]

    class Launcher(ThreadLauncher):
        def start(self, args: Any, jobs: Any, results: Any) -> Any:
            return handles[args.worker_id]

    launcher = Launcher()
    from curation.gpu_pass.bounds import WorkerBounds

    bounds = WorkerBounds(0.25, 0.01, 0.25, 0.25)  # test-only: start, stop, exit, teardown
    results = ResultChannel.open("fixture", launcher, bounds)
    workers = {}
    for wid in range(len(handles)):
        lane = WorkerLane("fixture", "fixture", wid, launcher)
        lane.start(partial(SimpleNamespace, worker_id=wid), results.raw, bounds)
        workers[wid] = gp_run.Worker(lane, lane)
    report = gp_run.PassReport("h")
    with pytest.raises(KeyboardInterrupt):
        gp_run.teardown(workers, results, launcher, 0.01, report)
    assert all(h.calls.count("kill") == 1 and "terminate" not in h.calls for h in handles)
    assert not first.alive and not third.alive
    assert report.workers_alive == {1: 12}  # accounted for: the one worker not seen dead
    gp_run.write_pass_timing(store, "gpu_pass", RUN, report)  # no timing while it could still publish a shard
    assert report.timing_key == "" and "1 worker(s)" in report.timing_note
    assert "worker 1 (pid 12)" in str(gp_run._pass_failure(report))
    assert "error: worker 1 (pid 12) is still running: stop it by that PID" in oc._evidence_lines(report)


def test_d1_an_interrupt_in_the_sampler_stop_still_finishes_the_cleanup() -> None:
    # T-030 extra round 2: the reader is waited for on its completion record, so there is no join left to interrupt
    proc = InterruptedSmi([])  # a terminal exception in the graceful wait of the first stop
    sampler = UtilizationSampler("smi", 0.5, [0], popen=lambda argv: proc, teardown_timeout_s=0.5)
    sampler.start()
    report = gp_run.PassReport("h")
    with pytest.raises(KeyboardInterrupt):
        gp_run._stop_sampler(sampler, report)
    assert proc.poll() == 0 and not sampler.owned and not sampler.reader_alive and sampler.early_exit is None
    assert report.sampler_alive_pid is None and not report.sampler_reader_alive
    assert proc.stdout is not None and proc.stdout.closed and _timing_threads() == []


class BlockedStream:
    """test-only pipe whose reader blocks until `gate` is set (the pipe still held open after the child exited)."""

    def __init__(self) -> None:
        self.gate = threading.Event()
        self.closed = False

    def __iter__(self) -> BlockedStream:
        return self

    def __next__(self) -> str:
        self.gate.wait(30)
        raise StopIteration

    def close(self) -> None:
        self.closed = True


def test_d1_a_reader_still_running_after_its_join_stays_owned_and_fails_the_pass(
    root: Path, decoded_store: Callable[[int], Storage], monkeypatch: Any
) -> None:
    store = decoded_store(2)
    log = root / "events"
    log.mkdir()
    smi, stream = FakeSmi([]), BlockedStream()
    smi.stdout = cast(Any, stream)
    samplers: list[UtilizationSampler] = []

    def factory(interval: float, gpus: list[int]) -> UtilizationSampler:
        samplers.append(
            UtilizationSampler("smi", interval, gpus, popen=lambda argv: smi, teardown_timeout_s=0.5)
        )
        return samplers[0]

    on = settings_of(root, **{"gpu_pass.profiling.sample_s": 0.5})
    try:
        with pytest.raises(GpuPassError, match="stdout=reading") as info:
            _run(store, on, log, sampler_factory=factory)
        report = info.value.report  # type: ignore[attr-defined]
        assert report.sampler_reader_alive and report.sampler_alive_pid is None
        # no samples file and no pipe closed under a running reader
        assert report.sampler_key == "" and not stream.closed
        assert "cutoff" in report.timing_note and not report.timing_key and samplers[0].owned
    finally:
        stream.gate.set()
    command = samplers[0]._command
    assert command is not None and command.wait(time.monotonic() + 5)
    samplers[0].stop()
    assert not samplers[0].owned and stream.closed and _timing_threads() == []


def test_g3_a_decode_pool_close_fails_the_pending_work_first_and_completes_only_on_exit_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decode_lifecycle_doubles import Handle, open_pool

    from curation.decode import pool as pool_mod

    child = Handle(4242, unknown=True)
    pool = open_pool(monkeypatch, [child], tmp_path)
    waiting = pool.submit(b"x")
    with pytest.raises(pool_mod.PoolError, match="4242"):
        pool.close()
    assert isinstance(waiting.exception(timeout=0), pool_mod.PoolError)
    (row,) = pool.unsettled
    assert row.pid == 4242 and row.exit_code is None
    child.unknown = False
    with pytest.raises(pool_mod.PoolError):
        pool.close()
    assert pool.unsettled == (row,) and child.kills == 1


def _publish_then_interrupt(writer: Any) -> None:
    real_commit = writer.commit

    def commit() -> Any:
        real_commit()
        raise KeyboardInterrupt

    writer.commit = commit


def _abort_fails_too(writer: Any) -> None:
    _interrupted_after_write(writer)

    def abort() -> None:
        raise OSError("abort failed")

    writer.abort = abort


def _commit_cleanup_raises_over_the_interrupt(writer: Any) -> None:
    def commit() -> Any:
        try:
            raise KeyboardInterrupt
        except KeyboardInterrupt:
            raise OSError("discard failed")  # noqa: B904 - as a backend cleanup that fails while it handles Ctrl-C

    writer.commit = commit


def _disk_full(writer: Any) -> None:
    def commit() -> Any:
        raise OSError("disk full")

    writer.commit = commit


def test_d2_a_failing_writer_cleanup_never_replaces_the_interrupt_of_an_evidence_write(
    root: Path, decoded_store: Callable[[int], Storage], monkeypatch: Any
) -> None:
    store = decoded_store(2)
    entry = [("shard-a", "a" * 32, timing_doc(1.0, 1, {}))]

    def published() -> list[str]:
        return [k for k in _timing_keys(store, store.run_id, "flags") if k.endswith(".parquet")]

    for patch, text in (
        (_abort_fails_too, "abort failed"),
        (_commit_cleanup_raises_over_the_interrupt, "discard"),
    ):
        _patch_writers(monkeypatch, "/flags/", patch)
        with pytest.raises(KeyboardInterrupt) as info:  # never turned into a `timing not recorded` note
            record_pass(store, "flags", entry)
        assert any(text in note for note in info.value.__notes__)  # the cleanup failure is kept, apart
        monkeypatch.undo()
        assert published() == []  # before publication: no timing file (a failed abort leaves only its temp)
    # an ordinary write failure under a caller's interrupt in flight (a pass's teardown) is still only the note
    _patch_writers(monkeypatch, "/flags/", _disk_full)
    try:
        raise KeyboardInterrupt
    except KeyboardInterrupt:
        key, note = record_pass(store, "flags", entry)
    assert key == "" and "disk full" in note
    monkeypatch.undo()
    # interrupted after the commit published: the abort removes nothing and the file is readable evidence
    _patch_writers(monkeypatch, "/flags/", _publish_then_interrupt)
    with pytest.raises(KeyboardInterrupt):
        record_pass(store, "flags", entry)
    monkeypatch.undo()
    (key,) = published()
    assert pq.read_table(io.BytesIO(store.backend.read(key))).num_rows == 1


class ExitSmi(FakeSmi):
    """test-only: a `SystemExit` arrives in the graceful wait (terminate has no effect, kill works)."""

    def terminate(self) -> None:
        self.calls.append("terminate")

    def wait(self, timeout: float | None = None) -> int:
        self.calls.append("wait")
        if self._alive:
            raise SystemExit(7)
        return 0


def test_d3_secondary_errors_and_an_outranked_primary_reach_score(
    root: Path, decoded_store: Callable[[int], Storage]
) -> None:
    from curation.cli import outcome as oc

    store = decoded_store(2)
    log = root / "events"
    log.mkdir()
    # an ordinary primary that is no `GpuPassError`, a sampler that ignores every kill, VRAM not returned
    probe, stuck = GrowingProbe(), UnkillableSmi(None)
    real_terminate = stuck.kill

    def terminate() -> None:
        probe.grown = True
        real_terminate()

    stuck.kill = terminate  # type: ignore[method-assign]
    out = _score_step(store, root, log, probe, lambda argv: stuck, FailingLauncher())
    assert [o.status for o in out] == [oc.FAILED] and out[0].detail == "OSError: spawn failed"
    assert ALIVE_LINE in out[0].lines  # the PID on this path too
    # T-GPUSTART: the return check has its own window (`worker_exit_timeout_s`), no longer what the stuck sampler
    # left of the CPU clock, so it reads and reports the excess instead of "not verified"; either way it has a line
    assert any("VRAM" in line and "above the baseline" in line for line in out[0].lines)
    stuck._exited.set()

    # Ctrl-C during teardown outranks that primary: the run stops and the primary is still shown
    smi = InterruptedSmi([])
    by_name = _score_run(store, root, log, FixedProbe(IDLE_GPU), lambda argv: smi, FailingLauncher())
    step = by_name["S2 gpu_pass"][0]
    assert (step.status, step.detail) == (oc.FAILED, "interrupted: KeyboardInterrupt")
    assert "error: pass: OSError: spawn failed" in step.lines and by_name["after"][0].status == oc.SKIPPED
    assert smi.poll() == 0 and ALIVE_LINE not in step.lines

    # another terminal exception keeps its own semantics: no interrupted outcome, it leaves `run_steps`
    leaving = ExitSmi([])
    with pytest.raises(SystemExit) as info:
        _score_run(store, root, log, FixedProbe(IDLE_GPU), lambda argv: leaving, FailingLauncher())
    assert info.value.code == 7 and leaving.poll() == 0
    assert "pass: OSError: spawn failed" in info.value.report.secondary  # type: ignore[attr-defined]


def test_d3_the_outcome_of_any_stage_shows_the_pass_report_its_error_carries() -> None:
    from curation.cli import outcome as oc
    from curation.teardown import attach

    report = gp_run.PassReport("h")  # as S3 and S0/S1 attach theirs: no S2 adapter builds these outcomes
    report.secondary.append("VRAM check: GpuPassError: not returned")
    report.workers_alive = {0: 77}
    expected = [
        "error: worker 0 (pid 77) is still running: stop it by that PID",
        "error: VRAM check: GpuPassError: not returned",
    ]
    error, ctrl_c = OSError("parent step"), KeyboardInterrupt()
    attach(error, report)
    attach(ctrl_c, report)
    failed = oc.failed("S3 concepts", error)
    assert failed.detail == "OSError: parent step" and [x for x in failed.lines if x in expected] == expected
    stopped = oc.interrupted("S3 concepts", ctrl_c, "interrupted")
    assert (stopped.status, stopped.detail) == (oc.FAILED, "interrupted: KeyboardInterrupt")
    assert [x for x in stopped.lines if x in expected] == expected
    assert oc.interrupted("S4 dedup", None, "interrupted").lines == ()  # not the step the interrupt stopped
    assert oc.failed("S4 dedup", OSError("no report")).lines == ()


def test_d3_teardown_runs_every_step_and_resolves_in_the_stage_order() -> None:
    from curation.teardown import Teardown

    ran: list[str] = []

    def step(name: str, exc: BaseException | None = None) -> tuple[str, Any]:
        def action() -> None:
            ran.append(name)
            if exc is not None:
                raise exc

        return name, action

    # S3: a parent step's error collected by the stage stays the headline over a failed VRAM check
    parent = OSError("parent step")
    lines: list[str] = []
    seq = Teardown(None, lines)
    seq.run([step("a"), step("VRAM check", RuntimeError("not returned")), step("c"), step("d")])
    assert ran == ["a", "VRAM check", "c", "d"] and lines == ["VRAM check: RuntimeError: not returned"]
    assert seq.resolve([parent]) is parent and lines == ["VRAM check: RuntimeError: not returned"]
    assert parent.__notes__ == lines
    # the first interrupt wins over an earlier ordinary primary and over a later interrupt
    primary, ctrl_c = ValueError("body"), KeyboardInterrupt()
    lines = []
    seq = Teardown(primary, lines)
    seq.run([step("x", ctrl_c), step("y", KeyboardInterrupt()), step("z")])
    assert ran[-3:] == ["x", "y", "z"] and seq.resolve() is ctrl_c
    assert lines == ["y: KeyboardInterrupt", "pass: ValueError: body"]
    assert Teardown(primary, []).resolve() is primary and Teardown().resolve() is None
