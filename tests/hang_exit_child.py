"""T-HANG fix round 1 child: the real hard supervisor (`_supervise(..., hard=True)`, the real `os._exit`) in one
scenario of the Codex review (F1-F3). Every stuck peer is a TEST DOUBLE: a thread holding a real `StreamHandler`
lock forever, a received exception whose `__str__` blocks forever, an `await_settled` cutoff on a predicate that
never turns true. Arguments: scenario, project root (the exit record goes under its `.tmp/teardown/`), seconds
(non-default `runtime.teardown_timeout_s`). Markers are written with `os.write`: `os._exit` flushes no buffer."""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

import curation.cli  # noqa: F401 - loads `curation.cli.main`; the attribute of that name is the function
from curation import cancel, exit_record, teardown

main_mod: Any = sys.modules["curation.cli.main"]
SCENARIO, PROJECT, SECONDS = sys.argv[1], Path(sys.argv[2]), float(sys.argv[3])
FLUSHED = b"LOGGING-FLUSHED\n"  # test-only marker
HOSTILE = b"HOSTILE-STR-ENTERED\n"  # test-only marker


class Boom(BaseException):
    """TEST DOUBLE of a terminal exception from the command body."""


class Hostile(RuntimeError):
    """TEST DOUBLE of a received exception whose formatter never returns."""

    def __str__(self) -> str:
        os.write(2, HOSTILE)
        threading.Event().wait()
        return ""


class MarkerHandler(logging.Handler):
    """TEST DOUBLE of a buffering handler: its close is the flush `logging.shutdown` owes."""

    def emit(self, record: logging.LogRecord) -> None:
        pass

    def close(self) -> None:
        os.write(1, FLUSHED)
        super().close()


def _hold_handler_lock() -> None:
    """A second thread holds a real `StreamHandler` lock forever (a handler blocked on its stream)."""
    held = logging.StreamHandler(sys.stderr)
    logging.getLogger("hang-probe").addHandler(held)
    taken = threading.Event()

    def hold() -> None:
        held.acquire()
        taken.set()
        threading.Event().wait()

    threading.Thread(target=hold, name="handler-holder", daemon=True).start()
    taken.wait(5.0)


def _abandon() -> None:
    """One real `await_settled` cutoff, with a stuck non-daemon thread the interpreter's exit would join."""
    threading.Thread(target=threading.Event().wait, name="stuck-worker", daemon=False).start()
    due = time.monotonic() + 0.05
    try:
        teardown.await_settled("probe", "stuck task", lambda: False, lambda: due)
    except teardown.OperationCutoff:
        pass


def command() -> int:
    cancel.children.report = exit_record.ExitRecord(PROJECT, "probe")
    cancel.bind_teardown(SECONDS)  # published as the CLI does
    if SCENARIO == "crash-held-lock":
        _hold_handler_lock()
        raise Boom("received")
    if SCENARIO == "abandon-held-lock":
        _hold_handler_lock()
        _abandon()
        return 0
    if SCENARIO == "abandon-flush":
        _abandon()
        return 0
    if SCENARIO == "crash-record":
        raise Boom("received")
    if SCENARIO == "abandon-then-crash":
        _abandon()
        raise Boom("received")
    if SCENARIO == "hostile-str":
        threading.Event().wait()  # the body stays running; the supervisor poll seam raises
    raise AssertionError(SCENARIO)


def hostile_poll() -> None:
    """Labelled test seam: the supervisor's poll raises a received exception with a blocking formatter."""
    if cancel.children.report is not None and cancel.teardown_seconds() is not None:
        raise Hostile("received")


if __name__ == "__main__":
    logging.getLogger().addHandler(MarkerHandler())
    if SCENARIO == "hostile-str":
        main_mod._poll_hook = hostile_poll
    main_mod._supervise(command, hard=True)
    os.write(1, b"RETURNED\n")
