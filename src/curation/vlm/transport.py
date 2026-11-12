"""The HTTP transport: the only place a key becomes a header (N130).

One `urllib3.PoolManager`. Redirects are never followed (a 3xx is returned as an answer, so no header can reach
another host) and urllib3's own retries are off (every attempt is the client's, counted by the ledger). A failure
raises `TransportError` with the cause cut (`from None`) and the text scrubbed of the key.

**One deadline per request.** urllib3's `Timeout` bounds each socket read, so a server that sends one byte just
before every read timeout keeps a request alive for as long as it likes (P3-1). The pool classes below register the
connection a request uses; a timer started with the request shuts down and closes that connection's socket at
`timeout_s` (`shutdown` wakes a blocked read on Linux, `close` on Windows: tested on Windows, Linux `not_run`), and
the request ends as a `TransportError`. The kind is the phase reached: `connect` when the connection was not yet
open, `read_timeout` once it was (set by the connection itself, never by a timer, so the label does not depend on
which timer fires first). urllib3's own per-read timeout is twice `timeout_s` and only a backstop.

**What the timer cannot reach (R2-1, R2-2).** The socket inside `_new_conn()` (DNS and TCP connect) and the TLS
handshake: `ssl.SSLSocket._create` detaches the raw socket before the handshake, and an `https://` connection is
registered only at `request()`. Those phases are bounded per operation by urllib3's connect timeout, not by the total
deadline. `connect()` therefore checks the deadline when it returns (`_mark_connected`): a deadline that passed
meanwhile ends the request at once, labelled `connect` (no byte was sent), and the connection is closed by urllib3's
own error path.

**A timer owns its connection only while the request holds it (T-012c, N138).** urllib3 puts the connection back into
the pool as soon as the body has been read (inside `resp.read()`), so a timer that fires after the read, in the gap
before `cancel`, used to close a connection that was already pooled (the next request on it failed as `connection`)
or that another request had just taken. The pool classes now hand a connection back through `_hand_back`: under the
watch's lock the watch lets go of it, and a deadline that had already closed its socket leaves the connection closed
cleanly (`HTTPConnection.close`), so it reconnects. `fire` takes the same lock and touches only a connection the
request still holds. `let_go` also records, under that lock, whether the deadline had fired before the hand-back
(`released_clean`): a deadline that fired only after it cut nothing, so the complete answer stands (the call is
counted); one that fired before it may have cut the read, so the request ends as `read_timeout`. Which
timer values a platform can take at all is checked at load (`curation.profile.waits`, N137)."""

from __future__ import annotations

import _socket  # the C base class of `socket.socket`: its `close` ignores the `makefile()` references
import socket
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import urllib3
from urllib3 import exceptions as u3
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

from .errors import TransportError
from .secret import Secret, redact_cut

MAX_RESPONSE_BYTES = (
    16 * 1024 * 1024
)  # safety-bound: a verifier answer is small; a larger body is refused unread
READ_BACKSTOP_FACTOR = (
    2  # safety-bound: urllib3's per-read timeout is this many times the profile `timeout_s`
)


@dataclass(frozen=True, slots=True)
class AuthScheme:
    """How a provider takes the key: header `name`, value `prefix + key`."""

    name: str
    prefix: str


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]  # lower-case names
    body: bytes


_CURRENT = threading.local()  # the deadline watch of the request this thread is sending


class _Deadline:
    """The total-time watch of one request: `fire` shuts the socket of the connection the request uses.

    **One authority for the label (N-1).** The failure kind of an expired request depends on the *phase reached*:
    `connected` is set by the request's own thread when the connection is open (`connect()` returned, or a pooled
    connection that was already open is reused), and by nothing else. A timer never writes it, so which timer fires
    first (the deadline or urllib3's own timeouts) cannot change the label."""

    def __init__(self) -> None:
        self.expired = threading.Event()
        self.conn: Any = None
        self.connected = False
        # Guards `conn` (the connection this request still holds) against `fire` on the timer thread (T-012c, N138)
        self._lock = threading.Lock()
        # Set by `let_go`: the connection went back to the pool before the deadline fired, so the whole answer had been
        # read (urllib3 releases it inside `read()` once the body is complete) and a later `fire` cut nothing
        self.released_clean = False

    def error(self, timeout_s: float) -> TransportError:
        kind = "read_timeout" if self.connected else "connect"
        return TransportError(kind, f"the request took longer than {timeout_s:g} s in total")

    def hold(self, conn: Any) -> None:
        """The request is about to use `conn`: from now on `fire` may shut its socket."""
        with self._lock:
            self.conn = conn

    def let_go(self, conn: Any) -> None:
        """`conn` goes back to the pool: no timer may touch it any more. If the deadline had already shut its socket,
        the connection is closed properly now, so the pool never holds one with a dead descriptor. Whether the deadline
        had fired by then is recorded in `released_clean`, under the same lock `fire` takes, so exactly one of the two
        orders is seen: fired first (the read may have been cut: not clean), or let go first (the answer is complete)."""
        with self._lock:
            fired = self.expired.is_set()
            if self.conn is conn:
                self.conn = None
                self.released_clean = not fired
        if fired:
            conn.close()

    def fire(self) -> None:
        with self._lock:
            self.expired.set()
            self._shut(self.conn)

    @staticmethod
    def _shut(conn: Any) -> None:
        sock = getattr(conn, "sock", None)
        if sock is not None:
            # A blocked read is woken by `shutdown` on Linux (documented, `not_run` here) but NOT on Windows, where
            # only closing the descriptor ends it. `socket.close()` is not enough: http.client reads through
            # `makefile()`, whose reference keeps the descriptor open, so the base class `close` is called (experiment
            # on Windows 11, Python 3.12: shutdown and `socket.close()` left a makefile reader blocked, the base
            # `close` woke it in 0.5 s). Both calls are made, so either platform ends the read at the deadline.
            for end in (lambda: sock.shutdown(socket.SHUT_RDWR), lambda: _socket.socket.close(sock)):
                try:
                    end()
                except OSError:
                    pass  # already closed or never connected: the read ends anyway


def _register(conn: Any) -> None:
    watch: _Deadline | None = getattr(_CURRENT, "watch", None)
    if watch is not None:
        conn.deadline_watch = watch  # read back by `_hand_back` when the pool takes the connection
        watch.hold(conn)
        # `expired` is read before `connected` is written: a request that never sent a byte is a `connect` failure
        # whichever way the connection came about (R2-2)
        if watch.expired.is_set():
            raise TimeoutError("the request deadline passed before the connection was used")
        if getattr(conn, "sock", None) is not None:  # a pooled connection that is already open
            watch.connected = True


def _mark_connected() -> None:
    """Called by `connect()` once the socket is open (and, for TLS, the handshake is done).

    **Write, then read on both sides (R2-1).** `fire` sets `expired` and then reads the connection's `sock`; `connect()`
    has set `sock` and now reads `expired`. Whichever of the two ran second sees the other's write, so a deadline that
    passed while no socket could be reached (DNS, TCP connect, the TLS handshake) is either closed by the timer or
    caught here. Raising before `connected` is set makes the request end at once as `connect`; urllib3's error path
    closes the connection."""
    watch: _Deadline | None = getattr(_CURRENT, "watch", None)
    if watch is not None:
        if watch.expired.is_set():
            raise TimeoutError("the request deadline passed while the connection was being made")
        watch.connected = True


class _WatchedConnection(HTTPConnection):
    def request(self, *args: Any, **kwargs: Any) -> None:
        _register(self)
        super().request(*args, **kwargs)

    def connect(self) -> None:
        super().connect()
        _mark_connected()


class _WatchedTlsConnection(HTTPSConnection):
    def request(self, *args: Any, **kwargs: Any) -> None:
        _register(self)
        super().request(*args, **kwargs)

    def connect(self) -> None:
        super().connect()
        _mark_connected()  # after the handshake, which the timer cannot interrupt (see the module docstring)


def _hand_back(conn: Any) -> None:
    """Called by both pool classes before a connection (or `None`, after an error) goes back into the pool."""
    watch: _Deadline | None = getattr(conn, "deadline_watch", None)
    if watch is not None:
        conn.deadline_watch = None
        watch.let_go(conn)


class _WatchedPool(HTTPConnectionPool):
    ConnectionCls = _WatchedConnection

    def _put_conn(self, conn: Any) -> None:
        _hand_back(conn)
        super()._put_conn(conn)


class _WatchedTlsPool(HTTPSConnectionPool):
    ConnectionCls = _WatchedTlsConnection

    def _put_conn(self, conn: Any) -> None:
        _hand_back(conn)
        super()._put_conn(conn)


class Transport:
    def __init__(
        self,
        *,
        max_connections: int,
        max_response_bytes: int = MAX_RESPONSE_BYTES,
        timer: Callable[..., Any] = threading.Timer,
    ) -> None:
        self._max = max_response_bytes
        self._timer = (
            timer  # a seam for tests: they fire the deadline at a chosen phase instead of racing a clock
        )
        self._pool = urllib3.PoolManager(
            num_pools=max(1, max_connections), maxsize=max(1, max_connections), block=True
        )
        # `pool_classes_by_scheme` is the PoolManager attribute that names the pool class per scheme (N130)
        self._pool.pool_classes_by_scheme = {"http": _WatchedPool, "https": _WatchedTlsPool}

    def post(
        self,
        url: str,
        headers: Mapping[str, str],
        body: bytes,
        *,
        timeout_s: float,
        secret: Secret | None,
        auth: AuthScheme | None,
    ) -> HttpResponse:
        send_headers = dict(headers)
        if secret is not None and auth is not None:
            send_headers[auth.name] = auth.prefix + secret.reveal()
        # urllib3's per-read timeout is only a backstop (should the socket calls in `fire` not wake a read somewhere):
        # it is longer than the deadline, so it can never fire first and the deadline alone decides the label (N-1)
        timeout = urllib3.Timeout(connect=timeout_s, read=timeout_s * READ_BACKSTOP_FACTOR)
        resp: Any = None
        complete = False  # the whole answer was read: only then may the connection be reused
        watch = _Deadline()
        timer = self._timer(timeout_s, watch.fire)
        timer.daemon = True
        failure: TransportError
        _CURRENT.watch = watch
        timer.start()
        try:
            resp = self._pool.request(
                "POST",
                url,
                body=body,
                headers=send_headers,
                timeout=timeout,
                retries=False,
                redirect=False,
                preload_content=False,
            )
            data = resp.read(self._max + 1)
            # A cut-off read can look like the clean end of a body without a length. A deadline that fired only after
            # the connection had gone back to the pool cut nothing: the answer is complete and stands (T-012c, N138)
            if watch.expired.is_set() and not watch.released_clean:
                raise watch.error(timeout_s)
            if len(data) > self._max:
                raise TransportError("response_too_large", f"the answer is larger than {self._max} bytes")
            complete = True
            return HttpResponse(
                status=int(resp.status),
                headers={k.lower(): v for k, v in resp.headers.items()},
                body=data,
            )
        except TransportError as exc:
            failure = exc
        except Exception as exc:
            if watch.expired.is_set():
                failure = watch.error(timeout_s)
            else:
                failure = _transport_error(exc, secret)
        finally:
            _CURRENT.watch = None
            timer.cancel()
            timer.join()
            send_headers = {}  # the only copy of the key header leaves this frame's locals (P4)
            if resp is not None:
                if not complete:
                    resp.close()  # unread bytes would corrupt the next request on this connection
                resp.release_conn()
        # Raised here, outside the `except` blocks, so the error carries no `__context__`: the library's exception
        # and its traceback frames (which hold the request headers, the key among them) are not reachable from it.
        raise failure

    def close(self) -> None:
        self._pool.clear()


def _transport_error(exc: Exception, secret: Secret | None) -> TransportError:
    """Name an exception of the HTTP library by its class; the text is scrubbed whole, then cut (`redact_cut`)."""
    if isinstance(exc, u3.ReadTimeoutError):
        kind = "read_timeout"
    elif isinstance(exc, u3.ConnectTimeoutError | u3.NewConnectionError | u3.MaxRetryError):
        kind = "connect"
    elif isinstance(exc, u3.SSLError):
        kind = "tls"
    elif isinstance(exc, u3.ProtocolError | u3.HTTPError | OSError | ValueError):
        kind = "connection"
    else:  # nothing in urllib3's documented set: still one request's outcome, never an escape from `run()`
        kind = "unexpected"
    return TransportError(kind, redact_cut(f"{type(exc).__name__}: {exc}", secret))
