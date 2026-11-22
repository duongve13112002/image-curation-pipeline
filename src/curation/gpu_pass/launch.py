"""How worker processes are started and stopped. The real launcher spawns processes (never fork: a CUDA context does
not survive a fork, and Windows has only spawn); a test may pass a labelled in-process double with the same shape."""

from __future__ import annotations

import multiprocessing
from collections.abc import Callable
from typing import Any, Protocol

from curation import cancel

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


class ProcessLauncher:
    """One spawned `multiprocessing.Process` per worker. The recorded handle is the only way a process is stopped
    (by handle, never by name or command line)."""

    def __init__(self, entry: Callable[[Any, Any, Any], None] = process_entry) -> None:
        self._ctx = multiprocessing.get_context("spawn")
        self._entry = (
            entry  # the stage's worker entry; S2 by default, S3 passes its own (a module-level function)
        )

    def new_queue(self) -> Any:
        return self._ctx.Queue()

    def start(self, args: Any, jobs: Any, results: Any) -> WorkerHandle:
        name = f"gpu-pass-worker-{getattr(args, 'worker_id', 0)}"
        target_args = (self._entry, args, jobs, results)
        proc = self._ctx.Process(target=shielded_entry, args=target_args, name=name, daemon=True)
        # Announced before the start and adopted the moment it returns (`curation.cancel`): the forced exit of a
        # third Ctrl-C kills the worker by this handle even while the stage has not recorded it yet.
        with cancel.children.starting("worker", name) as slot:
            proc.start()
            slot.adopt(proc)
        return proc

    def close_queue(self, queue: Any) -> None:
        queue.close()
        queue.cancel_join_thread()  # a killed worker must never make the parent wait for a feeder thread
