"""The bounded-wait helpers turn a would-be hang into a named error (T-CISHARD)."""

import io
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from experiments.aesthetic.bounded import read_line, stop_server


def test_read_line_returns_a_line_and_times_out_on_a_silent_stream() -> None:
    assert read_line(io.StringIO("held\nnext\n"), timeout=5) == "held\n"
    read_end, write_end = os.pipe()
    stream = os.fdopen(read_end, "r")
    try:
        with pytest.raises(TimeoutError, match="no line within"):
            read_line(stream, timeout=0.2)
    finally:
        os.close(write_end)  # lets the daemon reader finish
        stream.close()


def _server() -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


def test_stop_server_stops_a_running_server_and_fails_on_one_that_cannot_stop() -> None:
    server = _server()
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    stop_server(server, thread, timeout=10)
    assert not thread.is_alive()
    # `shutdown` waits for a `serve_forever` loop that never runs: the hang this helper bounds
    idle = _server()
    with pytest.raises(TimeoutError, match="did not stop"):
        stop_server(idle, threading.Thread(target=lambda: None), timeout=0.3)
