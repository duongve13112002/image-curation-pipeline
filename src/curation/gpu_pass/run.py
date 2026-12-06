"""The GPU pass over every configured source: plan the shards from the decode index, skip the finished ones, start one
worker process per GPU, hand shards out through a dynamic queue (a worker gets the next shard when it finishes the
last), retry a failed shard a bounded number of times, and stop every process on every path.

The parent owns no result: a shard exists when its state file is committed on the storage layer, so a killed or failed
pass resumes at the first unfinished shard (R-031, decision 92). Models load inside the workers only, so a pass with
nothing left to do touches no GPU."""

from __future__ import annotations

import copy
import queue
import shutil
import sys
import time
import uuid
from collections import Counter, deque
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from curation import cancel
from curation.storage import Storage, adopt_preflight
from curation.teardown import (
    OperationCutoff,
    Teardown,
    attach,
    copy_diagnostic,
    describe,
    observe_preflight,
    raise_hidden,
    safe_point,
)
from curation.timing import UtilizationSampler, record_pass, utilization_key, write_table

if TYPE_CHECKING:
    from curation.concepts.discover import FolderRules

from . import devices
from .adapters import AdapterFactory, default_adapter_factory
from .artifacts import inspect_file, resolve_files
from .channel import ResultChannel
from .custody import PendingWorker, WorkerLane
from .devices import VramReading
from .environment import _check_path, _remove_cache, cache_environment, check_cache_dir
from .errors import DeviceUnavailable, GpuPassError
from .launch import ProcessLauncher, WorkerHandle, WorkerLauncher
from .modelstore import ensure_models
from .passes import EARLY_SAFE_POINT, PassSpec, early_spec, late_spec
from .plan import LATE_STAGE, STAGE, ShardJob, plan_jobs, plan_late_jobs, reference_jobs
from .settings import GpuPassSettings, ModelSpec
from .shard import ShardResult, commit_empty
from .worker import WorkerArgs

QUEUE_POLL_S = 0.2  # safety-bound: how often the parent looks at its workers while waiting for a result


def _prepare_module_cache(
    root: Path, settings: GpuPassSettings, modules: Path, specs: tuple[ModelSpec, ...]
) -> None:
    _check_path(root, modules)
    modules.mkdir(parents=True, exist_ok=False)
    for spec in specs:
        if spec.adapter not in ("mistral_embedding_vision", "mistral_embedding_text"):
            continue
        from .adapters.mistral_embedding import populate_module_cache

        files = resolve_files(root, settings.models_dir, spec)
        entries = [entry for entry in spec.files if entry.path.lower().endswith((".py", ".json"))]
        for entry in entries:
            problem = inspect_file(spec.model_id, entry, files[entry.path], deep=True)
            if problem is not None:
                raise GpuPassError(problem.line())
        directory = files["config.json"].parent
        populate_module_cache(modules, directory, files)
        for entry in entries:
            problem = inspect_file(spec.model_id, entry, files[entry.path], deep=True)
            if problem is not None:
                raise GpuPassError(problem.line())
        for entry in entries:
            if entry.path.endswith(".py"):
                for copied in modules.rglob(Path(entry.path).name):
                    problem = inspect_file(spec.model_id, entry, copied, deep=True)
                    if problem is not None:
                        raise GpuPassError(problem.line())


@dataclass
class PassReport:
    stage_hash: str
    shards: list[ShardResult] = field(default_factory=list)  # finished by a worker in this run
    already_done: list[str] = field(default_factory=list)  # committed before this run (resume)
    failed: dict[str, str] = field(default_factory=dict)  # shard id -> last error, after the retries
    unfinished: list[str] = field(default_factory=list)  # shard ids no worker could take
    devices: list[int] = field(default_factory=list)  # GPU ids that got a worker
    idle_devices: list[int] = field(default_factory=list)  # configured GPUs without a shard to take
    pids: list[int] = field(default_factory=list)
    baseline: dict[int, VramReading] = field(default_factory=dict)
    after: dict[int, VramReading] = field(default_factory=dict)
    vram_error: str = ""
    worker_close_errors: list[str] = field(default_factory=list)
    kept_stale: list[str] = field(
        default_factory=list
    )  # `already_done` shards kept under another config hash
    # counts of a listed stage (`current`, `kept_stale`, `no_parts`, `redo`, `ran_new`); empty when not listed
    adopted: dict[str, int] = field(default_factory=dict)
    # T-030 utilization sampler (`gpu_pass.profiling.sample_s`): its pid, the evidence file, or why there is none
    sampler_pid: int | None = None
    sampler_unsettled: str = ""
    sampler_key: str = ""
    sampler_note: str = ""
    # Recorded sampler PID whose exit was still unconfirmed at the teardown deadline.
    sampler_alive_pid: int | None = None
    # lifecycle defect: the sampler's child exited but its reader thread still ran after the bounded joins
    sampler_reader_alive: bool = False
    # lifecycle defect: the sampler's child exited and its reader ended, but its pipe was not closed after the
    # bounded stops (R8-4): the sampler stays owned and the pass fails
    sampler_pipe_open: bool = False
    # lifecycle defect: worker id -> pid of every worker not seen dead after `teardown` (it could still publish a
    # shard); filled before the first stop action and emptied only by the liveness check, so an interrupted
    # teardown never reads as settled
    workers_alive: dict[int, int | None] = field(default_factory=dict)
    # errors of this pass that are not the one it raised (`curation.teardown`): a teardown step that failed, a VRAM
    # check that failed under another error, the pass's own error when a later interrupt outranked it
    secondary: list[str] = field(default_factory=list)
    unsettled: tuple[PendingWorker, ...] = ()
    # T-030 timing of the shards this pass committed: one file written at the end of the pass, or why it was not
    timing_key: str = ""
    timing_note: str = ""
    stage: str = STAGE  # the state stage this pass wrote: `gpu_pass`, or `gpu_pass_late` for the late pass
    # late pass: shards whose job named no content, committed by the parent with empty tables and no model work
    empty: list[str] = field(default_factory=list)
    # T-GPUSTART section 5, evidence only (no decision reads it): seconds per sample, one per worker (one per pass
    # for `vram_return_s`). `start_s` admission to adoption, `ready_s` adoption to the "ready" message,
    # `graceful_exit_s` stop message to observed exit (workers never killed), `reap_s` kill (else exit) to reaped,
    # relay drained and job feeder released, `vram_return_s` start of the VRAM return check to within tolerance
    durations: dict[str, list[float]] = field(default_factory=dict)

    def add_duration(self, name: str, seconds: float) -> None:
        self.durations.setdefault(name, []).append(seconds)

    def record_message(self, message: tuple[Any, ...]) -> None:
        """Consume report evidence from one frame removed by the sole FIFO reader."""
        if message[0] == "done":
            self.shards.append(message[2])
        elif message[0] == "exit" and message[2]:
            self.worker_close_errors.append(f"worker {message[1]}: {message[2]}")

    @property
    def statuses(self) -> Counter[str]:
        total: Counter[str] = Counter()
        for s in self.shards:
            total.update(s.statuses)
        return total


@dataclass
class Worker:
    handle: WorkerHandle
    jobs: Any


def _module_cache_path(root: Path, cache_dir: str) -> Path:
    home = Path(cache_environment(root, cache_dir)["HF_HOME"])
    return home.parent / "runs" / uuid.uuid4().hex / "modules"


def _remove_run_module_cache(root: Path, modules: Path, workers: dict[int, Worker]) -> None:
    if any(
        w.handle.is_alive()
        and not (isinstance(w.handle, WorkerLane) and w.handle.ended and w.handle.pid is None)
        for w in workers.values()
    ):
        raise GpuPassError(f"module cache retained because worker exit is unconfirmed: {modules}")
    _remove_cache(root, modules.parent)


def run_gpu_pass(
    store: Storage,
    settings: GpuPassSettings,
    *,
    run_id: str,
    adapter_factory: AdapterFactory = default_adapter_factory,
    launcher: WorkerLauncher | None = None,
    probe: devices.VramProbe | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    reference_rules: FolderRules | None = None,
    sampler_factory: Callable[[float, list[int]], UtilizationSampler | None] | None = None,
) -> PassReport:
    """Run S2 over every source. `launcher`, `probe`, `sleep` and `clock` are for tests (labelled doubles); by default
    workers are spawned processes and the GPUs are read with `nvidia-smi`. `reference_rules` (the profile's folder-mode
    rules, passed by the CLI) adds the reference shards' jobs (T-REFINFO B3); without it only image shards run and S3
    refuses a source whose references have no current S2 shard. Under `gpu_pass.schedule.mode: lazy` this is the early
    pass (the early slots over every content); the deferred heads run in `run_late_pass` after the election."""
    try:
        return _run_pass(
            store,
            settings,
            run_id=run_id,
            adapter_factory=adapter_factory,
            launcher=launcher,
            probe=probe,
            sleep=sleep,
            clock=clock,
            reference_rules=reference_rules,
            wanted=None,
            sampler_factory=sampler_factory,
        )
    except BaseException as exc:
        failure = exc.with_traceback(None)
    finally:
        del store, settings, adapter_factory, launcher, probe, sleep, clock, reference_rules, sampler_factory
    try:
        raise failure
    finally:
        del failure


def run_late_pass(
    store: Storage,
    settings: GpuPassSettings,
    wanted: Collection[str],
    *,
    run_id: str,
    adapter_factory: AdapterFactory = default_adapter_factory,
    launcher: WorkerLauncher | None = None,
    probe: devices.VramProbe | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    sampler_factory: Callable[[float, list[int]], UtilizationSampler | None] | None = None,
) -> PassReport:
    """Run the late pass of `gpu_pass.schedule.mode: lazy`: the deferred heads on the contents in `wanted` (the
    contents of the elected representatives; the caller reads them from the election, this package never imports the
    stage that writes it), one `gpu_pass_late` state per image shard. A shard with no wanted content is committed by
    the parent with empty tables: no cache check, no model, no GPU and no process for it. A committed late shard is
    kept only under the exact hash and digest (no adoption)."""
    try:
        return _run_pass(
            store,
            settings,
            run_id=run_id,
            adapter_factory=adapter_factory,
            launcher=launcher,
            probe=probe,
            sleep=sleep,
            clock=clock,
            reference_rules=None,
            wanted=wanted,
            sampler_factory=sampler_factory,
        )
    except BaseException as exc:
        failure = exc.with_traceback(None)
    finally:
        del store, settings, adapter_factory, launcher, probe, sleep, clock, wanted, sampler_factory
    try:
        raise failure
    finally:
        del failure


def _plan_pass(
    store: Storage,
    settings: GpuPassSettings,
    reference_rules: FolderRules | None,
    wanted: Collection[str] | None,
) -> tuple[PassSpec, PassReport, list[ShardJob]]:
    if wanted is None:
        spec = early_spec(settings)
        jobs = plan_jobs(store, settings)
        if reference_rules is not None:
            jobs += reference_jobs(store, reference_rules, settings.source_ids)
    else:
        spec = late_spec(settings)
        jobs = plan_late_jobs(store, settings, wanted)
    report = PassReport(spec.stage_hash, stage=spec.stage)
    # a committed shard of another identity refuses the whole stage before any model, GPU or write (T-ADOPTSTALE);
    # `adopt` is None unless the stage is listed in `runtime.adopt_stale_config` (the late stage cannot be listed)
    summary = adopt_preflight(
        store, spec.stage, [(j.shard_id, j.input_digest) for j in jobs], spec.stage_hash, spec.adopt
    )
    pending: list[ShardJob] = []
    for job in jobs:
        verdict = store.resume_check(spec.stage, job.shard_id, spec.stage_hash, job.input_digest, spec.adopt)
        if verdict.done:
            report.already_done.append(job.shard_id)
            if verdict.adopted:
                report.kept_stale.append(job.shard_id)
        else:
            pending.append(job)
    if spec.adopt is not None:
        report.adopted = {**summary.as_dict(), "ran_new": len(pending)}
    return spec, report, pending


def _run_pass(
    store: Storage,
    settings: GpuPassSettings,
    *,
    run_id: str,
    adapter_factory: AdapterFactory,
    launcher: WorkerLauncher | None,
    probe: devices.VramProbe | None,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    reference_rules: FolderRules | None,
    wanted: Collection[str] | None,
    sampler_factory: Callable[[float, list[int]], UtilizationSampler | None] | None,
) -> PassReport:
    def plan() -> tuple[PassSpec, PassReport, list[ShardJob]]:
        with store.lease():
            return _plan_pass(store, settings, reference_rules, wanted)

    stage = STAGE if wanted is None else LATE_STAGE
    spec, report, pending = observe_preflight(
        stage, "plan and resume reads", settings.teardown_timeout_s, plan
    )
    settings = spec.settings
    if spec.selected_only:
        for job in pending:
            if job.content_ids == ():
                safe_point(spec.safe_point)
                store.write_pool.map(partial(commit_empty, store, spec), [job])
                report.empty.append(job.shard_id)
        pending = [job for job in pending if job.content_ids != ()]
    if not pending:
        return (
            report  # nothing to do: no GPU is read, no process started, no model loaded, nothing downloaded
        )

    # decision 122: models are found (given folder, default folder) or downloaded here, once, before any GPU is read
    # or process started; a refusal lists everything that is wrong
    def prepare_models() -> None:
        check_cache_dir(store.project_root, settings.cache_dir)
        ensure_models(store.project_root, settings, settings.models(), sleep=sleep, clock=clock)

    observe_preflight(spec.stage, "model fetch", settings.teardown_timeout_s, prepare_models)
    chosen: list[int | None]
    baseline: dict[int, VramReading] = {}
    check = settings.vram_check
    the_probe = probe
    if settings.compute == "gpu":
        the_probe = the_probe or devices.NvidiaSmiProbe(
            check.query_timeout_s, teardown_s=settings.teardown_timeout_s
        )
        configured, baseline = devices.device_baseline(settings, the_probe, sleep=sleep, clock=clock)
        name_owned_probes(report)  # a probe an earlier read left owned is named by this pass's reads too
        used = configured[: len(pending)]
        report.devices = list(used)
        report.idle_devices = list(configured[len(pending) :])
        chosen = list(used)
        report.baseline = baseline
    else:
        chosen = [None] * min(settings.cpu_processes, len(pending))
    the_launcher = launcher or ProcessLauncher()
    results = ResultChannel.open(spec.stage, the_launcher, settings.worker_bounds)
    workers: dict[int, Worker] = {}
    primary: BaseException | None = None
    sampler: UtilizationSampler | None = None
    modules = _module_cache_path(store.project_root, settings.cache_dir)
    owned_modules = False
    try:
        _check_path(store.project_root, modules)
        modules.parent.mkdir(parents=True, exist_ok=False)
        owned_modules = True
        _prepare_module_cache(store.project_root, settings, modules, settings.models())
        if settings.profiling_sample_s is not None and settings.compute == "gpu":
            # ownership first: `sampler` is set before `start`, so the `finally` below stops whatever started
            sampler = _make_sampler(sampler_factory or _nvidia_smi_sampler, settings, chosen, report)
            if sampler is not None and not _start_sampler(sampler, report):
                sampler = None
        elif settings.profiling_sample_s is not None:
            report.sampler_note = "gpu_pass.compute is cpu: no GPU to sample"
        for wid, device in enumerate(chosen):
            lane = WorkerLane(run_id, spec.stage, wid, the_launcher)
            workers[wid] = Worker(lane, lane)
            make_args = partial(
                WorkerArgs,
                wid,
                settings.compute,
                device,
                str(store.project_root),
                run_id,
                store.settings,
                settings,
                spec.stage_hash,
                adapter_factory,
                spec=spec if spec.selected_only else None,
                writer_session=store.authority.session,
                module_cache=str(modules),
            )
            lane.start(make_args, results.raw, settings.worker_bounds)
            if lane.pid is not None:
                report.pids.append(lane.pid)
        drive(
            pending,
            settings.retry_limit,
            settings.shard_timeout_s,
            workers,
            results,
            report,
            clock,
            spec.safe_point,
        )
    except BaseException as exc:
        primary = exc
        raise
    finally:
        # One teardown sequence (`curation.teardown`): required steps first, in this order, then the optional
        # evidence writes; each runs whatever an earlier one did, and one exception is chosen at the end. The two
        # writes are synchronous storage calls with no end-to-end bound, so nothing required sits behind them.
        vram = (
            settings.compute == "gpu"
            and check.after_must_match_baseline
            and bool(baseline)
            and the_probe is not None
        )
        # T-GPUSTART / T-SAMPLERFIX: the worker step uses `WorkerBounds`; sampler exit and VRAM return each get
        # `worker_exit_timeout_s` from their own start; the CPU steps share one CPU clock
        # (`runtime.teardown_timeout_s`), paused while a settled sampler exit or VRAM poll runs so GPU/process waits
        # never spend the budget of later CPU steps
        cpu_clock: dict[str, float] = {}

        def cutoff() -> float:
            if "at" not in cpu_clock:
                cpu_clock["at"] = time.monotonic() + settings.teardown_timeout_s
            return cpu_clock["at"] + cpu_clock.get("paused", 0.0)

        def stop_workers() -> None:
            try:
                teardown(workers, results, the_launcher, settings.worker_stop_s, report)
            finally:
                # fix round 1 (W11): the bounded worker step ended; the evidence writes after it observe from here
                cancel.observe()

        def stop_sampler_step() -> None:
            began = time.monotonic()
            cpu_clock.setdefault("at", began + settings.teardown_timeout_s)
            try:
                _stop_sampler(sampler, report, deadline=began + settings.worker_bounds.exit_s)
            finally:
                ended = time.monotonic()
                if sampler is None or (not sampler.owned and sampler.abandoned is None):
                    cpu_clock["paused"] = cpu_clock.get("paused", 0.0) + (ended - began)
                else:
                    cpu_clock["at"] = min(cpu_clock["at"], ended)
                cancel.observe()  # the bounded sampler exit step ended

        def vram_step() -> None:
            began = time.monotonic()
            try:
                if vram:
                    check_vram_returned(
                        report,
                        the_probe,
                        baseline,
                        check.tolerance_mb,
                        deadline=began + settings.worker_bounds.exit_s,
                        poll_s=check.poll_s,
                    )
            finally:
                cpu_clock["paused"] = cpu_clock.get("paused", 0.0) + (time.monotonic() - began)
                cancel.observe()  # the bounded VRAM step ended (also without a check)

        def remove_modules() -> None:
            if not owned_modules:
                return
            _remove_run_module_cache(store.project_root, modules, workers)

        seq = Teardown(primary, report.secondary)
        try:
            seq.run(
                [
                    ("stop workers", stop_workers),
                    ("remove module cache", remove_modules),
                    ("stop sampler", stop_sampler_step),
                    ("VRAM check", vram_step),
                    (
                        "sampler samples",
                        lambda: _keep_samples(sampler, store, run_id, report, deadline=cutoff()),
                    ),
                    (
                        "pass timing",
                        lambda: write_pass_timing(store, spec.stage, run_id, report, deadline=cutoff()),
                    ),
                ]
            )
            lifecycle = _pass_failure(report)
            failure = seq.resolve([lifecycle] if lifecycle is not None else [])
        except BaseException as raw:
            # an interrupt between two steps: the later steps still ran (`Teardown.run`); it leaves with the report
            attach(raw, report)
            raise
        if failure is not None:
            attach(failure, report)  # any type: `score` keeps the evidence lines on every path
            if failure is not primary:
                raise failure
    return report


def _pass_failure(report: PassReport) -> GpuPassError | None:
    """What fails a pass whose body and teardown steps raised nothing: shards that did not finish, then the
    lifecycle defects (a worker, the sampler or its reader still running): never a silent return."""
    if report.failed or report.unfinished:
        return GpuPassError(
            f"{len(report.failed)} shard(s) failed and {len(report.unfinished)} were not taken; committed shards "
            f"stay and a rerun resumes: {next(iter(report.failed.items()), ('', ''))}"
        )
    if report.workers_alive:
        return GpuPassError(workers_alive_text(report.workers_alive))
    if report.sampler_unsettled:
        return GpuPassError(f"lifecycle defect at teardown cutoff: {report.sampler_unsettled}")
    if report.sampler_alive_pid is not None:
        return GpuPassError(sampler_alive_text(report.sampler_alive_pid))
    if report.sampler_reader_alive:
        return GpuPassError(
            "lifecycle defect: the reader thread of the GPU utilization sampler "
            f"(pid {report.sampler_pid}, exited) still runs at the teardown cutoff"
        )
    if report.sampler_pipe_open:
        return GpuPassError(
            "lifecycle defect: the pipe of the GPU utilization sampler "
            f"(pid {report.sampler_pid}, exited) was not closed at the teardown cutoff"
        )
    return None


def workers_alive_text(alive: dict[int, int | None]) -> str:
    listed = ", ".join(f"worker {wid} (pid {pid})" for wid, pid in sorted(alive.items()))
    return f"lifecycle defect: worker exit not confirmed at the teardown cutoff: {listed}"


def sampler_alive_text(pid: int | None) -> str:
    return f"lifecycle defect: GPU utilization sampler (pid {pid}) exit not confirmed at the teardown cutoff"


def check_vram_returned(
    report: PassReport,
    probe: devices.VramProbe | None,
    baseline: dict[int, VramReading],
    tolerance_mb: float,
    *,
    deadline: float | None = None,
    poll_s: float | None = None,
) -> None:
    """The required VRAM return check of a pass (S2, S3). A mismatch, an error or an interrupt of the check itself
    is recorded in `report.vram_error` before it propagates: an unverified return is never read as a clean one.
    Whatever the result, it names every VRAM probe still owned (`devices.unsettled`): in `vram_error` when the
    check failed, else as a line of `report.secondary` (`name_owned_probes`). With `poll_s` the check reads again
    until the VRAM is back or `deadline` (the stage's `worker_exit_timeout_s`; `devices.check_returned`)."""
    assert probe is not None
    started = time.monotonic()
    try:
        read = partial(
            devices.check_returned, probe, baseline.copy(), tolerance_mb, deadline=deadline, poll_s=poll_s
        )
        report.after = (
            read()
            if deadline is None
            # D2-2: the last read starts by `deadline` and keeps the probe's query allowance (and its reap)
            else devices.observe_probe(
                report.stage,
                "VRAM return query",
                0.0,
                read,
                close_deadline=deadline + devices.read_allowance(probe),
            )
        )
        # evidence only (T-GPUSTART section 5)
        report.add_duration("vram_return_s", time.monotonic() - started)
    except OperationCutoff as exc:
        report.vram_error = devices.with_unsettled(f"the VRAM return was not verified: {exc}")
        raise DeviceUnavailable(report.vram_error) from None
    except GpuPassError as problem:
        report.vram_error = devices.with_unsettled(str(problem))
        raise
    except BaseException as exc:
        report.vram_error = devices.with_unsettled(f"the VRAM return was not verified: {describe(exc)}")
        raise
    name_owned_probes(report)


def name_owned_probes(report: PassReport) -> None:
    """After a VRAM read that succeeded (the baseline, the return check; S2, S3): one `report.secondary` line per
    probe an earlier read left owned, with its PID. Named, never a failure of the pass by itself."""
    for note in devices.unsettled_notes():
        if note not in report.secondary:
            report.secondary.append(note)


def write_pass_timing(
    store: Storage, stage: str, run_id: str, report: PassReport, *, deadline: float | None = None
) -> None:
    """The pass's only timing write (S2, S3): optional evidence, last in the teardown. Never while a worker could
    still publish a shard. `record_pass` turns every `Exception` into the note; an interrupt propagates, and the
    file then exists only if its commit had completed (`timings` reads it if so)."""
    if report.workers_alive:
        alive = len(report.workers_alive)
        report.timing_note = (
            f"timing not recorded: {alive} worker(s) not seen stopped could still publish a shard"
        )
        return
    if deadline is None:
        deadline = time.monotonic() + store.settings.teardown_timeout_s
    entries = tuple((s.shard_id, s.attempt_id, copy.deepcopy(s.timing)) for s in report.shards)

    def write() -> tuple[str, str]:
        with store.lease():
            return record_pass(store, stage, entries, run_id)

    try:
        report.timing_key, report.timing_note = observe_preflight(
            stage, "pass timing write", 0.0, write, close_deadline=deadline
        )
    except OperationCutoff as exc:
        report.timing_note = str(exc)
    except BaseException:
        report.timing_note = TIMING_INTERRUPTED
        raise


# protocol-bound: evidence text of an interrupted end-of-pass timing write
TIMING_INTERRUPTED = "the timing write was interrupted: its file exists only if the commit had completed"


def worker_exited(worker: Worker) -> bool:
    handle = worker.handle
    if not isinstance(handle, WorkerLane):
        raise GpuPassError("worker has no start custody")
    return handle.drained_exit()


def next_worker_wait(
    interval: float,
    workers: dict[int, Worker],
    since: dict[int, float],
    assigned: set[int],
    shard_timeout_s: float,
    clock: Callable[[], float],
) -> float:
    waits = [QUEUE_POLL_S, interval]
    if assigned:
        waits.append(min(since[wid] for wid in assigned) + shard_timeout_s - clock())
    now = time.monotonic()
    for worker in workers.values():
        lane = worker.handle
        if (
            isinstance(lane, WorkerLane)
            and lane.retire_at is not None
            and (lane.is_alive() or lane.relay_pending())
        ):
            waits.append(lane.retire_at - now)
    return max(0.0, min(waits))


def drive(
    jobs: list[ShardJob],
    retry_limit: int,
    shard_timeout_s: float,
    workers: dict[int, Worker],
    results: Any,
    report: PassReport,
    clock: Callable[[], float],
    safe_point_name: str = EARLY_SAFE_POINT,
) -> None:
    if not isinstance(results, ResultChannel):
        raise GpuPassError("worker results require a registered result channel")
    if any(not isinstance(w.handle, WorkerLane) or w.jobs is not w.handle for w in workers.values()):
        raise GpuPassError("worker has no start custody")
    pending: deque[ShardJob] = deque(jobs)
    attempts: Counter[str] = Counter()
    in_flight: dict[int, ShardJob] = {}
    since: dict[int, float] = {}  # worker -> when it got its shard
    idle: set[int] = set()
    alive: set[int] = set(workers)
    timed_out: set[int] = set()  # killed here for the shard timeout: the dead-worker path reports that reason
    last_error: list[str] = []

    def attempt_failed(job: ShardJob, text: str) -> None:
        attempts[job.shard_id] += 1
        last_error.append(text)
        if attempts[job.shard_id] <= retry_limit:
            pending.append(job)
        else:
            report.failed[job.shard_id] = text

    def handle(message: tuple[Any, ...]) -> None:
        report.record_message(message)
        kind, wid = message[0], message[1]
        if kind == "ready":
            if wid in workers:
                note_ready(workers[wid].handle)
            if wid in alive:
                idle.add(wid)
        elif kind == "done":
            in_flight.pop(wid, None)  # committed: the shard clock stops here (T-030)
            # T-030: the shard's timing stays in memory in its result; the pass writes it once, at its end, so no
            # timing I/O runs between a `done` and the next dispatch or deadline check
            if wid in alive:
                idle.add(wid)
        elif kind == "error":
            _, _, shard, text, fatal = message
            job = in_flight.pop(wid, None)
            if job is not None:
                attempt_failed(job, f"worker {wid}: {text}")
            else:
                last_error.append(f"worker {wid}: {text}")
            if fatal:
                alive.discard(wid)
                idle.discard(wid)
            elif wid in alive:
                idle.add(wid)
        elif kind == "exit":
            alive.discard(wid)
            idle.discard(wid)
            lost = in_flight.pop(wid, None)
            if lost is not None:
                attempt_failed(lost, f"worker {wid} left with the shard in progress")

    def drain() -> None:
        results.drain_into(results.drain_deadline(), handle)

    while pending or in_flight:
        # the safe point of the pass (T-030 extra round 2): between rounds no shard of this thread is half written;
        # a recorded Ctrl-C raises `Cancelled` here and the pass's `finally` runs the whole teardown
        safe_point(safe_point_name)
        for wid in sorted(idle):
            if not pending:
                break
            job = pending.popleft()
            in_flight[wid] = job
            since[wid] = clock()
            idle.discard(wid)
            workers[wid].jobs.put(("job", job))
        try:
            timeout = next_worker_wait(
                results.interval, workers, since, in_flight.keys() - timed_out, shard_timeout_s, clock
            )
            handle(results.get(timeout=timeout))
        except queue.Empty:
            pass
        for wid in list(in_flight):
            if wid in alive and wid not in timed_out and clock() - since[wid] >= shard_timeout_s:
                timed_out.add(wid)
                workers[wid].handle.kill()
        for wid in timed_out & alive:
            proc = workers[wid].handle
            if isinstance(proc, WorkerLane) and proc.retirement_expired():
                report.unfinished = sorted({j.shard_id for j in (*pending, *in_flight.values())})
                raise GpuPassError(f"unsettled worker {wid} after shard timeout")
        dead = [w for w in sorted(alive) if worker_exited(workers[w])]
        if dead:
            drain()  # a final message may still be in the pipe
            for wid in dead:
                if wid in alive:  # no "exit" message came: the process died (crash, kill)
                    alive.discard(wid)
                    idle.discard(wid)
                    died = in_flight.pop(wid, None)
                    if died is not None:
                        # the clock starts at hand-out, so a model load in a fresh process counts
                        if wid in timed_out:
                            reason = (
                                f"worker {wid} was killed: shard {died.shard_id} ran longer than "
                                f"gpu_pass.shard_timeout_s ({shard_timeout_s:g} s, model loading included)"
                            )
                        else:
                            reason = f"worker {wid} died with the shard in progress"
                        attempt_failed(died, reason)
        if not alive and (pending or in_flight):
            report.unfinished = sorted({j.shard_id for j in (*pending, *in_flight.values())})
            if not report.failed and last_error:
                report.failed[report.unfinished[0]] = last_error[-1]
            return


def _nvidia_smi_sampler(interval_s: float, gpus: list[int]) -> UtilizationSampler | None:
    exe = shutil.which("nvidia-smi")
    return None if exe is None else UtilizationSampler(exe, interval_s, gpus)


def _make_sampler(
    make: Callable[[float, list[int]], UtilizationSampler | None],
    settings: GpuPassSettings,
    chosen: list[int | None],
    report: PassReport,
) -> UtilizationSampler | None:
    """Build (never start) the optional sampler. Evidence only: any `Exception` is a `sampler_note`, no samples."""
    assert settings.profiling_sample_s is not None
    outer = sys.exception()
    try:
        sampler = observe_preflight(
            report.stage,
            "sampler construction",
            settings.teardown_timeout_s,
            partial(make, settings.profiling_sample_s, [d for d in chosen if d is not None]),
            operation_deadline=time.monotonic() + settings.teardown_timeout_s,
        )
    except Exception as exc:  # noqa: BLE001 - evidence only, reported
        raise_hidden(exc, outer)  # a terminal exception an ordinary error replaced is never a note (G4)
        report.sampler_note = f"the sampler did not start: {type(exc).__name__}: {exc}"
        return None
    if sampler is not None:
        sampler.teardown_timeout_s = settings.teardown_timeout_s
        sampler.start_timeout_s = settings.worker_bounds.start_s  # decision 520: the stage start key
        sampler.exit_timeout_s = settings.worker_bounds.exit_s  # T-SAMPLERFIX: the stage exit key
    else:
        report.sampler_note = "gpu_pass.profiling.sample_s is set but nvidia-smi was not found: no samples"
    return sampler


def _start_sampler(sampler: UtilizationSampler, report: PassReport) -> bool:
    """Start a sampler the pass already owns (its `finally` stops it, so an interrupt anywhere in a start, after the
    spawn included, still reaps the child). Evidence only: an `Exception` (a refused interval, a failed spawn) is a
    `sampler_note`, the started part is stopped here and False tells the pass to drop the sampler. The pass keeps a
    sampler whose stop returned without finishing the cleanup (`owned`: a child or a reader is left), so its
    `finally` stops it again and reports what remains (H2)."""
    outer = sys.exception()
    try:
        sampler.start()
        report.sampler_pid = sampler.pid
        return True
    except Exception as exc:  # noqa: BLE001 - evidence only, reported
        raise_hidden(exc, outer)  # the pass's `finally` owns the sampler and stops it
        report.sampler_note = f"the sampler did not start: {type(exc).__name__}: {exc}"
        try:
            sampler.stop()
        except Exception as stop_exc:  # noqa: BLE001 - reported with the start failure
            raise_hidden(stop_exc, outer)
            report.sampler_note += f"; stopping it failed: {type(stop_exc).__name__}: {stop_exc}"
            return True  # a child that may outlive this stays owned: the pass's `finally` stops it again
        return sampler.owned


def _add_sampler_notes(report: PassReport, notes: list[str]) -> None:
    report.sampler_note = "; ".join([n for n in (report.sampler_note, *notes) if n])


def _stop_sampler(
    sampler: UtilizationSampler | None, report: PassReport, *, deadline: float | None = None
) -> None:
    """Issue one stop and consume the signal, exit and stream observations made before cutoff."""
    if sampler is None:
        return
    try:
        sampler.stop(deadline=deadline)
    except Exception as exc:  # noqa: BLE001 - evidence; terminal errors propagate with the report
        raise_hidden(exc)
        _add_sampler_notes(report, [f"stopping the sampler failed: {describe(exc)}"])
    finally:
        report.sampler_pid = sampler.pid
        abandoned = sampler.abandoned
        if abandoned is not None:
            report.sampler_unsettled = abandoned.text()
            _add_sampler_notes(report, [report.sampler_unsettled])
        if abandoned is not None or sampler.owned:
            child_alive = abandoned.code is None if abandoned is not None else sampler.child_alive
            reader_alive = (
                any(phase == "reading" for _, _, phase in abandoned.streams)
                if abandoned is not None
                else sampler.reader_alive
            )
            if child_alive:
                report.sampler_alive_pid = abandoned.pid if abandoned is not None else sampler.pid
            elif reader_alive:
                report.sampler_reader_alive = True
            else:
                report.sampler_pipe_open = True
                _add_sampler_notes(report, ["the sampler ended but its pipe was not closed"])
        sampler.release()


def sampler_line_notes(sampler: UtilizationSampler) -> list[str]:
    """The two counts of sampler output that is not a full sample, kept apart: lines with no sample (skipped) and
    values nvidia-smi did not report on a line that was kept (null in the evidence file)."""
    notes: list[str] = []
    if sampler.bad_lines:
        notes.append(f"{sampler.bad_lines} sampler line(s) were not numeric and were skipped")
    if sampler.unavailable:
        notes.append(
            f"{sampler.unavailable} sampler value(s) were not reported by nvidia-smi and are null in the samples"
        )
    return notes


def _keep_samples(
    sampler: UtilizationSampler | None,
    store: Storage,
    run_id: str,
    report: PassReport,
    *,
    deadline: float | None = None,
) -> None:
    """Optional teardown step, after the VRAM check: keep the sampler's rows as run evidence. Only when the sampler
    is fully stopped (child exited, reader ended: nothing appends rows any more). Evidence only: an `Exception` is a
    `sampler_note`; an interrupt propagates, and the file then exists only if its commit had completed."""
    if sampler is None or sampler.owned or sampler.reader_alive or sampler.abandoned is not None:
        return  # no evidence file from a sampler still running (the report names what is left)
    notes: list[str] = []
    outer = sys.exception()
    try:
        if sampler.early_exit is not None:
            notes.append(f"the sampler exited before the pass ended (return code {sampler.early_exit})")
        if sampler.reader_error:
            notes.append(f"the sampler output could not be read to the end: {sampler.reader_error}")
        notes.extend(sampler_line_notes(sampler))
        key = utilization_key(run_id, report.stage)

        def write_samples() -> None:
            with store.lease():
                write_table(store, key, sampler.table())

        if deadline is None:
            deadline = time.monotonic() + store.settings.teardown_timeout_s
        observe_preflight(report.stage, "sampler samples write", 0.0, write_samples, close_deadline=deadline)
        report.sampler_key = key
    except Exception as exc:  # noqa: BLE001 - evidence only, reported
        raise_hidden(exc, outer)
        notes.append(f"sampler evidence not kept: {type(exc).__name__}: {exc}")
    except BaseException:
        notes.append("the samples write was interrupted: its file exists only if the commit had completed")
        raise
    finally:
        _add_sampler_notes(report, notes)


def teardown(
    workers: dict[int, Worker],
    results: ResultChannel,
    launcher: WorkerLauncher,
    stop_s: float,
    report: PassReport,
) -> None:
    """Settle only starts retained by this pass; a raw queue has no registered reader."""
    if not isinstance(results, ResultChannel):
        raise GpuPassError("worker teardown requires a registered result channel")
    if any(not isinstance(w.handle, WorkerLane) for w in workers.values()):
        raise GpuPassError("worker has no start custody")
    _settle_stage(workers, results, launcher, report)


def _settle_stage(
    workers: dict[int, Worker], results: ResultChannel, launcher: WorkerLauncher, report: PassReport
) -> None:
    """Issue every eligible signal before observing any individual outcome."""
    # T-GPUSTART: a live worker is killed at the graceful cutoff (`worker_stop_s`, or stop + the CPU clock), then
    # reaped, its relay drained and the queue released within `worker_exit_timeout_s` after it
    # (a lane killed earlier keeps its own `retire_at`, which is earlier than this deadline). Fix round 1 (W2): the
    # graceful cutoff is recomputed after every wake from the settle entry, so a stop during it kills at stop + C; this
    # first value is the upper bound a second settle caller waits to
    entry = time.monotonic()
    graceful = results.bounds.graceful_cutoff(entry)
    deadline = graceful + results.bounds.exit_s
    lanes = [w.handle for w in workers.values() if isinstance(w.handle, WorkerLane)]
    with results.condition:
        if results.settle_deadline is not None:
            while not results.settled:
                if not cancel.wait_due(results.condition, results.settle_deadline):
                    raise GpuPassError("worker settlement is still in progress at cutoff")
            if results.settle_failure is not None:
                raise copy_diagnostic(results.settle_failure)  # each caller its own instance (RR2-3)
            return
        results.settle_deadline = deadline
    try:
        _finish_stage(lanes, results, launcher, report, entry)
    except BaseException as exc:
        # custody keeps a detached copy, never the raised instance
        results.settle_failure = copy_diagnostic(exc)
        raise
    finally:
        with results.condition:
            results.settled = True
            results.condition.notify_all()


def _finish_stage(
    lanes: list[WorkerLane],
    results: ResultChannel,
    launcher: WorkerLauncher,
    report: PassReport,
    entry: float,
) -> None:
    stopped: dict[int, float] = {}  # lane wid -> when its stop message was sent (evidence only)
    for lane in lanes:
        if lane.started and not lane.revoked:
            lane.put_stop()
            stopped[lane.wid] = time.monotonic()
    graceful_lanes = set(stopped)
    bounds = results.bounds
    with cancel.publications:
        graceful = bounds.graceful_cutoff(entry)
        while any(lane.started and lane.is_alive() and not lane.revoked for lane in lanes):
            graceful = bounds.graceful_cutoff(entry)  # a stop recorded during the wait moves it earlier
            if not cancel.wait_due(cancel.publications, graceful):
                break
        deadline = graceful + bounds.exit_s
        for lane in lanes:
            if lane.child is not None:
                lane.child.limit_status(deadline)
            if lane.is_alive():
                graceful_lanes.discard(lane.wid)
                lane.kill()
            else:
                lane.release()
        settled_at: dict[int, float] = {}

        def open_lanes() -> list[WorkerLane]:
            now = time.monotonic()
            left = []
            for lane in lanes:
                if lane.settling() or (lane.child is not None and lane.child.signal_pending):
                    left.append(lane)
                else:
                    settled_at.setdefault(lane.wid, now)
            return left

        def lane_cutoff(lane: WorkerLane) -> float:
            # R2-6: a lane killed earlier (its start cutoff) keeps its own `retire_at`, never this pass's later window
            feeder = lane.feeder_cutoff(graceful, deadline)
            cutoff = deadline if feeder is None else feeder
            return cutoff if lane.retire_at is None else min(cutoff, lane.retire_at)

        while left := open_lanes():
            # the wait ends at the latest cutoff of the lanes still open: a reaped worker whose job feeder alone is
            # left has the shorter feeder window (`WorkerLane.feeder_cutoff`), a live one the exit deadline
            if not cancel.wait_due(cancel.publications, max(lane_cutoff(lane) for lane in left)):
                break
        now = time.monotonic()
        _record_durations(report, lanes, stopped, graceful_lanes, settled_at)
        report.workers_alive = {
            lane.wid: lane.pid for lane in lanes if lane.pid is not None and lane.is_alive()
        }
        pending = []
        effects: list[BaseException] = []
        for lane in lanes:
            if lane.settling() or lane.release_error:
                pending.append(lane.pending(lane_cutoff(lane), now))
            if lane.release_error:
                report.secondary.append(lane.release_error)
            if lane.child is not None and lane.child.signal_pending:
                pending.append(lane.pending(deadline, now, signal=True))
            if lane.child is not None:
                effects.extend(copy_diagnostic(error) for error in lane.child.status_failures)
                if lane.child.signal_failure is not None:
                    effects.append(copy_diagnostic(lane.child.signal_failure))
            if lane.release_failure is not None:
                effects.append(copy_diagnostic(lane.release_failure))
        report.unsettled = tuple(pending)

    primary = GpuPassError(f"unsettled worker teardown: {report.unsettled}") if report.unsettled else None
    cleanup = Teardown(primary, report.secondary)
    cleanup.run(
        [
            (
                "drain worker results",
                lambda: results.drain_into(deadline, report.record_message, final=launcher),
            ),
            ("release worker results", lambda: results.release(launcher, deadline)),
        ]
    )
    if results.final_note:
        report.secondary.append(results.final_note)
    failure = cleanup.resolve(effects)
    if failure is not None:
        # the step failure stays in the cleanup record; the caller raises its own copy (class c, design B 1109)
        raise copy_diagnostic(failure)


def _record_durations(
    report: PassReport,
    lanes: list[WorkerLane],
    stopped: dict[int, float],
    graceful_lanes: set[int],
    settled_at: dict[int, float],
) -> None:
    """Evidence-only lifecycle samples of each lane whose two marks exist (T-GPUSTART section 5)."""
    for lane in lanes:
        exited = lane.child.exit_observed_at if lane.child is not None else None
        if lane.admitted_at is not None and lane.adopted_at is not None:
            report.add_duration("start_s", lane.adopted_at - lane.admitted_at)
        if lane.adopted_at is not None and lane.ready_at is not None:
            report.add_duration("ready_s", lane.ready_at - lane.adopted_at)
        sent = stopped.get(lane.wid)
        if lane.wid in graceful_lanes and sent is not None and exited is not None and exited >= sent:
            report.add_duration("graceful_exit_s", exited - sent)
        reaped_from = lane.killed_at if lane.killed_at is not None else exited
        if reaped_from is not None and lane.wid in settled_at:
            report.add_duration("reap_s", settled_at[lane.wid] - reaped_from)


def note_ready(handle: object) -> None:
    """Mark a worker's "ready" message on its lane (evidence only, `PassReport.durations`; S2 and S3)."""
    if isinstance(handle, WorkerLane) and handle.ready_at is None:
        handle.ready_at = time.monotonic()
