"""The HTTP transport against the loopback double: where the key goes, redirects, timeouts, size cap."""

from __future__ import annotations

import itertools
import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from curation.vlm import TransportError
from curation.vlm.secret import Secret
from curation.vlm.transport import AuthScheme, HttpResponse, Transport
from doubles import Double, Reply

KEY = "sk-DUMMY-transport-0123"


@pytest.fixture
def transport() -> Iterator[Transport]:
    t = Transport(max_connections=2)
    yield t
    t.close()


def post(
    t: Transport,
    url: str,
    *,
    key: str | None = KEY,
    auth: AuthScheme | None = None,
    timeout_s: float = 5.0,
    headers: dict[str, str] | None = None,
    body: bytes = b'{"a":1}',
) -> HttpResponse:
    return t.post(
        url,
        headers or {"content-type": "application/json"},
        body,
        timeout_s=timeout_s,
        secret=Secret(key) if key else None,
        auth=auth if auth is not None else AuthScheme("x-api-key", ""),
    )


def test_vlm_transport_key_is_only_in_the_auth_header(transport: Transport, double: Double) -> None:
    double.script.append(Reply(200, {"ok": True}))
    r = post(transport, double.url + "/v1/messages")
    assert r.status == 200 and r.body == b'{"ok": true}'
    got = double.received[0]
    assert got.headers["x-api-key"] == KEY
    assert KEY not in got.path and KEY.encode() not in got.body
    assert sum(KEY in v for v in got.headers.values()) == 1  # one header, not copied into any other


def test_vlm_transport_bearer_prefix_and_no_key_no_header(transport: Transport, double: Double) -> None:
    double.script.extend([Reply(200, {}), Reply(200, {})])
    post(transport, double.url, auth=AuthScheme("authorization", "Bearer "))
    post(transport, double.url, key=None)
    assert double.received[0].headers["authorization"] == f"Bearer {KEY}"
    assert "x-api-key" not in double.received[1].headers and "authorization" not in double.received[1].headers


def test_vlm_transport_redirect_is_not_followed_and_nothing_reaches_the_target(
    transport: Transport, make_double: Callable[..., Double]
) -> None:
    target = make_double()
    origin = make_double()
    origin.script.append(Reply(307, b"", {"location": target.url + "/steal"}))
    r = post(transport, origin.url + "/v1/x")
    assert r.status == 307 and r.headers["location"].endswith("/steal")
    assert target.count == 0  # the key header never reached the other host


def test_vlm_transport_read_timeout_is_a_named_error_and_does_not_leak_the_key(
    transport: Transport, double: Double
) -> None:
    double.script.append(Reply(hang=True))
    with pytest.raises(TransportError) as err:
        # the timeout is the mechanism under test (nothing else can end a hanging answer); 1 s leaves the loopback
        # connection ample time to be made first, so the deadline is always met while reading
        post(transport, double.url, timeout_s=1.0)
    assert err.value.kind == "read_timeout" and KEY not in str(err.value) and err.value.__cause__ is None


class DripServer:
    """TEST DOUBLE: a loopback socket that answers one request one byte at a time, as slowly as it is allowed to.

    Every byte comes well inside the per-read timeout, so only a deadline over the whole request can end it. The
    answer never completes by itself within a test (it is stopped by `stop`, or after `limit_s`)."""

    def __init__(self, *, drip_headers: bool, interval_s: float = 0.05, limit_s: float = 30.0) -> None:
        self.drip_headers = drip_headers
        self.interval_s = interval_s
        self.limit_s = limit_s
        self.sent = 0
        self.stopped = threading.Event()
        self._listener = socket.socket()
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(1)
        self._thread = threading.Thread(target=self._serve, name="vlm-test-drip", daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._listener.getsockname()[1]}/x"

    def start(self) -> DripServer:
        self._thread.start()
        return self

    def _serve(self) -> None:
        try:
            conn, _ = self._listener.accept()
        except OSError:
            return
        with conn:
            data = b""
            conn.settimeout(5)
            try:
                while b"\r\n\r\n" not in data:
                    data += conn.recv(4096)
                head = b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: 1000000\r\n\r\n"
                deadline = time.monotonic() + self.limit_s
                if not self.drip_headers:
                    conn.sendall(head)
                    head = b""
                for byte in itertools.chain(head, itertools.repeat(ord("x"))):
                    if self.stopped.is_set() or time.monotonic() > deadline:
                        return
                    conn.sendall(bytes([byte]))
                    self.sent += 1
                    self.stopped.wait(self.interval_s)
            except OSError:
                return

    def stop(self) -> None:
        self.stopped.set()
        self._listener.close()
        self._thread.join(timeout=10)


@pytest.fixture
def drip() -> Iterator[Callable[..., DripServer]]:
    made: list[DripServer] = []

    def factory(**kw: Any) -> DripServer:
        server = DripServer(**kw).start()
        made.append(server)
        return server

    yield factory
    for server in made:
        server.stop()
    assert not any(t.name == "vlm-test-drip" and t.is_alive() for t in threading.enumerate())


@pytest.mark.parametrize("drip_headers", [False, True], ids=["body_drip", "header_drip"])
def test_vlm_transport_a_dripping_server_is_bounded_by_the_deadline_over_the_whole_request(
    transport: Transport, drip: Callable[..., DripServer], double: Double, drip_headers: bool
) -> None:
    """P3-1: a byte inside every read timeout kept the request alive for as long as the server liked."""
    server = drip(drip_headers=drip_headers)
    with pytest.raises(TransportError) as err:
        post(
            transport, server.url, timeout_s=1.0
        )  # the server drips for 30 s: only the deadline can end this
    assert err.value.kind == "read_timeout" and "in total" in str(err.value)
    assert (
        not server.stopped.is_set() and server.sent >= 1
    )  # the server was still dripping: the deadline ended it
    assert err.value.__cause__ is None and err.value.__context__ is None
    double.script.append(Reply(200, {"ok": True}))
    assert post(transport, double.url).status == 200  # the pool is usable after a cut-off request


def test_vlm_transport_an_error_holds_no_key_in_its_traceback_frames(
    transport: Transport, double: Double
) -> None:
    """P4: the headers (the key among them) must not stay in a frame local reachable from the raised error."""
    double.script.append(Reply(hang=True))
    with pytest.raises(TransportError) as err:
        post(transport, double.url, timeout_s=1.0)
    tb = err.value.__traceback__
    seen = 0
    while tb is not None:
        frame_file = Path(tb.tb_frame.f_code.co_filename)
        if frame_file.parent.name == "vlm" and frame_file.name == "transport.py":  # the package's own frame
            assert KEY not in repr(tb.tb_frame.f_locals)  # (the test's frames hold the dummy key by design)
            seen += 1
        tb = tb.tb_next
    assert seen >= 1


def test_vlm_transport_connection_refused_and_closed_early(transport: Transport, double: Double) -> None:
    with socket.socket() as s:  # a port nobody listens on: bind, note it, close
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    with pytest.raises(TransportError) as refused:
        post(transport, f"http://127.0.0.1:{free}/x", timeout_s=2)
    assert refused.value.kind == "connect"
    double.script.append(Reply(close_early=True))
    with pytest.raises(TransportError) as early:
        post(transport, double.url)
    assert early.value.kind == "connection"


def test_vlm_transport_answer_over_the_cap_is_refused(double: Double) -> None:
    t = Transport(max_connections=1, max_response_bytes=100)
    try:
        double.script.append(Reply(200, b"x" * 1000))
        with pytest.raises(TransportError) as err:
            post(t, double.url)
        assert err.value.kind == "response_too_large"
        double.script.append(Reply(200, b"y" * 100))
        assert len(post(t, double.url).body) == 100  # at the cap is fine
    finally:
        t.close()


def test_vlm_transport_header_injection_is_refused_without_echoing_the_value(
    transport: Transport, double: Double
) -> None:
    with pytest.raises(TransportError) as err:
        post(transport, double.url, headers={"x-note": f"a\r\nx-evil: {KEY}"})
    assert KEY not in str(err.value)
    assert double.count == 0


def test_vlm_transport_error_statuses_are_returned_not_raised(transport: Transport, double: Double) -> None:
    double.script.extend(
        [Reply(429, {"error": {"message": "slow"}}, {"retry-after": "3"}), Reply(500, b"boom")]
    )
    a = post(transport, double.url)
    b = post(transport, double.url)
    assert (a.status, a.headers["retry-after"], b.status, b.body) == (429, "3", 500, b"boom")
