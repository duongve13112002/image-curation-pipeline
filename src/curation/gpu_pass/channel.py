"""Single-consumer result transport for the worker stages. Only its reader enters the native queue."""

from __future__ import annotations

import _thread
import queue
import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import fields
from typing import Any

from curation import cancel
from curation.teardown import (
    _is,
    copy_diagnostic,
    detached_describe,
    detached_exit,
    is_genuine,
    observe_preflight,
    rank,
    terminal_candidate,
    terminal_in,
)

from .bounds import WorkerBounds
from .errors import GpuPassError
from .launch import WorkerLauncher, end_of_stream
from .shard import ShardResult


def _value(obj: Any) -> Any:
    """Copy supported wire data on the reader, including the nested timing document."""
    if obj is None or type(obj) in (str, bool, int, float):
        return obj
    if type(obj) is tuple:
        return tuple(_value(v) for v in obj)
    if type(obj) is list:
        return [_value(v) for v in obj]
    if type(obj) in (dict, Counter):
        copied = {_value(k): _value(v) for k, v in obj.items()}
        return Counter(copied) if type(obj) is Counter else copied
    from curation.concepts.compute import TaskResult

    for cls in (ShardResult, TaskResult):
        if type(obj) is cls:
            return cls(**{f.name: _value(getattr(obj, f.name)) for f in fields(cls)})
    raise ValueError("unsupported value in worker result")


def late_read_type_only(exc: BaseException, failed: BaseException) -> str:
    return f"{type(exc).__name__} (text not rendered: its conversion raised {type(failed).__name__})"


def late_read_note(exc: BaseException) -> str:
    try:
        return f"{type(exc).__name__}: {exc}"
    except BaseException as failed:
        return late_read_type_only(exc, failed)


def _read_failure(exc: BaseException, publish: Callable[[BaseException], None]) -> tuple[BaseException, str]:
    hidden = terminal_in(exc)
    winner = hidden if hidden is not None and (is_genuine(hidden) or not is_genuine(exc)) else exc
    candidate = terminal_candidate(winner)
    if candidate is not None:
        publish(candidate)
    try:
        text = late_read_note(exc) if not _is(type(exc), SystemExit) else "SystemExit"
    except BaseException:
        text = "an error (diagnostic unavailable)"
    failure: BaseException
    # rank from the real type and its MRO (decision 523): `isinstance` reads an overridable `__class__` and may raise
    if _is(type(winner), SystemExit):
        status, diagnostic = detached_exit(winner)  # type: ignore[arg-type]
        failure = SystemExit(status)
        if diagnostic is not None:
            failure.add_note(diagnostic)
    elif is_genuine(winner):
        failure = KeyboardInterrupt(text)
    elif _is(type(winner), cancel.Cancelled):
        failure = cancel.Cancelled(text)
    else:
        failure = GpuPassError(text)
    if hidden is not None:
        failure.add_note(f"hidden by: {text}")
    return failure, f"late-message read ended by {text}; any unread frame was dropped"


class ResultChannel:
    def __init__(self, raw: Any, bounds: WorkerBounds) -> None:
        self.raw = raw
        self.bounds = bounds
        self.grace = bounds.stop_s  # `worker_stop_s`: the graceful window of a normal close
        self.interval = bounds.teardown_s  # the CPU command clock (stop-relative waits, CPU preflights)
        self.condition = cancel.publications
        self.items: deque[tuple[Any, ...]] = deque()
        self.error: BaseException | None = None
        self._reading_terminal: BaseException | None = None
        self.request: tuple[str, float] | None = None
        self.busy = False
        self.closed = False
        self.parent_ready = False
        self.drain_sequence = 0
        self.launcher: WorkerLauncher | None = None
        self.released = threading.Event()
        self.writer_done = threading.Event()
        self.reader_done = threading.Event()
        self.release_errors: list[BaseException] = []
        self.final_note = ""
        self.settle_deadline: float | None = None
        self.settled = False
        self.settle_failure: BaseException | None = None
        self.reader_id = _thread.start_new_thread(self._reader, ())

    @classmethod
    def open(cls, stage: str, launcher: WorkerLauncher, bounds: WorkerBounds) -> ResultChannel:
        raw = observe_preflight(
            stage, "create result queue", bounds.teardown_s, launcher.new_queue, discard=launcher.close_queue
        )
        return cls(raw, bounds)

    def wake_parent(self) -> None:
        with self.condition:
            self.parent_ready = True
            self.condition.notify_all()

    def _start_release(self, launcher: WorkerLauncher) -> None:
        # Called with the local condition held. The reader never closes beneath an active read.
        if self.launcher is None:
            self.launcher = launcher
            _thread.start_new_thread(self._release_writer, (launcher,))

    def _release_writer(self, launcher: WorkerLauncher) -> None:
        try:
            try:
                launcher.close_queue(self.raw)
            except BaseException as exc:
                self._release_failed(exc)
            end_of_stream(self.raw)
        except BaseException as exc:
            self._release_failed(exc)
        finally:
            with self.condition:
                self.writer_done.set()
                if self.reader_done.is_set():
                    self.released.set()
                self.condition.notify_all()

    def _release_failed(self, exc: BaseException) -> None:
        position: int | None = None

        def record(failure: BaseException) -> None:
            nonlocal position
            with self.condition:
                if position is None:
                    position = len(self.release_errors)
                    self.release_errors.append(failure)
                else:
                    self.release_errors[position] = failure

        failure, _ = _read_failure(exc, record)
        record(failure)

    def _publish_read_terminal(self, failure: BaseException) -> None:
        with self.condition:
            if not self.closed:
                self._reading_terminal = failure
                self.condition.notify_all()

    def _reader(self) -> None:
        try:
            self._receive()
        finally:
            try:
                if self.launcher is not None and getattr(self.raw, "_thread", None) is None:
                    reader = getattr(self.raw, "_reader", None)
                    if reader is not None:
                        reader.close()
            except BaseException as exc:
                self._release_failed(exc)
            finally:
                with self.condition:
                    self.reader_done.set()
                    if self.writer_done.is_set():
                        self.released.set()
                    self.condition.notify_all()

    def _receive(self) -> None:
        while True:
            with self.condition:
                while self.request is None and not self.closed:
                    self.condition.wait()
                if self.closed:
                    return
                assert self.request is not None
                mode, timeout = self.request
                self.request = None
            try:
                while True:
                    message = self.raw.get(timeout=timeout) if mode == "one" else self.raw.get_nowait()
                    detached = _value(message)
                    if type(detached) is not tuple:
                        raise ValueError("worker result must be a tuple")
                    with self.condition:
                        if self.closed:
                            return
                        self.items.append(detached)
                        self.condition.notify_all()
                    if mode == "one":
                        break
            except queue.Empty:
                pass
            except BaseException as exc:
                failure, note = _read_failure(exc, self._publish_read_terminal)
                with self.condition:
                    if not self.closed:
                        if mode == "final" and isinstance(failure, Exception):
                            self.final_note = note
                        else:
                            self.error = failure
            finally:
                with self.condition:
                    if mode in ("drain", "final"):
                        self.drain_sequence += 1
                    self.busy = False
                    self.condition.notify_all()

    def _request(self, mode: str, timeout: float) -> None:
        self.request = (mode, timeout)
        self.busy = True
        self.condition.notify_all()

    def get(self, timeout: float) -> tuple[Any, ...]:
        deadline = time.monotonic() + timeout
        with self.condition:
            if timeout > 0 and not (self.busy or self.items or self.error or self.parent_ready):
                self._request("one", timeout)
            while self.busy and not (self.items or self.error or self.parent_ready):
                if cancel.requested() or not cancel.wait_due(self.condition, deadline):
                    break
            if self.items:
                return self.items.popleft()
            if self.error is not None:
                raise copy_diagnostic(self.error)
            if self._reading_terminal is not None:
                raise copy_diagnostic(self._reading_terminal)
            self.parent_ready = False
            raise queue.Empty

    def drain(self, deadline: float) -> list[tuple[Any, ...]]:
        """Acknowledge a native empty observation following any active read, on the same cursor."""
        messages: list[tuple[Any, ...]] = []
        self.drain_into(deadline, messages.append)
        return messages

    def drain_into(
        self,
        deadline: float,
        consume: Callable[[tuple[Any, ...]], None],
        *,
        final: WorkerLauncher | None = None,
    ) -> None:
        """Publish an eligible FIFO prefix even when reading the following frame never finishes."""
        with self.condition:
            before = self.drain_sequence
        requested = False
        release_at = min(time.monotonic() + self.grace, deadline)
        while True:
            with self.condition:
                batch = list(self.items)
                self.items.clear()
                acknowledged = self.drain_sequence != before
                remaining = deadline - time.monotonic()
                failure = self.error or (self._reading_terminal if remaining <= 0 else None)
                if not (batch or acknowledged or failure or remaining <= 0):
                    if not requested and not self.busy:
                        self._request("final" if final is not None else "drain", remaining)
                        requested = True
                    due = deadline
                    if final is not None and self.launcher is None:
                        if time.monotonic() >= release_at:
                            self._start_release(final)
                        else:
                            due = min(deadline, release_at)
                    cancel.wait_due(self.condition, due)
                    continue
            for message in batch:
                consume(message)
            if failure is not None:
                raise copy_diagnostic(failure)
            if acknowledged:
                return
            if remaining <= 0:
                raise GpuPassError(f"unsettled worker result drain on reader {self.reader_id}")

    def drain_deadline(self) -> float:
        deadline = time.monotonic() + min(self.grace, self.interval)
        origin = cancel.first_stop()
        return min(deadline, origin + self.interval) if origin is not None else deadline

    def release(self, launcher: WorkerLauncher, deadline: float) -> None:
        with self.condition:
            self._start_release(launcher)
            self.retire()
            # both release lanes notify this condition when they set `released`
            while not self.released.is_set() and cancel.wait_due(self.condition, deadline):
                pass
        with self.condition:
            failures = [copy_diagnostic(error) for error in self.release_errors]
            if not self.released.is_set():
                failures.insert(0, GpuPassError(f"unsettled result queue on reader {self.reader_id}"))
        if failures:
            raise rank(failures, what="releasing the result queue failed", describe_error=detached_describe)

    def retire(self) -> bool:
        with self.condition:
            self.closed = True
            self.condition.notify_all()
            return not self.busy
