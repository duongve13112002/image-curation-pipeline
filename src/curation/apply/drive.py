"""The bounded chunk pool of `apply run` and `apply undo` (T-APPLYSTOP, decision 523).

At most `apply.workers` chunks are in flight. A stop request (`curation.cancel`: Ctrl+C recorded by the command's
scope, or `cancel.request`) or a failed chunk stops submission; the running chunks are then waited for up to
`apply.teardown_timeout_s` from the first stop (a failure without a stop: from the moment it was seen). Chunks that
settle in time are journalled as usual. When the budget expires first, the workers may still be writing, so the
journal lock must not be released while this process lives: the process ends itself (`os._exit`), the operating
system then releases the lock, no worker survives, and the next run reconciles every chunk whose intent has no
outcome (`recover.reconcile`).

Fix round 1 (Review 1): the cutoff is enforced by a deadline guard thread as well as by the coordinator, so a
coordinator blocked in the chunk reader cannot bypass it, and the coordinator reads the next chunk only when a slot
is free and no stop or failure is recorded (R1-2). The hard exit (`_Cutoff`) is unconditional: the caller's stop
record and the stream flush run on a helper thread for at most one more budget, and `os._exit` follows on every path,
also when they raise or stall (R1-1). A failure seen together with a stop is returned with the stop (R1-3)."""

from __future__ import annotations

import _thread
import contextlib
import os
import sys
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Generic, NoReturn, TypeVar

from curation import cancel, teardown

C = TypeVar("C")
R = TypeVar("R")

STOP_LAYOUT = "apply_stop_report.v1"  # artifact-bound: the report of a stopped run or undo
EXIT_STOPPED = 3  # protocol-bound: the command's exit code for a stopped run (resumable; docs/execution.md)
STOP_REQUESTED = "stop_requested"  # protocol-bound: stop report reason, every running chunk settled
TEARDOWN_CUTOFF = "teardown_cutoff"  # protocol-bound: stop report reason, the process ended at the budget

OnCutoff = Callable[[list[int], BaseException | None], None]


@dataclass(frozen=True, slots=True)
class Drained:
    """How a pool ended without the hard exit: `stopped` when a stop request ended submission (every submitted chunk
    settled and was collected); `failure` a chunk or reader failure seen together with that stop."""

    stopped: bool
    failure: BaseException | None = None


def failure_text(failure: BaseException | None) -> str | None:
    """The stop report's text of a failure (None without one)."""
    return None if failure is None else f"{type(failure).__name__}: {failure}"


def _flush_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError, AttributeError):
            pass  # a closed or missing stream: nothing more can be flushed


class _Cutoff:
    """The one hard exit of a pool. Whichever thread reaches the cutoff first (the coordinator's drain or the deadline
    guard) starts the diagnostics (`on_cutoff`, then the stream flush) on a helper thread; every caller ends the
    process (`os._exit(EXIT_STOPPED)`) once they finished or one more `teardown_s` passed, and also when anything in
    between raises. A failing or stalled report therefore never keeps the process, and so the journal lock, alive."""

    def __init__(self, teardown_s: float, on_cutoff: OnCutoff) -> None:
        self._teardown_s = teardown_s
        self._on_cutoff = on_cutoff
        self._due: float | None = None
        self._reported = threading.Event()

    def exit(self, unsettled: list[int], failure: BaseException | None) -> NoReturn:
        try:
            with cancel.publications:
                first = self._due is None
                if self._due is None:
                    self._due = time.monotonic() + self._teardown_s
                due = self._due
            if first:
                _thread.start_new_thread(self._report, (unsettled, failure))
            while not self._reported.is_set():
                left = due - time.monotonic()
                if left <= 0:
                    break
                self._reported.wait(left)
        finally:
            os._exit(EXIT_STOPPED)

    def _report(self, unsettled: list[int], failure: BaseException | None) -> None:
        try:
            try:
                self._on_cutoff(unsettled, failure)
            except BaseException as exc:  # noqa: BLE001 - the exit follows anyway; say why the report is missing
                with contextlib.suppress(BaseException):
                    sys.stderr.write(f"stop report not written: {failure_text(exc)}\n")
            _flush_streams()
        finally:
            self._reported.set()


@dataclass
class _Pool(Generic[R]):
    """What the coordinator and the deadline guard share, under `cancel.publications`."""

    running: dict[Future[R], int] = field(default_factory=dict)
    failure: BaseException | None = None  # the first chunk or reader failure
    failed_at: float | None = None  # monotonic time it was seen
    finished: bool = False  # the coordinator returned or raised with no unsettled chunk: the guard ends
    claimed_cutoff: list[int] | None = None  # guard owns the exit; the coordinator must not return

    def fail(self, failure: BaseException) -> None:
        with cancel.publications:
            if self.failure is None:
                self.failure, self.failed_at = failure, time.monotonic()
            cancel.publications.notify_all()

    def unsettled(self) -> list[int]:
        with cancel.publications:
            return sorted(i for f, i in self.running.items() if not f.done())


def run_chunks(
    name: str,
    chunks: Iterable[C],
    work: Callable[[C], R],
    collect: Callable[[int, R], None],
    *,
    workers: int,
    teardown_s: float,
    on_cutoff: OnCutoff,
) -> Drained:
    """Run `work` on every chunk (at most `workers` at once) and `collect(index, result)` each in completion order.
    Without a stop, a chunk's exception, or one raised while reading `chunks`, propagates after the running chunks
    settle. With a stop, returns `Drained(True, failure)` (a stop raised at the reader's own safe point is no
    failure). At the budget, `on_cutoff(unsettled chunk indexes, failure)` records the stop and the process ends;
    never returns then."""
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix=name)
    shared: _Pool[R] = _Pool()
    cutoff = _Cutoff(teardown_s, on_cutoff)

    def deadline() -> float | None:
        if shared.failed_at is not None:
            return teardown.close_deadline(teardown_s, shared.failed_at)
        return cancel.stop_cutoff(teardown_s)

    def terminal() -> bool:
        return shared.failure is not None or cancel.requested()

    def settled(future: Future[R]) -> None:  # a done callback: a failure moves the deadline at once
        failure = future.exception(timeout=0)
        if failure is not None:
            shared.fail(failure)
        teardown.wake(future)

    def guard() -> None:
        """End the process at the cutoff while a chunk is unsettled, wherever the coordinator is (a blocked chunk
        reader included). Acts only after a stop or a failure (decision 467: no watchdog otherwise)."""
        with cancel.publications:
            while True:
                if shared.finished:
                    return
                due = deadline()
                if due is not None and time.monotonic() >= due:
                    unsettled = shared.unsettled()
                    if unsettled:
                        unsettled = shared.unsettled()
                        if unsettled and not shared.finished:
                            shared.claimed_cutoff = unsettled
                            break
                    due = None  # nothing unsettled: wait for a completion, a submission or the end
                cancel.wait_due(cancel.publications, due, heartbeat=cancel.POLL_S)
        cutoff.exit(unsettled, shared.failure)

    def harvest() -> None:
        with cancel.publications:
            done = [(f, shared.running.pop(f)) for f in list(shared.running) if f.done()]
        for future, index in done:
            failure = future.exception(timeout=0)
            if failure is not None:
                shared.fail(failure)
                continue
            collect(index, future.result(timeout=0))

    try:
        threading.Thread(target=guard, name=f"{name}-deadline", daemon=True).start()
        try:
            reader = iter(chunks)
            index = 0
            while True:
                # capacity and terminal state first: the reader is entered only for a chunk that can start now
                while len(shared.running) >= workers and not terminal():
                    # back-pressure: wait for a chunk to end or a stop; no stop, no cutoff (decision 467)
                    teardown.await_settled(
                        name,
                        "a chunk slot",
                        lambda: terminal() or any(f.done() for f in shared.running),
                        lambda: cancel.stop_cutoff(teardown_s),
                    )
                    harvest()
                if terminal():
                    break
                try:
                    chunk = next(reader)
                except StopIteration:
                    break
                if terminal():
                    break  # a stop recorded during the read: this chunk does not start
                future = pool.submit(work, chunk)
                with cancel.publications:
                    shared.running[future] = index
                future.add_done_callback(settled)
                index += 1
        except BaseException as exc:  # noqa: BLE001 - a reader failure: settle the running chunks, then decide
            shared.fail(exc)
        # every submitted chunk runs (at most `workers`, so none waits long in the queue); idle workers exit
        pool.shutdown(wait=False)
        try:
            while shared.running:
                teardown.await_settled(
                    name, "running chunks", lambda: any(f.done() for f in shared.running), deadline
                )
                harvest()
        except BaseException as exc:
            # the cutoff (`Cancelled` is a KeyboardInterrupt), a raw interrupt of a caller without `cancel.scope`,
            # or a failing `collect`: while a worker may still write, the lock must outlive it
            unsettled = shared.unsettled()
            if unsettled or isinstance(exc, (teardown.OperationCutoff, KeyboardInterrupt)):
                cutoff.exit(unsettled, shared.failure)
            raise
    finally:
        with cancel.publications:
            shared.finished = True
            claimed_cutoff = shared.claimed_cutoff
            cancel.publications.notify_all()
        if claimed_cutoff is not None:
            cutoff.exit(claimed_cutoff, shared.failure)
    failure = shared.failure
    if cancel.requested():
        return Drained(True, None if isinstance(failure, cancel.Cancelled) else failure)
    if failure is not None:
        raise failure
    return Drained(False)
