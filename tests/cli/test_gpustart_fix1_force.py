"""T-GPUSTART fix round 1 (R2-4, D2-5) and code fix round 1 (R1-P2-1): the forced route drains, flushes every output
(the distinct original `sys.__stdout__`/`sys.__stderr__` too), then seals the exit record, then exits. The drain and the
seal end by `cancel.forced_deadline()`; the flush lanes get the later of it and one command clock from now, so a third
press after first stop + C still leaves the buffered output on disk. The exit, the record writer and the streams are
labelled TEST DOUBLES; no process ends here."""

from __future__ import annotations

import io
import sys
import threading
import time
from pathlib import Path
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

    def flush(deadline: float) -> None:
        order.append(("flush", deadline))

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


def test_a_held_flush_ends_one_command_clock_after_an_expired_deadline_and_covers_the_original_streams(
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
    monkeypatch.setattr(main_mod.cancel, "teardown_seconds", lambda: 0.5)  # test-only command clock
    started = time.monotonic()
    try:
        main_mod._flush_outputs(started - 10.0)  # the forced deadline of a late third press: long expired
        took = time.monotonic() - started
        assert 0.4 <= took < 2.0, took  # one command clock from now: bounded, never held by the stream
        assert original_out.flushes >= 1 and original_err.flushes >= 1
    finally:
        release.set()


def test_the_forced_route_flushes_a_redirected_file_after_an_expired_forced_deadline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # R1-P2-1 (code fix round 1): the third press comes long after first stop + C; the buffered outcome line of a
    # redirected run must still be on disk when the route reaches `_exit`
    target = tmp_path / "out.txt"
    handle = target.open("w", encoding="utf-8")

    class SlowFile:
        """TEST DOUBLE of a redirected stdout: a real buffered file whose flush takes 0.2 s."""

        def write(self, text: str) -> int:
            return handle.write(text)

        def flush(self) -> None:
            time.sleep(0.2)
            handle.flush()

    def hard_exit(code: int) -> None:
        raise Exited(code)

    out = SlowFile()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "__stdout__", out)
    monkeypatch.setattr(main_mod.logging, "shutdown", lambda: None)  # the real one closes pytest's handlers
    # TEST DOUBLE: no record file
    monkeypatch.setattr(main_mod, "_publish_exit", lambda *args, **kwargs: None)
    monkeypatch.setattr(main_mod, "_exit", hard_exit)
    body = SimpleNamespace(ended=threading.Event(), error=None, result=0)
    out.write("S2 gpu_pass: done\n")
    try:
        with cancel.scope():
            cancel.bind_teardown(1.0)  # test-only command clock
            cancel.request("test: stop", at=time.monotonic() - 10.0)
            assert cancel.forced_deadline() < time.monotonic()
            with pytest.raises(Exited):
                main_mod._force(cancel.Notices(), lambda: None, body, hard=True)
            on_disk = target.read_text(encoding="utf-8")
    finally:
        handle.close()
    assert "S2 gpu_pass: done" in on_disk
