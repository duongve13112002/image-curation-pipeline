"""T-030 Part 1, fix round after code review 8: the edges of the four shared helpers (R8-1 to R8-5).

Probe children are real CPU processes behind a labelled `Popen` subclass; threads are real. Pipes, sampler processes,
streams and pass reports are labelled doubles where the review used them. Each case names the fault classes of the
PM's fault model that reach it (a: an ordinary error or timeout; b: a child that survives its kill; c: a blocked
pipe; e: concurrency the code creates; f: a cooperative `Cancelled` in flight) or says it is outside the model."""

from __future__ import annotations

import gc
import subprocess
import sys
import threading
import time
import weakref
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from probe_fixture import direct_probe_interpreter  # noqa: F401 - module-scoped fixture registration

from curation import cancel, teardown, timing
from curation.gpu_pass import devices
from curation.gpu_pass import run as run_mod
from curation.teardown import Body

REAL_POPEN = subprocess.Popen
pytestmark = pytest.mark.usefixtures("direct_probe_interpreter")
SLEEPER = [sys.executable, "-c", "import time; time.sleep(120)"]  # test-only: a CPU child that never answers
ANSWER = [sys.executable, "-c", "print('0, 10, 100')"]  # test-only: a CPU child that answers like the probe
WAIT_S = 60.0  # test-only: the bound of every wait of a test
STOP_TRIES = timing.SAMPLER_STOP_TRIES


@pytest.fixture(autouse=True)
def _no_owned_probe() -> Iterator[None]:
    yield
    devices._owned.clear()
    timing._abandoned.clear()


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


def _returned(call: Any) -> Any:
    """The value of `call()`, or the exception that left it (a terminal one must not end the test run)."""
    try:
        return call()
    except BaseException as exc:  # noqa: BLE001 - compared by the test
        return ("escaped", exc)


def _wrapped(terminal: BaseException, wrapper: type[Exception]) -> Exception:
    try:
        try:
            raise terminal
        except BaseException as original:
            raise wrapper("wrapped") from original
    except wrapper as error:
        return error


class HeldPipe:
    """TEST DOUBLE of a pipe end: the first close blocks until the test releases it; closes are counted."""

    def __init__(self) -> None:
        self.entered, self.release = threading.Event(), threading.Event()
        self.closes = 0
        self._lock = threading.Lock()

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def close(self) -> None:
        with self._lock:
            self.closes += 1
            first = self.closes == 1
        if first:
            self.entered.set()
            assert self.release.wait(WAIT_S)


def _settle_all(end: Any) -> None:
    deadline = time.monotonic() + WAIT_S
    while devices.unsettled():
        assert time.monotonic() < deadline, "the owned record was never settled"
        devices._settle_owned()
    assert end.settled


# ---- R8-1: every error of an attempt is returned --------------------------------------------------------------------
def test_r8_1_a_terminal_in_the_last_exit_read_is_ranked_and_the_probe_stays_owned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review's reproduction (b, plus a terminal raised inside `poll`: outside the model, defended): the
    exchange is interrupted, the kill fails, the reap times out, the last read of the exit code raises."""
    started: list[Any] = []
    interrupt, late = KeyboardInterrupt("in the exchange"), SystemExit(9)
    armed: list[bool] = []

    class FaultPopen(REAL_POPEN):  # type: ignore[type-arg]
        """A real sleeping child; only the four methods below are replaced."""

        def __init__(self, argv: Any, **kwargs: Any) -> None:
            super().__init__(SLEEPER, **kwargs)
            started.append(self)

        def communicate(self, *args: Any, **kwargs: Any) -> Any:
            raise interrupt

        def kill(self) -> None:
            raise PermissionError("probe kill refused")

        def wait(self, timeout: float | None = None) -> int:
            armed.append(True)
            raise subprocess.TimeoutExpired(SLEEPER, timeout or 0.0)

        def poll(self) -> int | None:
            if armed:  # only the read that follows the timed-out wait
                armed.clear()
                raise late
            return super().poll()

    monkeypatch.setattr(devices, "PROBE_REAP_S", 0.05)
    monkeypatch.setattr(subprocess, "Popen", FaultPopen)
    try:
        left = _returned(lambda: devices._run(SLEEPER, 5.0))
        (proc,) = started
        owned = devices.unsettled()
        alive = REAL_POPEN.poll(proc) is None
    finally:
        _end_for_real(started)
    assert left == ("escaped", interrupt)  # 61f15a3: SystemExit(9) left `attempt` unranked
    notes = " ".join(interrupt.__notes__)
    assert "SystemExit: 9" in notes and "PermissionError: probe kill refused" in notes
    assert f"the VRAM probe pid {proc.pid} was not seen to exit after the kill" in notes
    # 61f15a3: the live child was in no list
    assert alive and [end.proc for end in owned] == [proc] and not owned[0].settled


def test_r8_1_premortem_a_terminal_in_the_wait_for_the_close_is_returned_and_the_claim_is_released() -> None:
    """The same guarantee around the close-completion wait (outside the model, defended)."""
    late = SystemExit(9)

    class RaisingEvent:
        """TEST DOUBLE of the completion event of a close still running: waiting for it raises."""

        def is_set(self) -> bool:
            return False

        def wait(self, timeout: float | None = None) -> bool:
            raise late

    pipe = HeldPipe()
    pipe.release.set()
    end = teardown.ProcessEnd(SimpleNamespace(pid=77), (pipe,), code=0)
    running: Any = SimpleNamespace(ended=RaisingEvent(), started=True, error=None, result=None)
    end.closing = running
    assert _returned(lambda: end.attempt(0.05)) == [late]  # 61f15a3: it left `attempt`
    assert not end.settled and pipe.closes == 0
    end.closing = None
    assert end.attempt(WAIT_S) == [] and end.settled and pipe.closes == 1  # the record can be attempted again


def test_gemini_8_a_reap_timeout_the_exit_raced_is_not_an_error() -> None:
    class Raced:
        """TEST DOUBLE of a child: the bounded wait times out, the exit code is there on the next read."""

        pid = 91

        def kill(self) -> None:
            pass

        def wait(self, timeout: float | None = None) -> int:
            raise subprocess.TimeoutExpired("probe", timeout or 0.0)

        def poll(self) -> int:
            return 0

    end = teardown.ProcessEnd(Raced())
    assert end.attempt(0.05) == [] and end.settled and end.code == 0  # 61f15a3: [TimeoutExpired]


# ---- R8-2: the exception in flight is never an error of the retry ---------------------------------------------------
class StuckProc:
    """TEST DOUBLE of a probe that survives its kill: the kill is refused and the wait times out."""

    pid = 4141

    def kill(self) -> None:
        raise PermissionError("retry kill refused")

    def wait(self, timeout: float | None = None) -> int:
        raise subprocess.TimeoutExpired("probe", timeout or 0.0)

    def poll(self) -> int | None:
        return None


@pytest.mark.parametrize("kind", ["interrupt", "cancelled"])
def test_r8_2_a_probe_retry_inside_a_handler_never_takes_the_exception_in_flight_as_its_own(
    kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The review's reproduction (a + b, with the pass's exception in flight: d or f): an owned probe whose retry
    fails with an ordinary error, then the fresh VRAM query the check needs."""
    enclosing: BaseException = KeyboardInterrupt("the pass was interrupted")
    if kind == "cancelled":
        enclosing = cancel.Cancelled("the pass stopped")
    launched: list[Any] = []

    class AnswerPopen(REAL_POPEN):  # type: ignore[type-arg]
        """A real CPU child that prints one valid reading."""

        def __init__(self, argv: Any, **kwargs: Any) -> None:
            launched.append(argv)
            super().__init__(ANSWER, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", AnswerPopen)
    # TEST DOUBLE: containment is not under test
    monkeypatch.setattr(cancel, "external_argv", lambda argv: argv)
    pending = teardown.ProcessEnd(StuckProc())
    devices._owned.append(pending)
    probe = devices.NvidiaSmiProbe(WAIT_S, executable="nvidia-smi-double")
    try:
        raise enclosing
    except BaseException:  # noqa: BLE001 - the pass's teardown: its exception is in flight
        readings = _returned(probe.read)
    # 61f15a3: the retry raised `enclosing` as its own terminal, with the retry error as its note, and no probe ran
    assert len(launched) == 1 and isinstance(readings, dict) and readings[0].used_mb == 10.0
    assert not getattr(enclosing, "__notes__", [])
    assert devices.unsettled() == [pending] and not pending.settled  # still owned


def test_r8_2_premortem_a_fresh_terminal_in_front_of_the_exception_in_flight_is_still_found() -> None:
    """The guard bars only the exception being handled: a terminal raised by the retry itself stays the answer."""
    enclosing, fresh = KeyboardInterrupt("in flight"), SystemExit(3)
    try:
        raise enclosing
    except BaseException:  # noqa: BLE001 - the exception in flight
        try:
            try:
                raise fresh
            except BaseException:  # noqa: BLE001
                raise OSError("the retry failed") from None
        except OSError as exc:
            error = exc
        assert error.__context__ is fresh and fresh.__context__ is enclosing
        inside = (teardown.terminal_in(error), teardown.rank([error]))
    assert inside == (fresh, fresh)  # 61f15a3: the exception in flight, twice
    assert teardown.terminal_in(error) is enclosing  # nothing in flight: the oldest of the whole chain


# ---- R8-3: one owner per record ----------------------------------------------------------------------------------------
def _watch_close_starts(monkeypatch: pytest.MonkeyPatch, after: Any) -> list[Body]:
    """Record every start of a pipe-close body; `after(n)` runs right after the n-th one returned."""
    real_start = Body.start
    starts: list[Body] = []

    def start(self: Body) -> None:
        real_start(self)
        if self.name.startswith("pipe-close"):
            starts.append(self)
            after(len(starts))

    monkeypatch.setattr(Body, "start", start)
    return starts


def test_r8_3_a_second_retry_never_starts_a_second_close_nor_removes_the_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review's reproduction (c + e): the first retry is held right after its close thread started; a second
    retry runs on the same record."""
    pipe = HeldPipe()
    after_start, resume = threading.Event(), threading.Event()

    def hold_the_first(count: int) -> None:
        if count == 1:
            after_start.set()
            assert resume.wait(WAIT_S)

    starts = _watch_close_starts(monkeypatch, hold_the_first)
    end = teardown.ProcessEnd(SimpleNamespace(pid=88), (pipe,), code=0)
    devices._owned.append(end)
    first = Body("r8-3-first-retry", devices._settle_owned)
    first.start()
    try:
        assert after_start.wait(WAIT_S) and pipe.entered.wait(WAIT_S)
        devices._settle_owned()  # the second retry
        during = (len(starts), pipe.closes, devices.unsettled() == [end])
    finally:
        resume.set()
        pipe.release.set()
    assert first.ended.wait(WAIT_S) and first.error is None
    assert during == (1, 1, True)  # 61f15a3: (2, 2, False): two closers, and the only registry entry removed
    _settle_all(end)
    assert pipe.closes == 1 and len(starts) == 1 and end.closing is starts[0]


def test_r8_3_a_close_whose_start_was_interrupted_is_still_the_records_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review's second reproduction (an interrupt inside a thread start: outside the model, defended)."""
    pipe = HeldPipe()
    interrupt = KeyboardInterrupt("in the thread start")

    def interrupt_the_first(count: int) -> None:
        if count == 1:
            assert pipe.entered.wait(WAIT_S)
            raise interrupt

    starts = _watch_close_starts(monkeypatch, interrupt_the_first)
    end = teardown.ProcessEnd(SimpleNamespace(pid=89), (pipe,), code=0)
    try:
        first = end.attempt(0.05)
        named = end.closing is not None and end.closing is starts[0]
        second = end.attempt(0.05)
        during = (len(starts), pipe.closes, end.settled)
    finally:
        pipe.release.set()
    assert first == [interrupt] and named  # 61f15a3: the running close was in no record
    assert second == [] and during == (1, 1, False)  # 61f15a3: a second close ran and the record read settled
    assert end.attempt(WAIT_S) == [] and end.settled and pipe.closes == 1


def test_r8_3_premortem_a_close_thread_that_could_not_start_is_started_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The in-model side of the same edge (a: the thread start fails): that close never ran, so the record must
    not wait for it for ever; the next attempt starts a new one."""
    real_start = threading.Thread.start
    refused: list[str] = []

    def thread_start(self: threading.Thread) -> None:
        if self.name.startswith("pipe-close") and not refused:
            refused.append(self.name)
            raise RuntimeError("can't start new thread")
        real_start(self)

    monkeypatch.setattr(threading.Thread, "start", thread_start)
    pipe = HeldPipe()
    pipe.release.set()
    end = teardown.ProcessEnd(SimpleNamespace(pid=90), (pipe,), code=0)
    (error,) = end.attempt(0.05)
    assert isinstance(error, RuntimeError) and not end.settled and pipe.closes == 0
    assert end.closing is not None and not end.closing.started
    assert end.attempt(WAIT_S) == [] and end.settled and pipe.closes == 1


# ---- R8-4: the sampler's reader terminal and its pipe ------------------------------------------------------------------
class ExitedSampler:
    """TEST DOUBLE of a sampler process that has exited."""

    pid = 4343

    def __init__(self, stream: Any) -> None:
        self.stdout = stream

    def poll(self) -> int:
        return 0

    def terminate(self) -> None:
        raise AssertionError("an exited child is never signalled")

    def kill(self) -> None:
        pass

    def wait(self, timeout: float | None = None) -> int:
        return 0


class FailingClose:
    """TEST DOUBLE of the sampler's stdout: iterating raises `error` (or yields nothing); every close raises
    `OSError` while `fail` is set."""

    def __init__(self, error: BaseException | None = None) -> None:
        self.error, self.closes, self.fail = error, 0, True

    def __iter__(self) -> Iterator[str]:
        if self.error is not None:
            raise self.error
        return iter(())

    def close(self) -> None:
        self.closes += 1
        if self.fail:
            raise OSError("the pipe close failed")


def _report() -> Any:
    """TEST DOUBLE of the pass report: the fields the sampler owner and `_pass_failure` use."""
    return SimpleNamespace(
        failed={},
        unfinished=[],
        workers_alive={},
        sampler_pid=None,
        sampler_note="",
        sampler_alive_pid=None,
        sampler_reader_alive=False,
        sampler_pipe_open=False,
    )


def _exited_sampler(stream: Any) -> timing.UtilizationSampler:
    sampler = timing.UtilizationSampler(
        "sampler-double", 1.0, [0], popen=lambda argv: ExitedSampler(stream), teardown_timeout_s=0.5
    )
    sampler.start()
    assert sampler._reader is not None and sampler._reader.ended.wait(WAIT_S)
    return sampler


def test_r8_4_a_failing_close_never_withholds_the_reader_terminal_nor_lets_the_pass_succeed() -> None:
    """The review's reproduction (a for the close; the reader's terminal is outside the model, defended)."""
    terminal = SystemExit(7)
    stream = FailingClose(_wrapped(terminal, RuntimeError))
    sampler, report = _exited_sampler(stream), _report()
    assert sampler._reader is not None and sampler._reader.terminal is terminal
    left = _returned(lambda: run_mod._stop_sampler(sampler, report))
    assert left == ("escaped", terminal)  # 61f15a3: returned normally, the terminal was never read
    assert any("OSError: the pipe close failed" in note for note in terminal.__notes__)
    closer = sampler._end  # the settlement record: its last close has ended before the count is read
    assert closer is not None and closer.closing is not None and closer.closing.ended.wait(WAIT_S)
    assert stream.closes == STOP_TRIES + 1  # every stop and the release tried the close again
    assert sampler.owned and report.sampler_pipe_open and "pipe was not closed" in report.sampler_note
    failure = run_mod._pass_failure(report)
    assert failure is not None and "pipe of the GPU utilization sampler" in str(failure)
    # pre-mortem: the pipe stays owned and a later stop closes it; the terminal was delivered once
    stream.fail = False
    later = _report()
    assert _returned(lambda: run_mod._stop_sampler(sampler, later)) is None
    assert not sampler.owned and not later.sampler_pipe_open and run_mod._pass_failure(later) is None


def test_r8_4_an_unresolved_pipe_fails_the_pass_also_without_a_reader_terminal() -> None:
    """In the model with (a) alone: every close of the exited sampler's pipe raises `OSError`."""
    stream = FailingClose()
    sampler, report = _exited_sampler(stream), _report()
    assert _returned(lambda: run_mod._stop_sampler(sampler, report)) is None  # nothing terminal to raise
    assert sampler.owned and report.sampler_pipe_open
    assert run_mod._pass_failure(report) is not None  # 61f15a3: None, the pass succeeded


def test_r8_4_premortem_a_blocked_sampler_pipe_close_never_stalls_the_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The sampler's close now runs through `ProcessEnd` (c): a close that blocks is bounded, has one closer,
    fails the pass while it is unresolved, and is settled by a later stop."""
    monkeypatch.setattr(timing, "SAMPLER_STOP_S", 0.05)  # test-only: the bound of each stop
    stream = HeldPipe()
    sampler, report = _exited_sampler(stream), _report()
    owner = Body("r8-4-owner", lambda: run_mod._stop_sampler(sampler, report))
    owner.start()
    try:
        ended = owner.ended.wait(10.0)  # 61f15a3: the stop sat in `stdout.close()` on the caller's thread
        state = (stream.closes, sampler.owned, getattr(report, "sampler_pipe_open", False))
    finally:
        stream.release.set()
    assert owner.ended.wait(WAIT_S)
    assert ended and owner.error is None and state == (1, True, True)
    assert run_mod._pass_failure(report) is not None
    deadline = time.monotonic() + WAIT_S
    while sampler.owned:
        assert time.monotonic() < deadline, "the released pipe was never settled"
        sampler.release()
    assert stream.closes == 1


# ---- R8-5: the oldest terminal over shared nodes -----------------------------------------------------------------------
def test_r8_5_a_terminal_reached_by_two_paths_keeps_its_age() -> None:
    """The review's graph: the older interrupt is the root's context and also the context of a younger terminal
    reached through the root's cause."""
    oldest, younger = KeyboardInterrupt("older"), SystemExit(5)
    younger.__context__ = oldest
    wrapper = RuntimeError("wrapper")
    wrapper.__context__ = younger
    root = RuntimeError("root")
    root.__context__ = oldest
    root.__cause__ = wrapper
    assert teardown.terminal_in(root) is oldest  # 61f15a3: the younger SystemExit
    assert teardown.rank([root]) is oldest


def test_r8_5_a_cycle_ends_and_the_link_that_closes_it_is_dropped() -> None:
    first, second = KeyboardInterrupt("first met"), SystemExit(2)
    first.__context__ = second
    second.__context__ = first  # an assigned cycle
    root = RuntimeError("root")
    root.__context__ = first
    assert teardown.terminal_in(root) is second  # root, first, second; the link back to `first` is dropped
    root.__cause__ = second  # a second, shorter path to the same node
    assert teardown.terminal_in(root) is second  # 61f15a3: `first`


KINDS = st.sampled_from(["ordinary", "marker", "genuine"])
# test-only: (kind, index of the context node, index of the cause node); an index at or above the node's own is no link
GRAPHS = st.lists(st.tuples(KINDS, st.integers(-1, 6), st.integers(-1, 6)), min_size=1, max_size=7)


def _graph(spec: list[tuple[str, int, int]]) -> list[BaseException]:
    """Acyclic by construction (a link points at an earlier node); nodes are shared freely."""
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


def _ages(root: BaseException, barred: list[BaseException]) -> dict[int, int]:
    """Reference model: the longest path from `root` to every node below it, found by walking every path."""
    ages: dict[int, int] = {}

    def walk(node: BaseException, depth: int) -> None:
        for link in (node.__context__, node.__cause__):
            if link is None or any(link is b for b in barred):
                continue
            ages[id(link)] = max(ages.get(id(link), 0), depth + 1)
            walk(link, depth + 1)

    walk(root, 0)
    return ages


@given(spec=GRAPHS, outer_at=st.integers(-1, 6))
def test_r8_5_property_the_oldest_terminal_is_exact_over_shared_nodes(
    spec: list[tuple[str, int, int]], outer_at: int
) -> None:
    made = _graph(spec)
    root = made[-1]
    barred = [made[outer_at]] if 0 <= outer_at < len(made) - 1 else []
    ages = _ages(root, barred)
    below = [node for node in made[:-1] if id(node) in ages]
    genuine = [node for node in below if teardown.is_genuine(node)]
    markers = [node for node in below if isinstance(node, cancel.Cancelled)]
    chosen = teardown.terminal_in(root, barred[0] if barred else None)
    same_kind = genuine or markers  # a marker only when no genuine terminal exists
    if not same_kind:
        assert chosen is None
        return
    assert chosen is not None and any(chosen is node for node in same_kind)
    assert ages[id(chosen)] == max(ages[id(node)] for node in same_kind)  # exactly the oldest of its kind
    older = _ages(chosen, barred)
    assert not any(id(node) in older for node in same_kind)  # causal: none of its kind lies below it


# ---- review 9: the sampler close has a process-scope owner, and reports read the completion record --------------------
def _failed_pass(stream: Any) -> tuple[Any, Any]:
    """One pass's sampler teardown in a frame of its own: its sampler is garbage once this returns."""
    sampler, report = _exited_sampler(stream), _report()
    run_mod._stop_sampler(sampler, report)
    return weakref.ref(sampler), report


def test_r9_1_an_unresolved_sampler_close_outlives_its_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    """The review's case (c + e) at the sampler owner: the bounded stops expire with the close thread blocked,
    the pass fails, its sampler is collected. The close record must still have an owner."""
    monkeypatch.setattr(timing, "SAMPLER_STOP_S", 0.05)  # test-only: the bound of each stop
    stream = HeldPipe()
    try:
        gone, report = _failed_pass(stream)
        gc.collect()
        # a03e03b: no owner outside the sampler
        owned: list[teardown.ProcessEnd] = getattr(timing, "unsettled", list)()
        state = (gone() is None, report.sampler_pipe_open, len(owned), stream.closes)
    finally:
        stream.release.set()
    assert state == (True, True, 1, 1)
    assert run_mod._pass_failure(report) is not None  # the bounded failure of that pass stays
    (record,) = owned
    assert record.closing is not None and record.closing.ended.wait(WAIT_S)
    # confirmed: the record reads settled and leaves the owner, with no call into the dead sampler
    assert record.settled and timing.unsettled() == [] and stream.closes == 1


def test_r9_1_the_next_sampler_start_tries_a_close_left_by_an_earlier_pass() -> None:
    """(a) for the close: it failed in every stop of its pass; the next sampler start closes again."""
    stream = FailingClose()
    _, report = _failed_pass(stream)  # the failed close keeps its traceback: collection is the test above
    owned: list[teardown.ProcessEnd] = getattr(timing, "unsettled", list)()
    assert (report.sampler_pipe_open, len(owned)) == (True, 1)  # a03e03b: no record
    (record,) = owned
    assert record.closing is not None and record.closing.ended.wait(WAIT_S)
    record.attempt(0.0, WAIT_S)  # the last failed close is read, whatever the last bounded wait saw of it
    before = stream.closes
    stream.fail = False
    later_stream = HeldPipe()
    later_stream.release.set()
    later = _exited_sampler(later_stream)  # its start tries the earlier close once more
    try:
        assert record.closing is not None and record.closing.ended.wait(WAIT_S)
        assert stream.closes == before + 1 and record.settled and timing.unsettled() == []
    finally:
        later.stop()
    assert not later.owned


def test_r9_2_a_close_confirmed_before_the_final_classification_is_not_reported_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review's case (c + e): the close is held through the last bounded wait and ends before the report."""
    monkeypatch.setattr(timing, "SAMPLER_STOP_S", 0.05)  # test-only: the bound of each stop
    stream = HeldPipe()
    sampler, report = _exited_sampler(stream), _report()
    real_release = sampler.release

    def release() -> None:
        real_release()  # the last bounded wait: the close is still held
        stream.release.set()
        closer = sampler._end
        assert closer is not None and closer.closing is not None and closer.closing.ended.wait(WAIT_S)

    monkeypatch.setattr(sampler, "release", release)
    try:
        run_mod._stop_sampler(sampler, report)
    finally:
        stream.release.set()
    # a03e03b: reported open from the handle still held, and the pass failed
    assert not report.sampler_pipe_open and run_mod._pass_failure(report) is None
    assert not sampler.owned and stream.closes == 1 and "pipe was not closed" not in report.sampler_note
    assert getattr(timing, "unsettled", list)() == []


def test_r9_3_a_contender_never_sees_a_claimed_record_as_settled(monkeypatch: pytest.MonkeyPatch) -> None:
    """The review's case (e): the first retry is paused after its close has ended, still holding its claim."""
    pipe = HeldPipe()
    pipe.release.set()
    paused, resume = threading.Event(), threading.Event()

    def pause_after_the_close_ended(count: int) -> None:
        if count == 1:
            assert starts[0].ended.wait(WAIT_S)
            paused.set()
            assert resume.wait(WAIT_S)

    starts = _watch_close_starts(monkeypatch, pause_after_the_close_ended)
    end = teardown.ProcessEnd(SimpleNamespace(pid=92), (pipe,), code=0)
    devices._owned.append(end)
    first = Body("r9-3-first-retry", devices._settle_owned)
    first.start()
    try:
        assert paused.wait(WAIT_S)
        devices._settle_owned()  # the contender
        during = (end.settled, devices.unsettled() == [end])
    finally:
        resume.set()
    assert first.ended.wait(WAIT_S) and first.error is None
    assert during == (False, True)  # a03e03b: (True, False): the contender removed the claimer's record
    assert end.settled and devices.unsettled() == [] and pipe.closes == 1 and len(starts) == 1


def test_r9_4_a_raced_timeout_that_hides_a_terminal_is_kept() -> None:
    interrupt = KeyboardInterrupt("under the timeout")

    class RacedOver:
        """TEST DOUBLE of a child: the wait raises a timeout from an interrupt, the next exit read has the code."""

        pid = 93

        def kill(self) -> None:
            pass

        def wait(self, timeout: float | None = None) -> int:
            raise subprocess.TimeoutExpired("probe", timeout or 0.0) from interrupt

        def poll(self) -> int:
            return 0

    end = teardown.ProcessEnd(RacedOver())
    errors = end.attempt(0.05)
    assert len(errors) == 1 and isinstance(errors[0], subprocess.TimeoutExpired)  # a03e03b: dropped
    assert end.code == 0 and teardown.rank(errors) is interrupt
