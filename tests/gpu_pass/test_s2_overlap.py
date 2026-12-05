"""T-S2OVERLAP (decision 717): the CPU-provider ONNX heads of S2 run beside the other models of their group.

Every model here is a TEST DOUBLE (`gp_doubles.DoubleAdapter`, wrapped by `SleepyAdapter` where a test needs time to
pass): nothing in this file is evidence about a real model or a real speed. What is proven: the overlapped order
writes the same shard bytes as the serial one (`gpu_pass.cpu_head_workers: 0`), also under the detector gate; a CPU
head's batches run while the other models run (wall close to the larger sum, not the total); a CPU head failure fails
the shard and leaves no thread; a stop and a hung head end at the teardown cutoff, never in an unbounded wait.

Platform note: thread workers only; no spawn, signal or temp behaviour beyond `cancel.scope`."""

from __future__ import annotations

import dataclasses
import functools
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from queue import SimpleQueue
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from test_t008c_nudenet import DET, _values

from curation import cancel
from curation.cancel import Cancelled
from curation.gpu_pass import GpuPassSettings, worker
from curation.gpu_pass.adapters import ModelAdapter
from curation.gpu_pass.errors import ModelContractError
from curation.gpu_pass.host import ModelHost, pack_groups
from curation.gpu_pass.plan import plan_jobs
from curation.gpu_pass.settings import ModelSpec, OnnxOptions
from curation.gpu_pass.shard import CpuHeads, HeadRows, ShardProcessor, is_cpu_head
from curation.gpu_pass.stagehash import stage_hash_of
from gp_doubles import DoubleAdapter, FaultPlan, reset_counters
from gp_helpers import build_decoded

GPU_SLEEP_S = 0.06  # test-only: one batch of a device-model double
CPU_SLEEP_S = 0.3  # test-only: one batch of the CPU-head double (about the five device models of a chunk)
TEARDOWN_S = 0.3  # test-only: `runtime.teardown_timeout_s` of the bounded-wait tests


class SleepyAdapter:
    """TEST DOUBLE: `DoubleAdapter` plus a sleep per batch and a record of each run's interval and thread."""

    def __init__(self, spec: ModelSpec, plan: FaultPlan, log: list[tuple[str, float, float, int]]) -> None:
        self._inner = DoubleAdapter(spec, plan)
        self._spec = spec
        self._log = log
        self.labels = self._inner.labels

    def load(self, files: Mapping[str, Path], device: str) -> None:
        self._inner.load(files, device)

    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        start = time.perf_counter()
        time.sleep(CPU_SLEEP_S if is_cpu_head(self._spec) else GPU_SLEEP_S)
        out = self._inner.run(batch)
        self._log.append((self._spec.model_id, start, time.perf_counter(), threading.get_ident()))
        return out

    def peak_vram_mb(self) -> float | None:
        return None

    def unload(self) -> None:
        self._inner.unload()


def _settings(root: Path, workers: int, cpu_classifier: bool, **overrides: Any) -> GpuPassSettings:
    """The helper profile plus the CPU-provider detector `nudenet-test`; batch size 1, so a shard of 4 is 4 chunks.
    `cpu_classifier`: the NSFW classifier double is marked as a CPU-provider head too (the double ignores the
    provider), so the detector gate depends on a deferred head."""

    def model(spec: ModelSpec) -> ModelSpec:
        on_cpu = cpu_classifier and spec.adapter == "hf_image_classifier"
        return dataclasses.replace(spec, batch_size=1, onnx=OnnxOptions("cpu", 1, 1) if on_cpu else spec.onnx)

    values = _values(root, **{"gpu_pass.cpu_head_workers": workers, **overrides})
    settings = GpuPassSettings.from_values(values)
    return dataclasses.replace(
        settings,
        vram_budget_gb=64,
        slots=tuple(dataclasses.replace(s, model=model(s.model)) for s in settings.slots),
    )


def _run(
    arm: Path,
    workers: int,
    plan: FaultPlan | None = None,
    sleepy: bool = False,
    cpu_classifier: bool = False,
    **overrides: Any,
) -> tuple[Any, dict[str, bytes], float, list[tuple[str, float, float, int]]]:
    arm.mkdir()
    store, _, _ = build_decoded(arm, 4)
    settings = _settings(arm, workers, cpu_classifier, **overrides)
    (arm / "events").mkdir()
    plan = plan or FaultPlan(str(arm / "events"))
    log: list[tuple[str, float, float, int]] = []

    def factory(spec: ModelSpec) -> ModelAdapter:
        return SleepyAdapter(spec, plan, log) if sleepy else DoubleAdapter(spec, plan)

    host = ModelHost(factory, arm, settings.models_dir, "cpu")
    groups = pack_groups(settings.models(), settings.vram_budget_gb)
    assert len(groups) == 1 and any(is_cpu_head(m) for m in groups[0])
    job = plan_jobs(store, settings)[0]
    reset_counters()
    started = time.perf_counter()
    try:
        result = ShardProcessor(store, settings, stage_hash_of(settings), host, groups, "cpu").run(job)
    finally:
        wall = time.perf_counter() - started
        host.close()
    state = store.read_state("gpu_pass", job.shard_id)
    assert state is not None
    files = {}
    for file in state.files:
        with store.open_listed(state, file.key) as handle:
            files[file.key.rpartition("/")[2]] = handle.read()
    return result, files, wall, log


def _no_head_thread() -> bool:
    """No executor thread of `CpuHeads` is left; an idle one exits right after `shutdown(wait=False)`, so poll."""
    deadline = time.monotonic() + 5  # test-only bound
    while any(t.name.startswith("gpu-pass-cpu-head") for t in threading.enumerate()):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


@pytest.mark.parametrize("cpu_classifier", [False, True])
@pytest.mark.parametrize(
    "run_on",
    # the doubles' levels sit near 1.5: a cut of 1.52 lets some images through and stops others, so a gate that read
    # a classifier row before it was filed (None runs the detector) would write other bytes
    [{"mode": "all", "min_nsfw_level": None}, {"mode": "nsfw_level_at_least", "min_nsfw_level": 1.52}],
)
def test_overlapped_order_writes_the_serial_bytes(
    root: Path, run_on: dict[str, Any], cpu_classifier: bool
) -> None:
    gate: dict[str, Any] = {"gpu_pass.heads.nudenet.run_on": run_on}
    serial, serial_files, _, _ = _run(root / "serial", 0, cpu_classifier=cpu_classifier, **gate)
    overlapped, files, _, _ = _run(root / "overlap", 2, cpu_classifier=cpu_classifier, **gate)
    assert files == serial_files  # scores, index, embeddings, descriptors and meta, byte for byte
    assert overlapped.statuses == serial.statuses
    assert serial.timing is not None and overlapped.timing is not None
    # the head's counters reach the timing doc as before
    for model_id, entry in serial.timing["models"].items():
        got = overlapped.timing["models"][model_id]
        assert (got["batches"], got["items"]) == (entry["batches"], entry["items"]), model_id
    items = serial.timing["models"][DET]["items"]
    # the gate stops some images, not all
    assert 0 < items and (run_on["mode"] == "all") == (items == 4), items
    assert _no_head_thread()


def test_the_cpu_head_runs_beside_the_device_models(root: Path) -> None:
    _, serial_files, _, serial_log = _run(root / "serial", 0, sleepy=True)
    _, files, _, log = _run(root / "overlap", 2, sleepy=True)
    assert files == serial_files
    head = [(s, e) for m, s, e, _ in log if m == DET]
    device = [(s, e) for m, s, e, _ in log if m != DET]
    assert {t for m, _, _, t in log if m == DET}.isdisjoint({t for m, _, _, t in log if m != DET})
    head_total = sum(e - s for s, e in head)
    shared = sum(max(0.0, min(e, de) - max(s, ds)) for s, e in head for ds, de in device)
    assert shared >= 0.5 * head_total  # most of the head's time is spent while a device model runs
    device_total = sum(e - s for s, e in device)
    # the model span (first run start to last run end; shard read, decode and write excluded, they are the same in
    # both orders): serial is about the sum of the two totals, overlapped about the larger plus one head batch
    span = max(e for _, _, e, _ in log) - min(s for _, s, _, _ in log)
    serial_span = max(e for _, _, e, _ in serial_log) - min(s for _, s, _, _ in serial_log)
    assert serial_span >= sum(e - s for _, s, e, _ in serial_log)  # the serial order never overlaps
    assert span < max(head_total, device_total) + CPU_SLEEP_S + 0.5 * min(head_total, device_total), (
        span,
        serial_span,
    )


def test_a_failing_cpu_head_fails_the_shard(root: Path) -> None:
    events = root / "plan"
    events.mkdir()
    plan = FaultPlan(str(events), raise_on_run=(2,), fail_model=DET)
    with pytest.raises(RuntimeError, match="injected run failure 2"):
        _run(root / "arm", 2, plan)
    assert _no_head_thread()


def _hung(release: threading.Event) -> HeadRows:
    release.wait(timeout=60)  # test-only bound: the test sets it in `finally`
    return HeadRows(np.zeros((1, 1), np.float32), {})


def test_a_stop_ends_the_wait_for_a_hung_head_at_the_cutoff() -> None:
    release = threading.Event()
    applied: list[HeadRows] = []
    try:
        with cancel.scope():
            heads = CpuHeads(1, TEARDOWN_S)
            timer = threading.Timer(0.1, cancel.request, args=("test: stop while a head runs",))
            timer.start()
            started = time.monotonic()
            with pytest.raises(Cancelled) as caught:
                with heads:
                    heads.submit("head", lambda: _hung(release), applied.append)
                    heads.settle()
            elapsed = time.monotonic() - started
            timer.join(timeout=5)
    finally:
        release.set()
    assert applied == []
    assert elapsed < 0.1 + 2 * TEARDOWN_S + 1.0, elapsed  # stop + cutoff (+ the close's cutoff), with slack
    # the close still owned the running head and waited for it, bounded, before the stop propagated
    assert any("running cpu head batches" in note for note in getattr(caught.value, "__notes__", []))


def test_an_error_beside_a_hung_head_leaves_at_the_teardown_cutoff() -> None:
    release = threading.Event()
    try:
        heads = CpuHeads(1, TEARDOWN_S)
        started = time.monotonic()
        with pytest.raises(ValueError, match="device model failed") as caught:
            with heads:
                heads.submit("head", lambda: _hung(release), lambda _: None)
                raise ValueError("device model failed")
        elapsed = time.monotonic() - started
    finally:
        release.set()
    assert TEARDOWN_S <= elapsed < TEARDOWN_S + 1.0, elapsed
    assert any("running cpu head batches" in note for note in getattr(caught.value, "__notes__", []))


def test_one_task_per_head_and_rows_applied_in_order() -> None:
    order: list[str] = []
    running: dict[str, int] = {"a": 0}
    peak = [0]
    lock = threading.Lock()

    def work(tag: str) -> HeadRows:
        with lock:
            running["a"] += 1
            peak[0] = max(peak[0], running["a"])
        time.sleep(0.02)
        with lock:
            running["a"] -= 1
        return HeadRows(np.zeros((1, 1), np.float32), {"tag": tag})

    with CpuHeads(4, TEARDOWN_S) as heads:
        for n in range(5):
            heads.submit("a", functools.partial(work, str(n)), lambda got: order.append(got.stats["tag"]))
        heads.settle()
    assert order == ["0", "1", "2", "3", "4"]
    assert peak[0] == 1  # never two tasks of one head at once, though the pool has four threads
    assert _no_head_thread()


# ---- Fix round 1 (Review 1: R1-1, R1-2) ----------------------------------------------------------------------------


class ScriptedAdapter:
    """TEST DOUBLE: `DoubleAdapter` plus scripted behaviour for the CPU head `DET`: its first call blocks until
    `release` (a head stuck past the teardown cutoff) or raises `head_error`; every call records how many calls run in
    this adapter at once and whether it was unloaded while one ran."""

    def __init__(self, spec: ModelSpec, plan: FaultPlan, script: dict[str, Any]) -> None:
        self._inner = DoubleAdapter(spec, plan)
        self._spec = spec
        self._script = script
        self.labels = self._inner.labels

    def load(self, files: Mapping[str, Path], device: str) -> None:
        self._inner.load(files, device)

    def run(self, batch: Sequence[np.ndarray]) -> np.ndarray:
        script = self._script
        if self._spec.model_id != DET:
            return self._inner.run(batch)
        with script["lock"]:
            script["active"] += 1
            script["calls"] += 1
            script["peak"] = max(script["peak"], script["active"])
            first = script["calls"] == 1
        try:
            if first and script.get("head_error") is not None:
                raise script["head_error"]
            if first and "release" in script:
                script["release"].wait(timeout=60)  # test-only bound: the test sets it in `finally`
            return self._inner.run(batch)
        finally:
            with script["lock"]:
                script["active"] -= 1

    def peak_vram_mb(self) -> float | None:
        return None

    def unload(self) -> None:
        with self._script["lock"]:
            if self._spec.model_id == DET and self._script["active"]:
                self._script["unloaded_while_running"] = True
        self._inner.unload()


def _scripted(
    arm: Path, workers: int, script: dict[str, Any]
) -> tuple[Any, ModelHost, GpuPassSettings, Any, Any]:
    """One shard of four 1-image chunks; the first device model ahead of `DET` raises on its second run."""
    arm.mkdir()
    store, _, _ = build_decoded(arm, 4)
    settings = _settings(arm, workers, False, **{"runtime.teardown_timeout_s": TEARDOWN_S})
    groups = pack_groups(settings.models(), settings.vram_budget_gb)
    ids = [m.model_id for m in groups[0]]
    device = next(m.model_id for m in groups[0] if not is_cpu_head(m))
    assert ids.index(device) < ids.index(DET)  # the device error comes before the head's next submit
    (arm / "events").mkdir()
    plan = FaultPlan(str(arm / "events"), raise_on_run=(2,), fail_model=device)
    script.update(lock=threading.Lock(), active=0, calls=0, peak=0, unloaded_while_running=False)
    host = ModelHost(lambda spec: ScriptedAdapter(spec, plan, script), arm, settings.models_dir, "cpu")
    reset_counters()
    return store, host, settings, groups, plan_jobs(store, settings)[0]


def test_a_head_left_running_at_the_cutoff_retires_the_worker(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R1-1: the head of chunk 1 is still running when the device error of chunk 2 ends the shard at the cutoff.
    The worker must not run the retry (a second thread in the same adapter) nor unload that adapter: it reports a
    fatal error and leaves; the parent's teardown reaps it."""
    release = threading.Event()
    script: dict[str, Any] = {"release": release}
    try:
        store, host, settings, groups, job = _scripted(root / "arm", 2, script)
        # test-only: the fixture store outlives the worker
        monkeypatch.setattr(store, "close", lambda *_: None)
        monkeypatch.setattr(worker, "Storage", SimpleNamespace(open=lambda *_, **__: store))
        monkeypatch.setattr(worker, "ModelHost", lambda *_: host)
        monkeypatch.setattr(worker, "pack_groups", lambda *_: groups)
        jobs: SimpleQueue[Any] = SimpleQueue()
        results: SimpleQueue[Any] = SimpleQueue()
        for message in (("job", job), ("job", job), ("stop",)):
            jobs.put(message)
        args = SimpleNamespace(
            worker_id=0,
            compute="cpu",
            device_index=None,
            project_root=str(root / "arm"),
            run_id="r",
            storage_settings=None,
            settings=settings,
            stage_hash=stage_hash_of(settings),
            adapter_factory=None,
            spec=None,
            writer_session=None,
            writer_fence=None,
        )
        worker.worker_main(args, jobs, results)  # type: ignore[arg-type]
        messages = []
        while not results.empty():
            messages.append(results.get())
        peak, unloaded = script["peak"], script["unloaded_while_running"]
    finally:
        release.set()
    assert [m[0] for m in messages] == ["ready", "error", "exit"], messages
    _, _, shard, text, fatal = messages[1]
    assert fatal is True and shard == job.shard_id
    assert "injected run failure 2" in text and f"CPU head {DET} still running" in text
    assert peak == 1 and not unloaded  # one thread in the head's adapter, never unloaded under it
    assert _no_head_thread()


@pytest.mark.parametrize("workers", [0, 2])
def test_an_earlier_fatal_head_error_outranks_a_later_device_error(root: Path, workers: int) -> None:
    """R1-2: the head of chunk 1 fails with a fatal `ModelContractError`, a device model of chunk 2 with a retryable
    error. The serial order (0) meets the head's error first; the overlapped order (2) must raise the same."""
    script: dict[str, Any] = {"head_error": ModelContractError("fatal CPU head failure")}
    store, host, settings, groups, job = _scripted(root / "arm", workers, script)
    try:
        with pytest.raises(ModelContractError, match="fatal CPU head failure") as caught:
            ShardProcessor(store, settings, stage_hash_of(settings), host, groups, "cpu").run(job)
    finally:
        host.close()
    if workers:  # the later error is kept for diagnosis
        assert "injected run failure 2" in str(caught.value.__context__)
    assert _no_head_thread()


def _fails(text: str) -> HeadRows:
    raise ValueError(text)


def _ok() -> HeadRows:
    return HeadRows(np.zeros((1, 1), np.float32), {})


@pytest.mark.parametrize("b_fails", [True, False])
def test_a_head_failure_outranks_only_tasks_submitted_after_it(b_fails: bool) -> None:
    """R1-2: `a` fails at its settle. `b`, submitted before that task, ran before it on the serial path, so its failure
    wins; `c`, submitted after it, never ran there, so its failure is not raised."""
    with pytest.raises(ValueError) as caught:
        with CpuHeads(3, TEARDOWN_S) as heads:
            heads.submit("a", _ok, lambda _: None)
            heads.submit("b", functools.partial(_fails, "b first") if b_fails else _ok, lambda _: None)
            heads.submit("a", functools.partial(_fails, "a second"), lambda _: None)
            heads.submit("c", functools.partial(_fails, "c third"), lambda _: None)
            heads.settle("a")
    assert str(caught.value) == ("b first" if b_fails else "a second")
    assert not heads.unsettled
    assert _no_head_thread()
