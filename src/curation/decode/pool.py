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

import multiprocessing
import os
import queue
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, InvalidStateError, ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass, field
from multiprocessing.connection import Connection, wait
from typing import Any, Protocol

from curation import cancel
from curation.teardown import (
    Body,
    JoinedProcess,
    ProcessEnd,
    child_start,
    describe,
    is_interrupt,
    rank,
    terminal_in,
    wait_ended,
)

from .analyse import Analysis, analyse, configure_process, scoped_process, unknown_facts
from .settings import DecodeSettings

KILL_GRACE_S = 5.0  # safety-bound: how long a terminated worker may take to exit before it is killed outright
PARENT_POLL_S = 1.0  # safety-bound: how often a worker checks that its parent is alive
_READY = "ready"


class PoolError(RuntimeError):
    """The pool cannot make progress (workers cannot start), was closed with work pending, or could not confirm at
    `close` that its manager and every started worker had ended."""


@dataclass(frozen=True, slots=True)
class StartFailure:
    """Sent by a worker whose `configure_process` failed, just before it exits: the parent shows the cause."""

    text: str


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


@dataclass(slots=True, eq=False)
class _Worker:
    proc: Any
    conn: Any  # a Connection (a PipeConnection on Windows)
    ready: bool = False
    task: _Task | None = None
    deadline: float = 0.0
    started: float = 0.0  # clock time at spawn: bounds the wait for `ready`
    spawn_failures: int = field(default=0)
    start_error: str | None = None  # the cause a worker reported before exiting during start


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


class DecodePool:
    def __init__(
        self,
        settings: DecodeSettings,
        *,
        workers: int | None = None,
        clock: Callable[[], float] = time.monotonic,
        worker_target: Callable[[Connection, DecodeSettings], None] | None = None,
    ) -> None:
        """`worker_target` replaces the worker's entry function; it exists so tests can start workers that hang or
        crash on cue (a labelled test seam). Production code never passes it."""
        self._target = worker_target or worker_main
        self._settings = settings
        self._n = workers or settings.cpu_workers
        self._limit = settings.decode_time_limit_s
        self._start_limit = settings.worker_start_timeout_s
        self._retries = settings.retry_limit
        self._clock = clock
        self._ctx = multiprocessing.get_context("spawn")
        self._queue: queue.Queue[_Task] = queue.Queue()
        self._retry: deque[_Task] = deque()
        self._workers: list[_Worker] = []
        self._wake_r, self._wake_w = self._ctx.Pipe(duplex=False)
        self._stop = threading.Event()
        self._failed: PoolError | None = None
        self._startup_failures = 0
        self._closed = False
        self._close_done = False  # `close` confirmed the manager's end and every worker's exit code
        self._lock = threading.Lock()
        self._admitted: set[_Task] = set()  # every task whose future nobody has completed yet
        self._starting = 0  # admitted worker starts that have not returned
        self._wake_pending = False  # one wake byte is in the pipe: a second poke sends nothing
        self._started: list[Any] = []  # every worker process ever started; `close` needs an exit code of each
        # the settlement record of each started process, by identity, kept across reaps: its exit code is read
        # once, inside the record's own guarded attempt
        self._ends: dict[int, ProcessEnd] = {}
        self._reap_notes: list[str] = []  # why the last reap left a worker without an exit code
        self._manager = Body("decode-pool", self._run)
        try:
            for _ in range(self._n):
                worker = self._spawn()
                if worker is not None:
                    self._workers.append(worker)
            self._manager.start()
        except BaseException:
            with self._lock:
                self._closed = True
            self._reap_started()
            raise

    # ---- public ----------------------------------------------------------------------------------------------
    def submit(self, data: bytes) -> Future[Analysis]:
        future: Future[Analysis] = Future()
        if not data:
            # Zero bytes cannot be an image, and an empty message is this pool's "stop" signal to a worker, so the
            # answer is given here without a worker.
            future.set_result(Analysis(unknown_facts("non_image", None), None, None, 0))
            return future
        task = _Task(data, future)
        with self._lock:
            refused = self._closed or self._failed is not None
            error = self._failed
            if not refused:
                self._admitted.add(task)
                self._queue.put(task)
        if refused:
            future.set_exception(error or PoolError("the pool is closed"))
            return future
        self._poke()
        return future

    def close(self) -> None:
        """Stop the pool. Order: task and replacement admission end; every admitted future fails (a thread waiting
        on one wakes before anything here can wait); every started worker is killed through its settlement record
        (`_reap_started`; a killed worker breaks its pipe, so a manager held in a pipe write returns); the manager's completion record is
        waited for, bounded; a worker whose start returned meanwhile is reaped; the pipes are closed only once the
        manager ended. The close completes only when the manager ended and every started process has an exit code:
        otherwise it raises a `PoolError` naming what is unresolved, keeps every handle and can be called again. A
        terminal exception that ended the manager is raised after the confirmation; a finished close is a no-op."""
        with self._lock:
            if self._close_done:
                return
            self._closed = True
        self._stop.set()
        self._fail_admitted(PoolError("the pool was closed with work pending"))
        self._poke()
        self._reap_started()
        ended = wait_ended([self._manager], deadline=time.monotonic() + KILL_GRACE_S * 4)
        alive = self._reap_started()
        with self._lock:
            starting = self._starting  # an admitted start that has not returned still owns a worker to end
        if not ended or alive or starting:
            raise PoolError(
                "decode pool unresolved: "
                f"the manager thread {'ended' if ended else 'was not seen to end'}, {starting} worker start(s) in "
                f"flight, worker pid(s) without an exit code: {alive or 'none'}; call close again"
                + "".join(f"; {note}" for note in self._reap_notes)
            )
        for end in (self._wake_r, self._wake_w, *(w.conn for w in self._workers)):
            try:
                end.close()
            except OSError:
                pass
        with self._lock:
            self._close_done = True
        cause = self._manager.terminal  # the record's own terminal, also one hidden behind an ordinary error
        if cause is not None:
            raise cause

    def __enter__(self) -> DecodePool:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def started_pids(self) -> list[int]:
        return [p.pid for p in self._started if p.pid is not None]

    def alive_pids(self) -> list[int]:
        return [p.pid for p in self._started if p.pid is not None and p.is_alive()]

    # ---- internals -------------------------------------------------------------------------------------------
    def _spawn(self) -> _Worker | None:
        """Start one worker; None when the pool is closed or stopping (the slot is retired: no replacement after
        stop). The start is admitted and counted under `_lock`, which is released before the native start, so a
        start that hangs never keeps `close` from failing the admitted futures. The process is in `_started` the
        moment its start returned, before anything else can raise."""
        with self._lock:
            if self._closed or self._stop.is_set():
                return None
            self._starting += 1
            label = str(len(self._started) + self._starting)
        try:
            parent_end, child_end = self._ctx.Pipe(duplex=True)
            proc = self._ctx.Process(target=self._target, args=(child_end, self._settings), daemon=True)
            with child_start("decode worker", label) as slot:
                proc.start()
                with self._lock:
                    self._started.append(proc)
                    closed = self._closed
                slot.adopt(proc)
            child_end.close()
            if closed:
                # the pool closed while this start was in flight: the starter ends its own worker; `close` reports
                # the start as unresolved until then and confirms the exit code when it is called again
                self._reap(_Worker(proc, parent_end))
                return None
            return _Worker(proc, parent_end, started=self._clock())
        finally:
            with self._lock:
                self._starting -= 1

    def _poke(self) -> None:
        """Wake the manager. At most one byte waits in the wake pipe, so this never blocks on a full pipe."""
        with self._lock:
            if self._wake_pending:
                return
            self._wake_pending = True
        try:
            self._wake_w.send_bytes(b"x")
        except (OSError, ValueError):
            pass

    def _resolve(
        self, task: _Task, *, result: Analysis | None = None, error: BaseException | None = None
    ) -> bool:
        """Complete a task's future exactly once: only the caller that removes the task from `_admitted` (under
        `_lock`) sets the result or the error (outside it). False: another caller had resolved it."""
        with self._lock:
            if task not in self._admitted:
                return False
            self._admitted.discard(task)
        _settle(task.future, result=result, error=error)
        return True

    def _fail_admitted(self, error: PoolError) -> None:
        """Fail every admitted future, wherever the manager holds its task. Takes `_lock` only for the swap."""
        with self._lock:
            tasks, self._admitted = self._admitted, set()
        for task in tasks:
            _settle(task.future, error=self._failed or error)

    def _next_task(self) -> _Task | None:
        while True:
            if self._retry:
                task = self._retry.popleft()
            else:
                try:
                    task = self._queue.get_nowait()
                except queue.Empty:
                    return None
            with self._lock:
                if task in self._admitted:  # a task `close` already failed is dropped here
                    return task

    def _replace(self, old: _Worker, new: _Worker | None) -> None:
        index = next(i for i, w in enumerate(self._workers) if w is old)
        if new is None:
            del self._workers[index]  # the pool is closing: the slot is retired
        else:
            self._workers[index] = new

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                self._dispatch()
                now = self._clock()
                timeout = 0.5
                waitables: list[Any] = [self._wake_r]
                for w in self._workers:
                    waitables.append(w.conn)
                    waitables.append(w.proc.sentinel)
                    if w.task is not None:
                        timeout = min(timeout, max(0.0, w.deadline - now))
                    elif not w.ready:
                        timeout = min(timeout, max(0.0, w.started + self._start_limit - now))
                ready = set(wait(waitables, timeout))
                if self._wake_r in ready:
                    while self._wake_r.poll():
                        self._wake_r.recv_bytes()
                    with self._lock:  # after the drain: a poke in between is covered by the dispatch below
                        self._wake_pending = False
                for w in list(self._workers):
                    if w.conn in ready and self._read(w):
                        continue
                    if w.proc.sentinel in ready or not w.proc.is_alive():
                        self._replace(w, self._on_death(w))
                now = self._clock()
                for w in list(self._workers):
                    if w.task is not None and now >= w.deadline:
                        self._replace(w, self._on_timeout(w))
                    elif not w.ready and now >= w.started + self._start_limit:
                        # a worker that never reports ready (a hung import, a stuck spawn) is killed and counted as a
                        # startup failure, so the pool fails after the same bound as for workers that exit early
                        self._replace(w, self._on_death(w, start_limit_hit=True))
        except BaseException as exc:  # noqa: BLE001  the manager must never die silently with work pending
            failure = PoolError(f"the decode pool stopped: {exc!r}")
            failure.__cause__ = exc  # a waiting consumer's error carries the cause (H4)
            self._failed = failure
            self._fail_admitted(failure)
            raise  # kept on the manager's record: `close` raises a terminal one after its confirmation

    def _dispatch(self) -> None:
        for w in self._workers:
            if self._stop.is_set():
                return
            if w.ready and w.task is None:
                task = self._next_task()
                if task is None:
                    return
                try:
                    w.conn.send_bytes(task.data)
                except (OSError, ValueError):
                    self._retry.appendleft(task)  # the death handler sees the dead worker next round
                    continue
                w.task, w.deadline = task, self._clock() + self._limit

    def _read(self, w: _Worker) -> bool:
        """Consume one message from a worker; False when the connection is closed (the worker died)."""
        try:
            message = w.conn.recv()
        except (EOFError, OSError):
            return False
        if message == _READY and not w.ready:
            w.ready = True
            self._startup_failures = 0
            return True
        if isinstance(message, StartFailure):
            w.start_error = message.text
            return True
        task, w.task = w.task, None
        if task is not None and isinstance(message, Analysis):
            self._resolve(task, result=message)
        return True

    def _on_death(self, w: _Worker, *, start_limit_hit: bool = False) -> _Worker | None:
        """A worker is gone. `start_limit_hit`: the parent killed it because it was not ready within
        `integrity.worker_start_timeout_s` (otherwise it exited or crashed by itself); only the message differs."""
        if not w.ready:
            self._drain_start_failure(w)  # a report sent just before the exit may not have been read yet
        self._reap(w)
        task = w.task
        if not w.ready:
            self._startup_failures += 1
            if self._startup_failures > self._retries + 1:
                if w.start_error is not None:
                    cause = f"failed while starting: {w.start_error}"
                elif start_limit_hit:
                    cause = f"was not ready within integrity.worker_start_timeout_s ({self._start_limit:g} s) and was killed"
                else:
                    cause = "exited before becoming ready"
                self._failed = PoolError(
                    f"decode workers cannot start: {self._startup_failures} workers in a row failed, the last one {cause}"
                )
                self._fail_admitted(self._failed)
                self._stop.set()
                return w
        elif task is not None:
            task.attempts += 1
            if task.attempts <= self._retries:
                self._retry.append(task)
            else:
                self._resolve(
                    task, result=Analysis(unknown_facts("unprocessed", "worker_crash"), None, None, 1)
                )
        return self._spawn()

    @staticmethod
    def _drain_start_failure(w: _Worker) -> None:
        """Read what a not-ready worker left in its pipe: only its own start-failure report matters here."""
        try:
            while w.conn.poll():
                message = w.conn.recv()
                if isinstance(message, StartFailure):
                    w.start_error = message.text
        except (EOFError, OSError, ValueError):
            pass

    def _on_timeout(self, w: _Worker) -> _Worker | None:
        task = w.task
        self._reap(w)
        if task is not None:
            self._resolve(
                task, result=Analysis(unknown_facts("unprocessed", "decode_timeout"), None, None, 1)
            )
        return self._spawn()

    @staticmethod
    def _reap(w: _Worker) -> None:
        """Terminate (then kill) and join a worker, close its pipe. The pipe is closed whatever the signals and
        the joins raised: the error still propagates, and the process stays in `_started` for `close`."""
        proc = w.proc
        try:
            if proc.is_alive():
                proc.terminate()
                proc.join(KILL_GRACE_S)
                if proc.is_alive():
                    proc.kill()
                    proc.join(KILL_GRACE_S)
            else:
                proc.join(0)
        finally:
            try:
                w.conn.close()
            except OSError:
                pass

    def _reap_started(self) -> list[int]:
        """Kill every started process without an exit code, each through a settlement record of its own
        (`teardown.ProcessEnd` over `JoinedProcess`, one per process, kept across reaps): every one gets its kill
        and its wait whatever the kill or the wait of another raised, a terminal exception included, and all the
        waits share one `KILL_GRACE_S` deadline whatever the number of workers.

        Every kill is sent before the first status read, each in a step of its own (`ProcessEnd.signal`), and an
        exit code is read only inside a record's guarded attempt (review 1, R2): a read that raises is an error of
        that one record and never decides whether another worker is killed. The answer comes from the records, not
        from a second read: the PIDs whose record holds no exit code; why (the ordinary errors of such a worker)
        is kept in `_reap_notes` for `close`. A worker whose record holds an exit code gets no further signal; every
        other one gets exactly one kill per reap (the wait behind the kill pass is wait-only: re-review 1, RR3),
        which on a worker that exited by itself is a no-op (CPython 3.12.10
        `multiprocessing/popen_spawn_win32.py:124-142`, `popen_fork.py:46-60`; docs/note/N208).

        Of a worker that did settle, the ordinary kill errors and the wait timeouts of this reap are no failure
        (the kill pass waits for nothing, so its record of "not exited yet" is expected) and never become a note
        of another worker's error, unless they hide a terminal exception. A terminal exception met on the way is
        raised after the last worker was attempted (`teardown.rank`). Kill without a terminate first: a decode
        worker holds nothing to flush (on win32 the two are one call; elsewhere it installs no SIGTERM handler).
        Safe beside the manager's own `_reap` of one of them: the exit code is stored by whichever wait saw it."""
        with self._lock:
            procs = list(self._started)
        outer = sys.exception()  # in flight before the reap (a failed start, a pass's error): never ours
        pairs = [(p, self._ends.setdefault(id(p), ProcessEnd(JoinedProcess(p)))) for p in procs]
        # by the record's own stored code: no read of the process before its kill
        ends = [end for _, end in pairs if end.code is None]
        # (record, error, passing): `passing` errors are no failure once their record holds an exit code
        found: list[tuple[ProcessEnd, BaseException, bool]] = []
        # every kill first: no wait and no status read decides whether the next worker is killed
        for end in ends:
            found.extend((end, exc, True) for exc in end.signal())
        deadline = time.monotonic() + KILL_GRACE_S
        for end in ends:
            # the wait alone: this reap's kill of the worker was sent by the pass above
            for exc in end.attempt(max(0.0, deadline - time.monotonic()), kill=False):
                found.append((end, exc, isinstance(exc, subprocess.TimeoutExpired)))
        errors: list[BaseException] = []
        for end, exc, passing in found:
            settled = passing and end.code is not None and not is_interrupt(exc)
            if settled and terminal_in(exc, outer) is None:
                continue
            if all(exc is not seen for seen in errors):  # one signal error raised by both passes: ranked once
                errors.append(exc)
        self._reap_notes = [
            f"pid {end.pid}: {describe(exc)}"
            for end, exc, _ in found
            if end.code is None and not is_interrupt(exc)
        ]
        if errors:
            chosen = rank(errors, what="ending a decode worker failed", outer=outer)
            if is_interrupt(chosen):
                raise chosen
        return [p.pid for p, end in pairs if end.code is None]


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
