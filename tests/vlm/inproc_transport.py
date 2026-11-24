"""A LABELLED TEST DOUBLE of `curation.vlm.transport.Transport` that answers in process (no socket is bound or
connected): every `post` becomes a `doubles.Received` handed to a `doubles.Reply` handler, so the handlers of the
loopback double serve here unchanged. `install` makes every client built afterwards (also one a stage builds and owns)
use it, by patching the name `VlmClient.__init__` resolves. Never live evidence of a model or a provider."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

import pytest

import curation.vlm.client as client_mod
from curation.vlm.transport import HttpResponse
from doubles import Received, Reply

URL = "http://127.0.0.1:9"  # a profile value only: nothing connects to it


class InProcess:
    url = URL

    def __init__(self, handler: Callable[[Received], Reply]) -> None:
        self.handler = handler
        self.received: list[Received] = []
        self.closes = 0
        self._lock = threading.Lock()

    @property
    def count(self) -> int:
        with self._lock:
            return len(self.received)

    def post(
        self, url: str, headers: Mapping[str, str], body: bytes, *, timeout_s: float, secret: Any, auth: Any
    ) -> HttpResponse:
        rec = Received("POST", urlsplit(url).path, dict(headers), body, threading.get_ident())
        with self._lock:
            self.received.append(rec)
        reply = self.handler(rec)
        data = reply.body
        if isinstance(data, (dict, list)):
            data = json.dumps(data).encode("utf-8")
        elif isinstance(data, str):
            data = data.encode("utf-8")
        elif data is None:
            data = b""
        return HttpResponse(reply.status, {"content-type": "application/json", **reply.headers}, data)

    def close(self) -> None:
        with self._lock:
            self.closes += 1


def install(monkeypatch: pytest.MonkeyPatch, handler: Callable[[Received], Reply]) -> InProcess:
    double = InProcess(handler)
    monkeypatch.setattr(client_mod, "Transport", lambda **_: double)
    return double
