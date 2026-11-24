"""Local completion slots for a pipeline of individual reads or decode answers."""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import Future
from typing import Generic, TypeVar

from curation import cancel
from curation.teardown import copy_diagnostic

from .pool import Unsettled, detached_failure

T = TypeVar("T")


class StopClock:
    def __init__(self, interval: float) -> None:
        self.interval = interval
        self.cutoff: float | None = None

    def stop(self) -> float:
        with cancel.publications:
            now = time.monotonic()
            cutoff = min(now, cancel.first_stop() or now) + self.interval
            self.cutoff = min(self.cutoff or cutoff, cutoff)
            cancel.publications.notify_all()
            return self.cutoff


class Completion(Generic[T]):
    def __init__(
        self,
        name: str,
        clock: StopClock,
        window: float | None = None,
        queue: Callable[[float], float] | None = None,
    ) -> None:
        """`window` (`storage.map_timeout_s`) bounds the action from its start, a fixed deadline. Before it starts,
        the record's deadline is `queue(admitted)` (its pool's `queued_due`: renewed by a worker start or end there
        only while it is still live, latched once expired, decision 468), else `window` after admission. An action
        whose queue expired never runs. A result or error is sealed with its publication time, and `value()` refuses
        one sealed after the action's deadline. Without `window` (generic use) none of this applies."""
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
        error = detached_failure(exc)  # conversion belongs to the producing thread
        with cancel.publications:
            if not self.discarded:
                self.error = error
            self.sealed = time.monotonic()
            self.finished = True
            cancel.publications.notify_all()

    def queued_due(self) -> float | None:
        """The deadline while queued (the caller holds `cancel.publications`); None without `window`."""
        if self.window is None:
            return None
        return self.queue(self.admitted) if self.queue is not None else self.admitted + self.window

    def run(self, action: Callable[[], T]) -> None:
        with cancel.publications:
            if self.discarded:
                return
            now, queued = time.monotonic(), self.queued_due()
            if queued is not None and now >= queued:  # review F8: a start never revives an expired queue
                expired = Unsettled(f"unsettled {self.name}: expired in the queue at {queued}")
                self.error, self.sealed, self.finished = expired, now, True
                cancel.publications.notify_all()
                return
            self.started = True
            if self.window is not None:
                self.deadline = now + self.window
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
                queued = None if self.started else self.queued_due()
                limits = [d for d in (self.deadline, queued, self.clock.cutoff) if d is not None]
                if stop is not None:
                    limits.append(stop + self.clock.interval)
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
