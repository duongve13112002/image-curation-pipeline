"""The private operations of one decode start. Its signal ticket is shared with the command registry."""

from __future__ import annotations

import _thread
import queue
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from curation import cancel

from . import frames
from .analyse import Analysis
from .settings import DecodeSettings

if TYPE_CHECKING:
    from .pool import _Task


class _Hints:
    def put(self, _: Any) -> None:
        with cancel.publications:
            cancel.publications.notify_all()


class Generation:
    def __init__(self, number: int, interval: float) -> None:
        self.number = number
        self.reservation = time.monotonic() + interval
        self.end: cancel.Child | None = None
        self.started: float | None = None
        self.retirement: float | None = None
        self.phase = "start reservation"
        self.thread_id = 0
        self.released = False
        self.failure: str | None = None
        self.sequence: frames.Sequence | None = None
        self.next_frame = 1
        self.projecting = False
        self.reply: Analysis | frames.StartFailure | str | None = None
        self.ready = False
        self.task: _Task | None = None
        self.deadline = 0.0
        self.requests: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()
        self.projections: queue.SimpleQueue[int | None] = queue.SimpleQueue()
        self.retired = False

    def start(self, folder: Path, target: Any, settings: DecodeSettings, clock: Callable[[], float]) -> None:
        self.thread_id = _thread.start_new_thread(self._serve, (folder, target, settings, clock))

    def _serve(self, base: Path, target: Any, settings: DecodeSettings, clock: Callable[[], float]) -> None:
        from curation.gpu_pass import stdio

        folder: Path | None = None
        channel = stdio.Channel()
        projected = False
        projector_done = False

        def project() -> None:
            nonlocal projector_done
            try:
                assert folder is not None
                while (number := self.projections.get()) is not None:
                    reply = frames.read_frame(folder, number)
                    with cancel.publications:
                        if not self.retired:
                            self.reply = reply
                        cancel.publications.notify_all()
            except BaseException as exc:
                self.failure = f"decode projection failed: {type(exc).__name__}"
            finally:
                with cancel.publications:
                    projector_done = True
                    cancel.publications.notify_all()

        try:
            with cancel.children.starting("decode worker", str(self.number), standalone=True) as slot:
                self.end = slot.record
                if self.retired:
                    return
                base.mkdir(parents=True, exist_ok=True)
                folder = Path(tempfile.mkdtemp(dir=base))
                self.sequence = frames.Sequence(folder / "seq", create=True)
                _thread.start_new_thread(project, ())
                projected = True
                if self.retired:
                    return
                self.phase = "worker bootstrap"
                stdio.start(frames.child, (folder, target, settings), channel, _Hints(), slot)  # type: ignore[arg-type]
                with cancel.publications:
                    self.started = clock()
                    cancel.publications.notify_all()
                while (data := self.requests.get()) is not None:
                    if not self.retired:
                        self.phase = "request pipe write"
                        channel.put(data)
                        self.phase = "waiting for reply"
        except BaseException as exc:
            self.failure = f"decode worker {self.number} {self.phase}: {type(exc).__name__}: {exc}"
        finally:
            # Never close a pipe or mapping under its borrower. A held writer stays here until it unwinds.
            try:
                channel.close()
            except OSError:
                pass
            with cancel.publications:
                cancel.publications.notify_all()
                while not self.retired:
                    cancel.publications.wait()
                while projected and not projector_done:
                    cancel.publications.wait()
            if self.end is not None and self.end.handle is not None:
                self.end.observed.wait()
                self.end.handle.drained.wait()
            if self.sequence is not None:
                self.sequence.close()
            if folder is not None:
                for path in folder.iterdir():
                    if path.name == "seq" or path.name.isdecimal():
                        path.unlink(missing_ok=True)
                folder.rmdir()
            with cancel.publications:
                self.released = True
                cancel.publications.notify_all()

    def retire(self, deadline: float) -> None:
        self.retirement = min(self.retirement, deadline) if self.retirement is not None else deadline
        if self.end is not None:
            self.end.limit_status(self.retirement)
        if self.retired:
            return
        self.retired = True
        if self.end is not None:
            self.end.kill()
        self.requests.put(None)
        self.projections.put(None)
        with cancel.publications:
            cancel.publications.notify_all()

    @property
    def pid(self) -> int | None:
        return self.end.pid if self.end is not None else None

    @property
    def exited(self) -> bool:
        return self.end is not None and self.end.code is not None

    def observe_frame(self) -> bool:
        """One acquire-load at the scan. A complete frame reserves projection through L."""
        if self.projecting:
            return True
        if self.sequence is None or self.sequence.read() < self.next_frame:
            return False
        self.projecting = True
        self.projections.put(self.next_frame)
        return True
