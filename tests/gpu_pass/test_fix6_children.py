"""T-030 Part 1 round 2, fix round after code review 6: the child and evidence findings (R6-4, R6-6, R6-7).

The VRAM probe child is a real CPU process; the sampler process, its stream, the report and the storage writer are
labelled doubles around the real `devices._run`, `UtilizationSampler`, `_stop_sampler` and `write_table`."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest
from probe_fixture import direct_probe_interpreter  # noqa: F401 - module-scoped fixture registration

from curation import timing
from curation.gpu_pass import devices
from curation.gpu_pass import run as run_mod

pytestmark = pytest.mark.usefixtures("direct_probe_interpreter")
SLEEPER = [sys.executable, "-c", "import time; time.sleep(120)"]  # test-only: a CPU child that never answers


def test_r6_4_a_probe_communication_error_ends_the_child_and_keeps_the_cause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[subprocess.Popen[str]] = []
    cause = OSError("injected in communicate")

    class BrokenExchange(subprocess.Popen):  # type: ignore[type-arg]
        """A real child process; only `communicate` is replaced (labelled fault injection)."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            started.append(self)

        def communicate(self, *args: Any, **kwargs: Any) -> Any:
            raise cause

    def fail_read(stream: Any) -> str:
        raise cause

    monkeypatch.setattr(devices, "_read_text", fail_read)
    monkeypatch.setattr(subprocess, "Popen", BrokenExchange)
    try:
        with pytest.raises(OSError, match="injected in communicate") as raised:
            devices._run(SLEEPER, 30.0)
        assert "injected in communicate" in str(raised.value)
        (proc,) = started
        assert proc.poll() is not None  # killed and reaped: an exit code, before the cause propagated
        assert proc.stdout is not None and proc.stdout.closed
        assert proc.stderr is not None and proc.stderr.closed
    finally:
        for proc in started:
            proc.kill()
            proc.wait(30)


def test_r6_4_the_probe_timeout_still_ends_the_child() -> None:
    with pytest.raises(subprocess.TimeoutExpired):
        devices._run(SLEEPER, 0.2)


class EndedProcess:
    """TEST DOUBLE of a sampler process that has exited; its stdout is the given stream double."""

    pid = 4242

    def __init__(self, stdout: Any) -> None:
        self.stdout = stdout

    def poll(self) -> int:
        return 0

    def terminate(self) -> None:
        pass

    def kill(self) -> None:
        pass

    def wait(self, timeout: float | None = None) -> int:
        return 0


class FailingStream:
    """TEST DOUBLE of the sampler's stdout: iterating it raises the given exception."""

    def __init__(self, error: BaseException) -> None:
        self.error, self.closed = error, False

    def __iter__(self) -> Iterator[str]:
        raise self.error

    def close(self) -> None:
        self.closed = True


def _wrapped(terminal: BaseException) -> OSError:
    try:
        try:
            raise terminal
        except BaseException as exc:
            raise OSError("the stream failed") from exc
    except OSError as wrapper:
        return wrapper


@pytest.mark.parametrize("case", ["direct", "hidden"])
def test_r6_7_the_reader_terminal_reaches_the_sampler_owner_after_everything_settled(case: str) -> None:
    terminal = SystemExit(7)
    stream = FailingStream(terminal if case == "direct" else _wrapped(terminal))
    sampler = timing.UtilizationSampler(
        "sampler-double", 1.0, [0], popen=lambda argv: EndedProcess(stream), teardown_timeout_s=0.5
    )
    sampler.start()
    assert sampler._command is not None and sampler._command.wait(
        time.monotonic() + 2, finish_after_error=True
    )
    report = SimpleNamespace(  # TEST DOUBLE of the pass report: the fields the sampler owner writes
        sampler_pid=None, sampler_note="", sampler_alive_pid=None, sampler_reader_alive=False
    )
    with pytest.raises(SystemExit) as raised:
        run_mod._stop_sampler(sampler, report)  # type: ignore[arg-type]
    assert raised.value.code == terminal.code
    assert not sampler.owned and stream.closed  # child, reader and pipe were settled before it was raised
    assert report.sampler_alive_pid is None and not report.sampler_reader_alive
    sampler.stop()  # delivered once: a later stop is a no-op


class Writer:
    """TEST DOUBLE of an atomic writer whose write and abort raise the given exceptions."""

    def __init__(self, write: BaseException, abort: BaseException) -> None:
        self._write, self._abort = write, abort
        self.aborted = False

    def write(self, data: bytes) -> None:
        raise self._write

    def commit(self) -> None:
        raise AssertionError("the write failed: no commit")

    def abort(self) -> None:
        self.aborted = True
        raise self._abort


def test_r6_6_a_terminal_abort_never_replaces_the_terminal_write_failure() -> None:
    first = KeyboardInterrupt("in the write")
    writer = Writer(first, SystemExit(7))
    store = SimpleNamespace(open_writer=lambda key: writer)  # TEST DOUBLE of the storage
    with pytest.raises(KeyboardInterrupt) as raised:
        timing.write_table(store, "timings/r1/t.parquet", pa.table({"a": [1]}))  # type: ignore[arg-type]
    assert raised.value is first and writer.aborted
    assert any("the abort of timings/r1/t.parquet failed: SystemExit: 7" in n for n in first.__notes__)
