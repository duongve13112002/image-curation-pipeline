"""Custody of an external executable and each captured text stream."""

from __future__ import annotations

import _thread
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import IO, Any

from curation import cancel, exit_record
from curation.teardown import describe, detached_exit, is_genuine, terminal_in


@dataclass(frozen=True, slots=True)
class ExternalSnapshot:
    name: str
    pid: int | None
    code: int | None
    starter: int
    streams: tuple[tuple[str, int | None, str], ...]
    signal_at: float | None
    signal_error: str
    signal_entered: float | None
    signal_finished: bool
    deadline: float
    observed_at: float

    def text(self) -> str:
        pipes = ", ".join(f"{name}={phase} (thread {tid})" for name, tid, phase in self.streams)
        exit_state = "exit unknown" if self.code is None else f"exit {self.code}"
        signal = (
            "signal pending" if self.signal_at is not None and not self.signal_finished else "signal settled"
        )
        return f"{self.name} pid {self.pid}, starter {self.starter}, {exit_state}, {signal}, {pipes}; {self.signal_error}".rstrip(
            "; "
        )


def project_error(error: BaseException) -> BaseException:
    """Project a foreign exception and any hidden terminal on its own lane."""
    hidden = terminal_in(error)
    winner = hidden if hidden is not None and (is_genuine(hidden) or not is_genuine(error)) else error
    terminal = winner if not isinstance(winner, Exception) else None

    def diagnostic(exc: BaseException) -> str:
        try:
            return describe(exc)
        except BaseException:
            return "external operation failed (diagnostic unavailable)"

    if isinstance(terminal, SystemExit):
        status, note = detached_exit(terminal)
        projected: BaseException = SystemExit(status)
        if note is not None:
            projected.add_note(note)
    elif isinstance(terminal, cancel.Cancelled):
        projected = cancel.Cancelled(diagnostic(terminal))
    elif terminal is not None:
        projected = KeyboardInterrupt(diagnostic(terminal))
    elif isinstance(error, cancel.Uncontained):
        projected = cancel.Uncontained(diagnostic(error))
    else:
        projected = OSError(diagnostic(error))
    if terminal is not None:
        for line in getattr(terminal, "__notes__", ()):
            if type(line) is str:
                projected.add_note(line)
        if terminal is not error:
            projected.add_note(f"hidden by: {diagnostic(error)}")
    return projected


class ExternalCommand:
    """One starter, one signal ticket, one status observer and a reader/closer per stream.

    The starter stays alive until exit observation for Linux parent-death containment.
    All fields observed by the caller are local publications under the same condition.
    """

    def __init__(self, name: str, streams: Mapping[str, Callable[[IO[str]], str]]) -> None:
        self.name = name
        self.readers = dict(streams)
        self.phases = dict.fromkeys(streams, "reserved")
        self.ids: dict[str, int] = {}
        self.child: cancel.Child | None = None
        self.starter = 0
        self.adopted = False
        self.start_failed = False
        self.start_error: BaseException | None = None
        self.revoked = False
        self.errors: list[BaseException] = []
        self.output: dict[str, str] = {}

    def start(self, executable: str, spawn: Callable[[], Any]) -> None:
        self.starter = _thread.start_new_thread(self._start, (executable, spawn))

    def _fail(self, error: BaseException, *, during_start: bool = False) -> None:
        try:
            projected = project_error(error)
        except BaseException:
            projected = OSError("external operation failed during diagnostic projection")
        with cancel.publications:
            self.errors.append(projected)
            if during_start:
                self.start_error = projected
            cancel.publications.notify_all()

    def _start(self, executable: str, spawn: Callable[[], Any]) -> None:
        spawned = False
        try:
            with cancel.children.starting(self.name, executable, standalone=True) as slot:
                child = slot.record
                assert child is not None
                with cancel.publications:
                    self.child = child
                    child.resource_phase = exit_record.STARTING
                    if self.revoked:
                        self.start_failed = True
                        child.resource_phase = exit_record.RELEASED
                        cancel.publications.notify_all()
                        return
                proc = spawn()
                spawned = True
                try:
                    slot.adopt(proc)
                    for name, reader in self.readers.items():
                        stream = getattr(proc, name)
                        with cancel.publications:
                            self.ids[name] = _thread.start_new_thread(self._consume, (name, reader, stream))
                except BaseException:
                    self.kill()
                    for name in self.readers.keys() - self.ids.keys():
                        stream = getattr(proc, name, None)
                        if stream is not None:
                            self.ids[name] = _thread.start_new_thread(self._close_stream, (name, stream))
                    raise
                with cancel.publications:
                    self.adopted = True
                    child.resource_phase = exit_record.FEEDING
                    cancel.publications.notify_all()
                child.observed.wait()
                with cancel.publications:
                    if self.streams_closed:
                        child.resource_phase = exit_record.RELEASED
        except BaseException as error:
            self.kill()
            self._fail(error, during_start=True)
            with cancel.publications:
                self.start_failed = not spawned
                cancel.publications.notify_all()

    def _consume(self, name: str, read: Callable[[IO[str]], str], stream: IO[str]) -> None:
        try:
            with cancel.publications:
                self.phases[name] = "reading"
                cancel.publications.notify_all()
            value = read(stream)
            with cancel.publications:
                if not self.revoked:
                    self.output[name] = value
        except BaseException as error:
            self._fail(error)
        finally:
            self._close_stream(name, stream)

    def _close_stream(self, name: str, stream: IO[str]) -> None:
        try:
            with cancel.publications:
                self.phases[name] = "closing"
                cancel.publications.notify_all()
            stream.close()
        except BaseException as error:
            self._fail(error)
            phase = "close failed"
        else:
            phase = "closed"
        with cancel.publications:
            self.phases[name] = phase
            if self.child is not None and self.streams_closed:
                self.child.resource_phase = exit_record.RELEASED
            cancel.publications.notify_all()

    def kill(self) -> None:
        with cancel.publications:
            self.revoked = True
            if self.child is not None:
                self.child.kill()
            cancel.publications.notify_all()

    def snapshot(self, deadline: float) -> ExternalSnapshot:
        with cancel.publications:
            child = self.child
            return ExternalSnapshot(
                self.name,
                child.pid if child else None,
                child.code if child else None,
                self.starter,
                tuple((name, self.ids.get(name), phase) for name, phase in self.phases.items()),
                child.issued if child else None,
                child.kill_error if child else "",
                child.entered if child else None,
                child.signal_finished if child else False,
                deadline,
                time.monotonic(),
            )

    @property
    def streams_closed(self) -> bool:
        return all(phase == "closed" for phase in self.phases.values())

    @property
    def settled(self) -> bool:
        return (
            self.start_failed
            or self.child is not None
            and self.child.code is not None
            and not self.child.signal_pending
            and self.streams_closed
        )

    def wait_started(self, teardown_s: float) -> None:
        with cancel.publications:
            while not self.adopted and self.start_error is None:
                if self.start_failed:
                    raise cancel.Cancelled(f"{self.name}: revoked before spawn")
                stop = cancel.first_stop()
                remaining = teardown_s if stop is None else stop + teardown_s - time.monotonic()
                if remaining <= 0:
                    self.kill()
                    raise cancel.Cancelled(f"{self.name}: start unsettled at teardown cutoff")
                cancel.publications.wait(remaining)
            if self.start_error is not None:
                # The starter delivers its own diagnostic; cleanup still owns subsequent faults.
                error = self.start_error
                self.errors[:] = [other for other in self.errors if other is not error]
                raise error

    def wait(self, deadline: float, *, finish_after_error: bool = False) -> bool:
        with cancel.publications:
            while True:
                if (
                    self.errors or self.child is not None and self.child.status_failures
                ) and not finish_after_error:
                    return False
                if self.settled:
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                cancel.publications.wait(remaining)
