"""T-P3BATCH3 item 4 (T-TEARDOWN9 noticed gap): a failure while `FakeHub` binds or launches its two loopback servers leaves no
open socket and no serving thread, and never hangs in `shutdown()`. The failures are injected through labelled
patches of `Thread.start` and of the server factory; no real network is touched."""

from __future__ import annotations

import threading
from collections.abc import Callable
from http.server import ThreadingHTTPServer
from typing import Any

import pytest

from fake_hub import FakeHub, Plan

PLAN = Plan(files={})


class Probe:
    """Records every server `FakeHub._make` built and every serving thread it started (labelled recorder)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.servers: list[ThreadingHTTPServer] = []
        self.threads: list[threading.Thread] = []
        real_make = FakeHub._make

        def make(hub: FakeHub, name: str) -> ThreadingHTTPServer:
            server = real_make(hub, name)
            self.servers.append(server)
            return server

        monkeypatch.setattr(FakeHub, "_make", make)

    def patch_start(
        self, monkeypatch: pytest.MonkeyPatch, second: Callable[[threading.Thread], None]
    ) -> None:
        real_start = threading.Thread.start
        starts: list[threading.Thread] = []

        def start(thread: threading.Thread) -> None:
            starts.append(thread)
            try:
                if len(starts) == 2:
                    second(thread)  # the second serving thread: the injected failure
                else:
                    real_start(thread)
            finally:
                if thread.ident is not None:  # it really launched, so the test joins it
                    self.threads.append(thread)

        monkeypatch.setattr(threading.Thread, "start", start)

    def assert_clean(self) -> None:
        assert len(self.servers) == 2
        assert all(s.socket.fileno() == -1 for s in self.servers)  # both listening sockets are closed
        for t in self.threads:
            t.join(5)
            assert not t.is_alive()  # no serving thread is left running


def test_a_thread_that_cannot_start_leaves_no_socket_and_no_serving_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = Probe(monkeypatch)

    def refuse(thread: threading.Thread) -> None:
        raise RuntimeError("can't start new thread (test double)")

    probe.patch_start(monkeypatch, refuse)
    with pytest.raises(RuntimeError, match="can't start new thread"):
        FakeHub(PLAN)
    probe.assert_clean()
    assert len(probe.threads) == 1  # the first server was serving, and was shut down, not abandoned


def test_an_interruption_after_the_native_launch_leaves_no_socket_and_no_serving_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CPython's `Thread.start` waits after the launch, so an interruption can land with the thread already running."""
    probe = Probe(monkeypatch)
    real_start = threading.Thread.start

    def launch_then_interrupt(thread: threading.Thread) -> None:
        real_start(thread)
        raise KeyboardInterrupt

    probe.patch_start(monkeypatch, launch_then_interrupt)
    with pytest.raises(KeyboardInterrupt):
        FakeHub(PLAN)
    probe.assert_clean()
    assert len(probe.threads) == 2  # both serving threads had launched, and both were shut down


def test_a_second_server_that_cannot_bind_closes_the_first(monkeypatch: pytest.MonkeyPatch) -> None:
    probe = Probe(monkeypatch)
    made = FakeHub._make

    def second_fails(hub: FakeHub, name: str) -> Any:
        if name == "cdn":
            raise OSError(98, "Address already in use (test double)")
        return made(hub, name)

    monkeypatch.setattr(FakeHub, "_make", second_fails)
    with pytest.raises(OSError, match="Address already in use"):
        FakeHub(PLAN)
    assert len(probe.servers) == 1 and probe.servers[0].socket.fileno() == -1


def test_a_hub_that_started_normally_still_closes_and_serves() -> None:
    with FakeHub(Plan(files={"/x": b"abc"})) as hub:
        assert hub.hub_port != hub.cdn_port
    assert all(s.socket.fileno() == -1 for s in hub._servers)
