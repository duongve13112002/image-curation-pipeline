"""The per-test guard against a leaked pool: which `BoundedPool` worker threads a test left alive (T-TESTHYG2).

`tests/conftest.py` runs `leaked_since(snapshot)` after every test; this module holds the logic so it has its own tests.
A pool that a module or session fixture opened grows its worker threads on demand, so a new thread of a pool that already
had one in the snapshot is that fixture's business, not the test's.
Platform note: nothing here depends on the OS."""

from __future__ import annotations

import gc
import threading
import time
from dataclasses import dataclass

# artifact-bound: the thread-name prefixes `BoundedPool` workers carry (`storage/layer.py`, `flags/inputs.py`)
POOL_THREAD_PREFIXES = ("storage-", "flags-input")
# test-only: how long a worker that already reported its pool released may take to end (the window between its last
# notify and its return is a scheduler slice; a thread still alive after this is a leak, not a race)
GRACE_S = 5.0


def _pending(thread: threading.Thread) -> bool:
    """True while a worker `BoundedPool` started (`_thread.start_new_thread(thread.start, ())`) has not yet begun to run:
    `threading.enumerate()` lists it (limbo) but `is_alive()` is False and it has no `ident`."""
    return thread.ident is None


def pool_threads() -> set[threading.Thread]:
    """The pool worker threads that run or are about to run: a worker still starting counts, or a leak or a name
    would be missed for the scheduler slice a new worker needs to begin (T-SUITEFIX-1129)."""
    return {
        t
        for t in threading.enumerate()
        if t.name.startswith(POOL_THREAD_PREFIXES) and (t.is_alive() or _pending(t))
    }


def _owner(thread: threading.Thread) -> object | None:
    """The pool state whose `serve` loop the thread runs (`BoundedPool` starts each worker on a bound method), or None
    when the thread does not say (then it is judged on its own)."""
    # artifact-bound: `threading.Thread._target`, the callable a thread runs while it runs (CPython 3.11 and later)
    return getattr(getattr(thread, "_target", None), "__self__", None)


@dataclass(frozen=True)
class Snapshot:
    threads: frozenset[threading.Thread]
    owners: tuple[object, ...]  # held strongly for the length of one test; compared by identity


def snapshot() -> Snapshot:
    threads = pool_threads()
    return Snapshot(frozenset(threads), tuple(o for o in (_owner(t) for t in threads) if o is not None))


def _new_threads(before: Snapshot) -> set[threading.Thread]:
    found = set()
    for thread in pool_threads() - before.threads:
        owner = _owner(thread)
        if owner is None or not any(owner is known for known in before.owners):
            found.add(thread)
    return found


def _join_all(threads: set[threading.Thread], grace_s: float) -> set[threading.Thread]:
    """The threads still alive after at most `grace_s` in total."""
    end = time.monotonic() + grace_s
    for thread in sorted(threads, key=lambda t: t.name):
        while _pending(thread) and time.monotonic() < end:  # `join` refuses a thread that has not started
            time.sleep(0.001)
        if not _pending(thread):
            thread.join(timeout=max(0.0, end - time.monotonic()))
    return {t for t in threads if t.is_alive() or _pending(t)}


def leaked_since(before: Snapshot, grace_s: float = GRACE_S) -> str | None:
    """None when every worker of a pool that is not in `before` has ended; else a message naming the survivors and
    whether a collection ended them (an unreachable pool nobody closed) or they are still referenced."""
    alive = _join_all(_new_threads(before), grace_s)
    if not alive:
        return None
    names = sorted(t.name for t in alive)
    gc.collect()
    collected = not _join_all(alive, grace_s)
    how = (
        "they ended only after gc.collect(): the pool is unreachable but was never closed"
        if collected
        else "they are still alive after gc.collect(): the pool is still referenced"
    )
    return f"the test left pool worker threads alive (close every Storage on every outcome): {names}; {how}"
