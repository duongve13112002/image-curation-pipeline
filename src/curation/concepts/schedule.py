"""The S3 scheduler (T-RESOPT-CONCEPTS, decision 296, standing rule S43): every phase of every source is a node of one
dependency graph, run on ONE worker pool kept for the whole stage.

Why not one `_execute` per phase (the earlier shape): each phase started its own workers, ran the model check and the
free-VRAM wait again, used only as many devices as that phase had tasks, and waited for the slowest task before the next
phase could start, even where the graph had no edge (stats waited for the reference chain, source 2 for source 1).

Here a node starts as soon as the nodes it reads are done (`concepts.run.overlap: true`), or one node at a time in the
canonical (source, phase) order (`overlap: false`, the serial reference the differential tests compare with). A node's
`start` and `finish` run on the parent pool (`concepts.run.parent_threads`): resume checks, the parent-written shards
(concepts, the reference selection and assembly, health) and the task lists. Its worker tasks go to one priority queue,
ordered by (source, phase, shard): earlier sources first, so a worker's one-source caches (`worker._Cache`) stay warm.

Workers start lazily: one more each time a task waits, no worker is free and a configured device (or a CPU slot of
`concepts.run.cpu_processes`) is still unused, so no device idles while tasks wait and no worker starts without work. The
model check (decision 122), the device resolution and the free-VRAM wait run once, before the first worker; the VRAM
return check once, after the last one stopped.

Timeouts, dead workers and retries mirror `gpu_pass.run.drive` (which S2 shares, so it is not changed here): a task held
longer than `concepts.run.shard_timeout_s` kills its worker; a task is retried `gpu_pass.retry_limit` times; a fatal error
removes the worker. After a task fails for good, or a parent step raises, no new node starts; what is queued or running
finishes (as `drive` finished a phase), the workers stop, then the error is raised. When the loop itself raises (an
exception, KeyboardInterrupt, a cancellation), parent steps not started are cancelled, the workers stop within
`concepts.run.worker_stop_s` and the VRAM check runs before the scheduler waits for a parent step still running, so a
blocked storage call never holds a worker or a device. Committed shards stay and a rerun
resumes (R-031): every shard has one writer (one task or one parent step), and its state lives on the store (decision 92);
the only lock here guards the in-memory bookkeeping of the parent threads' outcomes, never storage."""

from __future__ import annotations

import _thread
import heapq
import itertools
import queue
import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from curation import cancel
from curation.gpu_pass import devices
from curation.gpu_pass.adapters import AdapterFactory
from curation.gpu_pass.bounds import WorkerBounds
from curation.gpu_pass.channel import ResultChannel
from curation.gpu_pass.custody import WorkerLane
from curation.gpu_pass.devices import VramReading
from curation.gpu_pass.environment import _check_path, check_cache_dir
from curation.gpu_pass.launch import ProcessLauncher, WorkerLauncher
from curation.gpu_pass.modelstore import ensure_models
from curation.gpu_pass.run import (
    PassReport,
    Worker,
    _module_cache_path,
    _prepare_module_cache,
    _remove_run_module_cache,
    check_vram_returned,
    name_owned_probes,
    next_worker_wait,
    note_ready,
    teardown,
    worker_exited,
    workers_alive_text,
    write_pass_timing,
)
from curation.gpu_pass.wave_vram import current as wave_vram_owner
from curation.storage import Storage
from curation.storage.adopt import AdoptRefused
from curation.storage.pool import converted_failure
from curation.teardown import (
    Teardown,
    _kind,
    attach,
    detached_exit,
    is_genuine,
    is_interrupt,
    observe_preflight,
    safe_point,
    terminal_in,
    wait_ended,
)

from .errors import ConceptsError, ConceptsInputError, ConceptsMemoryError
from .settings import ConceptsSettings
from .tables import STAGE_SCORES
from .worker import ConceptsWorkerArgs, Task, process_entry

Order = tuple[int, int]  # (source index, phase index): the canonical order, a topological order of the graph


@dataclass(frozen=True)
class Node:
    """One phase of one source. `start` (a parent thread) returns its worker tasks, possibly none; `finish` (a parent
    thread) runs after the last of them is done. `deps` name the nodes whose shards this one reads."""

    order: Order
    name: str
    start: Callable[[], list[Task]]
    finish: Callable[[], None] | None = None
    deps: tuple[Order, ...] = ()


@dataclass(frozen=True)
class Snapshot:
    """The pool after a hand-out round (for the labelled idle-device tests): tasks waiting, free workers, workers
    started but not yet ready, unused devices or CPU slots, tasks running."""

    queued: int
    idle: int
    starting: int
    slots_left: int
    in_flight: int


@dataclass
class Execution:
    """What the scheduler needs, kept together. `launcher`, `probe`, `sleep`, `clock`, `adapter_factory` and `observe`
    are test seams (labelled doubles)."""

    store: Storage
    settings: ConceptsSettings
    run_id: str
    adapter_factory: AdapterFactory
    backend_name: str
    launcher: WorkerLauncher | None
    probe: devices.VramProbe | None
    sleep: Callable[[float], None]
    clock: Callable[[], float]
    report: Any  # `run.ConceptsReport` (its `executions` gets the one `PassReport` of the stage)
    observe: Callable[[Snapshot], None] | None = None
    # T-032: the stage the pool's channel, observer and timing record are filed under, and the step a cooperative stop
    # names; S3 keeps its own, the probe stage (`curation.probe.run`) passes `concept_probe` and `S3 probe`
    stage: str = STAGE_SCORES
    safe_point: str = "S3 concepts"


_WAITING, _PARENT, _TASKS, _DONE, _FAILED = range(5)
SAFE_POINT = "S3 concepts"  # protocol-bound: the stage named by a cooperative stop


@dataclass(eq=False)
class ParentStep:
    """The completion record of one parent step, created and listed before the step is submitted (T-030 extra
    round 2, J4). Under the scheduler's lock exactly one of two things happens to it: the pool thread claims it (the
    step runs to its end and sets `ended` in its own `finally`, with `tasks` or `error` stored first), or it is
    withdrawn (a failed submit, or teardown: the step can never run, and the record is ended at once). So a record is
    never stranded, whether a failed submit left it unclaimed or a pool thread had already picked it up."""

    order: Order
    kind: str
    ended: threading.Event = field(default_factory=threading.Event)
    claimed: bool = False
    effects_done: bool = False
    withdrawn: bool = False
    handled: bool = False  # the scheduler applied the outcome to the graph
    tasks: list[Task] | None = None
    error: BaseException | None = None

    @property
    def settled(self) -> bool:
        return self.ended.is_set()


@dataclass
class _Queued:
    order: Order
    seq: int
    task: Task = field(compare=False)

    def __lt__(self, other: _Queued) -> bool:
        return (self.order, self.seq) < (other.order, other.seq)


class ParentPool:
    """Only the scheduler submits. Idle lanes exit on a sentinel and install no interpreter exit hook."""

    def __init__(self, size: int) -> None:
        self.jobs: queue.SimpleQueue[tuple[Callable[[ParentStep], None], ParentStep] | None] = (
            queue.SimpleQueue()
        )
        self.count = 0
        self.closed = False
        try:
            for _ in range(size):
                _thread.start_new_thread(self._run, ())
                self.count += 1
        except BaseException:
            self.close()
            raise

    def _run(self) -> None:
        while (job := self.jobs.get()) is not None:
            action, step = job
            action(step)

    def submit(self, action: Callable[[ParentStep], None], step: ParentStep) -> None:
        self.jobs.put((action, step))

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            for _ in range(self.count):
                self.jobs.put(None)


class _Scheduler:
    def __init__(self, ex: Execution, nodes: list[Node], *, needs_models: bool) -> None:
        self.ex = ex
        self.nodes = {n.order: n for n in nodes}
        if len(self.nodes) != len(nodes):
            raise ValueError("two S3 nodes share one (source, phase) order")
        self.needs_models = needs_models
        run = ex.settings.run
        self.overlap = run.overlap
        self.state = dict.fromkeys(self.nodes, _WAITING)
        self.outstanding: Counter[Order] = Counter()
        self.heap: list[_Queued] = []
        self.seq = itertools.count()
        self.attempts: Counter[tuple[Order, str]] = Counter()
        self.parent_errors: list[BaseException] = []
        self.steps: list[ParentStep] = []  # every parent step's record not yet applied to the graph
        self.lock = threading.Lock()  # the parent steps' records and `closed` (memory only, never storage)
        self.closed = False  # set under `lock` before teardown closes `results` (no late parent post)
        self.stop = False
        self.report = PassReport("concepts")
        self.launcher = ex.launcher or ProcessLauncher(entry=process_entry)
        observe_preflight(
            ex.stage,
            "check cache directory",
            ex.settings.gpu.teardown_timeout_s,
            lambda: check_cache_dir(ex.store.project_root, ex.settings.gpu.cache_dir),
        )
        # T-GPUSTART (decision 520): the S3 worker lifecycle keys
        self.bounds: WorkerBounds = run.bounds(ex.settings.gpu.teardown_timeout_s)
        self.results = ResultChannel.open(ex.stage, self.launcher, self.bounds)
        self.workers: dict[int, Worker] = {}
        self.module_cache: Path | None = None
        self.alive: set[int] = set()
        self.idle: set[int] = set()
        self.in_flight: dict[int, _Queued] = {}
        self.since: dict[int, float] = {}
        self.timed_out: set[int] = set()
        self.last_error: list[str] = []
        self.prepared = False
        self.slots: list[int | None] = []
        self.configured: list[int] = []
        self.baseline: dict[int, VramReading] = {}
        self.the_probe = ex.probe

    # ---- the parent pool ----------------------------------------------------------------------------------------
    def _call(self, step: ParentStep) -> None:
        with self.lock:
            if step.withdrawn:
                return  # a failed submit or teardown withdrew it: the step never runs (its record is ended)
            step.claimed = True
        try:
            node = self.nodes[step.order]
            store = self.ex.store
            target = f"S3/{step.order[0]}/{step.order[1]}/{step.kind}"
            with store.lease(), store.authority.claim("prepare", target, store.authority.session):
                # Admission may have taken until after the owner fenced this start.
                with self.lock:
                    if self.closed:
                        return
                if step.kind == "start":
                    step.tasks = list(node.start())
                elif node.finish is not None:
                    node.finish()
        except BaseException as exc:
            # Publish priority before converting any received message. A blocked formatter
            # still leaves a locally ranked candidate for the owner's final observation.
            hidden = terminal_in(exc)
            winner = hidden if hidden is not None and (is_genuine(hidden) or not is_genuine(exc)) else exc
            # Rank from the real type and MRO, never an overridable `__class__` (decision 523): `isinstance` reads
            # it and may raise, which would end the step with no failure record.
            rank = _kind(type(winner))
            candidate: BaseException
            if rank == "exit":
                candidate = SystemExit(detached_exit(winner)[0])  # type: ignore[arg-type]
            elif rank == "cancelled":
                candidate = cancel.Cancelled("parent step stopped")
            elif is_interrupt(winner):
                candidate = KeyboardInterrupt()
            else:
                candidate = ConceptsError("parent step failed; diagnostic pending")
            with self.lock:
                step.effects_done = True
                step.error = candidate
            self._wake()
            projected = converted_failure(  # total: the record always gets the projection
                winner, (AdoptRefused, ConceptsInputError, ConceptsMemoryError, ConceptsError)
            )
            with self.lock:
                if not step.handled:
                    step.error = projected
        finally:
            with self.lock:
                step.effects_done = True
                step.ended.set()
            self._wake()
            # D2-6: the teardown's `wait_parents` waits on `cancel.publications`, closed or not: wake it at this end
            with cancel.publications:
                cancel.publications.notify_all()

    def _wake(self) -> None:
        """Tell the scheduler a record ended. Only a wake-up: the outcome is on the record, and the loop reads the
        records on every round, so a post that fails loses nothing."""
        if not self.closed:
            self.results.wake_parent()

    def _submit(self, pool: ParentPool, order: Order, kind: str) -> None:
        self.state[order] = _PARENT
        step = ParentStep(order, kind)
        with self.lock:
            # recorded before the submit: teardown waits for it whatever the submit does
            self.steps.append(step)
        try:
            pool.submit(self._call, step)
        except BaseException:
            # The submit failed, possibly after the pool queued the work (a pool thread that could not be started).
            # Unclaimed: withdrawn here, so the step can never run and its record ends now. Already claimed by a
            # pool thread: it runs to its own end, teardown waits for it and its error keeps its place.
            with self.lock:
                if not step.claimed:
                    step.withdrawn = step.handled = True
                    step.ended.set()
            raise

    def _collect(self, pool: ParentPool) -> None:
        """Apply every ended parent step to the graph, in submission order."""
        with self.lock:
            ready = [s for s in self.steps if s.ended.is_set() and not s.handled]
            for step in ready:
                step.handled = True
            self.steps = [s for s in self.steps if not s.handled]
        for step in ready:
            if step.error is not None:
                self.parent_errors.append(step.error)
                self.state[step.order] = _FAILED
                self.stop = True
            elif step.kind == "start" and step.tasks:
                self.state[step.order] = _TASKS
                self.outstanding[step.order] = len(step.tasks)
                for task in step.tasks:
                    heapq.heappush(self.heap, _Queued(step.order, next(self.seq), task))
            elif step.kind == "start":
                self._finish_phase(pool, step.order)
            else:
                self.state[step.order] = _DONE

    def _finish_phase(self, pool: ParentPool, order: Order) -> None:
        if self.nodes[order].finish is None:
            self.state[order] = _DONE
        else:
            self._submit(pool, order, "finish")

    def _active(self) -> bool:
        return any(s in (_PARENT, _TASKS) for s in self.state.values())

    def _start_ready(self, pool: ParentPool) -> None:
        if self.stop:
            return
        for order in sorted(o for o, s in self.state.items() if s == _WAITING):
            if not self.overlap and self._active():
                return
            node = self.nodes[order]
            if all(self.state.get(d, _DONE) == _DONE for d in node.deps):
                self._submit(pool, order, "start")
            elif not self.overlap:
                return  # serial: the canonical order is topological, so the first waiting node is the next

    # ---- the worker pool ----------------------------------------------------------------------------------------
    def _prepare(self) -> None:
        """Once, before the first worker: the model check, the devices and the free-VRAM baseline."""
        ex, settings = self.ex, self.ex.settings
        gpu, run = settings.gpu, settings.run
        ex.report.executions.append(self.report)
        if (
            self.needs_models
        ):  # decision 122: found or downloaded once, before any GPU is read or process started
            observe_preflight(
                ex.safe_point,
                "model fetch",
                gpu.teardown_timeout_s,
                partial(
                    ensure_models,
                    ex.store.project_root,
                    gpu,
                    settings.models(),
                    sleep=ex.sleep,
                    clock=ex.clock,
                ),
            )
        modules = _module_cache_path(ex.store.project_root, gpu.cache_dir)
        _check_path(ex.store.project_root, modules)
        modules.parent.mkdir(parents=True, exist_ok=False)
        self.module_cache = modules
        _prepare_module_cache(
            ex.store.project_root, gpu, modules, settings.models() if self.needs_models else ()
        )
        check = gpu.vram_check
        if run.compute == "gpu":
            self.the_probe = self.the_probe or devices.NvidiaSmiProbe(
                check.query_timeout_s, teardown_s=gpu.teardown_timeout_s
            )
            owner = wave_vram_owner()
            if owner is not None:
                owner.add_window(self.bounds.exit_s)
            baseline = owner.baseline if owner is not None else devices.device_baseline
            configured, self.baseline = baseline(gpu, self.the_probe, sleep=ex.sleep, clock=ex.clock)
            self.configured = list(configured)
            # a probe an earlier read left owned is named by this pass's reads too, like S2 (review 1, R5): the
            # return check may be disabled, so the baseline is where the report gets the line
            name_owned_probes(self.report)
            self.report.baseline = self.baseline
            self.slots = list(self.configured)
        else:
            self.slots = [None] * run.cpu_processes
        self.prepared = True

    def _start_worker(self) -> None:
        ex, run = self.ex, self.ex.settings.run
        device = self.slots.pop(0)
        wid = len(self.workers)
        lane = WorkerLane(ex.run_id, ex.safe_point, wid, self.launcher)
        self.workers[wid] = Worker(lane, lane)
        make_args = partial(
            ConceptsWorkerArgs,
            wid,
            run.compute,
            device,
            str(ex.store.project_root),
            ex.run_id,
            ex.store.settings,
            ex.settings,
            ex.backend_name,
            ex.adapter_factory,
            ex.store.authority.session,
            module_cache=str(self.module_cache),
        )
        lane.start(make_args, self.results.raw, self.bounds)
        self.alive.add(wid)
        if device is not None:
            self.report.devices.append(device)
        if lane.pid is not None:
            self.report.pids.append(lane.pid)

    def _grow(self) -> None:
        """One more worker for each waiting task that no free or starting worker will take, while slots remain."""
        if not self.heap:
            return
        if not self.prepared:
            self._prepare()
        starting = len(self.alive) - len(self.idle) - len(self.in_flight)
        for _ in range(min(len(self.heap) - len(self.idle) - starting, len(self.slots))):
            self._start_worker()

    def _hand_out(self) -> None:
        for wid in sorted(self.idle):
            if not self.heap:
                break
            item = heapq.heappop(self.heap)
            self.in_flight[wid] = item
            self.since[wid] = self.ex.clock()
            self.idle.discard(wid)
            self.workers[wid].jobs.put(("job", item.task))

    def _label(self, item: _Queued) -> str:
        return f"{self.nodes[item.order].name}/{item.task.shard_id}"

    def _task_ended(self, pool: ParentPool, item: _Queued) -> None:
        self.outstanding[item.order] -= 1
        if self.outstanding[item.order] == 0 and self.state[item.order] == _TASKS:
            self._finish_phase(pool, item.order)

    def _attempt_failed(self, pool: ParentPool, item: _Queued, text: str) -> None:
        key = (item.order, item.task.shard_id)
        self.attempts[key] += 1
        self.last_error.append(text)
        if self.attempts[key] <= self.ex.settings.gpu.retry_limit:
            heapq.heappush(self.heap, item)
            return
        self.report.failed[self._label(item)] = text
        self.state[item.order] = _FAILED
        self.stop = True
        self._task_ended(pool, item)

    # ---- messages -----------------------------------------------------------------------------------------------
    def _handle(self, pool: ParentPool, message: tuple[Any, ...]) -> None:
        kind = message[0]
        if kind == "parent":
            return  # a wake-up only: the loop applies the ended records at the top of its next round
        self.report.record_message(message)
        wid = message[1]
        if kind == "ready":
            if wid in self.workers:
                note_ready(self.workers[wid].handle)
            if wid in self.alive:
                self.idle.add(wid)
        elif kind == "done":
            item = self.in_flight.pop(wid, None)  # committed: the shard clock stops here (T-030)
            # T-030: a scoring shard's timing stays in memory in its result; `run` writes it once, at the pass's end
            if item is not None:
                self._task_ended(pool, item)
            if wid in self.alive:
                self.idle.add(wid)
        elif kind == "error":
            _, _, _shard, text, fatal = message
            item = self.in_flight.pop(wid, None)
            if item is not None:
                self._attempt_failed(pool, item, f"worker {wid}: {text}")
            else:
                self.last_error.append(f"worker {wid}: {text}")
            if fatal:
                self.alive.discard(wid)
                self.idle.discard(wid)
            elif wid in self.alive:
                self.idle.add(wid)
        elif kind == "exit":
            self.alive.discard(wid)
            self.idle.discard(wid)
            lost = self.in_flight.pop(wid, None)
            if lost is not None:
                self._attempt_failed(pool, lost, f"worker {wid} left with the shard in progress")

    def _drain(self, pool: ParentPool) -> None:
        self.results.drain_into(self.results.drain_deadline(), partial(self._handle, pool))

    def _check_workers(self, pool: ParentPool) -> None:
        run = self.ex.settings.run
        for wid in list(self.in_flight):
            if (
                wid in self.alive
                and wid not in self.timed_out
                and self.ex.clock() - self.since[wid] >= run.shard_timeout_s
            ):
                self.timed_out.add(wid)
                self.workers[wid].handle.kill()
        for wid in self.timed_out & self.alive:
            handle = self.workers[wid].handle
            if isinstance(handle, WorkerLane) and handle.retirement_expired():
                self.report.unfinished = [self._label(item) for item in self.in_flight.values()]
                raise ConceptsError(f"unsettled worker {wid} after shard timeout")
        dead = [w for w in sorted(self.alive) if worker_exited(self.workers[w])]
        if dead:
            self._drain(pool)  # a final message may still be in the pipe
            for wid in dead:
                if wid not in self.alive:
                    continue
                self.alive.discard(wid)  # no "exit" message came: the process died (crash, kill)
                self.idle.discard(wid)
                died = self.in_flight.pop(wid, None)
                if died is None:
                    continue
                if wid in self.timed_out:
                    reason = (
                        f"worker {wid} was killed: shard {died.task.shard_id} ran longer than "
                        f"concepts.run.shard_timeout_s ({run.shard_timeout_s:g} s, model loading included)"
                    )
                else:
                    reason = f"worker {wid} died with the shard in progress"
                self._attempt_failed(pool, died, reason)
        if self.prepared and not self.alive and not self.slots and self.heap:
            # every worker is gone and no device is left to start one: the waiting tasks cannot be taken
            self.report.unfinished = sorted(self._label(i) for i in self.heap)
            if not self.report.failed and self.last_error:
                self.report.failed[self.report.unfinished[0]] = self.last_error[-1]
            for item in self.heap:
                self.state[item.order] = _FAILED
            self.heap.clear()
            self.stop = True

    def _observe(self) -> None:
        if self.ex.observe is not None:
            starting = len(self.alive) - len(self.idle) - len(self.in_flight)
            free = len(self.slots) if self.prepared else -1  # -1: not prepared yet (no device read)
            observer = self.ex.observe
            snapshot = Snapshot(len(self.heap), len(self.idle), starting, free, len(self.in_flight))
            observe_preflight(
                self.ex.stage, "scheduler observer", self.results.interval, lambda: observer(snapshot)
            )

    # ---- the loop -----------------------------------------------------------------------------------------------
    def run(self) -> None:
        settings = self.ex.settings
        run, gpu = settings.run, settings.gpu
        primary: BaseException | None = None
        pool = ParentPool(run.parent_threads)
        try:
            while True:
                # between scheduler rounds: no shard of this thread is half written
                safe_point(self.ex.safe_point)
                self._collect(pool)
                with self.lock:
                    failed_parent = any(step.error is not None for step in self.steps)
                if failed_parent or self.parent_errors:
                    break
                self._start_ready(pool)
                self._grow()
                self._hand_out()
                self._observe()
                if not self._active() and not self.in_flight and not self.heap:
                    waiting = [o for o, s in self.state.items() if s == _WAITING]
                    if self.stop or not waiting:
                        break
                    raise ConceptsError(
                        f"S3 nodes {waiting} wait for a node that never runs"
                    )  # a graph defect
                try:
                    timeout = next_worker_wait(
                        self.results.interval,
                        self.workers,
                        self.since,
                        self.in_flight.keys() - self.timed_out,
                        run.shard_timeout_s,
                        self.ex.clock,
                    )
                    self._handle(pool, self.results.get(timeout=timeout))
                except queue.Empty:
                    pass
                self._check_workers(pool)
        except BaseException as exc:
            primary = exc
            raise
        finally:
            self.stop = True
            # T-GPUSTART: the worker step runs on `self.bounds`; the VRAM return gets `worker_exit_timeout_s` from its
            # own start; the CPU steps after the worker step share the CPU clock anchored where that step ended
            anchor: list[float] = []

            def cpu_deadline() -> float:
                if not anchor:
                    anchor.append(time.monotonic() + gpu.teardown_timeout_s)
                return anchor[0]

            with self.lock:  # the loop has left: no further submit
                pending = list(self.steps)  # the records it has not applied: submitted, running or ended late
            check = gpu.vram_check
            vram = (
                run.compute == "gpu"
                and wave_vram_owner() is None
                and check.after_must_match_baseline
                and bool(self.baseline)
                and self.the_probe is not None
            )

            def stop_parents() -> None:
                # Fix round 1 (RC1): a parent step can block (storage I/O), so the workers stop first, within
                # `worker_stop_s`, never behind that wait. Steps no pool thread claimed are withdrawn (they never run:
                # their records end here); a running one cannot be killed and is waited for below. On an idle graph
                # (the normal end) there is nothing to withdraw.
                pool.close()
                with self.lock:
                    self.closed = True
                    for step in self.steps:
                        if not step.claimed:
                            step.withdrawn = True
                            step.ended.set()

            def stop_workers() -> None:
                try:
                    teardown(self.workers, self.results, self.launcher, run.worker_stop_s, self.report)
                finally:
                    self.report.idle_devices = [d for d in self.configured if d not in self.report.devices]
                    cancel.observe()  # fix round 1 (W11): the bounded worker step ended

            def vram_step() -> None:
                try:
                    if vram:
                        check_vram_returned(
                            self.report,
                            self.the_probe,
                            self.baseline,
                            check.tolerance_mb,
                            deadline=time.monotonic() + self.bounds.exit_s,
                            poll_s=check.poll_s,
                        )
                finally:
                    cancel.observe()  # the bounded VRAM step ended (also without a check)

            def remove_modules() -> None:
                if self.module_cache is not None:
                    _remove_run_module_cache(self.ex.store.project_root, self.module_cache, self.workers)

            def wait_parents() -> None:
                # A claimed callback owns both its lease and durable writer claim. At cutoff,
                # revoke publication before exposing an unfinished callback to the caller.
                if not wait_ended(pending, poll_s=cancel.POLL_S, deadline=cpu_deadline()):
                    with self.lock:
                        outstanding = [(s.order, s.kind) for s in pending if not s.settled]
                        if any(step.claimed and not step.effects_done for step in pending):
                            self.ex.store.authority.abandon()
                    raise ConceptsError(f"unsettled S3 parent steps at teardown cutoff: {outstanding}")

            def write_timing() -> None:
                # T-030: the pass's only timing write, optional and last, only once every publisher has ended: the
                # workers (`write_pass_timing`) and the parent steps
                if not all(step.settled for step in pending):
                    self.report.timing_note = "timing not recorded: a parent step was not seen to end"
                    return
                ex = self.ex
                write_pass_timing(ex.store, ex.stage, ex.run_id, self.report, deadline=cpu_deadline())

            # One teardown sequence (`curation.teardown`), as in S2: required steps in order, the optional write last
            seq = Teardown(primary, self.report.secondary)
            try:
                seq.run(
                    [
                        ("stop parent steps", stop_parents),
                        ("stop workers", stop_workers),
                        ("remove module cache", remove_modules),
                        ("VRAM check", vram_step),
                        ("wait for parent steps", wait_parents),
                        ("pass timing", write_timing),
                    ]
                )
                # a parent step's error keeps its place ahead of a teardown failure (D3)
                with self.lock:
                    late = [step.error for step in pending if step.error is not None]
                    for step in pending:
                        step.handled = True
                failure = seq.resolve([*self.parent_errors, *late]) or self._pass_failure()
            except BaseException as raw:
                attach(raw, self.report)  # an interrupt between two steps: the later steps still ran
                raise
            if failure is not None:
                # `score` shows the VRAM and teardown diagnostics of a failed S3 too
                attach(failure, self.report)
                if failure is not primary:
                    raise failure

    def _pass_failure(self) -> ConceptsError | None:
        """What fails a pass whose body, parent steps and teardown raised nothing: unfinished tasks, then a worker
        still running (a lifecycle defect)."""
        if self.report.failed or self.report.unfinished:
            return ConceptsError(
                f"{len(self.report.failed)} task(s) failed and {len(self.report.unfinished)} were not taken; "
                f"committed shards stay and a rerun resumes: {next(iter(self.report.failed.items()), ('', ''))}"
            )
        if self.report.workers_alive:
            return ConceptsError(workers_alive_text(self.report.workers_alive))
        return None


def run_nodes(ex: Execution, nodes: list[Node], *, needs_models: bool) -> None:
    """Run the S3 graph `nodes` (see the module docstring). `needs_models`: a text task is pending, so the model check
    runs before the first worker starts."""
    try:
        return _Scheduler(ex, nodes, needs_models=needs_models).run()
    except BaseException as exc:
        failure = exc.with_traceback(None)
    finally:
        del ex, nodes
    try:
        raise failure
    finally:
        del failure


__all__ = ["Execution", "Node", "Order", "Snapshot", "run_nodes"]
