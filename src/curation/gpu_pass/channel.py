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
from curation.teardown import describe, detached_exit, is_genuine, observe_preflight, rank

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


class ResultChannel:
    def __init__(self, raw: Any, grace: float, interval: float) -> None:
        self.raw = raw
        self.grace = grace
        self.interval = interval
        self.condition = cancel.publications
        self.items: deque[tuple[Any, ...]] = deque()
        self.error: BaseException | None = None
        self.request: tuple[str, float] | None = None
        self.busy = False
        self.closed = False
        self.parent_ready = False
        self.drain_sequence = 0
        self.launcher: WorkerLauncher | None = None
        self.released = threading.Event()
        self.release_error: str | None = None
        self.settle_deadline: float | None = None
        self.settled = False
        self.settle_failure: BaseException | None = None
        self.reader_id = _thread.start_new_thread(self._reader, ())

    @classmethod
    def open(cls, stage: str, launcher: WorkerLauncher, grace: float, interval: float) -> ResultChannel:
        raw = observe_preflight(
            stage, "create result queue", interval, launcher.new_queue, discard=launcher.close_queue
        )
        return cls(raw, grace, interval)

    def wake_parent(self) -> None:
        with self.condition:
            self.parent_ready = True
            self.condition.notify_all()

    def _reader(self) -> None:
        try:
            self._receive()
        finally:
            try:
                if self.launcher is not None:
                    self.launcher.close_queue(self.raw)
                    end_of_stream(self.raw)
                    reader = getattr(self.raw, "_reader", None)
                    if reader is not None:
                        reader.close()
            except BaseException as exc:
                self.release_error = describe(exc)
            finally:
                self.released.set()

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
            except (queue.Empty, EOFError):
                pass  # this cursor reached the end of the currently available frames
            except BaseException as exc:
                try:
                    winner = rank([exc])
                    failure: BaseException
                    if isinstance(winner, SystemExit):
                        code, diagnostic = detached_exit(winner)
                        failure = SystemExit(code)
                        if diagnostic is not None:
                            failure.add_note(diagnostic)
                    elif is_genuine(winner):
                        failure = KeyboardInterrupt(describe(winner))
                    elif isinstance(winner, cancel.Cancelled):
                        failure = cancel.Cancelled(describe(winner))
                    else:
                        failure = GpuPassError(describe(winner))
                except BaseException:
                    failure = GpuPassError("worker result diagnostic unavailable")
                with self.condition:
                    if not self.closed:
                        self.error = failure
            finally:
                with self.condition:
                    if mode == "drain":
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
                remaining = deadline - time.monotonic()
                if remaining <= 0 or cancel.requested():
                    break
                self.condition.wait(remaining)
            if self.items:
                return self.items.popleft()
            if self.error is not None:
                raise self.error
            self.parent_ready = False
            raise queue.Empty

    def drain(self, deadline: float) -> list[tuple[Any, ...]]:
        """Acknowledge a native empty observation following any active read, on the same cursor."""
        messages: list[tuple[Any, ...]] = []
        self.drain_into(deadline, messages.append)
        return messages

    def drain_into(self, deadline: float, consume: Callable[[tuple[Any, ...]], None]) -> None:
        """Publish an eligible FIFO prefix even when reading the following frame never finishes."""
        with self.condition:
            before = self.drain_sequence
        requested = False
        while True:
            with self.condition:
                batch = list(self.items)
                self.items.clear()
                acknowledged = self.drain_sequence != before
                failure = self.error
                remaining = deadline - time.monotonic()
                if not (batch or acknowledged or failure or remaining <= 0):
                    if not requested and not self.busy:
                        self._request("drain", remaining)
                        requested = True
                    self.condition.wait(remaining)
                    continue
            for message in batch:
                consume(message)
            if failure is not None:
                raise failure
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
            self.launcher = launcher
            self.retire()
        remaining = deadline - time.monotonic()
        if remaining > 0:
            self.released.wait(remaining)
        if not self.released.is_set():
            raise GpuPassError(f"unsettled result queue on reader {self.reader_id}")
        if self.release_error is not None:
            raise GpuPassError(self.release_error)

    def retire(self) -> bool:
        with self.condition:
            self.closed = True
            self.condition.notify_all()
            return not self.busy
