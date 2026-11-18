"""TEST-ONLY double of the Hugging Face hub and its CDN: two loopback HTTP servers in threads (never the real network).

The hub answers `GET /<repo>/resolve/<revision>/<file>` like the real one: either with the bytes, or (`redirect=True`)
with a 302 to the CDN server, whose URL carries a signed-looking query that must not reach a log. It supports `Range`,
a required bearer token, injected failures (a status for the first N requests, a cut connection, a server that ignores
`Range`, altered bytes, a wrong announced length) and a delay per request, and it records every request (path, headers)
so a test can assert what was asked, by whom and how often.

Platform note (Linux and Python 3.11): `127.0.0.1` with port 0 (the OS picks a free port) works the same on both; the
servers are daemon threads and `close()` shuts them down, so a failing test leaves nothing listening."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

LAUNCH_WAIT_S = (
    2.0  # test-only: how long `close` waits for a launched serving thread to start before it gives up on it
)


@dataclass(frozen=True)
class Seen:
    server: str  # "hub" or "cdn"
    path: str
    authorization: str | None
    range: str | None


@dataclass
class Plan:
    """What the double does; every field is test input."""

    files: dict[str, bytes]  # URL path on the hub (or on the CDN) -> bytes
    redirect: bool = False  # hub answers 302 to the CDN
    token: str | None = None  # the hub (not the CDN) answers 401 without `Authorization: Bearer <token>`
    fail_status: int = 0  # answer this status ...
    fail_first: int = 0  # ... to the first N requests of each path
    cut_first: int | None = (
        None  # the first response of each path sends only this many body bytes, then closes
    )
    ignore_range: bool = False
    altered: dict[str, bytes] = field(
        default_factory=dict
    )  # path -> bytes sent instead (same or other length)
    announce: int | None = None  # a Content-Length that is not the truth
    delay_s: float = 0.0  # pause before the body of every request
    loop: bool = False  # the hub redirects to itself, forever
    # A transfer that stalls on a gate instead of on a clock: the first response of each path (`hold_nth` selects which
    # response of the path) sends this many body bytes, sets `held`, then waits for the test to set `gate` before it
    # sends the rest. No test depends on how fast the machine is; only on the order of these events.
    hold_after: int | None = None
    hold_nth: int = 1
    hold_timeout_s: float = (
        120.0  # a safety net so a failing test cannot leave a server thread blocked for ever
    )
    gate: threading.Event = field(default_factory=threading.Event)
    held: threading.Event = field(default_factory=threading.Event)


class FakeHub:
    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self.seen: list[Seen] = []
        self._counts: dict[str, int] = {}
        self._lock = threading.Lock()
        self._active = 0
        self.max_active = 0
        self._servers: list[ThreadingHTTPServer] = []
        # one event per launched serving thread, set by the thread as its first action: `close` tells a thread that
        # runs (it must be shut down) from one that never ran (`shutdown()` would wait for ever)
        self._serving: list[threading.Event] = []
        try:  # a failure while binding or launching (T-P3BATCH3 item 4) must leave no socket and no thread behind
            for name in ("hub", "cdn"):
                self._servers.append(self._make(name))
            self.hub_port = self._servers[0].server_address[1]
            self.cdn_port = self._servers[1].server_address[1]
            for server in self._servers:
                self._launch(server)
        except BaseException:
            self.close()
            raise

    def _launch(self, server: ThreadingHTTPServer) -> None:
        serving = threading.Event()
        self._serving.append(
            serving
        )  # recorded before `start`: an interruption inside it is still seen by `close`

        def serve() -> None:
            serving.set()
            server.serve_forever()

        threading.Thread(target=serve, daemon=True).start()

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self.hub_port}"

    def count(self, server: str | None = None) -> int:
        with self._lock:
            return sum(1 for s in self.seen if server in (None, s.server))

    def requests(self, server: str) -> list[Seen]:
        with self._lock:
            return [s for s in self.seen if s.server == server]

    def close(self) -> None:
        for i, server in enumerate(self._servers):
            # a server whose thread never ran (launch failed) is only closed; `shutdown()` would wait for ever
            if i < len(self._serving) and self._serving[i].wait(LAUNCH_WAIT_S):
                server.shutdown()
            server.server_close()

    def __enter__(self) -> FakeHub:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _make(self, name: str) -> ThreadingHTTPServer:
        hub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - the base class signature
                return

            def do_GET(self) -> None:  # noqa: N802 - the base class hook
                hub._handle(self, name)

        return ThreadingHTTPServer(("127.0.0.1", 0), Handler)

    def _handle(self, h: BaseHTTPRequestHandler, name: str) -> None:
        path = urlsplit(h.path).path
        auth, rng = h.headers.get("Authorization"), h.headers.get("Range")
        with self._lock:
            self.seen.append(Seen(name, h.path, auth, rng))
            nth = self._counts[path] = self._counts.get(path, 0) + 1
            self._active += 1
            self.max_active = max(self.max_active, self._active)
        try:
            self._respond(h, name, path, auth, rng, nth)
        finally:
            with self._lock:
                self._active -= 1

    def _respond(
        self, h: BaseHTTPRequestHandler, name: str, path: str, auth: str | None, rng: str | None, nth: int
    ) -> None:
        plan = self.plan
        if plan.loop and name == "hub":
            self._send(h, 302, {"Location": f"http://127.0.0.1:{self.hub_port}{path}"}, b"")
            return
        if plan.fail_status and nth <= plan.fail_first:
            self._send(h, plan.fail_status, {}, b"")
            return
        if name == "hub" and plan.token is not None and auth != f"Bearer {plan.token}":
            self._send(h, 401, {}, b"unauthorized")
            return
        if name == "hub" and plan.redirect:
            if path not in plan.files:
                self._send(h, 404, {}, b"")
                return
            where = f"http://127.0.0.1:{self.cdn_port}/blob{path}?X-Signature=signed-secret-value"
            self._send(h, 302, {"Location": where}, b"")
            return
        key = path.removeprefix("/blob") if name == "cdn" else path
        data = plan.altered.get(key, plan.files.get(key))
        if data is None:
            self._send(h, 404, {}, b"")
            return
        start = 0
        status = 200
        if rng and not plan.ignore_range and rng.startswith("bytes=") and rng.endswith("-"):
            start = int(rng[6:-1])
            if start >= len(data):
                self._send(h, 416, {"Content-Range": f"bytes */{len(data)}"}, b"")
                return
            status = 206
        body = data[start:]
        headers = {"Content-Length": str(plan.announce if plan.announce is not None else len(body))}
        if status == 206:
            headers["Content-Range"] = f"bytes {start}-{len(data) - 1}/{len(data)}"
        if plan.delay_s:
            time.sleep(plan.delay_s)
        if plan.cut_first is not None and nth == 1:
            self._send(h, status, headers, body[: plan.cut_first], close=True)
            return
        if plan.hold_after is not None and nth == plan.hold_nth:
            self._send_held(h, status, headers, body, plan)
            return
        self._send(h, status, headers, body)

    @staticmethod
    def _send_held(
        h: BaseHTTPRequestHandler, status: int, headers: dict[str, str], body: bytes, plan: Plan
    ) -> None:
        assert plan.hold_after is not None
        h.send_response(status)
        for key, value in headers.items():
            h.send_header(key, value)
        h.end_headers()
        try:
            h.wfile.write(body[: plan.hold_after])
            h.wfile.flush()
            plan.held.set()
            plan.gate.wait(plan.hold_timeout_s)
            h.wfile.write(body[plan.hold_after :])
            h.wfile.flush()
        except OSError:  # the client was killed or gave up: nothing more to send
            h.close_connection = True

    @staticmethod
    def _send(
        h: BaseHTTPRequestHandler, status: int, headers: dict[str, str], body: bytes, close: bool = False
    ) -> None:
        h.send_response(status)
        if "Content-Length" not in headers:
            headers = {**headers, "Content-Length": str(len(body))}
        for key, value in headers.items():
            h.send_header(key, value)
        if close:
            h.send_header("Connection", "close")
        h.end_headers()
        try:
            h.wfile.write(body)
            h.wfile.flush()
        except OSError:
            pass
        if close:
            h.close_connection = True
