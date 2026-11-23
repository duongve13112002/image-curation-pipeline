"""Local completion slots for a pipeline of individual reads or decode answers."""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import Future
from typing import Generic, TypeVar

from curation import cancel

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
    def __init__(self, name: str, clock: StopClock, deadline: float | None = None) -> None:
        self.name, self.clock, self.deadline = name, clock, deadline
        self.started = False
        self.finished = False
        self.discarded = False
        self.values: list[T] = []
        self.error: BaseException | None = None

    def publish(self, value: T) -> None:
        with cancel.publications:
            if not self.discarded:
                self.values.append(value)
            self.finished = True
            cancel.publications.notify_all()

    def fail(self, exc: BaseException) -> None:
        error = detached_failure(exc)  # conversion belongs to the producing thread
        with cancel.publications:
            if not self.discarded:
                self.error = error
            self.finished = True
            cancel.publications.notify_all()

    def run(self, action: Callable[[], T]) -> None:
        with cancel.publications:
            if self.discarded:
                return
            self.started = True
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
                if consuming and (stop is not None or self.clock.cutoff is not None):
                    self.discard()
                    raise cancel.Cancelled(f"stopped while waiting for {self.name}")
                limits = [d for d in (self.deadline, self.clock.cutoff) if d is not None]
                if stop is not None:
                    limits.append(stop + self.clock.interval)
                remaining = min(limits) - time.monotonic() if limits else self.clock.interval
                if remaining <= 0:
                    self.discard()
                    raise Unsettled(f"unsettled {self.name} at cutoff {min(limits)}")
                cancel.publications.wait(min(remaining, self.clock.interval))

    def wait_release(self) -> None:
        self._wait()

    def value(self) -> T:
        self._wait(consuming=True)
        if self.error is not None:
            raise self.error
        if self.discarded:
            raise Unsettled(f"{self.name} was discarded")
        return self.values[0]
