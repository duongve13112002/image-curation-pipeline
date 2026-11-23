"""T-030 Part 1 round 2, fix round after code review 7: the child, precedence and record findings (R7-2 to R7-5).

The VRAM probe children are real CPU processes (only the named method of `subprocess.Popen` is replaced: labelled
fault injection); the sampler process, its stream and the pass report are labelled doubles around the real
`devices._run`, `NvidiaSmiProbe`, `check_vram_returned`, `UtilizationSampler`, `_stop_sampler`, `ProcessEnd`, `rank`
and `Body`."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from concurrent.futures import Future, InvalidStateError
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from probe_fixture import direct_probe_interpreter  # noqa: F401 - module-scoped fixture registration

from curation import cancel, teardown, timing
from curation.decode import pool
from curation.gpu_pass import devices, errors
from curation.gpu_pass import run as run_mod
from curation.teardown import Body, first_terminal

REAL_POPEN = subprocess.Popen
pytestmark = pytest.mark.usefixtures("direct_probe_interpreter")
SLEEPER = [sys.executable, "-c", "import time; time.sleep(120)"]  # test-only: a CPU child that never answers
WAIT_S = 60.0  # test-only: the bound of every wait of a test


@pytest.fixture(autouse=True)
def _no_owned_probe() -> Iterator[None]:
    yield
    # the list is absent on the base commit: each test then fails on its own assertion
    getattr(devices, "_owned", []).clear()


def _end_for_real(started: list[Any]) -> None:
    """Test cleanup: end every scratch child by its original handle (never by name) and settle its readers."""
    for proc in started:
        REAL_POPEN.kill(proc)
        REAL_POPEN.wait(proc, timeout=WAIT_S)
        for name in ("stdout_thread", "stderr_thread"):  # the reader threads of a win32 `communicate`
            reader = getattr(proc, name, None)
            if reader is not None:
                reader.join(WAIT_S)
                assert not reader.is_alive()
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()


def _fault_popen(started: list[Any], **faults: Any) -> type:
    """A real child process (always the sleeper); only the methods named in `faults` are replaced."""

    class FaultPopen(REAL_POPEN):  # type: ignore[type-arg]
        def __init__(self, argv: Any, **kwargs: Any) -> None:
            super().__init__(SLEEPER, **kwargs)
            started.append(self)

    for name, fault in faults.items():
        setattr(FaultPopen, name, fault)
    return FaultPopen


def _raising(error: BaseException) -> Any:
    def method(self: Any, *args: Any, **kwargs: Any) -> Any:
        raise error

    return method


# ---- R7-2: the probe settlement -------------------------------------------------------------------------------------
def test_r7_2_a_probe_that_survives_its_kill_never_stalls_the_caller_behind_a_pipe_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real `communicate` times out (on win32 with both reader threads started), the kill fails, the reap
    bound passes: the caller returns at the bound with the PID named, and no pipe is closed under a live child."""
    started: list[Any] = []
    fault = _fault_popen(started, kill=_raising(PermissionError("probe kill refused")))
    monkeypatch.setattr(subprocess, "Popen", fault)
    body = Body("r7-2-probe", lambda: devices._run(SLEEPER, 0.15))
    try:
        body.start()
        # ca9023a: the body sat in `stream.close()` behind the blocked reader until the child was killed by hand
        ended_at_the_bound = body.ended.wait(10.0)
        (proc,) = started
        alive_then = proc.poll() is None
        owned = devices.unsettled()
        phases = {phase for end in owned for _, _, phase in end.streams}
    finally:
        _end_for_real(started)
    assert body.ended.wait(WAIT_S)
    assert ended_at_the_bound and alive_then
    assert isinstance(body.error, subprocess.TimeoutExpired)
    notes = " ".join(body.error.__notes__)
    assert f"VRAM probe pid {proc.pid}" in notes
    assert ("signal pending" in notes or "probe kill refused" in notes) and "exit unknown" in notes
    assert len(owned) == 1 and owned[0].pid == proc.pid and owned[0].code is None
    assert phases == {"reading"}  # no pipe close was started under a child not seen to exit
    # the next probe attempts settle the owned one, now that the child has exited (killed by the test)
    deadline = time.monotonic() + WAIT_S
    while devices.unsettled():
        assert time.monotonic() < deadline, "the owned probe was never settled"
        time.sleep(0.005)
    assert devices.unsettled() == [] and owned[0].code is None


def test_r7_2_the_vram_report_names_the_probe_not_seen_to_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[Any] = []
    fault = _fault_popen(
        started,
        kill=_raising(PermissionError("probe kill refused")),
    )
    monkeypatch.setattr(subprocess, "Popen", fault)
    monkeypatch.setattr(devices, "_read_text", _raising(OSError("probe pipe failed")))
    report = SimpleNamespace(after=None, vram_error="")  # TEST DOUBLE of the pass report
    try:
        with pytest.raises(errors.DeviceUnavailable) as caught:
            run_mod.check_vram_returned(
                report,  # type: ignore[arg-type]
                devices.NvidiaSmiProbe(0.12, executable=sys.executable),
                {},
                0,
            )
        (proc,) = started
        assert proc.poll() is None  # the real child is alive: the report must say so
    finally:
        _end_for_real(started)
    assert report.vram_error.startswith("nvidia-smi could not run: OSError; ")  # ca9023a: ended here
    assert f"VRAM probe pid {proc.pid}" in report.vram_error
    assert "PermissionError: probe kill refused" in report.vram_error
    assert str(proc.pid) in str(caught.value)


def test_r7_2_a_terminal_in_the_reap_is_ranked_and_never_dropped_behind_the_kill_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[Any] = []
    terminal = KeyboardInterrupt("probe reap interrupted")
    fault = _fault_popen(
        started,
        kill=_raising(PermissionError("probe kill refused")),
        wait=_raising(terminal),
    )
    monkeypatch.setattr(subprocess, "Popen", fault)
    monkeypatch.setattr(devices, "_read_text", _raising(OSError("probe pipe failed")))
    try:
        with pytest.raises(KeyboardInterrupt) as raised:  # ca9023a: the OSError, the interrupt dropped
            devices._run(SLEEPER, 0.15)
        (proc,) = started
    finally:
        _end_for_real(started)
    assert type(raised.value) is KeyboardInterrupt and "probe reap interrupted" in str(raised.value)
    notes = " ".join(raised.value.__notes__)
    assert "probe pipe failed" in notes
    assert "PermissionError: probe kill refused" in notes
    assert f"VRAM probe pid {proc.pid}" in notes


class HeldPipe:
    """TEST DOUBLE of a pipe end whose close waits behind a blocked reader until the test releases it."""

    def __init__(self) -> None:
        self.release, self.closed = threading.Event(), False

    def close(self) -> None:
        assert self.release.wait(WAIT_S)
        self.closed = True


class ExitedProcess:
    """TEST DOUBLE of a child that exits on its kill."""

    pid = 4242

    def __init__(self, kill_error: BaseException | None = None) -> None:
        self.kill_error = kill_error
        self.code: int | None = None

    def kill(self) -> None:
        self.code = 0
        if self.kill_error is not None:
            raise self.kill_error

    def wait(self, timeout: float | None = None) -> int | None:
        return self.code

    def poll(self) -> int | None:
        return self.code


def test_r7_2_premortem_a_close_behind_a_blocked_reader_is_bounded_after_a_confirmed_exit() -> None:
    """The next interleaving: the exit is confirmed, a reader still holds the pipe (a grandchild kept the write
    end). The close runs under its own bound; the record stays unsettled and a later attempt reads it."""
    pipe = HeldPipe()
    end = teardown.ProcessEnd(ExitedProcess(), (None, pipe))
    try:
        assert end.attempt(0.05) == []
        assert end.code == 0 and not end.settled and not pipe.closed
        first = end.closing
        assert end.attempt(0.0) == [] and end.closing is first  # no second close while the first is pending
    finally:
        pipe.release.set()
    assert first is not None and first.ended.wait(WAIT_S)
    assert end.attempt(0.0) == [] and end.settled and pipe.closed


def test_r7_2_a_close_error_keeps_the_pipes_owned_and_a_later_attempt_closes_again() -> None:
    class FailsOnce:
        """TEST DOUBLE of a pipe end whose first close raises."""

        closes = 0

        def close(self) -> None:
            self.closes += 1
            if self.closes == 1:
                raise SystemExit(7)

    pipe = FailsOnce()
    end = teardown.ProcessEnd(ExitedProcess(), (pipe,))
    (error,) = end.attempt(WAIT_S)
    assert isinstance(error, SystemExit) and not end.settled  # returned for `rank`, the pipe still owned
    assert end.attempt(WAIT_S) == [] and end.settled and pipe.closes == 2


def test_r7_2_a_kill_error_is_moot_once_the_exit_is_confirmed_unless_it_is_terminal() -> None:
    assert teardown.ProcessEnd(ExitedProcess(OSError("already gone"))).attempt(WAIT_S) == []
    terminal = KeyboardInterrupt("in the kill")
    assert teardown.ProcessEnd(ExitedProcess(terminal)).attempt(WAIT_S) == [terminal]


# ---- R7-3: the precedence rule --------------------------------------------------------------------------------------
def test_r7_3_a_hidden_cooperative_marker_never_outranks_a_genuine_interrupt_in_the_same_chain() -> None:
    marker = cancel.Cancelled("cooperative marker")
    actual = KeyboardInterrupt("terminal cleanup")
    try:
        try:
            try:
                raise marker
            except cancel.Cancelled:
                raise actual  # noqa: B904 - the implicit context is the case
        except KeyboardInterrupt:
            raise OSError("wrapper")  # noqa: B904
    except OSError as operation:
        assert first_terminal(operation) is actual  # ca9023a: the deeper marker
        assert teardown.terminal_in(operation) is actual  # the walk every other site uses
    assert any("hidden by: OSError: wrapper" in note for note in actual.__notes__)


KINDS = ("ordinary", "marker", "genuine")
# one generated exception graph: per node its kind and the indexes (into the older nodes, or -1) of its context and
# cause; a higher index is a younger exception, so the oldest genuine terminal is the lowest genuine index reachable
NODES = st.lists(
    st.tuples(st.sampled_from(KINDS), st.integers(-1, 6), st.integers(-1, 6)), min_size=1, max_size=7
)


def _build(spec: list[tuple[str, int, int]]) -> list[BaseException]:
    made: list[BaseException] = []
    for i, (kind, context, cause) in enumerate(spec):
        exc: BaseException
        if kind == "ordinary":
            exc = RuntimeError(f"n{i}")
        elif kind == "marker":
            exc = cancel.Cancelled(f"n{i}")
        else:
            exc = KeyboardInterrupt(f"n{i}") if i % 2 else SystemExit(i)
        if 0 <= context < i:
            exc.__context__ = made[context]
        if 0 <= cause < i:
            exc.__cause__ = made[cause]
        made.append(exc)
    return made


def _reachable(root: BaseException, barred: list[BaseException]) -> list[BaseException]:
    """Reference model: everything below `root` over both links, never through a barred exception."""
    out: list[BaseException] = []
    todo = [root]
    while todo:
        node = todo.pop()
        for link in (node.__context__, node.__cause__):
            if link is None or any(link is b for b in barred) or any(link is o for o in out) or link is root:
                continue
            out.append(link)
            todo.append(link)
    return out


@given(spec=NODES, later_at=st.integers(-1, 6), outer_at=st.integers(-1, 6), cycle=st.booleans())
def test_r7_3_property_the_first_genuine_terminal_wins_over_generated_chains(
    spec: list[tuple[str, int, int]], later_at: int, outer_at: int, cycle: bool
) -> None:
    made = _build(spec)
    primary = made[-1]
    later = made[later_at] if 0 <= later_at < len(made) - 1 else None
    outer = made[outer_at] if 0 <= outer_at < len(made) - 1 and made[outer_at] is not later else None
    if cycle:
        made[0].__context__ = primary  # a cycle: the walk must still end
    errors = [primary] if later is None else [primary, later]
    barred = [outer] if outer is not None else []
    below_primary = _reachable(primary, barred)
    below_later = [] if later is None else _reachable(later, [*barred, primary])
    candidates = [*below_primary, primary, *below_later, *([later] if later is not None else [])]
    chosen = first_terminal(primary, later, outer=outer)
    assert any(chosen is c for c in candidates)  # never `outer`, never something reachable only through it
    genuine = [c for c in candidates if teardown.is_genuine(c)]
    markers = [c for c in candidates if isinstance(c, cancel.Cancelled)]
    if genuine:
        assert teardown.is_genuine(chosen)  # a marker or an ordinary error never outranks a genuine terminal
        first_holder = primary if any(teardown.is_genuine(c) for c in [*below_primary, primary]) else later
        assert first_holder is not None
        # time order: the operation's chain, then the operation, before anything of the cleanup
        if first_holder is primary:
            assert any(chosen is c for c in [*below_primary, primary])
    elif markers:
        assert isinstance(chosen, cancel.Cancelled)
    else:
        assert chosen is primary
    for exc in errors:  # every other top-level error is evidence on the chosen one
        if exc is not chosen:
            assert any(type(exc).__name__ in note for note in chosen.__notes__)


def test_r7_3_a_linear_chain_gives_the_oldest_genuine_terminal_whatever_sits_between() -> None:
    oldest, middle, marker = SystemExit(7), KeyboardInterrupt("younger"), cancel.Cancelled("oldest of all")
    oldest.__context__ = marker
    middle.__cause__ = oldest
    wrapper = RuntimeError("wrapper")
    wrapper.__context__ = middle
    assert teardown.rank([wrapper]) is oldest
    only_marker = RuntimeError("wrapper")
    only_marker.__cause__ = cancel.Cancelled("the only terminal")
    # a marker is returned only when no genuine terminal exists
    assert teardown.rank([only_marker]) is only_marker.__cause__


# ---- R7-4: the sampler owner ----------------------------------------------------------------------------------------
class SamplerProcess:
    """TEST DOUBLE of a sampler process: `terminate` raises `primary` when given; kill and reap succeed."""

    pid = 4242

    def __init__(self, stream: Any, primary: BaseException | None = None) -> None:
        self.stdout = stream
        self.code = 0 if primary is None else None
        self.primary = primary
        self.exited = threading.Event()
        if primary is None:
            self.exited.set()

    def poll(self) -> int | None:
        return self.code

    def terminate(self) -> None:
        assert self.primary is not None
        raise self.primary

    def kill(self) -> None:
        self.code = 0
        self.exited.set()
        if self.primary is not None:
            raise self.primary

    def wait(self, timeout: float | None = None) -> int:
        assert self.exited.wait(WAIT_S)
        assert self.code is not None
        return self.code


def _owner(stream: Any, primary: BaseException | None = None) -> tuple[timing.UtilizationSampler, Any]:
    sampler = timing.UtilizationSampler(
        "sampler-double",
        1.0,
        [0],
        popen=lambda argv: SamplerProcess(stream, primary),
        teardown_timeout_s=0.5,
    )
    report = SimpleNamespace(  # TEST DOUBLE of the pass report: the fields the sampler owner writes
        sampler_pid=None, sampler_note="", sampler_alive_pid=None, sampler_reader_alive=False
    )
    sampler.start()
    assert sampler._command is not None
    with cancel.publications:
        assert cancel.publications.wait_for(
            lambda: (
                sampler._command is not None
                and sampler._command.phases["stdout"] in ("closed", "close failed")
            ),
            WAIT_S,
        )
    return sampler, report


class CloseFailsOnce:
    """TEST DOUBLE of the sampler's stdout: empty, and its first close raises the given exception."""

    def __init__(self, error: BaseException) -> None:
        self.error, self.closes, self.closed = error, 0, False

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def close(self) -> None:
        self.closes += 1
        if self.closes == 1:
            raise self.error
        self.closed = True


def test_r7_4_a_release_failure_never_replaces_the_first_terminal_of_the_stop() -> None:
    primary, later = KeyboardInterrupt("terminating the sampler"), SystemExit(7)
    stream = CloseFailsOnce(later)
    sampler, report = _owner(stream, primary)
    with pytest.raises(BaseException) as raised:  # noqa: PT011 - the identity is asserted below
        run_mod._stop_sampler(sampler, report)
    # The reader's close is already published before the owner issues the signal.
    assert type(raised.value) is SystemExit and raised.value.code == 7
    assert any("KeyboardInterrupt" in note for note in raised.value.__notes__)
    assert stream.closes == 1 and not stream.closed and sampler.owned
    assert report.sampler_alive_pid is None and report.sampler_pipe_open


class FailingStream:
    """TEST DOUBLE of the sampler's stdout: iterating it raises the given exception."""

    def __init__(self, error: BaseException) -> None:
        self.error, self.closed = error, False

    def __iter__(self) -> Iterator[str]:
        raise self.error

    def close(self) -> None:
        self.closed = True


def _wrapped(terminal: BaseException, wrapper: type[Exception]) -> Exception:
    try:
        try:
            raise terminal
        except BaseException as original:
            raise wrapper("wrapped") from original
    except wrapper as error:
        return error


def test_r7_4_a_reader_terminal_behind_any_wrapper_reaches_the_owner_and_is_never_text() -> None:
    terminal = SystemExit(7)
    # not a stream error: the reader's own `except` never sees it, only its completion record does
    stream = FailingStream(_wrapped(terminal, RuntimeError))
    sampler, report = _owner(stream)
    with pytest.raises(BaseException) as raised:  # noqa: PT011 - the identity is asserted below
        run_mod._stop_sampler(sampler, report)
    # ca9023a: returned normally, `reader_error` was the wrapper's text
    assert type(raised.value) is type(terminal) and sampler.reader_error == ""
    assert stream.closed and not sampler.owned  # child, reader and pipe were settled before it was raised
    assert any("hidden by: RuntimeError: wrapped" in note for note in raised.value.__notes__)
    sampler.stop()  # delivered once


def test_r7_4_the_body_record_names_the_terminal_it_is_or_hides() -> None:
    terminal = KeyboardInterrupt("under two wrappers")
    twice = _wrapped(_wrapped(terminal, OSError), RuntimeError)

    def fail() -> None:
        raise twice

    hidden = Body("r7-4-hidden", fail)
    hidden.run()
    assert hidden.error is twice and hidden.terminal is terminal  # the object stays; the terminal is named
    plain = Body("r7-4-plain", lambda: 1 / 0)
    plain.run()
    assert isinstance(plain.error, ZeroDivisionError) and plain.terminal is None


def test_r7_4_premortem_a_marker_held_first_never_outranks_a_genuine_terminal_held_later() -> None:
    """The next interleaving: the stop itself ends with a cooperative marker and the reader's record holds a real
    terminal exception; the owner raises the genuine one, the marker is its note."""
    marker, terminal = cancel.Cancelled("stopped at a safe point"), SystemExit(7)
    stream = FailingStream(terminal)
    sampler = timing.UtilizationSampler(
        "sampler-double",
        1.0,
        [0],
        popen=lambda argv: SamplerProcess(stream, marker),
        teardown_timeout_s=0.5,
    )
    report: Any = SimpleNamespace(  # TEST DOUBLE of the pass report
        sampler_pid=None, sampler_note="", sampler_alive_pid=None, sampler_reader_alive=False
    )
    sampler.start()
    assert sampler._command is not None
    with cancel.publications:
        assert cancel.publications.wait_for(
            lambda: (
                sampler._command is not None
                and sampler._command.phases["stdout"] in ("closed", "close failed")
            ),
            WAIT_S,
        )
    with pytest.raises(BaseException) as raised:  # noqa: PT011 - the identity is asserted below
        run_mod._stop_sampler(sampler, report)
    assert type(raised.value) is SystemExit and raised.value.code == 7 and not sampler.owned
    assert any("stopped at a safe point" in note for note in raised.value.__notes__)


# ---- R7-5 -----------------------------------------------------------------------------------------------------------
def test_r7_4_a_terminal_hidden_in_the_pool_manager_record_is_raised_by_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decode_lifecycle_doubles import Handle, open_pool

    raw = KeyboardInterrupt("behind the manager error")
    wrapper = _wrapped(raw, RuntimeError)
    instance = open_pool(monkeypatch, [Handle(734)], tmp_path)

    def fail(_: Any) -> float:
        raise wrapper

    monkeypatch.setattr(instance, "_scan", fail)
    with cancel.publications:
        cancel.publications.notify_all()
        assert cancel.publications.wait_for(lambda: instance._manager_done, WAIT_S)
    with pytest.raises(KeyboardInterrupt) as caught:
        instance.close()
    assert type(caught.value) is KeyboardInterrupt and caught.value is not raw
    with pytest.raises(KeyboardInterrupt):
        instance.close()


def test_r7_5_a_second_completion_of_a_finished_future_stays_loud() -> None:
    finished: Future[Any] = Future()
    first = ValueError("first")
    finished.set_exception(first)
    with pytest.raises(InvalidStateError):  # ca9023a: swallowed
        pool._settle(finished, error=ValueError("second"))
    assert finished.exception() is first
    cancelled: Future[Any] = Future()
    assert cancelled.cancel()
    pool._settle(cancelled, error=ValueError("after the cancel"))  # R6-5 stays: a cancelled future is settled
