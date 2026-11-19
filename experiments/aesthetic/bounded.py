"""Bounded waits for the experiment's subprocess and loopback-server tests (T-CISHARD).

A blocking `readline()` on a child's pipe or a `server.shutdown()` that never returns would hang a CI job until its
time limit cancels it and the log is lost. These helpers turn such a wait into an error that names what was awaited,
so the step fails with a `TimeoutError` in its log before the step's `timeout-minutes` ends it.
"""

from __future__ import annotations

import threading
from http.server import ThreadingHTTPServer
from typing import IO


def read_line(stream: IO[str], timeout: float) -> str:
    """One line from `stream`, or `TimeoutError` after `timeout` seconds (the reader thread is a daemon)."""
    box: list[str] = []
    reader = threading.Thread(target=lambda: box.append(stream.readline()), daemon=True)
    reader.start()
    reader.join(timeout)
    if reader.is_alive():
        raise TimeoutError(f"no line within {timeout:g} s on the stream")
    return box[0]


def stop_server(server: ThreadingHTTPServer, thread: threading.Thread, timeout: float) -> None:
    """Stop a loopback double: `shutdown` blocks forever unless `serve_forever` is running, so it runs in a daemon."""
    stopper = threading.Thread(target=server.shutdown, daemon=True)
    stopper.start()
    stopper.join(timeout)
    stuck = stopper.is_alive()
    server.server_close()
    if not stuck:
        thread.join(timeout)
    if stuck or thread.is_alive():
        raise TimeoutError(f"the loopback server did not stop within {timeout:g} s")
