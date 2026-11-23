"""The GPU pass over every configured source: plan the shards from the decode index, skip the finished ones, start one
worker process per GPU, hand shards out through a dynamic queue (a worker gets the next shard when it finishes the
last), retry a failed shard a bounded number of times, and stop every process on every path.

The parent owns no result: a shard exists when its state file is committed on the storage layer, so a killed or failed
pass resumes at the first unfinished shard (R-031, decision 92). Models load inside the workers only, so a pass with
nothing left to do touches no GPU."""

from __future__ import annotations

import queue
import shutil
import sys
import threading
import time
from collections import Counter, deque
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Any

from curation import cancel
from curation.cancel import POLL_S
from curation.storage import Storage, adopt_preflight
from curation.teardown import (
    Body,
    RecordedCancellation,
    RecordedInterrupt,
    Teardown,
    attach,
    describe,
    is_genuine,
    is_interrupt,
    observe_preflight,
    raise_hidden,
    rank,
    safe_point,
)
from curation.timing import SAMPLER_STOP_TRIES, UtilizationSampler, record_pass, utilization_key, write_table

if TYPE_CHECKING:
    from curation.concepts.discover import FolderRules

from . import devices
from .adapters import AdapterFactory, default_adapter_factory
from .channel import ResultChannel
from .custody import PendingWorker, WorkerLane
from .devices import VramReading
from .environment import check_cache_dir
from .errors import GpuPassError
from .launch import ProcessLauncher, WorkerHandle, WorkerLauncher, end_of_stream
from .modelstore import ensure_models
from .passes import EARLY_SAFE_POINT, PassSpec, early_spec, late_spec
from .plan import LATE_STAGE, STAGE, ShardJob, plan_jobs, plan_late_jobs, reference_jobs
from .settings import GpuPassSettings
from .shard import ShardResult, commit_empty
from .worker import WorkerArgs

QUEUE_POLL_S = 0.2  # safety-bound: how often the parent looks at its workers while waiting for a result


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
    sampler_key: str = ""
    sampler_note: str = ""
    # lifecycle defect: the sampler's pid when it still ran after `SAMPLER_STOP_TRIES` stops (terminate, kill, bounded
    # waits); the pass fails with it (never left silently), and the PID is the one to stop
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
        the_probe = the_probe or devices.NvidiaSmiProbe(check.query_timeout_s)
        if settings.gpus is None or check.before:
            readings = the_probe.read()
            configured = devices.resolve_devices(settings, readings)
        else:
            configured = settings.gpus
        if check.before:
            baseline = devices.wait_for_free(
                the_probe,
                configured,
                settings.vram_budget_gb,
                check.wait_timeout_s,
                check.poll_s,
                sleep=sleep,
                clock=clock,
            )
        name_owned_probes(report)  # a probe an earlier read left owned is named by this pass's reads too
        used = configured[: len(pending)]
        report.devices = list(used)
        report.idle_devices = list(configured[len(pending) :])
        chosen = list(used)
        report.baseline = baseline
    else:
        chosen = [None] * min(settings.cpu_processes, len(pending))
    the_launcher = launcher or ProcessLauncher()
    results = ResultChannel.open(
        spec.stage, the_launcher, settings.worker_stop_s, settings.teardown_timeout_s
    )
    workers: dict[int, Worker] = {}
    primary: BaseException | None = None
    sampler: UtilizationSampler | None = None
    try:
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
            )
            lane.start(make_args, results.raw, settings.teardown_timeout_s)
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
        seq = Teardown(primary, report.secondary)
        try:
            seq.run(
                [
                    (
                        "stop workers",
                        lambda: teardown(workers, results, the_launcher, settings.worker_stop_s, report),
                    ),
                    ("stop sampler", lambda: _stop_sampler(sampler, report)),
                    (
                        "VRAM check",
                        lambda: (
                            check_vram_returned(report, the_probe, baseline, check.tolerance_mb)
                            if vram
                            else None
                        ),
                    ),
                    ("sampler samples", lambda: _keep_samples(sampler, store, run_id, report)),
                    ("pass timing", lambda: write_pass_timing(store, spec.stage, run_id, report)),
                ]
            )
            failure = seq.resolve() or _pass_failure(report)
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
    if report.sampler_alive_pid is not None:
        return GpuPassError(sampler_alive_text(report.sampler_alive_pid))
    if report.sampler_reader_alive:
        return GpuPassError(
            "lifecycle defect: the reader thread of the GPU utilization sampler "
            f"(pid {report.sampler_pid}, exited) still runs after {SAMPLER_STOP_TRIES} bounded stops"
        )
    if report.sampler_pipe_open:
        return GpuPassError(
            "lifecycle defect: the pipe of the GPU utilization sampler "
            f"(pid {report.sampler_pid}, exited) was not closed after {SAMPLER_STOP_TRIES} bounded stops"
        )
    return None


def workers_alive_text(alive: dict[int, int | None]) -> str:
    listed = ", ".join(f"worker {wid} (pid {pid})" for wid, pid in sorted(alive.items()))
    return f"lifecycle defect: not seen stopped after ask, terminate and kill: {listed}; stop them by PID"


def sampler_alive_text(pid: int | None) -> str:
    return (
        f"lifecycle defect: the GPU utilization sampler (pid {pid}) still runs after terminate, kill and "
        f"{SAMPLER_STOP_TRIES} bounded stops; stop that process by its PID"
    )


def check_vram_returned(
    report: PassReport, probe: devices.VramProbe | None, baseline: dict[int, VramReading], tolerance_mb: float
) -> None:
    """The required VRAM return check of a pass (S2, S3). A mismatch, an error or an interrupt of the check itself
    is recorded in `report.vram_error` before it propagates: an unverified return is never read as a clean one.
    Whatever the result, it names every VRAM probe still owned (`devices.unsettled`): in `vram_error` when the
    check failed, else as a line of `report.secondary` (`name_owned_probes`)."""
    assert probe is not None
    try:
        report.after = devices.check_returned(probe, baseline, tolerance_mb)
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


def write_pass_timing(store: Storage, stage: str, run_id: str, report: PassReport) -> None:
    """The pass's only timing write (S2, S3): optional evidence, last in the teardown. Never while a worker could
    still publish a shard. `record_pass` turns every `Exception` into the note; an interrupt propagates, and the
    file then exists only if its commit had completed (`timings` reads it if so)."""
    if report.workers_alive:
        alive = len(report.workers_alive)
        report.timing_note = (
            f"timing not recorded: {alive} worker(s) not seen stopped could still publish a shard"
        )
        return
    try:
        report.timing_key, report.timing_note = record_pass(
            store, stage, ((s.shard_id, s.attempt_id, s.timing) for s in report.shards), run_id
        )
    except BaseException:
        report.timing_note = TIMING_INTERRUPTED
        raise


# protocol-bound: evidence text of an interrupted end-of-pass timing write
TIMING_INTERRUPTED = "the timing write was interrupted: its file exists only if the commit had completed"


def worker_exited(worker: Worker) -> bool:
    handle = worker.handle
    return handle.drained_exit() if isinstance(handle, WorkerLane) else not handle.is_alive()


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
        kind, wid = message[0], message[1]
        if kind == "ready":
            if wid in alive:
                idle.add(wid)
        elif kind == "done":
            in_flight.pop(wid, None)  # committed: the shard clock stops here (T-030)
            # T-030: the shard's timing stays in memory in its result; the pass writes it once, at its end, so no
            # timing I/O runs between a `done` and the next dispatch or deadline check
            report.shards.append(message[2])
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
            if message[2]:
                report.worker_close_errors.append(f"worker {wid}: {message[2]}")
            lost = in_flight.pop(wid, None)
            if lost is not None:
                attempt_failed(lost, f"worker {wid} left with the shard in progress")

    def drain() -> None:
        if isinstance(results, ResultChannel):
            results.drain_into(results.drain_deadline(), handle)
            return
        while True:
            try:
                handle(results.get_nowait())
            except queue.Empty:
                return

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
            timeout = QUEUE_POLL_S
            if isinstance(results, ResultChannel):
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
        sampler = make(settings.profiling_sample_s, [d for d in chosen if d is not None])
    except Exception as exc:  # noqa: BLE001 - evidence only, reported
        raise_hidden(exc, outer)  # a terminal exception an ordinary error replaced is never a note (G4)
        report.sampler_note = f"the sampler did not start: {type(exc).__name__}: {exc}"
        return None
    if sampler is None:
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


def _stop_sampler(sampler: UtilizationSampler | None, report: PassReport) -> None:
    """Required teardown step: stop the sampler on every outcome. All `SAMPLER_STOP_TRIES` bounded stops are spent
    while the sampler is owned; an interrupt inside a stop is held until then (F1), an `Exception` is a note. The
    report then says what is really left: a live child (`sampler_alive_pid`), a live reader of an exited child
    (`sampler_reader_alive`); both fail the pass. The first held interrupt is raised last."""
    if sampler is None:
        return
    if report.sampler_pid is None and sampler.pid is not None:
        report.sampler_pid = sampler.pid  # spawned, but the start was interrupted before it returned
    notes: list[str] = []
    held: list[BaseException] = []
    outer = sys.exception()

    def attempt(action: Callable[[], None]) -> None:
        try:
            action()
        except BaseException as exc:  # noqa: BLE001 - held or reported; `owned` decides whether cleanup is complete
            # one rule for a raw terminal and for an error that hides one (G4, R7-4): the oldest genuine terminal
            # of the chain is held until the bounded reap finished; only an error that hides none is a note
            chosen = rank([exc], outer=outer)
            if is_interrupt(chosen):
                held.append(chosen)
                return
            notes.append(f"stopping the sampler failed: {type(exc).__name__}: {exc}")

    try:
        # a stop whose kill was not reaped, whose reader had not ended, or that was interrupted keeps the sampler
        # owned: stop again, bounded; then one release without a wait, so an interrupted last join cannot leave a
        # sampler that did end reported as running
        for _ in range(SAMPLER_STOP_TRIES):
            attempt(sampler.stop)
            if not sampler.owned:
                break
        attempt(sampler.release)
    finally:
        if sampler.owned:
            if sampler.child_alive:
                report.sampler_alive_pid = sampler.pid
            elif sampler.reader_alive:
                report.sampler_reader_alive = True
            else:
                report.sampler_pipe_open = True  # fails the pass, also when no stop raised (R8-4)
                notes.append("the sampler ended but its pipe was not closed")
        _add_sampler_notes(report, notes)
    if held:
        # the held terminals in the order raised (a stop's own, then the reader's recorded one, R6-7), ranked by the
        # one rule: the first genuine one is raised, a cooperative marker only when there is no other; every other
        # one is its note, never dropped
        distinct = [exc for i, exc in enumerate(held) if all(exc is not seen for seen in held[:i])]
        raise rank(distinct, what="also held while stopping the sampler", outer=outer)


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
    sampler: UtilizationSampler | None, store: Storage, run_id: str, report: PassReport
) -> None:
    """Optional teardown step, after the VRAM check: keep the sampler's rows as run evidence. Only when the sampler
    is fully stopped (child exited, reader ended: nothing appends rows any more). Evidence only: an `Exception` is a
    `sampler_note`; an interrupt propagates, and the file then exists only if its commit had completed."""
    if sampler is None or sampler.owned or sampler.reader_alive:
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
        write_table(store, key, sampler.table())
        report.sampler_key = key
    except Exception as exc:  # noqa: BLE001 - evidence only, reported
        raise_hidden(exc, outer)
        notes.append(f"sampler evidence not kept: {type(exc).__name__}: {exc}")
    except BaseException:
        notes.append("the samples write was interrupted: its file exists only if the commit had completed")
        raise
    finally:
        _add_sampler_notes(report, notes)


# protocol-bound: the name of the thread that reads late worker messages
LATE_READER = "gpu-pass-late-messages"
# every late-message read from before its thread starts until it ended: owned by the process, named by
# `unsettled_reads` (listed before the start, so no error of a later teardown step leaves a running read unnamed)
_LATE_READS: list[Body] = []
_LATE_LOCK = threading.Lock()


def unsettled_reads() -> list[Body]:
    """The late-message reader threads still running (inside a message cut short with a write end of its pipe
    still open somewhere, or still between two messages): owned by the process until their completion record
    reads ended."""
    with _LATE_LOCK:
        _LATE_READS[:] = [body for body in _LATE_READS if not body.settled]
        return list(_LATE_READS)


def _late_line(shown: str) -> str:
    return (
        f"late-message read (diagnostic only, never the pass status) ended by {shown}; "
        "a late worker message still unread, if any, was dropped at teardown"
    )


_NO_LATE_NOTE = _late_line("an error (diagnostic unavailable)")


def late_read_type_only(exc: BaseException, failed: BaseException) -> str:
    """Both type lookups can dispatch to a metaclass. The reader guards the entire diagnostic."""
    return _late_line(
        f"{type(exc).__qualname__} (text not rendered: its conversion raised {type(failed).__qualname__})"
    )


def late_read_note(exc: BaseException) -> str:
    """The `report.secondary` line of a late read that `exc` ended: its type and text verbatim. Nothing is inferred
    from them (re-review 2): one `get_nowait` covers the closed check, the transport and the decode (CPython
    3.12.10 `multiprocessing/queues.py:98-122`; docs/note/N208), so neither tells which of the three raised.
    Called on the reader thread only (re-review 3, D1): the text conversion runs the exception's own `__str__`
    over arguments a decode built, so it can raise (an integer above the conversion limit) or block. Whatever it
    raises gives the type-only line; one that blocks stays inside the reader's two bounds. The teardown caller
    reads the finished line and converts nothing."""
    try:
        return _late_line(f"{type(exc).__name__}: {exc}")
    except BaseException as failed:  # noqa: BLE001 - what the conversion raised is no outcome of the read
        return late_read_type_only(exc, failed)


class _LateRead(Body):
    rendering = False
    note = _NO_LATE_NOTE
    candidate: RecordedInterrupt | None = None
    terminal_notes: list[str]

    @staticmethod
    def _describe_error(exc: BaseException) -> str:
        try:
            return describe(exc)
        except BaseException:  # noqa: BLE001 - a diagnostic cannot replace the recorded stop
            return "reader error (diagnostic unavailable)"

    def _record_error(self, exc: BaseException) -> None:
        self.rendering = True
        try:
            self.note = late_read_note(exc)
        except BaseException:  # noqa: BLE001 - even failure to obtain a type name is diagnostic only
            pass
        super()._record_error(exc)
        if self.terminal is not None:
            # Rank a local candidate with the release and earlier steps. Only the final raise needs the original.
            kind = RecordedInterrupt if is_genuine(self.terminal) else RecordedCancellation
            self.candidate = kind(self._describe_error(self.terminal))
            # Bind a plain list on the reader. The owner appends only notes produced by its local ranking.
            state = BaseException.__dict__["__dict__"].__get__(self.terminal)
            self.terminal_notes = []
            previous = state.get("__notes__")
            if isinstance(previous, list):
                self.terminal_notes.extend(list.__iter__(previous))
            state["__notes__"] = self.terminal_notes


def teardown(
    workers: dict[int, Worker],
    results: Any,
    launcher: WorkerLauncher,
    stop_s: float,
    report: PassReport,
) -> None:
    """Stop every worker this run started (S2, S3): ask, wait `worker_stop_s`, then terminate and kill by handle.
    Every action on every worker runs even when another raised or was interrupted (`Teardown.run`), so one worker's
    join never decides whether the next worker is killed. Last, each worker is checked: one not seen dead stays in
    `report.workers_alive` (a lifecycle defect: it could still publish a shard). The first interrupt, else the first
    error, is raised after the last action."""
    if isinstance(results, ResultChannel):
        _settle_stage(workers, results, launcher, report)
        return

    # pessimistic until the check below sees each one dead
    report.workers_alive = {wid: w.handle.pid for wid, w in workers.items()}
    deadline: list[float] = []  # one shared graceful wait, started by the first join

    def ask(w: Worker) -> None:
        try:
            w.jobs.put(("stop",))
        except Exception:  # noqa: BLE001 - a closed queue means the worker is gone
            pass

    def wait(w: Worker) -> None:
        if not deadline:
            deadline.append(time.monotonic() + stop_s)
        w.handle.join(max(0.0, deadline[0] - time.monotonic()))

    def terminate(w: Worker) -> None:
        if w.handle.is_alive():
            w.handle.terminate()
            w.handle.join(stop_s)

    def kill(w: Worker) -> None:
        if w.handle.is_alive():
            w.handle.kill()
            w.handle.join(stop_s)

    def read_late() -> None:
        """Read the exit messages that arrived late (they carry close errors) until the queue is empty. Diagnostic
        only (re-review 2): the one thing kept from a late message is the close-error text of an `exit`; no shard
        state, counter or resume decision reads one. So nothing is caught or classified here but the empty queue:
        whatever else ends the read (an end of file, a frame that does not decode, the queue closed between two
        messages, an operating-system error) leaves by the completion record and `end_read` notes it. The line
        of that note is finished here, on the reader thread and inside its bounds (re-review 3, D1): the teardown
        caller never runs the text conversion of an exception a decode built."""
        while True:
            try:
                message = results.get_nowait()
            except queue.Empty:
                return
            if message[0] == "exit" and message[2]:
                report.worker_close_errors.append(f"worker {message[1]}: {message[2]}")

    # The read runs on a thread this teardown owns, under a bound (review 1, R4): `get_nowait` of a process queue
    # polls and then reads one whole message with no bound (CPython 3.12.10 `multiprocessing/queues.py:115-117`,
    # `connection.py:390-404,429-437`), so a message whose writer was killed part-way blocks it for as long as a
    # write end is open, and this process holds one (N208). The bound is the profile's `worker_stop_s`, never under
    # one poll interval; the steps behind it (the queue close, the check of the workers, the sampler, the VRAM
    # check) no longer wait for the read.
    late = _LateRead(LATE_READER, read_late)
    late_s = max(stop_s, POLL_S)

    def drain() -> None:
        # Start and first wait only. The record is listed before its thread runs (under the list's lock, so no
        # reader of the list drops a record not started yet) and its outcome is read in one place, `end_read`,
        # after both waits: nothing here decides what the read's error means.
        with _LATE_LOCK:
            _LATE_READS.append(late)
            late.start()
        late.ended.wait(late_s)

    def end_read() -> None:
        """Settle the late read, whatever the steps before raised. A read not ended in its first bound is inside
        a frame or between two messages (a timed wait cannot tell which): the queue close ends the second kind at
        its next call, and releasing this process's own write end gives the first its end of file once every
        worker stopped; it is waited for once more whatever that release raised (RR1). Then the completion record
        is read once. Still running is a lifecycle defect, raised (the record stays in the process-scope list).
        However else the read ended never decides the pass (re-review 2): its exception is one line of
        `report.secondary`, type and text verbatim, read here as the `str` the reader thread finished (re-review
        3, D1: nothing of the exception is converted on this caller, so a text that cannot be rendered neither
        fails nor holds the teardown, and the release errors are ranked whatever the line is). Only an interrupt
        the record names (`Body.terminal`) is raised: a stop of the process, never an outcome of a read. An error
        of the release (an owned pipe end, not the read) is raised as before."""
        outer = sys.exception()  # in flight before this step: never an error of the read or of the release
        release_errors: list[BaseException] = []
        try:
            if not late.settled:
                try:
                    end_of_stream(results)
                except BaseException as exc:  # noqa: BLE001 - ranked below, after the second wait
                    release_errors.append(exc)
                late.ended.wait(late_s)
            errors: list[BaseException] = []
            if not late.settled:
                released = (
                    "the release of its write end failed" if release_errors else "its write end released"
                )
                # what the thread is in, from the flag it set itself: nothing is read from the error
                doing, held = (
                    ("renders the error that ended its read", "that error's text conversion has not returned")
                    if late.rendering
                    else ("reads the result queue", "a worker not seen stopped may hold the pipe open")
                )
                errors.append(
                    GpuPassError(
                        f"lifecycle defect: the thread {LATE_READER} still {doing} {late_s:g} s "
                        f"after the queue was closed and {released}; {held}"
                    )
                )
            elif late.candidate is not None:
                errors.append(late.candidate)
            elif late.rendering:
                report.secondary.append(late.note)
            errors.extend(release_errors)
            if errors:
                raise rank(errors, what="releasing the write end of the result queue failed", outer=outer)
        finally:
            unsettled_reads()  # drops the record once its read ended; a running one stays listed

    def check() -> None:
        for wid, w in workers.items():
            if not w.handle.is_alive():
                report.workers_alive.pop(wid, None)

    def each(name: str, action: Callable[[Worker], None]) -> list[tuple[str, Callable[[], None]]]:
        return [(f"{name} worker {wid}", partial(action, w)) for wid, w in workers.items()]

    seq = Teardown()
    seq.run(
        [
            *each("ask", ask),
            *each("wait for", wait),
            *each("terminate", terminate),
            *each("kill", kill),
            *each("close the queue of", lambda w: launcher.close_queue(w.jobs)),
            ("read late messages", drain),
            ("close the result queue", lambda: launcher.close_queue(results)),
            ("check the workers", check),
            ("end the late-message read", end_read),
        ]
    )
    failure = seq.resolve()
    if failure is not None:
        if failure is late.candidate:
            assert late.terminal is not None
            late.terminal_notes.extend(getattr(failure, "__notes__", ()))
            raise late.terminal
        raise failure


def _settle_stage(
    workers: dict[int, Worker], results: ResultChannel, launcher: WorkerLauncher, report: PassReport
) -> None:
    """Issue every eligible signal before observing any individual outcome."""
    now = time.monotonic()
    origin = cancel.first_stop()
    deadline = min(origin, now) + results.interval if origin is not None else now + results.interval
    lanes = [w.handle for w in workers.values() if isinstance(w.handle, WorkerLane)]
    deadline = min([deadline, *(lane.retire_at for lane in lanes if lane.retire_at is not None)])
    with results.condition:
        if results.settle_deadline is not None:
            while not results.settled:
                remaining = results.settle_deadline - time.monotonic()
                if remaining <= 0:
                    raise GpuPassError("worker settlement is still in progress at cutoff")
                results.condition.wait(remaining)
            if results.settle_failure is not None:
                raise results.settle_failure
            return
        results.settle_deadline = deadline
    try:
        _finish_stage(lanes, results, launcher, report, deadline)
    except BaseException as exc:
        results.settle_failure = exc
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
    deadline: float,
) -> None:
    graceful = min(deadline, time.monotonic() + results.grace)
    for lane in lanes:
        if lane.started and not lane.revoked:
            lane.put_stop()
    with cancel.publications:
        while any(lane.started and lane.is_alive() and not lane.revoked for lane in lanes):
            remaining = graceful - time.monotonic()
            if remaining <= 0:
                break
            cancel.publications.wait(remaining)
        for lane in lanes:
            if lane.is_alive():
                lane.kill()
            else:
                lane.release()
        while any(
            not lane.ended or lane.relay_pending() or (lane.pid is not None and lane.is_alive())
            for lane in lanes
        ):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            cancel.publications.wait(remaining)
        now = time.monotonic()
        report.workers_alive = {
            lane.wid: lane.pid for lane in lanes if lane.pid is not None and lane.is_alive()
        }
        report.unsettled = tuple(
            lane.pending(deadline, now)
            for lane in lanes
            if not lane.ended or lane.relay_pending() or (lane.pid is not None and lane.is_alive())
        )

    def consume(message: tuple[Any, ...]) -> None:
        if message[0] == "exit" and message[2]:
            report.worker_close_errors.append(f"worker {message[1]}: {message[2]}")

    primary = GpuPassError(f"unsettled worker teardown: {report.unsettled}") if report.unsettled else None
    cleanup = Teardown(primary, report.secondary)
    cleanup.run(
        [
            ("drain worker results", lambda: results.drain_into(deadline, consume)),
            ("release worker results", lambda: results.release(launcher, deadline)),
        ]
    )
    failure = cleanup.resolve()
    if failure is not None:
        raise failure
