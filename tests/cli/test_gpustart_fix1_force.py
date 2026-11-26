"""T-GPUSTART fix round 1 (R2-4, D2-5): the forced route drains, flushes every output (the distinct original
`sys.__stdout__`/`sys.__stderr__` too), then seals the exit record, then exits, all inside `cancel.forced_deadline()`.
The exit, the record writer and the streams are labelled TEST DOUBLES; no process ends here."""

from __future__ import annotations

import io
import sys
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

import curation.cli  # noqa: F401  (loads `curation.cli.main`, the module)
from curation import cancel

main_mod: Any = sys.modules["curation.cli.main"]


class Stream(io.StringIO):
    """TEST DOUBLE of a buffered stream that counts its flushes."""

    def __init__(self) -> None:
        super().__init__()
        self.flushes = 0

    def flush(self) -> None:
        self.flushes += 1
        super().flush()


class Exited(BaseException):
    """TEST DOUBLE of `os._exit`: leaves the route without ending the test process."""


def test_the_forced_route_flushes_before_it_seals_the_exit_record_and_never_past_the_forced_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order: list[tuple[str, float]] = []

    def flush(deadline: float, **kwargs: Any) -> None:
        order.append(("flush", deadline if kwargs.get("forced") else float("inf")))

    def publish(*args: Any, deadline: float, **kwargs: Any) -> None:
        order.append(("publish", deadline))

    def hard_exit(code: int) -> None:
        raise Exited(code)

    monkeypatch.setattr(main_mod, "_flush_outputs", flush)
    monkeypatch.setattr(main_mod, "_publish_exit", publish)
    monkeypatch.setattr(main_mod, "_exit", hard_exit)
    body = SimpleNamespace(ended=threading.Event(), error=None, result=0)
    with cancel.scope():
        cancel.bind_teardown(0.5)  # test-only command clock
        cancel.request("test: stop")
        forced = cancel.forced_deadline()
        with pytest.raises(Exited):
            main_mod._force(cancel.Notices(), lambda: None, body, hard=True)
    assert [step for step, _ in order] == ["flush", "publish"], order
    assert all(at <= forced + 1e-6 for _, at in order), (order, forced)


def test_a_forced_flush_ends_by_its_deadline_and_covers_the_original_streams(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()

    class Blocked(Stream):
        def flush(self) -> None:
            release.wait(30)  # test-only: the stream does not answer

    original_out, original_err = Stream(), Stream()
    monkeypatch.setattr(sys, "stdout", Blocked())
    monkeypatch.setattr(sys, "stderr", Stream())
    monkeypatch.setattr(sys, "__stdout__", original_out)
    monkeypatch.setattr(sys, "__stderr__", original_err)
    monkeypatch.setattr(main_mod.logging, "shutdown", lambda: None)  # the real one closes pytest's handlers
    monkeypatch.setattr(main_mod.cancel, "teardown_seconds", lambda: 5.0)  # test-only command clock
    started = time.monotonic()
    try:
        main_mod._flush_outputs(started + 0.2, forced=True)
        assert time.monotonic() - started < 2.0  # the forced deadline, never now + the command clock
        assert original_out.flushes >= 1 and original_err.flushes >= 1
    finally:
        release.set()
