"""Decode worker pool: one process per worker, one file in flight per worker, a deadline per file.

Why not `ProcessPoolExecutor`: it cannot cancel a running task and a dead worker breaks the whole pool, so a hung or
crashing decoder on hostile bytes could neither be bounded nor attributed. Here the parent owns every worker process:
it kills the one whose file passed `integrity.decode_time_limit_s`, records that file as `unprocessed`
(`decode_timeout`), and starts a replacement. A worker that dies is attributed to its one in-flight file, retried up
to `runtime.retry_limit` times in a fresh worker, then recorded as `worker_crash`. A worker that is not ready within
`integrity.worker_start_timeout_s` is killed and counts as a startup failure. Workers also end themselves when
their parent disappears (a killed parent leaves no child behind), and `close` stops every worker on every path.
Lifecycle evidence: tests/stages/test_pool.py (docs/note/N124).
"""

from __future__ import annotations

import multiprocessing
import os
import queue
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass, field
from multiprocessing.connection import Connection, wait
from typing import Any, Protocol

from curation.teardown import Teardown

from .analyse import Analysis, analyse, configure_process, scoped_process, unknown_facts
from .settings import DecodeSettings

KILL_GRACE_S = 5.0  # safety-bound: how long a terminated worker may take to exit before it is killed outright
PARENT_POLL_S = 1.0  # safety-bound: how often a worker checks that its parent is alive
_READY = "ready"


class PoolError(RuntimeError):
    """The pool cannot make progress (workers cannot start) or was closed with work pending."""


@dataclass(frozen=True, slots=True)
class StartFailure:
    """Sent by a worker whose `configure_process` failed, just before it exits: the parent shows the cause."""

    text: str


class DecodeBackend(Protocol):
    def submit(self, data: bytes) -> Future[Analysis]: ...

    def close(self) -> None: ...


def worker_main(conn: Connection, settings: DecodeSettings) -> None:
    """Entry of a worker process (spawned: nothing is inherited but the arguments)."""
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


@dataclass(slots=True)
class _Task:
    data: bytes
    future: Future[Analysis]
    attempts: int = 0


@dataclass(slots=True)
class _Worker:
    proc: Any
    conn: Any  # a Connection (a PipeConnection on Windows)
    ready: bool = False
    task: _Task | None = None
    deadline: float = 0.0
    started: float = 0.0  # clock time at spawn: bounds the wait for `ready`
    spawn_failures: int = field(default=0)
    start_error: str | None = None  # the cause a worker reported before exiting during start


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
        self._close_done = False  # every part of `close` ran to its end
        self._lock = threading.Lock()
        self._started: list[Any] = []  # every worker process ever started (tests check none survives close)
        try:
            for _ in range(self._n):
                self._workers.append(self._spawn())
            self._thread = threading.Thread(target=self._run, name="decode-pool", daemon=True)
            self._thread.start()
        except BaseException:
            self._kill_all()
            raise

    # ---- public ----------------------------------------------------------------------------------------------
    def submit(self, data: bytes) -> Future[Analysis]:
        future: Future[Analysis] = Future()
        if not data:
            # Zero bytes cannot be an image, and an empty message is this pool's "stop" signal to a worker, so the
            # answer is given here without a worker.
            future.set_result(Analysis(unknown_facts("non_image", None), None, None, 0))
            return future
        with self._lock:
            if self._closed or self._failed is not None:
                future.set_exception(self._failed or PoolError("the pool is closed"))
                return future
            self._queue.put(_Task(data, future))
        self._poke()
        return future

    def close(self) -> None:
        """Stop the manager and the workers and fail the work still pending. Every part runs even when an earlier
        one raised or was interrupted, and a close that did not finish can be called again (T-030 D1): the pending
        futures must fail, or a thread waiting on one never wakes. The first interrupt, else the first error, is
        raised after the last part; a finished close is a no-op."""
        with self._lock:
            if self._close_done:
                return
            self._closed = True

        def stop_manager() -> None:
            self._stop.set()
            self._poke()
            if hasattr(self, "_thread"):
                self._thread.join(timeout=KILL_GRACE_S * 4)

        def close_wake() -> None:
            for end in (self._wake_r, self._wake_w):
                try:
                    end.close()
                except OSError:
                    pass

        seq = Teardown()
        seq.run(
            [
                ("stop the decode manager", stop_manager),
                ("stop the decode workers", self._kill_all),
                (
                    "fail the pending decodes",
                    lambda: self._fail_pending(PoolError("the pool was closed with work pending")),
                ),
                ("close the wake pipe", close_wake),
            ]
        )
        failure = seq.resolve()
        if failure is not None:
            raise failure
        self._close_done = True

    def __enter__(self) -> DecodePool:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def started_pids(self) -> list[int]:
        return [p.pid for p in self._started if p.pid is not None]

    def alive_pids(self) -> list[int]:
        return [p.pid for p in self._started if p.pid is not None and p.is_alive()]

    # ---- internals -------------------------------------------------------------------------------------------
    def _spawn(self) -> _Worker:
        parent_end, child_end = self._ctx.Pipe(duplex=True)
        proc = self._ctx.Process(target=self._target, args=(child_end, self._settings), daemon=True)
        proc.start()
        child_end.close()
        self._started.append(proc)
        return _Worker(proc, parent_end, started=self._clock())

    def _poke(self) -> None:
        try:
            self._wake_w.send_bytes(b"x")
        except (OSError, ValueError):
            pass

    def _next_task(self) -> _Task | None:
        if self._retry:
            return self._retry.popleft()
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return None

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
                for i, w in enumerate(list(self._workers)):
                    if w.conn in ready and self._read(w):
                        continue
                    if w.proc.sentinel in ready or not w.proc.is_alive():
                        self._workers[i] = self._on_death(w)
                now = self._clock()
                for i, w in enumerate(list(self._workers)):
                    if w.task is not None and now >= w.deadline:
                        self._workers[i] = self._on_timeout(w)
                    elif not w.ready and now >= w.started + self._start_limit:
                        # a worker that never reports ready (a hung import, a stuck spawn) is killed and counted as a
                        # startup failure, so the pool fails after the same bound as for workers that exit early
                        self._workers[i] = self._on_death(w, start_limit_hit=True)
        except BaseException as exc:  # noqa: BLE001  the manager must never die silently with work pending
            self._failed = PoolError(f"the decode pool stopped: {exc!r}")
            self._fail_pending(self._failed)

    def _dispatch(self) -> None:
        for w in self._workers:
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
            task.future.set_result(message)
        return True

    def _on_death(self, w: _Worker, *, start_limit_hit: bool = False) -> _Worker:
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
                if task is not None:
                    task.future.set_exception(self._failed)
                self._fail_pending(self._failed)
                self._stop.set()
                return w
        elif task is not None:
            task.attempts += 1
            if task.attempts <= self._retries:
                self._retry.append(task)
            else:
                task.future.set_result(Analysis(unknown_facts("unprocessed", "worker_crash"), None, None, 1))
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

    def _on_timeout(self, w: _Worker) -> _Worker:
        task = w.task
        self._reap(w)
        if task is not None:
            task.future.set_result(Analysis(unknown_facts("unprocessed", "decode_timeout"), None, None, 1))
        return self._spawn()

    def _reap(self, w: _Worker) -> None:
        """Terminate (then kill) and join a worker, close its pipe."""
        proc = w.proc
        if proc.is_alive():
            proc.terminate()
            proc.join(KILL_GRACE_S)
            if proc.is_alive():
                proc.kill()
                proc.join(KILL_GRACE_S)
        else:
            proc.join(0)
        try:
            w.conn.close()
        except OSError:
            pass

    def _kill_all(self) -> None:
        for w in self._workers:
            if w.ready and w.task is None and w.proc.is_alive():
                try:
                    w.conn.send_bytes(b"")  # polite stop first; the reap below makes sure
                except (OSError, ValueError):
                    pass
        for w in self._workers:
            self._reap(w)
        self._workers = []

    def _fail_pending(self, error: PoolError) -> None:
        for w in self._workers:
            if w.task is not None and not w.task.future.done():
                w.task.future.set_exception(error)
                w.task = None
        for task in list(self._retry):
            if not task.future.done():
                task.future.set_exception(error)
        self._retry.clear()
        while True:
            try:
                task = self._queue.get_nowait()
            except queue.Empty:
                break
            if not task.future.done():
                task.future.set_exception(error)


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
