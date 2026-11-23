"""T-030 Part 1 round 2, fix round after code review 7: the completion boundary (R7-1) and the notice writer.

Presses are real handled SIGINT deliveries (`signal.raise_signal`) on the real supervisor with a real command body;
ordering comes from events and from labelled seams around `cancel.seal` and `cancel.end`. The stream is a labelled
double."""

from __future__ import annotations

import signal
import sys
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

import curation.cli  # noqa: F401 - loads `curation.cli.main`, the module read from `sys.modules` below
from curation import cancel

main_mod: Any = sys.modules["curation.cli.main"]  # the module (`curation.cli.main` names the function)
WAIT_S = 60.0  # test-only: the bound of every wait of a test


@pytest.fixture(autouse=True)
def _clean_command_state() -> Iterator[None]:
    previous = signal.getsignal(signal.SIGINT)
    yield
    signal.signal(signal.SIGINT, previous)  # a hard-entry supervisor leaves the recorder installed
    main_mod._pending = None
    main_mod._notices = None
    cancel.end()


def _two_acknowledged_presses_then_release(release: threading.Event) -> Callable[[], None]:
    def poll() -> None:
        if not release.is_set():
            signal.raise_signal(signal.SIGINT)
            signal.raise_signal(signal.SIGINT)
            assert cancel.presses() == 2
            release.set()

    return poll


def _held_body(release: threading.Event) -> Callable[[], int]:
    def body() -> int:
        assert release.wait(WAIT_S)
        return 0

    return body


def test_r7_1_a_delivery_after_the_seal_is_evidence_and_three_recorded_presses_never_return_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review's reproduction: hard entry, two acknowledged presses, the body returns 0, the third delivery
    arrives at `cancel.end`, after the completion was decided and with the recorder still installed and active."""
    release = threading.Event()
    seen: list[tuple[int, int, bool]] = []
    real_end = cancel.end

    def end() -> None:
        assert cancel.active()
        signal.raise_signal(signal.SIGINT)  # handled by the recorder: it must not raise
        late = getattr(cancel, "late_presses", lambda: 0)()
        seen.append((cancel.presses(), late, signal.getsignal(signal.SIGINT) is cancel._record))
        real_end()

    monkeypatch.setattr(main_mod, "_poll_hook", _two_acknowledged_presses_then_release(release))
    monkeypatch.setattr(cancel, "end", end)
    try:
        code = main_mod._supervise(_held_body(release), hard=True)
    finally:
        release.set()
    ((recorded, late, installed),) = seen
    # ca9023a: 3 recorded presses and exit 0. Now the delivery is on the far side of the one boundary: the command's
    # count stays 2, the delivery is kept as evidence, and the non-raising recorder is still the handler
    assert not (code == 0 and recorded >= cancel.FORCE_AT)
    assert (code, recorded, late, installed) == (0, 2, 1, True)


def test_r7_1_premortem_a_delivery_before_the_seal_forces_the_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    """The next interleaving, at the hard entry: the third delivery lands after the notices settled and before
    the seal reads the count. It is inside the boundary: the forced route runs, never the body's 0."""
    release = threading.Event()
    exits: list[int] = []
    real_seal = cancel.seal
    sealed: list[int] = []

    def seal() -> int:
        if not sealed:
            signal.raise_signal(signal.SIGINT)
        sealed.append(real_seal())
        return sealed[-1]

    class Exited(Exception):
        """TEST DOUBLE of the hard exit: ends the supervisor the way `os._exit` ends the process."""

    def hard_exit(code: int) -> None:
        exits.append(code)
        raise Exited

    writers: list[cancel.Notices] = []
    real_notices = cancel.Notices

    def notices() -> cancel.Notices:
        writers.append(real_notices())
        return writers[-1]

    monkeypatch.setattr(main_mod, "_poll_hook", _two_acknowledged_presses_then_release(release))
    monkeypatch.setattr(cancel, "seal", seal)
    monkeypatch.setattr(cancel, "Notices", notices)
    monkeypatch.setattr(main_mod, "_exit", hard_exit)
    monkeypatch.setattr(cancel, "FORCED_STEP_S", 0.2)  # test-only: the bound of each forced step
    try:
        with pytest.raises(Exited):
            main_mod._supervise(_held_body(release), hard=True)
    finally:
        release.set()
        for writer in writers:  # the double of the hard exit left the process alive: end its notice writer
            assert writer.close(time.monotonic() + WAIT_S)
    assert exits == [main_mod.EXIT_FORCED]
    assert sealed[0] == 3 and set(sealed) == {3}  # one boundary: every later read returns the same count


def test_r7_1_the_seal_is_one_boundary_for_every_reader() -> None:
    with cancel.scope():
        signal.raise_signal(signal.SIGINT)
        assert cancel.presses() == 1 and cancel.late_presses() == 0
        assert cancel.seal() == 1
        signal.raise_signal(signal.SIGINT)
        signal.raise_signal(signal.SIGINT)  # recorded without raising, on the far side of the boundary
        assert (cancel.seal(), cancel.presses(), cancel.late_presses()) == (1, 1, 2)
    with cancel.scope():  # a new command starts open
        assert (cancel.presses(), cancel.late_presses()) == (0, 0)
        assert cancel.seal() == 0
        signal.raise_signal(signal.SIGINT)
        assert not cancel.requested()  # a delivery after the seal never becomes a stop
        cancel.check("after the seal")


def test_r7_1_a_press_during_the_forced_route_is_counted_in_its_report_and_changes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()
    written: list[str] = []

    class Stream:
        """TEST DOUBLE of stderr."""

        def write(self, text: str) -> int:
            written.append(text)
            return len(text)

        def flush(self) -> None:
            pass

    real_sweep = cancel.children.sweep

    def sweep(deadline: float) -> list[str]:
        signal.raise_signal(signal.SIGINT)  # a fourth delivery, while the forced route runs
        return real_sweep(deadline)

    def command() -> int:
        for n in (1, 2):
            signal.raise_signal(signal.SIGINT)
            deadline = time.monotonic() + WAIT_S
            while cancel.acted() != n:
                assert time.monotonic() < deadline
                time.sleep(0.005)
        signal.raise_signal(signal.SIGINT)
        assert release.wait(WAIT_S)
        return 0

    monkeypatch.setattr(sys, "stderr", Stream())
    monkeypatch.setattr(cancel.children, "sweep", sweep)
    try:
        assert main_mod._supervise(command, hard=False) == main_mod.EXIT_FORCED
        assert (cancel.presses(), cancel.late_presses()) == (3, 1)
    finally:
        release.set()
    body = main_mod._pending
    assert body is not None and body.ended.wait(WAIT_S)
    notices = main_mod.pending_notices()
    assert notices is None or notices.wait(WAIT_S)
    assert any("1 further interrupt(s) arrived after the forced exit began" in text for text in written)


# ---- the notice writer (Gemini) -------------------------------------------------------------------------------------
class HeldStream:
    """TEST DOUBLE of stderr: the first write of the notice thread is held until the test releases it."""

    def __init__(self) -> None:
        self.entered, self.release = threading.Event(), threading.Event()
        self.written: list[str] = []

    def write(self, text: str) -> int:
        self.entered.set()
        assert self.release.wait(WAIT_S)
        self.written.append(text)
        return len(text)

    def flush(self) -> None:
        pass


@pytest.mark.parametrize("finishes", [1, 2])
def test_notices_put_finish_put_settles_after_both(finishes: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """A line queued after `finish` while the writer is live, with no second `finish`: the writer took the only
    end marker and waited in `get` for ever (the review's case). Two finishes: no spin, the same end."""
    stream = HeldStream()
    monkeypatch.setattr(sys, "stderr", stream)
    notices = cancel.Notices()
    try:
        notices.put("first")
        assert stream.entered.wait(WAIT_S)  # the writer is inside its first write: live
        for _ in range(finishes):
            notices.finish()
        notices.put("second")  # no new writer: the live one writes it
    finally:
        stream.release.set()
    assert notices.wait(10.0)  # ca9023a: never settled
    assert notices.settled and [t for t in stream.written if t.strip()] == ["first", "second"]
    notices.put("third")  # after the writer ended: a new writer, and `close` ends it
    assert notices.close(time.monotonic() + WAIT_S)
    assert [t for t in stream.written if t.strip()] == ["first", "second", "third"]
