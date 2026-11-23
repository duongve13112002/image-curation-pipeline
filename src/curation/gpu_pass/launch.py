"""How worker processes are started and stopped. The real launcher spawns processes (never fork: a CUDA context does
not survive a fork, and Windows has only spawn); a test may pass a labelled in-process double with the same shape."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable, Iterator
from typing import Any, Protocol

from curation import cancel

from . import stdio
from .worker import process_entry


class WorkerHandle(Protocol):
    @property
    def pid(self) -> int | None: ...

    def is_alive(self) -> bool: ...

    def join(self, timeout: float | None = None) -> None: ...

    def terminate(self) -> None: ...

    def kill(self) -> None: ...


class WorkerLauncher(Protocol):
    def new_queue(self) -> Any:
        """A queue the parent and a worker share (put, get, get(timeout), get_nowait)."""
        ...

    def start(self, args: Any, jobs: Any, results: Any) -> WorkerHandle:
        """`args` is the stage's picklable worker arguments (S2 `WorkerArgs`, S3 `ConceptsWorkerArgs`)."""
        ...

    def close_queue(self, queue: Any) -> None: ...


def shielded_entry(entry: Callable[[Any, Any, Any], None], args: Any, jobs: Any, results: Any) -> None:
    """The target of every spawned worker process (S2, S3): the shield first (`curation.cancel.shield`: SIGINT is
    ignored, because a console Ctrl-C reaches every process and the parent decides when a worker stops; the worker
    ends itself when its parent disappears, so a hard exit of the command leaves none behind), then the stage's
    entry."""
    cancel.shield()
    entry(args, jobs, results)


def end_of_stream(queue: Any) -> None:
    """Release this process's own write end of a process queue that was closed (`close_queue`), so that a reader
    of this process blocked inside a message cut short meets the end of the stream once every other writer is gone
    (the workers were stopped). `multiprocessing.Queue` keeps that end as `_writer` (CPython 3.12.10
    `multiprocessing/queues.py:42`; docs/note/N208). Two cases, by whether this process ever put on the queue:

    - never (the S2 result queue): no feeder thread exists (`_thread` is None, `queues.py:77`) and `Queue.close`
      leaves both ends open (`queues.py:140-145`), so the write end is closed here.
    - it did (the S3 result queue: the parent posts its wake-ups on it, `concepts/schedule.py` `_wake`): a feeder
      thread owns the write end; `Queue.close` hands it a sentinel and it closes both ends itself
      (`queues.py:207-212,225-229,257-260`). Nothing is closed here: `Connection.close` is not safe against a
      second close running at the same time (`connection.py:174-180` reads the handle, closes, then clears it).

    A queue without a `_writer` (an in-process double) has no pipe to end."""
    writer = getattr(queue, "_writer", None)
    if writer is None or getattr(queue, "_thread", None) is not None:
        return
    writer.close()


_launch = threading.local()


@contextlib.contextmanager
def launch_slot(slot: cancel.Slot) -> Iterator[None]:
    _launch.slot = slot
    try:
        yield
    finally:
        del _launch.slot


class ProcessLauncher:
    """One fresh interpreter per worker. A project-owned sender and reader own its private pipes."""

    def __init__(self, entry: Callable[[Any, Any, Any], None] = process_entry) -> None:
        self._entry = entry

    def new_queue(self) -> Any:
        return stdio.Channel()

    def start(self, args: Any, jobs: Any, results: Any) -> WorkerHandle:
        name = f"gpu-pass-worker-{getattr(args, 'worker_id', 0)}"
        reserved = getattr(_launch, "slot", None)
        custody = (
            contextlib.nullcontext(reserved)
            if reserved is not None
            else cancel.children.starting("worker", name, standalone=True)
        )
        with custody as slot:
            return stdio.start(self._entry, args, jobs, results, slot)

    def close_queue(self, queue: Any) -> None:
        queue.close()
