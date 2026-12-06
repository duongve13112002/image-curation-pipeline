"""F-048: a dead worker's broken job pipe must not fail queue cleanup."""

import os
import subprocess
import sys
from typing import Any

import pytest

from curation.gpu_pass import stdio
from curation.gpu_pass.stdio import Channel


def test_dead_worker_pipe_cleanup() -> None:
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    channel = Channel()
    channel.writer = os.fdopen(write_fd, "wb")
    with pytest.raises(OSError):
        channel.put(("stop",))
    channel.close()


def test_cleanup_preserves_primary_and_chains_pipe_error() -> None:
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    channel = Channel()
    channel.writer = os.fdopen(write_fd, "wb")
    with pytest.raises(OSError) as caught:
        try:
            channel.put(("stop",))
        finally:
            channel.close()
    assert channel.writer is not None and channel.writer.closed
    assert isinstance(caught.value.__cause__, OSError)


def test_close_failure_during_other_error_preserves_that_error() -> None:
    class Writer:
        closed = False

        def close(self) -> None:
            self.closed = True
            raise OSError("pipe")

    channel = Channel()
    channel.writer = Writer()  # type: ignore[assignment]
    with pytest.raises(ValueError, match="primary") as caught:
        try:
            raise ValueError("primary") from LookupError("original cause")
        finally:
            channel.close()
    assert channel.writer is not None and channel.writer.closed
    assert isinstance(caught.value.__cause__, OSError)
    assert isinstance(caught.value.__cause__.__cause__, LookupError)


def test_bootstrap_failure_attempts_all_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[str] = []

    class Stream:
        def __init__(self, name: str) -> None:
            self.name = name

        def close(self) -> None:
            closed.append(self.name)
            raise OSError(self.name)

    class Proc:
        pid = 123
        returncode = None
        stdin = Stream("stdin")
        stdout = Stream("stdout")

        def kill(self) -> None:
            closed.append("kill")
            raise OSError("kill")

        def wait(self) -> int:
            closed.append("wait")
            return 0

    class Slot:
        record = None

        def adopt(self, process: Any) -> None:
            raise ValueError("adoption") from LookupError("original cause")

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: Proc())
    with pytest.raises(ValueError, match="adoption") as caught:
        stdio.start(None, None, Channel(), Channel(), Slot())  # type: ignore[arg-type]
    assert closed == ["kill", "wait", "stdin", "stdout"]
    assert isinstance(caught.value.__cause__, OSError)
    assert isinstance(caught.value.__cause__.__cause__, LookupError)
    assert any("stdin" in note for note in caught.value.__notes__)
    assert any("stdout" in note for note in caught.value.__notes__)


def test_bootstrap_interrupt_still_closes_all_handles(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[str] = []

    class Stream:
        def __init__(self, name: str) -> None:
            self.name = name

        def close(self) -> None:
            closed.append(self.name)

    class Proc:
        pid = 123
        returncode = None
        stdin = Stream("stdin")
        stdout = Stream("stdout")

        def kill(self) -> None:
            closed.append("kill")
            raise KeyboardInterrupt("cleanup")

        def wait(self) -> int:
            closed.append("wait")
            return 0

    class Slot:
        record = None

        def adopt(self, process: Any) -> None:
            raise ValueError("adoption")

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: Proc())
    with pytest.raises(KeyboardInterrupt, match="cleanup"):
        stdio.start(None, None, Channel(), Channel(), Slot())  # type: ignore[arg-type]
    assert closed == ["kill", "wait", "stdin", "stdout"]
