"""The HTTP transport: the only place a key becomes a header (N130).

One `urllib3.PoolManager`. Redirects are never followed (a 3xx is returned as an answer, so no header can reach
another host) and urllib3's own retries are off (every attempt is the client's, counted by the ledger). A failure
raises `TransportError` with the cause cut (`from None`) and the text scrubbed of the key.

**One deadline per request.** urllib3's `Timeout` bounds each socket read, so a server that sends one byte just
before every read timeout keeps a request alive for as long as it likes (P3-1). The pool classes below register the
connection a request uses; a timer started with the request shuts that connection's socket at `timeout_s`, which
wakes any blocked read on Windows and Linux alike, and the request ends as a `read_timeout` `TransportError`. The
TLS handshake is not covered by the deadline (it runs before the connection can be registered); the per-read
connect timeout still bounds each of its steps."""

from __future__ import annotations

import socket
import threading
from collections.abc import Mapping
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
    """The total-time watch of one request: `fire` shuts the socket of the connection the request uses."""

    def __init__(self) -> None:
        self.expired = threading.Event()
        self.conn: Any = None
        self.connected = False  # was a socket open when the deadline passed (else it passed while connecting)

    def error(self, timeout_s: float) -> TransportError:
        kind = "read_timeout" if self.connected else "connect"
        return TransportError(kind, f"the request took longer than {timeout_s:g} s in total")

    def fire(self) -> None:
        self.expired.set()
        sock = getattr(self.conn, "sock", None)
        self.connected = sock is not None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)  # wakes a blocked read; close() alone does not on Linux
            except OSError:
                pass  # already closed or never connected: the read ends anyway


def _register(conn: Any) -> None:
    watch: _Deadline | None = getattr(_CURRENT, "watch", None)
    if watch is not None:
        watch.conn = conn
        if watch.expired.is_set():
            raise TimeoutError("the request deadline passed before the connection was used")


class _WatchedConnection(HTTPConnection):
    def request(self, *args: Any, **kwargs: Any) -> None:
        _register(self)
        super().request(*args, **kwargs)


class _WatchedTlsConnection(HTTPSConnection):
    def request(self, *args: Any, **kwargs: Any) -> None:
        _register(self)
        super().request(*args, **kwargs)


class _WatchedPool(HTTPConnectionPool):
    ConnectionCls = _WatchedConnection


class _WatchedTlsPool(HTTPSConnectionPool):
    ConnectionCls = _WatchedTlsConnection


class Transport:
    def __init__(self, *, max_connections: int, max_response_bytes: int = MAX_RESPONSE_BYTES) -> None:
        self._max = max_response_bytes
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
        timeout = urllib3.Timeout(connect=timeout_s, read=timeout_s)
        resp: Any = None
        complete = False  # the whole answer was read: only then may the connection be reused
        watch = _Deadline()
        timer = threading.Timer(timeout_s, watch.fire)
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
            if (
                watch.expired.is_set()
            ):  # a cut-off read can look like the clean end of a body without a length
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
