"""TEST DOUBLE of an HTTP model backend (never live evidence, AGENTS.md section 7).

A threaded HTTP server bound to the loopback address on a port the operating system chooses. It records every
request it receives and answers from a script (a queue of replies, then a default). The reply builders reproduce the
response shapes the client reads: OpenAI Chat Completions with logprobs (N129, assumption for the logprobs
layout), Anthropic Messages (N127, assumption for the response section) and Gemini `generateContent` (N128). They
are the shapes the tests assume, not proof that a provider sends them. Every test stops the server through the
fixture in `conftest.py`."""

from __future__ import annotations

import json
import math
import socket
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

LOOPBACK = "127.0.0.1"  # the double never binds to another address
STOP_WAIT_S = (
    10.0  # test-only: one budget for the whole teardown of a test's doubles before a leak is reported
)
POLL_S = 0.05  # test-only: idle poll of the serving loop; the stop wake-up frees the exit of it
WAKE_TIMEOUT_S = 1.0  # test-only: bound of the loopback connection that wakes an idle serving loop


@dataclass
class Reply:
    status: int = 200
    body: Any = None  # a dict or list is sent as JSON, bytes and str as they are
    headers: dict[str, str] = field(default_factory=dict)
    delay_s: float = 0.0
    hang: bool = False  # never answers until the server stops
    close_early: bool = False  # closes the connection without answering


@dataclass
class Received:
    method: str
    path: str
    headers: dict[str, str]
    body: bytes
    thread: int

    @property
    def json(self) -> Any:
        try:
            return json.loads(self.body.decode("utf-8"))
        except ValueError:
            return None


class Double:
    def __init__(self, default: Callable[[Received], Reply] | None = None) -> None:
        self.received: list[Received] = []
        self.script: deque[Reply] = deque()
        self.default = default or (lambda r: Reply(500, {"error": {"message": "no reply scripted"}}))
        self.stop_event = threading.Event()
        self._lock = threading.Lock()
        self.in_flight = 0
        self.max_in_flight = 0
        double = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:  # silence the default stderr line
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("content-length") or 0)
                data = self.rfile.read(length) if length else b""
                rec = Received(
                    "POST",
                    self.path,
                    {k.lower(): v for k, v in self.headers.items()},
                    data,
                    threading.get_ident(),
                )
                with double._lock:
                    double.received.append(rec)
                    double.in_flight += 1
                    double.max_in_flight = max(double.max_in_flight, double.in_flight)
                    reply = double.script.popleft() if double.script else None
                try:
                    if reply is None:
                        reply = double.default(rec)
                    if reply.hang:
                        double.stop_event.wait(30)
                        self.close_connection = True
                        return
                    if reply.delay_s:
                        double.stop_event.wait(reply.delay_s)
                    if reply.close_early:
                        self.close_connection = True
                        return
                    payload = _encode(reply.body)
                    self.send_response(reply.status)
                    self.send_header("content-type", "application/json")
                    self.send_header("content-length", str(len(payload)))
                    for k, v in reply.headers.items():
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(payload)
                finally:
                    with double._lock:
                        double.in_flight -= 1

        class Server(ThreadingHTTPServer):
            def verify_request(self, request: Any, client_address: Any) -> bool:
                # a connection that arrives after the stop request (the wake-up of `wake`) is dropped at once,
                # so it never starts a handler thread
                return not double.stop_event.is_set()

        self.server = Server((LOOPBACK, 0), Handler)
        self.server.daemon_threads = True
        # `handle_request` returns after this long, so the serving loop sees the stop request
        self.server.timeout = POLL_S
        self._started = False
        self._serving = threading.Event()  # set by the serving thread as its first action
        self.thread = threading.Thread(target=self._serve, name="vlm-test-double", daemon=True)

    def _address(self) -> tuple[str, int]:
        host, port = self.server.server_address[:2]
        return str(host), int(port)

    @property
    def url(self) -> str:
        host, port = self._address()
        return f"http://{host}:{port}"

    def _serve(self) -> None:
        """The serving thread: one request at a time until the stop request, then it closes the listening socket itself.
        The loop is the double's own (not `serve_forever` and `shutdown()`: CPython's `shutdown()` waits without a timeout
        for the loop to leave, so no wait on it can be bounded), and this thread is the ONLY owner of the close: the
        socket is registered with the selector inside `handle_request`, so a close from another thread could land
        before that registration and fail it. A thread released late (after the wait gave up) sees the stop request
        before its first pass, closes and ends without raising."""
        self._serving.set()  # first action: `start` reads it to tell a serving thread from one that never ran
        try:
            while not self.stop_event.is_set():
                self.server.handle_request()
        finally:
            self.server.server_close()

    def start(self) -> Double:
        """Starts the serving thread. `_started` is recorded once the launch succeeded. A failed `Thread.start()` is
        either a rejected launch (for example `RuntimeError: can't start new thread`: nobody else would close the
        socket) or an interruption that landed AFTER the native launch (CPython waits on the thread's `_started` event
        once it is launched): the thread may already be inside `handle_request`, and a close from here would fail its
        selector registration with `ValueError: Invalid file descriptor: -1`. So the failure path first sets the stop
        event, then closes the socket only when the thread has not begun serving: such a thread, whenever it runs,
        sees the event before its loop (it sets `_serving` before it reads the event, this path sets the event before
        it reads `_serving`) and closes the socket itself. A thread that lives is recorded as started, so a later stop
        waits for it. A second call fails without touching the running thread's socket."""
        if self._started:
            raise RuntimeError(f"the double on {self.url} was already started")
        try:
            self.thread.start()
        except BaseException:
            self.stop_event.set()
            if self._serving.is_set() or self.thread.is_alive():
                self._started = True  # a live thread owns the close; a later stop signals, wakes and joins it
            if not self._serving.is_set():
                self.server.server_close()  # idempotent; the thread, if it ever runs, skips the loop and closes again
            raise
        self._started = True
        return self

    def signal_stop(self) -> bool:
        """Sets the stop event and does nothing else (no I/O, so it never blocks). Returns True when the caller should
        `wake` this double: the first signal of a running loop. A repeated call, or a double without a running loop,
        needs no wake (a connect to a closed port would refuse slowly)."""
        already = self.stop_event.is_set()
        self.stop_event.set()
        return not already and self._started and self.thread.is_alive()

    def wake(self, deadline: float) -> None:
        """Wakes an idle serving loop at once: the loop sleeps in a selector that an event cannot interrupt, so one
        loopback connection to the double's own address makes it return (`verify_request` drops that connection). The
        connect is bounded by `min(WAKE_TIMEOUT_S, time left to the monotonic deadline)` and skipped when no time is
        left, so a saturated accept queue never makes the wakes outlast the shared budget. The serving thread still owns
        the socket close."""
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return  # the loop sees the event on its next pass anyway
        try:
            socket.create_connection(self._address(), timeout=min(WAKE_TIMEOUT_S, remaining)).close()
        except OSError:
            pass  # the loop is gone or busy: its next pass sees the event anyway

    def finish_stop(self, deadline: float) -> None:
        """Waits, until the monotonic `deadline`, for the serving thread; one that outlives it is an error of THIS double
        and names it (the fixture used to scan every thread of the process by name, which made one test fail for
        another test's leftovers). That thread closes the listening socket in its own `finally`, now or later; this
        method closes it only for a double whose thread never started (nobody else would)."""
        if self.signal_stop():  # no-op when already signalled
            self.wake(deadline)
        if not self._started:
            self.server.server_close()
            return
        self.thread.join(timeout=max(0.0, deadline - time.monotonic()))
        if self.thread.is_alive():
            raise RuntimeError(f"the double on {self.url} did not stop within its wait budget")

    def stop(self, timeout: float | None = None) -> None:
        """Stops this double within `timeout` seconds (default `STOP_WAIT_S`)."""
        self.finish_stop(time.monotonic() + (STOP_WAIT_S if timeout is None else timeout))

    @property
    def count(self) -> int:
        with self._lock:
            return len(self.received)


def stop_all(doubles: Sequence[Double], budget_s: float) -> list[str]:
    """Stops every double inside ONE end-to-end budget and returns one message per double that outlived it. Every stop
    event is set before any blocking I/O, then the wakes share the deadline (each connect is bounded by the time left), so
    a stalled double cannot delay the stop of another, and every double is cleaned up even when an earlier one failed."""
    deadline = time.monotonic() + budget_s
    to_wake = [d for d in doubles if d.signal_stop()]
    for d in to_wake:
        d.wake(deadline)
    leaked: list[str] = []
    for d in doubles:
        try:
            d.finish_stop(deadline)
        except RuntimeError as exc:
            leaked.append(str(exc))
    return leaked


def _encode(body: Any) -> bytes:
    if body is None:
        return b""
    if isinstance(body, bytes):
        return body
    if isinstance(body, str):
        return body.encode("utf-8")
    return json.dumps(body).encode("utf-8")


# ---- reply builders (the shapes the tests assume; see the module text) -----------------------------------------------


def openai_reply(
    probs: Mapping[str, float] | None,
    *,
    first: str | None = None,
    content: str | None = None,
    finish: str = "stop",
    refusal: str | None = None,
    usage: bool = True,
) -> dict[str, Any]:
    """Chat Completions answer. `probs` maps a first-token string to its probability; None means no logprobs."""
    message: dict[str, Any] = {
        "role": "assistant",
        "content": content if content is not None else (first or ""),
    }
    if refusal is not None:
        message["refusal"] = refusal
    choice: dict[str, Any] = {"index": 0, "message": message, "finish_reason": finish, "logprobs": None}
    if probs is not None:
        top = [{"token": t, "logprob": math.log(p) if p > 0 else -1e9} for t, p in probs.items()]
        chosen = first if first is not None else max(probs, key=lambda t: probs[t])
        message["content"] = content if content is not None else chosen
        choice["logprobs"] = {
            "content": [{"token": chosen, "logprob": math.log(probs[chosen]), "top_logprobs": top}]
        }
    doc: dict[str, Any] = {"id": "chatcmpl-test", "object": "chat.completion", "choices": [choice]}
    if usage:
        doc["usage"] = {"prompt_tokens": 7, "completion_tokens": 1, "total_tokens": 8}
    return doc


def anthropic_reply(text: str, *, stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "usage": {"input_tokens": 9, "output_tokens": 4},
    }


def gemini_reply(
    text: str,
    *,
    probs: Mapping[str, float] | None = None,
    finish: str = "STOP",
    nested: bool = True,
) -> dict[str, Any]:
    cand: dict[str, Any] = {"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": finish}
    if probs is not None:
        entries = [
            {"token": t, "tokenId": i, "logProbability": math.log(p)}
            for i, (t, p) in enumerate(probs.items())
        ]
        top: Any = [{"candidates": entries}] if nested else entries
        cand["logprobsResult"] = {"topCandidates": top, "chosenCandidates": [entries[0]]}
    return {"candidates": [cand], "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 1}}


STRUCTURED_OK = json.dumps({"choice": "C", "confidence": {"A": 0.05, "B": 0.1, "C": 0.7, "D": 0.15}})
