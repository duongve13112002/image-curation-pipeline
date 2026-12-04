"""Decode worker pool: one process per worker, one file in flight per worker, a deadline per file.

Why not `ProcessPoolExecutor`: it cannot cancel a running task and a dead worker breaks the whole pool, so a hung or
crashing decoder on hostile bytes could neither be bounded nor attributed. Here the parent owns every worker process:
it kills the one whose file passed `integrity.decode_time_limit_s`, records that file as `unprocessed`
(`decode_timeout`), and starts a replacement. A worker that dies is attributed to its one in-flight file, retried up
to `runtime.retry_limit` times in a fresh worker, then recorded as `worker_crash`. A worker that is not ready within
`integrity.worker_start_timeout_s` is killed and counts as a startup failure. Workers also end themselves when
their parent disappears (a killed parent leaves no child behind), and `close` stops every worker on every path.
Lifecycle evidence: tests/stages/test_pool.py (docs/note/N124).

Ownership (T-030 extra round 2). Every submitted task is in `_admitted` until exactly one caller of `_resolve`
removes it and completes its future, wherever the manager holds the task (queue, dequeued, assigned, retry). `_lock`
guards the admitted set, the flags and the list of started processes; it is never held across a process start, a
pipe write or a wait, so `close` can always stop admission and fail the admitted futures at once. A start is admitted
under `_lock` (never after the pool closed or stopped: no replacement after stop) and counted until it returned.
"""

from __future__ import annotations

import _thread
import multiprocessing
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, InvalidStateError, ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Protocol

from curation import cancel
from curation.storage.pool import BoundedPool, converted_failure
from curation.teardown import _is, _type_name, copy_diagnostic, first_terminal, is_interrupt, terminal_in

from .analyse import Analysis, analyse, configure_process, scoped_process, unknown_facts
from .frames import StartFailure
from .generation import Generation
from .settings import DecodeSettings

PARENT_POLL_S = 1.0
_READY = "ready"


class PoolError(RuntimeError):
    """The decode pool could not settle its work or confirm a worker exit."""


class DecodeBackend(Protocol):
    def submit(self, data: bytes) -> Future[Analysis]: ...

    def close(self) -> None: ...


def worker_main(conn: Connection, settings: DecodeSettings) -> None:
    """Entry of a worker process (spawned: nothing is inherited but the arguments). SIGINT is ignored first: a
    console Ctrl-C reaches every process of the console, and the parent decides when a worker stops."""
    cancel.ignore_interrupts()
    parent = multiprocessing.parent_process()

    def watch_parent() -> None:
        while True:
            if parent is None or not parent.is_alive():
                os._exit(3)
            parent.join(PARENT_POLL_S)

    if parent is not None:  # direct-interpreter workers have the stdio launcher's parent capability
        threading.Thread(target=watch_parent, name="parent-watch", daemon=True).start()
    try:
        configure_process(settings)
        conn.send(_READY)
    except BaseException as exc:  # noqa: BLE001  a worker that cannot be configured says why, then exits
        try:
            conn.send(StartFailure(f"{type(exc).__name__}: {exc}"))
        except BaseException:  # noqa: BLE001  the parent also sees the exit
            pass
        os._exit(4)
    while True:
        try:
            data = conn.recv_bytes()
        except (EOFError, OSError):
            return
        if not data:  # an empty message is the request to stop
            return
        try:
            result = analyse(data, settings)
        except BaseException:  # noqa: BLE001  never let a decoder bug end the worker without an answer
            result = Analysis(unknown_facts("unprocessed", "decoder_exception"), None, None, 1)
        conn.send(result)


@dataclass(slots=True, eq=False)
class _Task:
    data: bytes
    future: Future[Analysis]
    attempts: int = 0


def _settle(
    future: Future[Analysis], *, result: Analysis | None = None, error: BaseException | None = None
) -> None:
    """Complete a future a caller may have cancelled, also while this runs (R6-5): a cancelled future is settled
    already, so its `InvalidStateError` is the expected answer and the rest of the teardown goes on. Any other
    refusal (a future that already has a result or an error: a second completion) is a defect and stays loud
    (R7-5: `done()` is true for both, so the guard reads `cancelled()`)."""
    try:
        if error is not None:
            future.set_exception(error)
        else:
            assert result is not None
            future.set_result(result)
    except InvalidStateError:
        if not future.cancelled():
            raise


class _Answer(Future[Analysis]):
    def __init__(self, dispatch: Callable[[Callable[[], object]], None] | None = None) -> None:
        super().__init__()
        self._dispatch = dispatch

    def add_done_callback(self, fn: Callable[[Future[Analysis]], object]) -> None:
        def schedule(future: Future[Analysis]) -> None:
            if self._dispatch is None:
                fn(future)
            else:
                self._dispatch(lambda: fn(future))

        super().add_done_callback(schedule)


@dataclass(frozen=True, slots=True)
class Pending:
    generation: int
    pid: int | None
    owner: int
    phase: str
    deadline: float
    observed_at: float
    issued: float | None
    exit_code: int | None
    signal_entered: float | None
    signal_error: str


class DecodePool:
    def __init__(
        self,
        settings: DecodeSettings,
        *,
        workers: int | None = None,
        clock: Callable[[], float] = time.monotonic,
        worker_target: Callable[[Connection, DecodeSettings], None] | None = None,
        scratch: Path | None = None,
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._target = worker_target or worker_main
        if scratch is None:
            # Standalone source-checkout API. Installed callers pass their configured storage scratch.
            checkout = Path(__file__).resolve().parents[3]
            if not (checkout / ".agents" / "project.json").is_file():
                raise PoolError("standalone decode requires a project-local scratch directory")
            scratch = checkout / ".tmp"
        self._folder = scratch / "decode-frames"
        self._n = workers or settings.cpu_workers
        self._interval = settings.teardown_timeout_s
        self._callbacks = BoundedPool(
            self._n, "decode-callback", map_timeout_s=self._interval, teardown_timeout_s=self._interval
        )
        self._callback_condition = cancel.publications
        self._callback_pending = 0
        self._callbacks_closed = False
        self._workers: list[Generation] = []
        self._history: list[Generation] = []
        self._retry: deque[_Task] = deque()
        self._admitted: set[_Task] = set()
        self._closed = False
        self._failed: PoolError | None = None
        self._cutoff: float | None = None
        self._sealed = False
        self._close_error: BaseException | None = None
        self._manager_terminal: BaseException | None = None
        self.unsettled: tuple[Pending, ...] = ()
        self._abandoned: dict[int, Pending] = {}
        self._startup_failures = 0
        self._manager_done = False
        with cancel.publications:
            try:
                for _ in range(self._n):
                    self._spawn()
                _thread.start_new_thread(self._run, ())
                while any(g.started is None and not g.retired and not g.failure for g in self._workers):
                    if self._failed:
                        raise copy_diagnostic(self._failed)
                    reservation = min(
                        g.reservation
                        for g in self._workers
                        if g.started is None and not g.retired and not g.failure
                    )
                    if not cancel.wait_due(cancel.publications, reservation):
                        raise PoolError("decode worker start reservation expired")
            except BaseException:
                self._fence(time.monotonic())
                raise

    def _spawn(self) -> Generation:
        g = Generation(len(self._history) + 1, self._interval)
        self._history.append(g)
        self._workers.append(g)
        g.start(self._folder, self._target, self._settings, self._clock)
        return g

    def submit(self, data: bytes) -> Future[Analysis]:
        future = _Answer(self._dispatch_callback)
        with cancel.publications:
            if self._closed or self._failed is not None:
                future.set_exception(
                    copy_diagnostic(self._failed) if self._failed else PoolError("the pool is closed")
                )
            elif not data:
                future.set_result(Analysis(unknown_facts("non_image", None), None, None, 0))
            else:
                task = _Task(data, future)
                self._admitted.add(task)
                self._retry.append(task)
            cancel.publications.notify_all()
        return future

    def _resolve(
        self, task: _Task, *, result: Analysis | None = None, error: BaseException | None = None
    ) -> bool:
        if task not in self._admitted:
            return False
        self._admitted.remove(task)
        _settle(task.future, result=result, error=error)
        return True

    def _fail_admitted(self, error: PoolError) -> None:
        for task in tuple(self._admitted):
            self._resolve(task, error=error)
        self._retry.clear()

    def _fence(self, cutoff: float) -> None:
        self._closed = True
        self._cutoff = min(self._cutoff or cutoff, cutoff)
        for g in self._history:
            g.retire(self._cutoff)
            g.task = None
            g.reply = None
        self._fail_admitted(self._failed or PoolError("the pool was closed with work pending"))
        cancel.publications.notify_all()

    def _observe_retirements(self, now: float) -> None:
        for g in self._history:
            due = g.retirement
            if due is not None and self._cutoff is not None:
                due = min(due, self._cutoff)
            if due is None or now < due or g.released or g.number in self._abandoned:
                continue
            end = g.end
            self._abandoned[g.number] = Pending(
                g.number,
                g.pid,
                g.thread_id,
                g.phase,
                due,
                now,
                end.issued if end else None,
                end.code if end else None,
                end.entered if end else None,
                end.kill_error if end else "",
            )

    def _dispatch_callback(self, fn: Callable[[], object]) -> None:
        with self._callback_condition:
            if self._callbacks_closed:
                inline = True
            else:
                inline = False
                self._callback_pending += 1

                def call() -> object:
                    try:
                        return fn()
                    finally:
                        with self._callback_condition:
                            self._callback_pending -= 1
                            self._callback_condition.notify_all()

                try:
                    self._callbacks.submit(call)
                except BaseException:
                    self._callback_pending -= 1
                    raise
        if inline:
            fn()

    def close(self) -> None:
        worker_error: BaseException | None = None
        try:
            self._close_workers()
        except BaseException as exc:
            worker_error = exc
        try:
            self._close_callbacks()
        except BaseException as exc:
            if worker_error is not None:
                raise first_terminal(worker_error, exc)  # noqa: B904  ranking retains the secondary diagnostic
            raise
        if worker_error is not None:
            raise worker_error

    def _close_callbacks(self) -> None:
        deadline = time.monotonic() + self._interval
        callback_timeout = False
        with self._callback_condition:
            while self._callback_pending:
                if not cancel.wait_due(self._callback_condition, deadline):
                    callback_timeout = True
                    break
            self._callbacks_closed = True
        try:
            self._callbacks.close()
        except BaseException as exc:
            if callback_timeout:
                raise PoolError("decode callbacks unsettled at cutoff") from exc
            raise
        if callback_timeout:
            raise PoolError("decode callbacks unsettled at cutoff")

    def _close_workers(self) -> None:
        with cancel.publications:
            if not self._sealed:
                now = time.monotonic()
                cutoff = min(now, cancel.first_stop() or now) + self._interval
                self._fence(cutoff)
                assert self._cutoff is not None
                while True:
                    now = time.monotonic()
                    self._observe_retirements(now)
                    pending = [g for g in self._history if not g.released and g.number not in self._abandoned]
                    if (self._manager_done and not pending) or now >= self._cutoff:
                        break
                    cutoff = min([self._cutoff, *(g.retirement for g in pending if g.retirement is not None)])
                    cancel.wait_due(cancel.publications, cutoff)
                self.unsettled = tuple(self._abandoned.values())
                if self.unsettled or not self._manager_done:
                    self._close_error = PoolError(f"decode pool unresolved at cutoff: {self.unsettled}")
                signals = [
                    g.end.signal_failure
                    for g in self._history
                    if g.end is not None and g.end.signal_failure is not None
                ]
                terminals = [
                    err
                    for err in [self._manager_terminal, *signals]
                    if err is not None and not isinstance(err, Exception)
                ]
                if terminals:
                    self._close_error = next(
                        (err for err in terminals if not isinstance(err, cancel.Cancelled)), terminals[0]
                    )
                self._sealed = True
            if self._close_error is not None:
                raise copy_diagnostic(self._close_error)  # a repeated close never shares the sealed instance

    def __enter__(self) -> DecodePool:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def started_pids(self) -> list[int]:
        with cancel.publications:
            return [g.pid for g in self._history if g.pid is not None]

    def alive_pids(self) -> list[int]:
        with cancel.publications:
            return [g.pid for g in self._history if g.pid is not None and not g.exited]

    def _run(self) -> None:
        try:
            with cancel.publications:
                while not self._closed:
                    began = time.monotonic()
                    self._observe_retirements(began)
                    # each scan returns its time to the next due claim; `POLL_S` is only the idle heartbeat
                    remaining = min([cancel.POLL_S, *(self._scan(g) for g in list(self._workers))])
                    if not self._closed:
                        cancel.wait_due(cancel.publications, began + max(0.0, remaining))
        except BaseException as exc:
            # Rank and text from the real type and the one total conversion (decision 523): `isinstance` reads an
            # overridable `__class__` and may raise, which would skip the publication and the fence.
            hidden = terminal_in(exc)
            ranked = hidden if hidden is not None else exc
            if is_interrupt(ranked):
                self._manager_terminal = converted_failure(ranked)
            if _is(type(exc), PoolError):
                failed = PoolError(str(converted_failure(exc)))  # built-in `str` of a project-built error
            else:
                failed = PoolError(f"decode manager failed: {_type_name(type(exc))}")
            with cancel.publications:
                self._failed = failed
                self._fence(time.monotonic() + self._interval)
        finally:
            with cancel.publications:
                self._manager_done = True
                cancel.publications.notify_all()

    def _scan(self, g: Generation) -> float:
        now = self._clock()
        wall = time.monotonic()
        if g.retired:
            if g.exited or (g.released and g.pid is None):
                self._workers.remove(g)
                self._spawn()
                return 0.0
            assert g.retirement is not None
            if wall >= g.retirement:
                raise PoolError(f"decode worker {g.number} pid {g.pid} has no confirmed exit")
            return g.retirement - wall
        if g.started is None:
            if g.failure:
                raise PoolError(g.failure)
            if wall >= g.reservation:
                g.retire(g.reservation)
                raise PoolError(f"unsettled decode reservation {g.number}")
            return g.reservation - wall
        deadline = g.deadline if g.task is not None else g.started + self._settings.worker_start_timeout_s
        eligible = (not g.ready or g.task is not None) and g.observe_frame()
        if eligible:
            if g.reply is None:
                if g.failure or now >= deadline + self._interval:
                    g.retire(wall + min(0.0, deadline + self._interval - now))
                    raise PoolError(
                        g.failure or f"unsettled decode frame {g.number}/{g.next_frame} projection"
                    )
                return deadline + self._interval - now
            reply, g.reply = g.reply, None
            g.next_frame += 1
            g.projecting = False
            if isinstance(reply, StartFailure):
                self._retire(g, False, reply.text)
            elif type(reply) is str and reply == _READY and not g.ready:
                g.ready = True
                self._startup_failures = 0
            elif isinstance(reply, Analysis) and g.task is not None:
                self._resolve(g.task, result=reply)
                g.task = None
            else:
                raise PoolError("unexpected decode frame for generation")
            return 0.0
        expired = (not g.ready or g.task is not None) and now >= deadline
        if expired or g.exited or g.failure:
            self._retire(g, expired, g.failure)
            return 0.0
        if g.ready and g.task is None and self._retry:
            task = self._retry.popleft()
            g.task, g.deadline = task, now + self._settings.decode_time_limit_s
            g.requests.put(task.data)  # the deadline and assignment precede the writer claim
            return 0.0
        return deadline - now if not g.ready or g.task is not None else cancel.POLL_S

    def _retire(self, g: Generation, expired: bool, reason: str | None) -> None:
        deadline = time.monotonic() + self._interval
        if expired:
            due = g.deadline if g.ready else (g.started or 0.0) + self._settings.worker_start_timeout_s
            deadline -= max(0.0, self._clock() - due)
        g.retire(deadline)
        if not g.ready:
            self._startup_failures += 1
            if self._startup_failures > self._settings.retry_limit + 1:
                detail = reason or (
                    f"was not ready within integrity.worker_start_timeout_s ({self._settings.worker_start_timeout_s:g} s) and was killed"
                    if expired
                    else "exited before becoming ready"
                )
                raise PoolError(
                    f"decode workers cannot start: {self._startup_failures} workers in a row failed; {detail}"
                )
        elif g.task is not None:
            task, g.task = g.task, None
            if not expired and task.attempts < self._settings.retry_limit:
                task.attempts += 1
                self._retry.appendleft(task)
            else:
                self._resolve(
                    task,
                    result=Analysis(
                        unknown_facts("unprocessed", "decode_timeout" if expired else "worker_crash"),
                        None,
                        None,
                        1,
                    ),
                )


class InlinePool:
    """TEST DOUBLE of `DecodePool`: runs `analyse` in threads of this process (no deadline, no kill). It lets tests
    count calls to the decoder entry, which a spawned worker would hide. It shares the process, so `close()` puts the
    library settings `configure_process` changed back (`scoped_process`)."""

    def __init__(self, settings: DecodeSettings, *, workers: int = 2) -> None:
        self._scope = ExitStack()
        self._scope.enter_context(scoped_process(settings))
        self._settings = settings
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="inline-decode")

    def submit(self, data: bytes) -> Future[Analysis]:
        return self._executor.submit(analyse, data, self._settings)

    def close(self) -> None:
        try:
            self._executor.shutdown(wait=True)
        finally:
            self._scope.close()  # a second close does nothing
