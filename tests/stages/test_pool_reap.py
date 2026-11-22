"""T-030PP N-1: `DecodePool._reap_started` ends every started worker through a settlement record
(`teardown.ProcessEnd`), whatever the kill or the wait of another worker raised; `_reap` always closes the worker's
pipe. No worker process: the processes are labelled doubles."""

from __future__ import annotations

import threading
import time

import pytest

from curation.cancel import Cancelled
from curation.decode import pool as pool_mod


class Proc:
    """TEST DOUBLE of a `multiprocessing.Process`: a signal stores an exit code unless the test makes it raise or
    makes the process survive."""

    def __init__(self, pid: int, *, error: BaseException | None = None, dies: bool = True) -> None:
        self.pid, self.error, self.dies = pid, error, dies
        self.exitcode: int | None = None
        self.calls: list[str] = []

    def _signal(self, name: str, code: int) -> None:
        self.calls.append(name)
        if self.error is not None:
            raise self.error
        if self.dies:
            self.exitcode = code

    def terminate(self) -> None:
        self._signal("terminate", -15)

    def kill(self) -> None:
        self._signal("kill", -9)

    def is_alive(self) -> bool:
        return self.exitcode is None

    def join(self, timeout: float | None = None) -> None:
        if self.exitcode is None and timeout:
            time.sleep(timeout)


class Pipe:
    """TEST DOUBLE of a worker's connection."""

    def __init__(self) -> None:
        self.closes = 0

    def close(self) -> None:
        self.closes += 1


GRACE_S = 0.3  # test-only: `KILL_GRACE_S` shortened, so a worker that never exits costs a test this long


@pytest.fixture(autouse=True)
def _short_grace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pool_mod, "KILL_GRACE_S", GRACE_S)


def _pool(procs: list[Proc]) -> pool_mod.DecodePool:
    """Only the state `_reap_started` uses."""
    pool = pool_mod.DecodePool.__new__(pool_mod.DecodePool)
    pool._lock, pool._started = threading.Lock(), list(procs)
    pool._ends, pool._reap_notes = {}, []
    return pool


class Polled(Proc):
    """TEST DOUBLE: a process whose exit-code reads are counted and logged, and raise `OSError` on the reads the
    test names (`fail`; None: on every read), like a native exit-code poll that fails. `slow`: the exit code
    appears only during a wait, never at the kill."""

    def __init__(
        self,
        pid: int,
        log: list[str],
        *,
        fail: set[int] | frozenset[int] | None = frozenset(),
        slow: bool = False,
    ) -> None:
        self.log, self.fail, self.slow, self.reads = log, fail, slow, 0
        self._code: int | None = None
        super().__init__(pid)

    @property
    def exitcode(self) -> int | None:
        self.reads += 1
        self.log.append(f"read {self.pid}")
        if self.fail is None or self.reads in self.fail:
            raise OSError(f"exit-code poll {self.reads} of pid {self.pid} failed")
        return self._code

    @exitcode.setter
    def exitcode(self, code: int | None) -> None:
        self._code = code

    def kill(self) -> None:
        self.log.append(f"kill {self.pid}")
        self.calls.append("kill")
        if not self.slow:
            self._code = -9

    def join(self, timeout: float | None = None) -> None:
        if self.slow and timeout:
            self._code = -9


def test_r2_a_failed_exit_code_poll_of_one_worker_never_keeps_any_worker_from_its_kill() -> None:
    """Review 1, R2: the first read of the first worker's exit code raises. Before the fix the reap raised it
    with kill counts [0, 0]."""
    log: list[str] = []
    first, second = Polled(701, log, fail={1}), Polled(702, log)
    assert _pool([first, second])._reap_started() == []  # the later reads answered: both have an exit code
    assert first.calls.count("kill") >= 1 and second.calls.count("kill") >= 1


def test_r2_every_kill_is_sent_before_the_first_status_read() -> None:
    log: list[str] = []
    _pool([Polled(701, log), Polled(702, log)])._reap_started()
    first_read = next(i for i, event in enumerate(log) if event.startswith("read"))
    assert {"kill 701", "kill 702"} <= set(log[:first_read])


@pytest.mark.parametrize("failing", [{2}, {3}, {4}])
def test_r2_a_one_shot_poll_failure_at_any_later_read_never_escapes(failing: set[int]) -> None:
    log: list[str] = []
    assert _pool([Polled(701, log, fail=failing), Polled(702, log)])._reap_started() == []


def test_r2_a_worker_whose_exit_code_cannot_be_read_stays_named_and_is_retried() -> None:
    log: list[str] = []
    unreadable, other = Polled(701, log, fail=None), Polled(702, log)
    pool = _pool([unreadable, other])
    assert pool._reap_started() == [701]  # from the records: no second, unguarded read
    assert other._code == -9
    assert any("pid 701" in note and "OSError" in note for note in pool._reap_notes)
    kills = unreadable.calls.count("kill")
    assert pool._reap_started() == [701] and unreadable.calls.count("kill") > kills  # the same record, again
    unreadable.fail = set()
    assert pool._reap_started() == [] and pool._reap_notes == []


def test_p3_a_worker_that_settled_leaves_no_timeout_note_on_another_workers_terminal_error() -> None:
    """Gemini review 1, P3: a worker that exits a moment after its kill was first recorded as a `TimeoutExpired`
    (the kill pass waited 0 s), and that record became a note of the `Cancelled` another worker raised."""
    stop = Cancelled("stopped at a safe point")
    log: list[str] = []
    slow = Polled(81, log, slow=True)
    with pytest.raises(Cancelled) as caught:
        _pool([slow, Proc(82, error=stop)])._reap_started()
    assert caught.value is stop and slow._code == -9
    assert not any("TimeoutExpired" in note and "81" in note for note in getattr(stop, "__notes__", []))


def test_n1_an_error_of_one_workers_signal_never_leaves_the_other_workers_running() -> None:
    refused = Proc(11, error=RuntimeError("signal refused"))  # not an OSError: the old loop let it out
    others = [Proc(12), Proc(13)]
    alive = _pool([refused, *others])._reap_started()
    assert alive == [11] and all(p.exitcode is not None for p in others)


def test_n1_a_terminal_error_of_one_signal_is_raised_after_every_other_worker_was_ended() -> None:
    stop = Cancelled("stopped at a safe point")
    others = [Proc(22), Proc(23)]
    with pytest.raises(Cancelled) as caught:
        _pool([Proc(21, error=stop), *others])._reap_started()
    assert caught.value is stop and all(p.exitcode is not None for p in others)


def test_n1_a_genuine_interrupt_outranks_a_cooperative_stop_raised_before_it() -> None:
    interrupt = KeyboardInterrupt()
    last = Proc(33)
    with pytest.raises(KeyboardInterrupt) as caught:
        _pool([Proc(31, error=Cancelled("stop")), Proc(32, error=interrupt), last])._reap_started()
    assert caught.value is interrupt and last.exitcode is not None


def test_n1_the_waits_of_all_workers_share_one_deadline() -> None:
    grace = GRACE_S
    stuck = [Proc(40 + i, dies=False) for i in range(4)]
    began = time.monotonic()
    alive = _pool(stuck)._reap_started()
    elapsed = time.monotonic() - began
    assert alive == [40, 41, 42, 43] and all("kill" in p.calls for p in stuck)
    # one deadline for all of them, never one per worker; and the bound was waited for (a worker without an exit
    # code is never read as ended)
    assert grace * 0.5 <= elapsed < grace * len(stuck)


def test_n1_a_worker_whose_exit_code_is_recorded_gets_no_further_signal_and_is_not_reported() -> None:
    """A worker that exited by itself gets the kill of the first reap (no status read comes before a kill; the
    kill of an exited process is a no-op in CPython); once its record holds the exit code, no reap signals it."""
    gone = Proc(51)
    gone.exitcode = 0
    pool = _pool([gone])
    assert pool._reap_started() == []
    assert gone.calls == ["kill"]  # re-review 1, RR3: exactly one in the first reap (before: two)
    assert pool._reap_started() == [] and gone.calls == ["kill"]


def test_rr3_every_worker_gets_exactly_one_kill_per_reap() -> None:
    """Re-review 1, RR3: the wait behind the kill pass is wait-only, also for a worker that never exits and for
    one whose kill raised; the next reap sends each of those one more."""
    slow = Polled(54, [], slow=True)  # first: its exit code appears in a wait that still has time left
    stuck, refused = Proc(52, dies=False), Proc(53, error=RuntimeError("signal refused"))
    pool = _pool([slow, stuck, refused])
    assert pool._reap_started() == [52, 53]
    assert [p.calls for p in (slow, stuck, refused)] == [["kill"], ["kill"], ["kill"]]
    assert pool._reap_started() == [52, 53]
    assert [p.calls for p in (slow, stuck, refused)] == [["kill"], ["kill"] * 2, ["kill"] * 2]


def test_n1_reap_closes_the_pipe_also_when_the_signal_raised() -> None:
    pipe = Pipe()
    worker = pool_mod._Worker(Proc(61, error=RuntimeError("signal refused")), pipe)
    with pytest.raises(RuntimeError, match="signal refused"):
        _pool([])._reap(worker)
    assert pipe.closes == 1
