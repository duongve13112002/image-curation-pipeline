"""Custody of an external executable and each captured text stream."""

from __future__ import annotations

import _thread
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import IO, Any

from curation import cancel, exit_record
from curation.teardown import (
    _is,
    copy_diagnostic,
    describe,
    detached_exit,
    is_genuine,
    is_interrupt,
    snapshot,
    terminal_candidate,
    terminal_in,
)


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


def project_error(
    error: BaseException, publish_terminal: Callable[[BaseException], None] | None = None
) -> BaseException:
    """Project a foreign exception and any hidden terminal on its own lane."""
    hidden = terminal_in(error)
    winner = hidden if hidden is not None and (is_genuine(hidden) or not is_genuine(error)) else error
    # rank from the real type and its MRO (decision 523): `isinstance` reads an overridable `__class__` and may raise
    terminal = winner if is_interrupt(winner) else None

    if terminal is not None and publish_terminal is not None:
        candidate = terminal_candidate(terminal)
        assert candidate is not None
        publish_terminal(candidate)

    def diagnostic(exc: BaseException) -> str:
        try:
            return describe(exc)
        except BaseException:
            return "external operation failed (diagnostic unavailable)"

    if terminal is not None and _is(type(terminal), SystemExit):
        status, note = detached_exit(terminal)  # type: ignore[arg-type]
        projected: BaseException = SystemExit(status)
        if note is not None:
            projected.add_note(note)
    elif terminal is not None and _is(type(terminal), cancel.Cancelled):
        projected = cancel.Cancelled(diagnostic(terminal))
    elif terminal is not None:
        projected = KeyboardInterrupt(diagnostic(terminal))
    elif _is(type(error), cancel.Uncontained):
        projected = cancel.Uncontained(diagnostic(error))
    else:
        projected = OSError(diagnostic(error))
    if terminal is not None:
        try:  # exact-`str` notes read by built-in descriptors, no received code
            notes = snapshot(terminal).notes
        except Exception:  # noqa: BLE001 - an unreadable record keeps the projection without its notes
            notes = ()
        for line in notes:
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
        self.streams = {name: exit_record.Stream() for name in streams}
        self._sealed = False
        self.deadline: float | None = None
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
        candidate: BaseException | None = None

        def publish(value: BaseException) -> None:
            nonlocal candidate
            with cancel.publications:
                candidate = value
                if not self._sealed:
                    self.errors.append(value)
                    if during_start:
                        self.start_error = value
                    cancel.publications.notify_all()

        try:
            projected = project_error(error, publish)
        except BaseException:
            if candidate is not None:
                return  # the classified terminal was already published
            projected = OSError("external operation failed during diagnostic projection")
        with cancel.publications:
            if self._sealed:
                return
            if candidate is None:
                self.errors.append(projected)
            else:
                for i, prior in enumerate(self.errors):
                    if prior is candidate:
                        self.errors[i] = projected
                        break
            if during_start:
                self.start_error = projected
            cancel.publications.notify_all()

    def _start(self, executable: str, spawn: Callable[[], Any]) -> None:
        spawned = False
        try:
            with cancel.children.starting(
                self.name, executable, standalone=True, streams=self.streams
            ) as slot:
                child = slot.record
                assert child is not None
                with cancel.publications:
                    self.child = child
                    if self.deadline is not None:
                        child.limit_status(self.deadline)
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
                            self.streams[name].thread_id = _thread.start_new_thread(
                                self._consume, (name, reader, stream)
                            )
                except BaseException:
                    self.kill()
                    for name, row in self.streams.items():
                        if row.thread_id is not None:
                            continue
                        stream = getattr(proc, name, None)
                        if stream is not None:
                            with cancel.publications:
                                self.streams[name].thread_id = _thread.start_new_thread(
                                    self._close_stream, (name, stream)
                                )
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
                self.streams[name].phase = "reading"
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
                self.streams[name].phase = "closing"
                cancel.publications.notify_all()
            stream.close()
        except BaseException as error:
            self._fail(error)
            phase = "close failed"
        else:
            phase = "closed"
        with cancel.publications:
            self.streams[name].phase = phase
            if self.child is not None and self.streams_closed:
                self.child.resource_phase = exit_record.RELEASED
            cancel.publications.notify_all()

    def kill(self) -> None:
        with cancel.publications:
            if self.revoked:
                return
            self.revoked = True
            if self.child is not None:
                self.child.kill()
            cancel.publications.notify_all()

    def limit_status(self, deadline: float) -> None:
        with cancel.publications:
            if self.deadline is None or deadline < self.deadline:
                self.deadline = deadline
                if self.child is not None:
                    self.child.limit_status(deadline)

    def seal(self, deadline: float) -> ExternalSnapshot:
        with cancel.publications:
            self.limit_status(min(time.monotonic(), deadline))
            self._sealed = True
            return self.snapshot(deadline)

    def snapshot(self, deadline: float) -> ExternalSnapshot:
        with cancel.publications:
            child = self.child
            return ExternalSnapshot(
                self.name,
                child.pid if child else None,
                child.code if child else None,
                self.starter,
                tuple((name, row.thread_id, row.phase) for name, row in self.streams.items()),
                child.issued if child else None,
                child.kill_error if child else "",
                child.entered if child else None,
                child.signal_finished if child else False,
                deadline,
                time.monotonic(),
            )

    @property
    def streams_closed(self) -> bool:
        return all(row.phase == "closed" for row in self.streams.values())

    @property
    def settled(self) -> bool:
        return (
            self.start_failed
            or self.child is not None
            and self.child.code is not None
            and not self.child.signal_pending
            and self.streams_closed
        )

    def failures(self) -> list[BaseException]:
        with cancel.publications:
            failures = list(self.errors)
            if self.child is not None:
                failures.extend(self.child.status_failures)
                if self.child.signal_failure is not None:
                    failures.append(self.child.signal_failure)
            return [copy_diagnostic(error) for error in failures]

    def wait_started(self, teardown_s: float, *, start_s: float | None = None) -> None:
        # The pre-PID reservation is bounded from admission (design 1021, 1078; F1): one cutoff, never re-armed.
        # T-GPUSTART (decision 520): `start_s` (the stage start key) bounds it from admission when given; the CPU
        # clock `teardown_s` then bounds it only from a recorded stop.
        admitted = time.monotonic()
        with cancel.publications:
            while not self.adopted and self.start_error is None:
                if self.start_failed:
                    raise cancel.Cancelled(f"{self.name}: revoked before spawn")
                if start_s is None:
                    cutoff = cancel.stop_cutoff(teardown_s, admitted=admitted)
                else:
                    cutoff = cancel.earliest(admitted + start_s, cancel.stop_cutoff(teardown_s))
                assert cutoff is not None
                if not cancel.wait_due(cancel.publications, cutoff):
                    self.limit_status(cutoff)
                    self.kill()
                    stop = cancel.first_stop()
                    if stop is not None and stop <= cutoff:
                        raise cancel.Cancelled(f"{self.name}: start unsettled at teardown cutoff")
                    raise TimeoutError(f"{self.name}: start timeout")
            if self.start_error is not None:
                # The starter delivers its own diagnostic; cleanup still owns subsequent faults.
                error = self.start_error
                self.errors[:] = [other for other in self.errors if other is not error]
                raise copy_diagnostic(error)

    def wait(
        self, deadline: float, *, finish_after_error: bool = False, stop_interval: float | None = None
    ) -> bool:
        with cancel.publications:
            while True:
                stop = cancel.first_stop()
                if stop is not None and stop_interval is not None:
                    deadline = min(deadline, stop + stop_interval)
                    self.limit_status(deadline)
                    self.kill()
                    if not finish_after_error:
                        return False
                if (
                    self.errors or self.child is not None and self.child.status_failures
                ) and not finish_after_error:
                    return False
                if self.settled:
                    return True
                if not cancel.wait_due(cancel.publications, deadline):
                    return False
