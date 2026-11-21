"""T-030 Part 1: timing evidence. Timing lives in per-shard Parquet files under `timings/<run_id>/<stage>/`, written
after the commit; no committed shard file (tables or meta) changes; the utilization sampler is owned, started and
stopped by the pass (CPU double for `nvidia-smi`, labelled test-only)."""

from __future__ import annotations

import io
import json
import subprocess
import threading
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from curation import timing
from curation.gpu_pass import run as gp_run
from curation.gpu_pass import shard as gp_shard
from curation.gpu_pass.settings import GpuPassConfigError, GpuPassSettings
from curation.storage import Storage
from curation.timing import Meter, UtilizationSampler, collect, record, report_lines, summarize, timing_doc
from gp_doubles import FaultPlan, factory_for
from gp_helpers import IDLE_GPU, FixedProbe, ThreadLauncher, build_decoded, gp_values, settings_of

S2_MODEL_FIELDS = ("slots", "load_s", "forward_s", "batches", "items", "peak_vram_mb")


class FakeSmi:
    """test-only double of an `nvidia-smi -lms` process: yields scripted lines, records terminate/kill/wait."""

    def __init__(self, lines: list[str], *, hang: bool = False) -> None:
        self.stdout = io.StringIO("".join(lines))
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
    monkeypatch.setattr(gp_shard, "record", lambda *a, **k: "")
    off = _run(store, settings_of(root), log)
    assert off.sampler_pid is None and off.sampler_key == "" and off.sampler_note == ""
    assert _timing_keys(store, RUN, "gpu_pass") == []
    files_off = _files(store)
    monkeypatch.undo()
    assert all("timing" not in d for d in _meta(store, "gpu_pass", "gpu_meta.json"))
    assert all("timing" not in d for d in _meta(store, "decode", "decode_meta.json"))

    # timing on (recorder and the sampler double), every shard redone: every committed byte, meta files included,
    # is identical, and each committed shard has one timing file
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
    assert len(_timing_keys(store, RUN, "gpu_pass")) == len(_meta(store, "gpu_pass", "gpu_meta.json"))
    decode_run = store.run_id  # S0/S1 ran earlier, in the helper's run
    assert decode_run is not None and decode_run != RUN
    assert len(_timing_keys(store, decode_run, "decode")) == len(_meta(store, "decode", "decode_meta.json"))

    table = collect(store, RUN)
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
    _run(store, settings_of(root), log)
    keys = sorted(_timing_keys(store, RUN, "gpu_pass"))
    assert keys
    store.backend.delete(keys[0])  # as after a crash between the commit and the timing write
    gone = keys[0].rpartition("/")[2].rpartition("-")[0]
    table = collect(store, RUN)
    missing = [r for r in table.to_pylist() if r["timing"] == "missing"]
    assert [(r["stage"], r["shard_id"]) for r in missing] == [("gpu_pass", gone)]
    assert missing[0]["wall_s"] is None
    assert collect(store, "other-run").to_pylist() == missing  # timed in no run: missing for every run
    lines = summarize(store, RUN)[1]
    assert lines[0] == f"timing missing for 1 committed shard(s): gpu_pass/{gone}"
    rerun = _run(store, settings_of(root), log)  # a missing timing file never makes a shard rerun
    assert rerun.shards == [] and gone in rerun.already_done

    def refuse(*_: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(timing, "write_table", refuse)
    assert record(store, "gpu_pass", gone, "a" * 32, timing_doc(1.0, 1, {})) == (
        "timing not recorded: OSError('disk full')"
    )
    monkeypatch.setattr(store, "run_id", None)
    assert record(store, "gpu_pass", gone, "a" * 32, timing_doc(1.0, 1, {})) == (
        "timing not recorded: the store was opened without a run id"
    )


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
