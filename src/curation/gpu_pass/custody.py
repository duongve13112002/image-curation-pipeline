"""Per-start custody for S2 and S3. The stage owner touches only the local record."""

from __future__ import annotations

import _thread
import mmap
import os
import queue
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from curation import cancel, exit_record
from curation.storage.authority import fence_directory
from curation.storage.layer import scratch_directory
from curation.storage.pool import converted_failure
from curation.teardown import copy_diagnostic

from . import stdio
from .bounds import WorkerBounds
from .errors import GpuPassError
from .launch import WorkerLauncher, launch_slot


@dataclass(frozen=True, slots=True)
class PendingWorker:
    run: str
    stage: str
    start_id: int
    pid: int | None
    resource: str
    thread_id: int
    phase: str
    deadline: float
    observed_at: float
    issued: float | None
    signal_entered: float | None
    signal_error: str
    exit_code: int | None


class WorkerLane:
    def __init__(self, run: str, stage: str, wid: int, launcher: WorkerLauncher) -> None:
        self.run = run
        self.stage = stage
        self.wid = wid
        self.launcher = launcher
        self.messages: queue.SimpleQueue[tuple[Any, ...] | None] = queue.SimpleQueue()
        self.child: cancel.Child | None = None
        self.phase = "reservation"
        self.started = False
        self.ended = False
        self.revoked = False
        self.retire_at: float | None = None
        self.bounds: WorkerBounds | None = None
        self.closing = False
        self.error: BaseException | None = None
        self.thread_id = 0
        self.release_failure: BaseException | None = None
        self.release_error = ""
        # T-GPUSTART section 5: evidence-only monotonic marks (`PassReport.durations`); no decision reads them
        self.admitted_at: float | None = None
        self.adopted_at: float | None = None
        self.ready_at: float | None = None
        self.killed_at: float | None = None

    def start(self, make_args: Callable[[], Any], results: Any, bounds: WorkerBounds) -> None:
        # T-GPUSTART: admission + `worker_start_timeout_s`; a recorded stop shortens it to stop + the CPU clock
        self.bounds = bounds
        admitted = self.admitted_at = time.monotonic()
        self.thread_id = _thread.start_new_thread(self._serve, (make_args, results))
        with cancel.publications:
            while not self.started and not self.ended:
                cutoff = bounds.start_cutoff(admitted)
                if not cancel.wait_due(cancel.publications, cutoff):
                    # the kill at the start cutoff keeps one exit window to reap (F4c), counted from the kill when
                    # the cutoff had already passed at admission (an old stop + C, R2-P3-4)
                    self.retire_at = max(cutoff, time.monotonic()) + bounds.exit_s
                    self.kill()
                    raise GpuPassError(f"unsettled worker {self.wid} during {self.phase}")
            if self.error is not None:
                raise copy_diagnostic(self.error)

    def _serve(self, make_args: Callable[[], Any], results: Any) -> None:
        raw_jobs: Any = None
        try:
            with cancel.children.starting("worker", f"{self.stage}-{self.wid}", standalone=True) as slot:
                child = slot.record
                assert child is not None
                self.child = child
                if self.revoked:
                    return
                child.resource_phase = exit_record.STARTING
                self.phase = "create job queue"
                raw_jobs = self.launcher.new_queue()
                if self.revoked:
                    return
                self.phase = "prepare worker arguments"
                args = make_args()
                if getattr(args, "writer_session", None) is not None:
                    folder = fence_directory(
                        scratch_directory(Path(args.project_root), args.storage_settings)
                    )
                    folder.mkdir(parents=True, exist_ok=True)
                    slot.check_open()  # no writer-fence file once the forced exit closed admission
                    with (folder / uuid.uuid4().hex).open("x+b") as gate:
                        gate.write(bytes(1) + os.getpid().to_bytes(4, "little"))
                        gate.flush()
                        child.fence_path = gate.name
                        child.writer_fence = mmap.mmap(gate.fileno(), 1)
                        args = replace(args, writer_fence=gate.name)
                    # closed during the create: refused here, and `starting` unlinks the file (`release_fence`)
                    slot.check_open()
                with cancel.publications:
                    if self.revoked:
                        return
                    self.phase = "worker start"
                with launch_slot(slot):
                    handle = self.launcher.start(args, raw_jobs, results)
                slot.adopt(handle)
                with cancel.publications:
                    self.adopted_at = time.monotonic()
                    self.started = True
                    if self.revoked:
                        self.kill()
                        return
                    cancel.publications.notify_all()
                while True:
                    self.phase = "await job or release"
                    message = self.messages.get()
                    if message is None:
                        break
                    if self.revoked:
                        continue
                    child.resource_phase = exit_record.FEEDING
                    self.phase = "job feeder/writer"
                    raw_jobs.put(message)
        except BaseException as exc:
            self.error = converted_failure(exc)  # total (decision 523): `start()` always sees the failure
        finally:
            if raw_jobs is not None:
                assert self.child is not None
                self.child.resource_phase = exit_record.RELEASING
                self.phase = "release job feeder/writer"
                try:
                    self.launcher.close_queue(raw_jobs)
                    join = getattr(raw_jobs, "join_thread", None)
                    if join is not None:
                        join()
                except BaseException as exc:
                    failure = converted_failure(exc)
                    self.release_error = f"worker {self.wid} job queue close failed: {failure}"
                    self.release_failure = failure
            with cancel.publications:
                self.phase = "job queue close failed" if self.release_error else "ended"
                self.ended = True
                if self.child is not None and not self.release_error:
                    self.child.resource_phase = exit_record.RELEASED
                cancel.publications.notify_all()

    def put_stop(self) -> None:
        self.messages.put(("stop",))

    def join(self, timeout: float | None = None) -> None:
        if self.child is not None:
            self.child.observed.wait(timeout)

    def terminate(self) -> None:
        self.kill()

    def put(self, message: tuple[Any, ...]) -> None:
        if self.error is not None:
            raise copy_diagnostic(self.error)
        self.messages.put(message)

    @property
    def pid(self) -> int | None:
        return self.child.pid if self.child else None

    def is_alive(self) -> bool:
        return self.child is None or self.child.code is None

    def relay_pending(self) -> bool:
        child = self.child
        return (
            child is not None
            and isinstance(child.handle, stdio.Process)
            and not child.handle.drained.is_set()
        )

    def drained_exit(self) -> bool:
        if self.is_alive():
            return False
        if not self.relay_pending():
            return True
        assert self.child is not None and self.child.exit_observed_at is not None
        cutoff = self.child.exit_observed_at + self._exit_s()
        self.retire_at = min(cutoff, self.retire_at) if self.retire_at is not None else cutoff
        if time.monotonic() >= self.retire_at:
            raise GpuPassError(f"unsettled result relay for worker {self.wid} pid {self.pid}")
        return False

    def kill(self) -> None:
        if self.retire_at is None:
            self.retire_at = time.monotonic() + self._exit_s()
        if self.killed_at is None:
            self.killed_at = time.monotonic()
        self.revoked = True
        if self.child is not None:
            self.child.limit_status(self.retire_at)
            self.child.kill()
        self.release()

    def feeder_cutoff(self, after: float, deadline: float) -> float | None:
        """When only this lane's job feeder/writer thread is left (its worker reaped, the relay drained, no signal
        pending), that parent thread is released within `worker_stop_s` of the later of `after` (the graceful cutoff)
        and the observed exit, never the GPU exit window (T-GPUSTART, PM decision pending user review); else None."""
        child = self.child
        if self.ended or child is None or child.code is None or child.signal_pending or self.relay_pending():
            return None
        assert self.bounds is not None
        observed = child.exit_observed_at if child.exit_observed_at is not None else after
        return min(deadline, max(after, observed) + self.bounds.stop_s)

    def _exit_s(self) -> float:
        # kill or exit to reaped and relay drained (`worker_exit_timeout_s`); a lane never started has no window
        return self.bounds.exit_s if self.bounds is not None else 0.0

    def retirement_expired(self) -> bool:
        return self.retire_at is not None and time.monotonic() >= self.retire_at and self.is_alive()

    def release(self) -> None:
        if not self.closing:
            self.closing = True
            self.messages.put(None)

    def settling(self) -> bool:
        return not self.ended or self.relay_pending() or (self.pid is not None and self.is_alive())

    def pending(self, deadline: float, now: float, *, signal: bool = False) -> PendingWorker:
        child = self.child
        return PendingWorker(
            self.run,
            self.stage,
            self.wid,
            self.pid,
            f"{self.stage}/{self.wid}/"
            + (
                "signal" if signal else "result-relay" if self.ended and self.relay_pending() else "job-queue"
            ),
            child.signal_thread_id if signal and child is not None else self.thread_id,
            "signal in progress" if signal else self.phase,
            deadline,
            now,
            child.issued if child else None,
            child.entered if child else None,
            child.kill_error if child else "",
            child.code if child else None,
        )
