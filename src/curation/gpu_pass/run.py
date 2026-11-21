"""The GPU pass over every configured source: plan the shards from the decode index, skip the finished ones, start one
worker process per GPU, hand shards out through a dynamic queue (a worker gets the next shard when it finishes the
last), retry a failed shard a bounded number of times, and stop every process on every path.

The parent owns no result: a shard exists when its state file is committed on the storage layer, so a killed or failed
pass resumes at the first unfinished shard (R-031, decision 92). Models load inside the workers only, so a pass with
nothing left to do touches no GPU."""

from __future__ import annotations

import queue
import shutil
import time
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from curation.storage import Storage, adopt_preflight
from curation.timing import SAMPLER_STOP_TRIES, UtilizationSampler, record_pass, utilization_key, write_table

if TYPE_CHECKING:
    from curation.concepts.discover import FolderRules

from . import devices
from .adapters import AdapterFactory, default_adapter_factory
from .adopt import adoption_of
from .devices import VramReading
from .environment import check_cache_dir
from .errors import GpuPassError
from .launch import ProcessLauncher, WorkerHandle, WorkerLauncher
from .modelstore import ensure_models
from .plan import STAGE, ShardJob, plan_jobs, reference_jobs
from .settings import GpuPassSettings
from .shard import ShardResult
from .stagehash import stage_hash_of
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
    # T-030 timing of the shards this pass committed: one file written at the end of the pass, or why it was not
    timing_key: str = ""
    timing_note: str = ""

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
    refuses a source whose references have no current S2 shard."""
    stage_hash = stage_hash_of(settings)
    report = PassReport(stage_hash)
    jobs = plan_jobs(store, settings)
    if reference_rules is not None:
        jobs += reference_jobs(store, reference_rules, settings.source_ids)
    adopt = adoption_of(settings)  # None unless `gpu_pass` is listed in `runtime.adopt_stale_config`
    # a committed shard of another identity refuses the whole stage before any model, GPU or write (T-ADOPTSTALE)
    summary = adopt_preflight(store, STAGE, [(j.shard_id, j.input_digest) for j in jobs], stage_hash, adopt)
    pending: list[ShardJob] = []
    for job in jobs:
        verdict = store.resume_check(STAGE, job.shard_id, stage_hash, job.input_digest, adopt)
        if verdict.done:
            report.already_done.append(job.shard_id)
            if verdict.adopted:
                report.kept_stale.append(job.shard_id)
        else:
            pending.append(job)
    if adopt is not None:
        report.adopted = {**summary.as_dict(), "ran_new": len(pending)}
    if not pending:
        return (
            report  # nothing to do: no GPU is read, no process started, no model loaded, nothing downloaded
        )
    # decision 122: models are found (given folder, default folder) or downloaded here, once, before any GPU is read
    # or process started; a refusal lists everything that is wrong
    check_cache_dir(store.project_root, settings.cache_dir)  # a cache outside the project is refused at once
    ensure_models(store.project_root, settings, settings.models(), sleep=sleep, clock=clock)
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
        used = configured[: len(pending)]
        report.devices = list(used)
        report.idle_devices = list(configured[len(pending) :])
        chosen = list(used)
        report.baseline = baseline
    else:
        chosen = [None] * min(settings.cpu_processes, len(pending))
    the_launcher = launcher or ProcessLauncher()
    results = the_launcher.new_queue()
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
            jobs_q = the_launcher.new_queue()
            args = WorkerArgs(
                wid,
                settings.compute,
                device,
                str(store.project_root),
                run_id,
                store.settings,
                settings,
                stage_hash,
                adapter_factory,
            )
            handle = the_launcher.start(args, jobs_q, results)
            workers[wid] = Worker(handle, jobs_q)
            if handle.pid is not None:
                report.pids.append(handle.pid)
        drive(
            pending,
            settings.retry_limit,
            settings.shard_timeout_s,
            workers,
            results,
            report,
            clock,
        )
    except BaseException as exc:
        primary = exc
        raise
    finally:
        try:
            teardown(workers, results, the_launcher, settings.worker_stop_s, report)
        finally:
            try:
                _finish_sampler(sampler, store, run_id, report)
            finally:
                # T-030: the pass's only timing write, after every shard settled and before the caller closes the
                # store; `record_pass` turns every `Exception` into the note
                report.timing_key, report.timing_note = record_pass(
                    store, STAGE, ((s.shard_id, s.attempt_id, s.timing) for s in report.shards), run_id
                )
        if (
            settings.compute == "gpu"
            and check.after_must_match_baseline
            and baseline
            and the_probe is not None
        ):
            try:
                report.after = devices.check_returned(the_probe, baseline, check.tolerance_mb)
            except GpuPassError as problem:
                report.vram_error = str(problem)
                if primary is None:
                    problem.report = report  # type: ignore[attr-defined]  # `score` keeps the evidence lines
                    raise
        if isinstance(primary, GpuPassError):
            primary.report = report  # type: ignore[attr-defined]
    if report.failed or report.unfinished:
        err = GpuPassError(
            f"{len(report.failed)} shard(s) failed and {len(report.unfinished)} were not taken; committed shards "
            f"stay and a rerun resumes: {next(iter(report.failed.items()), ('', ''))}"
        )
        err.report = report  # type: ignore[attr-defined]  # its evidence lines carry a live sampler too
        raise err
    if report.sampler_alive_pid is not None:  # a lifecycle defect fails the pass, never a silent return
        err = GpuPassError(sampler_alive_text(report.sampler_alive_pid))
        err.report = report  # type: ignore[attr-defined]
        raise err
    return report


def sampler_alive_text(pid: int | None) -> str:
    return (
        f"lifecycle defect: the GPU utilization sampler (pid {pid}) still runs after terminate, kill and "
        f"{SAMPLER_STOP_TRIES} bounded stops; stop that process by its PID"
    )


def drive(
    jobs: list[ShardJob],
    retry_limit: int,
    shard_timeout_s: float,
    workers: dict[int, Worker],
    results: Any,
    report: PassReport,
    clock: Callable[[], float],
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
        while True:
            try:
                handle(results.get_nowait())
            except queue.Empty:
                return

    while pending or in_flight:
        for wid in sorted(idle):
            if not pending:
                break
            job = pending.popleft()
            in_flight[wid] = job
            since[wid] = clock()
            idle.discard(wid)
            workers[wid].jobs.put(("job", job))
        try:
            handle(results.get(timeout=QUEUE_POLL_S))
            continue
        except queue.Empty:
            pass
        for wid in list(in_flight):
            if wid in alive and wid not in timed_out and clock() - since[wid] > shard_timeout_s:
                timed_out.add(wid)
                workers[
                    wid
                ].handle.terminate()  # a hung kernel never answers; the dead-worker path below takes over
                workers[wid].handle.kill()
        dead = [w for w in sorted(alive) if not workers[w].handle.is_alive()]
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
    try:
        sampler = make(settings.profiling_sample_s, [d for d in chosen if d is not None])
    except Exception as exc:  # noqa: BLE001 - evidence only, reported
        report.sampler_note = f"the sampler did not start: {type(exc).__name__}: {exc}"
        return None
    if sampler is None:
        report.sampler_note = "gpu_pass.profiling.sample_s is set but nvidia-smi was not found: no samples"
    return sampler


def _start_sampler(sampler: UtilizationSampler, report: PassReport) -> bool:
    """Start a sampler the pass already owns (its `finally` stops it, so an interrupt anywhere in a start, after the
    spawn included, still reaps the child). Evidence only: an `Exception` (a refused interval, a failed spawn) is a
    `sampler_note`, the started part is stopped here and False tells the pass to drop the sampler."""
    try:
        sampler.start()
        report.sampler_pid = sampler.pid
        return True
    except Exception as exc:  # noqa: BLE001 - evidence only, reported
        report.sampler_note = f"the sampler did not start: {type(exc).__name__}: {exc}"
        try:
            sampler.stop()
        except Exception as stop_exc:  # noqa: BLE001 - reported with the start failure
            report.sampler_note += f"; stopping it failed: {type(stop_exc).__name__}: {stop_exc}"
            return True  # a child that may outlive this stays owned: the pass's `finally` stops it again
        return False


def _finish_sampler(
    sampler: UtilizationSampler | None, store: Storage, run_id: str, report: PassReport
) -> None:
    """Stop the sampler on every outcome and keep its rows as run evidence. Evidence only: an `Exception` here is
    reported in `sampler_note` and never fails or masks the pass; an interrupt propagates after the child is reaped
    (`UtilizationSampler.stop`)."""
    if sampler is None:
        return
    notes: list[str] = []
    if report.sampler_pid is None and sampler.pid is not None:
        report.sampler_pid = sampler.pid  # spawned, but the start was interrupted before it returned
    try:
        # a stop whose kill was not reaped in its bounded wait keeps the handle (`owned`): stop again, bounded; a
        # child still running then is a lifecycle defect (below), never a note
        for _ in range(SAMPLER_STOP_TRIES):
            try:
                sampler.stop()
            except Exception as exc:  # noqa: BLE001 - reported; `owned` decides whether the child is gone
                notes.append(f"stopping the sampler failed: {type(exc).__name__}: {exc}")
            if not sampler.owned:
                break
        if sampler.owned:
            return  # the reader still runs on a live child: no evidence file (the `finally` reports the PID)
        if sampler.early_exit is not None:
            notes.append(f"the sampler exited before the pass ended (return code {sampler.early_exit})")
        if sampler.reader_error:
            notes.append(f"the sampler output could not be read to the end: {sampler.reader_error}")
        if sampler.bad_lines:
            notes.append(f"{sampler.bad_lines} sampler line(s) were not numeric and were skipped")
        key = utilization_key(run_id, STAGE)
        write_table(store, key, sampler.table())
        report.sampler_key = key
    except Exception as exc:  # noqa: BLE001 - evidence only, reported
        notes.append(f"sampler evidence not kept: {type(exc).__name__}: {exc}")
    finally:
        if sampler.owned:  # an interrupt in a stop included: the caller learns the PID either way
            report.sampler_alive_pid = sampler.pid
        report.sampler_note = "; ".join([n for n in (report.sampler_note, *notes) if n])


def teardown(
    workers: dict[int, Worker],
    results: Any,
    launcher: WorkerLauncher,
    stop_s: float,
    report: PassReport,
) -> None:
    """Stop every worker this run started: ask, wait `worker_stop_s`, then terminate and kill by handle."""
    for w in workers.values():
        try:
            w.jobs.put(("stop",))
        except Exception:  # noqa: BLE001 - a closed queue means the worker is gone
            pass
    deadline = time.monotonic() + stop_s
    for w in workers.values():
        w.handle.join(max(0.0, deadline - time.monotonic()))
    for w in workers.values():
        if w.handle.is_alive():
            w.handle.terminate()
            w.handle.join(stop_s)
        if w.handle.is_alive():
            w.handle.kill()
            w.handle.join(stop_s)
    for w in workers.values():
        launcher.close_queue(w.jobs)
    # exit messages that arrived late carry close errors; read them before the queue is closed
    while True:
        try:
            message = results.get_nowait()
        except (queue.Empty, OSError, ValueError):
            break
        if message[0] == "exit" and message[2]:
            report.worker_close_errors.append(f"worker {message[1]}: {message[2]}")
    launcher.close_queue(results)
