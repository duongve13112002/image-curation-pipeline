"""The HTTP transport: the only place a key becomes a header (N130).

One `urllib3.PoolManager`. Redirects are never followed (a 3xx is returned as an answer, so no header can reach
another host) and urllib3's own retries are off (every attempt is the client's, counted by the ledger). A failure
raises `TransportError` with the cause cut (`from None`) and the text scrubbed of the key."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import urllib3
from urllib3 import exceptions as u3

from .errors import TransportError
from .secret import Secret, scrub

MAX_RESPONSE_BYTES = (
    16 * 1024 * 1024
)  # safety-bound: a verifier answer is small; a larger body is refused unread
ERROR_TEXT_CHARS = 200  # protocol-bound: how much of an exception text may enter an error message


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


class Transport:
    def __init__(self, *, max_connections: int, max_response_bytes: int = MAX_RESPONSE_BYTES) -> None:
        self._max = max_response_bytes
        self._pool = urllib3.PoolManager(
            num_pools=max(1, max_connections), maxsize=max(1, max_connections), block=True
        )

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
            if len(data) > self._max:
                raise TransportError("response_too_large", f"the answer is larger than {self._max} bytes")
            complete = True
            return HttpResponse(
                status=int(resp.status),
                headers={k.lower(): v for k, v in resp.headers.items()},
                body=data,
            )
        except TransportError:
            raise
        except u3.ReadTimeoutError as exc:
            raise TransportError("read_timeout", _text(exc, secret)) from None
        except (u3.ConnectTimeoutError, u3.NewConnectionError) as exc:
            raise TransportError("connect", _text(exc, secret)) from None
        except u3.SSLError as exc:
            raise TransportError("tls", _text(exc, secret)) from None
        except u3.MaxRetryError as exc:
            raise TransportError("connect", _text(exc, secret)) from None
        except (u3.ProtocolError, u3.HTTPError, OSError, ValueError) as exc:
            raise TransportError("connection", _text(exc, secret)) from None
        finally:
            if resp is not None:
                if not complete:
                    resp.close()  # unread bytes would corrupt the next request on this connection
                resp.release_conn()

    def close(self) -> None:
        self._pool.clear()


def _text(exc: BaseException, secret: Secret | None) -> str:
    return str(scrub(f"{type(exc).__name__}: {exc}", secret))[:ERROR_TEXT_CHARS]
