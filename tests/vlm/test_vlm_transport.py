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
import urllib3.connection as u3_connection

from curation.vlm import TransportError
from curation.vlm import transport as transport_module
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


class ManualDeadline:
    """TEST DOUBLE of `threading.Timer`: it never fires by itself. The test calls `fire()` at the phase it chooses,
    so which of two clocks runs out first can no longer decide the outcome (N-1)."""

    def __init__(self) -> None:
        self.fire: Callable[[], None] | None = None

    def __call__(self, interval: float, function: Callable[[], None]) -> ManualDeadline:
        self.fire = function
        self.daemon = False
        return self

    def start(self) -> None:
        return None

    def cancel(self) -> None:
        return None

    def join(self) -> None:
        return None


def start_post(t: Transport, url: str, **kw: Any) -> tuple[threading.Thread, dict[str, TransportError]]:
    box: dict[str, TransportError] = {}

    def run() -> None:
        try:
            post(t, url, **kw)
        except TransportError as exc:
            box["error"] = exc

    thread = threading.Thread(target=run, name="vlm-test-post", daemon=True)
    thread.start()
    return thread, box


def finish(thread: threading.Thread, box: dict[str, TransportError]) -> TransportError:
    thread.join(timeout=20)
    assert not thread.is_alive(), "the request did not end"
    return box["error"]


def test_vlm_transport_a_deadline_after_the_request_arrived_is_a_read_timeout_whatever_the_timers_do(
    make_double: Callable[..., Double],
) -> None:
    """N-1: the label is the phase reached. The request is known to have reached the server (so the connection was
    open) when the deadline fires: the answer is `read_timeout`, on every run."""
    arrived = threading.Event()

    def hang(r: Any) -> Reply:
        arrived.set()
        return Reply(hang=True)

    manual = ManualDeadline()
    t = Transport(max_connections=1, timer=manual)
    try:
        server = make_double(hang)
        thread, box = start_post(t, server.url, timeout_s=30.0)
        assert arrived.wait(timeout=20)
        assert manual.fire is not None
        manual.fire()
        err = finish(thread, box)
    finally:
        t.close()
    assert err.kind == "read_timeout" and "in total" in str(err) and err.__context__ is None


def test_vlm_transport_a_deadline_while_connecting_is_a_connect_failure_whatever_the_timers_do(
    double: Double, monkeypatch: pytest.MonkeyPatch
) -> None:
    in_connect, release = threading.Event(), threading.Event()

    def blocked_connect(self: Any) -> None:
        in_connect.set()
        release.wait(timeout=20)
        raise OSError("the connection was never made")

    monkeypatch.setattr(transport_module._WatchedConnection, "connect", blocked_connect)
    manual = ManualDeadline()
    t = Transport(max_connections=1, timer=manual)
    try:
        thread, box = start_post(t, double.url, timeout_s=30.0)
        assert in_connect.wait(timeout=20)
        assert manual.fire is not None
        manual.fire()
        release.set()
        err = finish(thread, box)
    finally:
        release.set()
        t.close()
    assert err.kind == "connect" and "in total" in str(err) and double.count == 0


def test_vlm_transport_a_reused_open_connection_counts_as_connected(double: Double) -> None:
    """The second request of a pooled connection never calls `connect()`: it was open when the request began."""
    arrived = threading.Event()
    double.script.append(Reply(200, {"ok": True}))
    manual = ManualDeadline()
    t = Transport(max_connections=1, timer=manual)
    try:
        assert post(t, double.url).status == 200

        def hang(request: Any) -> Reply:
            arrived.set()
            return Reply(hang=True)

        double.default = hang
        thread, box = start_post(t, double.url, timeout_s=30.0)
        assert arrived.wait(timeout=20)
        assert manual.fire is not None
        manual.fire()
        err = finish(thread, box)
    finally:
        t.close()
    assert err.kind == "read_timeout"


class FireInCancel(ManualDeadline):
    """TEST DOUBLE of `threading.Timer` for the check-then-act gap (T-012c item 2): the deadline fires inside
    `cancel()`, which `post` calls after it has read the whole answer and checked `expired`, and before it gives the
    connection back to the pool. That is the real timer's worst case, made certain instead of a race."""

    def cancel(self) -> None:
        assert self.fire is not None
        self.fire()


def test_vlm_transport_a_deadline_after_the_answer_was_read_returns_it_and_leaves_the_pooled_connection_untouched(
    double: Double,
) -> None:
    """The timer fires between the expiry check and its cancel, when urllib3 has already put the connection (which
    delivered a whole answer) back into the pool. The answer is good, so it is returned (the call is counted and paid),
    and the timer must not touch the pooled connection: closed under the pool, it would make the next request on it fail
    as `connection` (`poll` on a closed descriptor)."""
    double.script.extend([Reply(200, {"n": 1}), Reply(200, {"n": 2}), Reply(200, {"n": 3})])
    t = Transport(max_connections=1, timer=FireInCancel())
    try:
        answers = [
            post(t, double.url).body for _ in range(3)
        ]  # each one is late-fired; none may poison the next
    finally:
        t.close()
    assert answers == [b'{"n": 1}', b'{"n": 2}', b'{"n": 3}']
    assert double.count == 3
    # urllib3 had pooled the connection when the timer fired, so the timer must not have touched it: the double's
    # one handler thread per connection saw all three requests (a closed-and-replaced connection would show two)
    assert len({r.thread for r in double.received}) == 1


@pytest.mark.parametrize("fires", ["after the hand-back", "before the hand-back"])
def test_vlm_transport_the_deadline_firing_at_the_hand_back_decides_the_answer_without_a_clock(
    double: Double, monkeypatch: pytest.MonkeyPatch, fires: str
) -> None:
    """The two orders of the race on the hand-back, each made certain by firing at that exact point (no sleep, no
    timer thread). urllib3 hands the connection back inside `read()` once the body is complete.

    After it: the deadline cut nothing, so the answer stands and the connection stays usable (Opus F2).
    Before it: the read may have been cut, so the request ends as `read_timeout`, and the connection is closed cleanly
    so the next request reconnects."""
    manual = ManualDeadline()
    real_hand_back = transport_module._hand_back  # noqa: SLF001

    def hand_back_and_fire(conn: Any) -> None:
        if fires == "before the hand-back":
            assert manual.fire is not None
            manual.fire()
        real_hand_back(conn)
        if fires == "after the hand-back":
            assert manual.fire is not None
            manual.fire()

    monkeypatch.setattr(transport_module, "_hand_back", hand_back_and_fire)
    double.script.extend([Reply(200, {"n": 1}), Reply(200, {"n": 2})])
    t = Transport(max_connections=1, timer=manual)
    try:
        if fires == "after the hand-back":
            first = post(t, double.url)
            assert first.status == 200 and first.body == b'{"n": 1}'
        else:
            with pytest.raises(TransportError) as err:
                post(t, double.url)
            assert err.value.kind == "read_timeout"
        monkeypatch.setattr(transport_module, "_hand_back", real_hand_back)
        again = post(t, double.url)  # the pooled connection is usable (or was closed cleanly and reconnects)
        assert again.status == 200
    finally:
        t.close()
    assert double.count == 2
    if fires == "after the hand-back":
        assert (
            len({r.thread for r in double.received}) == 1
        )  # the same connection served both: it was never closed


class FakeConnection:
    """TEST DOUBLE of a pooled connection: what `_put_conn` and the watch touch, with no socket or handshake."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock: socket.socket | None = sock
        self.deadline_watch: Any = None
        self.closed = False

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize(
    "pool_class", [transport_module._WatchedPool, transport_module._WatchedTlsPool], ids=["http", "https"]
)
def test_vlm_transport_both_pool_classes_let_the_watch_go_when_they_take_a_connection_back(
    pool_class: Any,
) -> None:
    """Opus F4: the plain and the TLS pool each override `_put_conn`; a mutant that drops one override left the TLS
    connection to a late timer and no test noticed. Each class must let the watch go before pooling the connection."""
    a, b = socket.socketpair()
    pool = pool_class("localhost", port=1, maxsize=1)  # nothing connects: the pool is only a queue here
    try:
        pool._get_conn()  # noqa: SLF001 - takes the pool's one slot, so the put below is a real return
        conn = FakeConnection(a)
        watch = transport_module._Deadline()  # noqa: SLF001
        conn.deadline_watch = watch
        watch.hold(conn)
        pool._put_conn(conn)  # noqa: SLF001
        assert conn.deadline_watch is None and watch.conn is None and watch.released_clean
        watch.fire()  # a late timer
        assert a.fileno() != -1 and not conn.closed  # the pooled connection was not touched
    finally:
        pool.close()
        a.close()
        b.close()


def test_vlm_transport_a_timer_touches_a_connection_only_while_the_request_holds_it() -> None:
    """The ownership rule behind the test above, at the unit level: after `let_go` a fired deadline leaves the socket
    alone (another request may be using the pooled connection); a deadline that fired first leaves a socket that
    `let_go` turns into a properly closed connection, and says so (`released_clean`)."""

    class Conn:
        def __init__(self, sock: socket.socket) -> None:
            self.sock: socket.socket | None = sock
            self.closed = False

        def close(self) -> None:
            self.closed = True
            self.sock = None

    a, b = socket.socketpair()
    c, d = socket.socketpair()
    try:
        released = Conn(a)
        watch = transport_module._Deadline()  # noqa: SLF001
        watch.hold(released)
        watch.let_go(released)
        assert watch.released_clean  # let go before any deadline: the whole answer was read
        watch.fire()  # a late timer: the connection is not this request's any more
        assert watch.expired.is_set() and a.fileno() != -1 and not released.closed
        assert watch.released_clean  # a later fire does not rewrite what happened at the hand-back

        held = Conn(c)
        other = transport_module._Deadline()  # noqa: SLF001
        other.hold(held)
        other.fire()  # the deadline passed while the request still held the connection
        assert c.fileno() == -1 and not held.closed
        other.let_go(held)  # handing it back finishes the close, so the pool never keeps a dead descriptor
        assert held.closed and held.sock is None
        assert not other.released_clean  # the deadline came first: the read may have been cut
    finally:
        for s in (a, b, c, d):
            s.close()


def test_vlm_transport_firing_the_deadline_never_rewrites_the_phase_reached() -> None:
    """N-1: `fire` used to set `connected` from the socket it found. When urllib3 had already dropped the socket
    (its own read timeout first) that wrote `connected = False` and a read was labelled `connect`."""
    watch = transport_module._Deadline()  # noqa: SLF001
    watch.conn = type("DroppedConnection", (), {"sock": None})()  # urllib3 already dropped the socket
    watch.connected = True  # the phase the request reached: it was connected and waiting for the answer
    watch.fire()
    assert watch.expired.is_set() and watch.connected is True
    assert watch.error(1.0).kind == "read_timeout"
    early = transport_module._Deadline()  # noqa: SLF001
    early.fire()  # fired before any connection: nothing to shut, and the phase stays "not connected"
    assert early.error(1.0).kind == "connect"


def test_vlm_transport_a_deadline_that_passes_inside_a_plain_http_connect_ends_the_request_at_once(
    double: Double, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2-1: the deadline fires inside `_new_conn()`, when `fire` finds no socket to close. The connect then
    succeeds; the request must not go on (before the fix it reached the server and ended after the backstop,
    2 x `timeout_s`, as `read_timeout`). It ends at once as `connect` and the server never sees it."""
    double.script.append(Reply(hang=True))
    manual = ManualDeadline()
    real = u3_connection.HTTPConnection._new_conn  # noqa: SLF001

    def new_conn(self: Any) -> Any:
        sock = real(self)
        assert manual.fire is not None
        manual.fire()  # the deadline passes while the connect is still in progress
        return sock

    monkeypatch.setattr(u3_connection.HTTPConnection, "_new_conn", new_conn)
    t = Transport(max_connections=1, timer=manual)
    try:
        thread, box = start_post(
            t, double.url, timeout_s=30.0
        )  # a long deadline: only the check can end it early
        err = finish(thread, box)  # asserts the request ended (its join did not time out)
    finally:
        t.close()
    # No wall-clock bound: what the check guarantees is the label and that nothing reached the server. Had the
    # request gone on, it would have hit the hanging double (the server count would be 1) and the label would be
    # `read_timeout`, so these two lines fail without the check on any machine, fast or slow.
    assert err.kind == "connect" and "in total" in str(err)
    assert double.count == 0  # not a byte left the client


def test_vlm_transport_a_deadline_that_passed_before_the_connection_was_used_is_a_connect_failure() -> None:
    """R2-2: no byte was sent, so the label is `connect` whether the connection was just made (`_mark_connected`,
    which a TLS handshake reaches too) or was already open in the pool (`_register`). Neither may set `connected`
    once `expired` is set. No TLS double is needed: both functions are called under a watch that has expired."""

    class OpenConnection:
        sock = object()  # a pooled connection that is already open

    for step in (transport_module._mark_connected, lambda: transport_module._register(OpenConnection())):  # noqa: SLF001
        watch = transport_module._Deadline()  # noqa: SLF001
        watch.fire()
        transport_module._CURRENT.watch = watch  # noqa: SLF001
        try:
            with pytest.raises(TimeoutError):
                step()
        finally:
            transport_module._CURRENT.watch = None  # noqa: SLF001
        assert watch.connected is False and watch.error(1.0).kind == "connect"


def test_vlm_transport_when_the_library_timeout_comes_first_the_label_is_still_read_timeout(
    double: Double,
) -> None:
    """With the deadline timer never firing, urllib3's own (backstop) read timeout ends the request; its label is
    the same, so the kind never depends on which of the two clocks was first."""
    double.script.append(Reply(hang=True))
    t = Transport(max_connections=1, timer=ManualDeadline())
    try:
        thread, box = start_post(t, double.url, timeout_s=0.5)
        err = finish(thread, box)
    finally:
        t.close()
    assert err.kind == "read_timeout" and KEY not in str(err)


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
