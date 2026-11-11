"""The HTTP transport against the loopback double: where the key goes, redirects, timeouts, size cap."""

from __future__ import annotations

import socket
from collections.abc import Callable, Iterator

import pytest
from doubles import Double, Reply

from curation.vlm import TransportError
from curation.vlm.secret import Secret
from curation.vlm.transport import AuthScheme, HttpResponse, Transport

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
        post(transport, double.url, timeout_s=0.3)
    assert err.value.kind == "read_timeout" and KEY not in str(err.value) and err.value.__cause__ is None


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
