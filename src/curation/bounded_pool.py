"""Spawned stage workers. The caller retains publication and reaps its children before releasing custody."""

from __future__ import annotations

import queue
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from typing import Any, TypeVar

from curation import cancel
from curation.gpu_pass import stdio

T = TypeVar("T")


@dataclass(frozen=True)
class PoolDeadline:
    due: float
    teardown_s: float

    @classmethod
    def start(cls, timeout_s: float, teardown_s: float, parent: PoolDeadline | None = None) -> PoolDeadline:
        due = time.monotonic() + timeout_s
        if parent is None:
            return cls(due, teardown_s)
        return cls(min(due, parent.due), min(teardown_s, parent.teardown_s))

    def check(self, stage: str, item: str) -> None:
        cancel.check(stage)
        if time.monotonic() >= self.due:
            raise TimeoutError(f"{stage} stopped before finishing {item}")


def _worker(args: tuple[str, PoolDeadline], inbox: Any, outbox: Any) -> None:
    stage, clock = args
    setup = inbox.get()
    try:
        with setup() if setup is not None else nullcontext() as state:
            while True:
                try:
                    item, work, arguments = inbox.get()
                except EOFError:
                    return
                clock.check(stage, item)
                result = work(*arguments) if setup is None else work(state, *arguments)
                clock.check(stage, item)
                outbox.put((True, result))
                del result
    except BaseException as exc:  # noqa: BLE001 - send stage failures back to their owner
        outbox.put((False, exc))
        raise SystemExit(1) from None


class _Replies(stdio.Channel):
    def put(self, item: Any, block: bool = True, timeout: float | None = None) -> None:
        super().put(item, block, timeout)
        with cancel.publications:
            cancel.publications.notify_all()


class ProcessPool:
    """The threads only transport IPC. No stage work or storage lease enters a transport thread."""

    def __init__(
        self,
        stage: str,
        clock: PoolDeadline,
        workers: int,
        setup: Callable[[], AbstractContextManager[Any]] | None = None,
    ) -> None:
        self.stage = stage
        self.clock = clock
        self._setup = setup
        self._workers = workers
        self._threads = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="stage-ipc")
        self._lanes: list[Future[None]] = []
        self._starts = 0
        self._active = 0
        self._children: list[cancel.Child] = []
        self._jobs: queue.SimpleQueue[tuple[str, Callable[..., Any], tuple[Any, ...], Future[Any]] | None] = (
            queue.SimpleQueue()
        )
        self._stopping = False

    def __enter__(self) -> ProcessPool:
        return self

    def submit(self, item: str, work: Callable[..., T], *arguments: Any) -> Future[T]:
        self.clock.check(self.stage, item)
        if self._starts < self._workers:
            # Reserve before submit so an interrupt inside the executor cannot strand an idle lane.
            self._starts += 1
            lane = self._threads.submit(self._run_lane, str(self._starts))
            self._lanes.append(lane)

            def wake(_: Future[None]) -> None:
                with cancel.publications:
                    cancel.publications.notify_all()

            lane.add_done_callback(wake)
        result: Future[T] = Future()
        self._jobs.put((item, work, arguments, result))
        return result

    def _run_lane(self, label: str) -> None:
        with cancel.publications:
            if self._stopping:
                return
            self._active += 1
        try:
            self._serve(label)
        finally:
            with cancel.publications:
                self._active -= 1
                cancel.publications.notify_all()

    def _serve(self, label: str) -> None:
        inbox, replies = stdio.Channel(), _Replies()
        with cancel.children.starting(self.stage, label, standalone=True) as slot:
            child = slot.record
            assert child is not None
            with cancel.publications:
                if self._stopping:
                    return
                self._children.append(child)
            try:
                process = stdio.start(_worker, (self.stage, self.clock), inbox, replies, slot)
                inbox.put(self._setup)
                while (job := self._jobs.get()) is not None:
                    with cancel.publications:
                        if self._stopping:
                            return
                    item, work, arguments, future = job
                    self.clock.check(self.stage, item)
                    inbox.put((item, work, arguments))
                    with cancel.publications:
                        while replies.empty() and not process.drained.is_set():
                            if not cancel.wait_due(cancel.publications, self.clock.due):
                                self.clock.check(self.stage, item)
                        if replies.empty():
                            raise RuntimeError(f"{child.text()} exited without a result for {item}")
                        ok, value = replies.get_nowait()
                        if not ok:
                            raise value
                        future.set_result(value)
                        cancel.publications.notify_all()
                    del job, work, arguments, value, future
            finally:
                inbox.close()

    def collect(self, jobs: Sequence[tuple[str, Future[T]]]) -> list[T]:
        with cancel.publications:
            while True:
                cancel.check(self.stage)
                if time.monotonic() >= self.clock.due:
                    names = ", ".join(item for item, future in jobs if not future.done())
                    raise TimeoutError(f"{self.stage} timed out; unfinished: {names or 'result collection'}")
                for lane in self._lanes:
                    if lane.done():
                        lane.result(timeout=0)
                if all(future.done() for _, future in jobs):
                    return [future.result(timeout=0) for _, future in jobs]
                cancel.wait_due(cancel.publications, self.clock.due)

    def _settled(self) -> bool:
        return not self._active and all(
            child.handle is None
            or (child.code is not None and child.handle.drained.is_set() and child.signal_finished)
            for child in self._children
        )

    def __exit__(self, exc_type: object, exc: BaseException | None, _tb: object) -> None:
        # On failure kill before joining transport threads (a pipe write may need the child's exit to unblock).
        # Once kill is issued, actual OS exit is the custody boundary, even if confirmation runs past the budget.
        entered = time.monotonic()
        stopped = cancel.first_stop()
        if exc_type is not None:
            entered = min(entered, self.clock.due, stopped if stopped is not None else entered)
        deadline = entered + self.clock.teardown_s
        interrupted = False
        forced = exc_type is not None
        over_budget = False
        with cancel.publications:
            self._stopping = True
            for _ in range(self._starts):
                self._jobs.put(None)
            while not self._settled():
                try:
                    if forced or time.monotonic() >= deadline:
                        over_budget |= time.monotonic() >= deadline
                        for child in self._children:
                            child.kill()
                    cancel.wait_due(
                        cancel.publications,
                        None if over_budget else deadline,
                        heartbeat=self.clock.teardown_s,
                    )
                except KeyboardInterrupt:
                    forced = interrupted = True
        self._threads.shutdown(wait=True, cancel_futures=True)
        while not self._jobs.empty():
            self._jobs.get_nowait()
        if interrupted:
            raise KeyboardInterrupt
        if over_budget:
            pids = ", ".join(str(child.pid) for child in self._children if child.pid is not None)
            note = f"{self.stage} exceeded the teardown budget; stopped worker PIDs: {pids}"
            if exc is None:
                raise TimeoutError(note)
            exc.add_note(note)
        if exc_type is None:
            for lane in self._lanes:
                lane.result(timeout=0)
            for child in self._children:
                if child.code != 0:
                    raise RuntimeError(f"{child.text()} exited with status {child.code}")


def ordered_results(
    pool: ProcessPool,
    workers: int,
    jobs: Iterable[tuple[str, Callable[..., T], tuple[Any, ...]]],
) -> Iterator[T]:
    """Bound outstanding shard payloads by the number of workers and publish in input order."""
    pending: deque[tuple[str, Future[T]]] = deque()
    for name, work, arguments in jobs:
        pending.append((name, pool.submit(name, work, *arguments)))
        if len(pending) == workers:
            yield pool.collect([pending.popleft()])[0]
    while pending:
        yield pool.collect([pending.popleft()])[0]
