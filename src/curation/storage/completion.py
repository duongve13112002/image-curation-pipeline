"""Local completion slots for a pipeline of individual reads or decode answers."""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import Future
from typing import Generic, TypeVar

from curation import cancel
from curation.teardown import copy_diagnostic

from .pool import Unsettled, converted_failure

T = TypeVar("T")


class StopClock:
    def __init__(self, interval: float) -> None:
        self.interval = interval
        self.cutoff: float | None = None

    def stop(self) -> float:
        with cancel.publications:
            now = time.monotonic()
            cutoff = min(now, cancel.observe_origin() or now) + self.interval
            self.cutoff = min(self.cutoff or cutoff, cutoff)
            cancel.publications.notify_all()
            return self.cutoff


class Completion(Generic[T]):
    def __init__(
        self,
        name: str,
        clock: StopClock,
        window: float | None = None,
        queue: Callable[[], float] | None = None,
    ) -> None:
        """`window` (`storage.map_timeout_s`) bounds the action from its start, a fixed deadline. A pool-queued record
        reads its deadline from `queue()` (`BoundedPool.queue_due` of its ticket, decision 498): while queued, renewed
        by a worker start or end there only while it is still live, latched once expired (decision 468); from the
        pool's take, fixed. Its action entry at or after that deadline is refused (SD2), and the same value is its
        running deadline; a queue expiry is sealed by `refuse`. A standalone windowed record (no `queue`) is due
        `window` after its creation until it starts, then `window` after its start. A result or error is sealed with
        its publication time, and `value()` refuses one sealed after the action's deadline. Without `window` (generic
        use) none of this applies."""
        self.name, self.clock, self.window, self.queue = name, clock, window, queue
        self.admitted = time.monotonic()
        self.deadline: float | None = None
        self.sealed: float | None = None  # publication time of the result or error
        self.started = False
        self.finished = False
        self.discarded = False
        self.values: list[T] = []
        self.error: BaseException | None = None

    def publish(self, value: T) -> None:
        with cancel.publications:
            if not self.discarded:
                self.values.append(value)
            self.sealed = time.monotonic()
            self.finished = True
            cancel.publications.notify_all()

    def fail(self, exc: BaseException) -> None:
        error = converted_failure(exc)  # total (F22): the record always seals; the producer converts
        with cancel.publications:
            if not self.discarded:
                self.error = error
            self.sealed = time.monotonic()
            self.finished = True
            cancel.publications.notify_all()

    def queue_due(self) -> float | None:
        """The deadline while queued (the caller holds `cancel.publications`); None without `window`."""
        if self.window is None:
            return None
        return self.queue() if self.queue is not None else self.admitted + self.window

    def refuse(self, expired: float) -> None:
        """The pool refused this record's unit at its take: its queue expired at `expired`; the action never runs."""
        with cancel.publications:
            if not self.finished:
                self.error = Unsettled(f"unsettled {self.name}: expired in the queue at {expired}")
                self.sealed, self.finished = time.monotonic(), True
                cancel.publications.notify_all()

    def run(self, action: Callable[[], T]) -> None:
        with cancel.publications:
            if self.discarded:
                return
            now, due = time.monotonic(), self.queue_due()
            if (
                due is not None and now >= due
            ):  # review F8 and SD2: an entry at or after the deadline never runs
                if self.queue is None:
                    what = f"expired in the queue at {due}"
                else:
                    what = f"entered at {now}, after its cutoff {due}"
                self.error = Unsettled(f"unsettled {self.name}: {what}")
                self.sealed, self.finished = now, True
                cancel.publications.notify_all()
                return
            self.started = True
            if self.window is not None:
                # a pool-queued record keeps the take's fixed deadline; a standalone one starts its window now
                self.deadline = due if self.queue is not None else now + self.window
                cancel.publications.notify_all()  # a waiter's bound now ends at the action's end
        try:
            value = action()
        except BaseException as exc:
            self.fail(exc)
        else:
            self.publish(value)

    def receive(self, future: Future[T]) -> None:
        """A completed-future callback registered by the disposable submitter."""
        self.run(future.result)

    def discard(self) -> None:
        with cancel.publications:
            self.discarded = True
            self.values.clear()
            if not self.started:
                self.finished = True
            cancel.publications.notify_all()

    def _wait(self, *, consuming: bool = False) -> None:
        with cancel.publications:
            while not self.finished:
                stop = cancel.first_stop()
                if consuming and stop is not None:
                    self.discard()
                    raise cancel.Cancelled(f"stopped while waiting for {self.name}")
                if consuming and self.clock.cutoff is not None:
                    # The owner stopped on its own (a failure of another thread), not a recorded stop: an ordinary
                    # error, so the failure that stopped it keeps its rank (a `Cancelled` is a `KeyboardInterrupt`
                    # and would outrank it, T-CIFIX6 F4).
                    self.discard()
                    raise Unsettled(f"{self.name} abandoned: its owner stopped after a failure")
                queued = None if self.started else self.queue_due()
                limits = [d for d in (self.deadline, queued, self.clock.cutoff) if d is not None]
                stop_cap = cancel.observe_cutoff(self.clock.interval)  # W11c: an observation wait
                if stop_cap is not None:
                    limits.append(stop_cap)
                due = cancel.earliest(*limits)
                if not cancel.wait_due(cancel.publications, due, heartbeat=self.clock.interval):
                    self.discard()
                    raise Unsettled(f"unsettled {self.name} at cutoff {min(limits)}")

    def wait_release(self) -> None:
        self._wait()

    def value(self) -> T:
        self._wait(consuming=True)
        with cancel.publications:  # review F4: late whenever observed, even if `finished` was seen first
            deadline, sealed = self.deadline, self.sealed
            if deadline is not None and sealed is not None and sealed > deadline:
                self.discard()
                raise Unsettled(f"unsettled {self.name}: published at {sealed}, after its cutoff {deadline}")
        if self.error is not None:
            raise copy_diagnostic(self.error)
        if self.discarded:
            raise Unsettled(f"{self.name} was discarded")
        return self.values[0]
