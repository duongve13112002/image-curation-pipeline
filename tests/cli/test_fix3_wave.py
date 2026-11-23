"""Fix round 3 (T-030PP): the command wave observes the recorded stop clock and keeps a published terminal result.

RR2-1: a stop armed while the wave owner is already waiting must shorten that wait (design lines 1009-1011, 1102).
RR2-2: a published exit is authoritative over a projection failure of an ended body (design B and C, 1109-1110).
All faults are labelled in-process doubles; the held stage is released in `finally`.
"""

from __future__ import annotations

import threading
import time

import pytest

from curation import cancel
from curation.cli.compose import Step, run_steps
from curation.cli.outcome import Outcome

TEARDOWN_S = 0.05  # test-only: the wave's teardown clock
STOP_AFTER_S = 0.02  # test-only: the held stage arms the stop after the owner entered its first wait
# test-only: host wake-up allowance on Win32 (reviewer measurement: Condition.wait overshoot median 0.009 s,
# max 0.025 s, clock tick 0.015625 s); the old 0.2 s poll returned 0.17-0.20 s after the stop
WAKE_ALLOWANCE_S = 0.06


def test_wave_uses_poll_sleep_past_new_stop() -> None:
    """Named after the reviewer's defect probe; asserts the corrected behaviour (return by T while held)."""
    gate = threading.Event()
    stopped_at: list[float] = []

    def held() -> list[Outcome]:
        time.sleep(STOP_AFTER_S)  # test-only: let the owner enter its wait first
        cancel.request("probe stop while the owner waits")
        stopped_at.append(time.monotonic())
        gate.wait(10)  # labelled hold: released by the test after its assertions
        return []

    try:
        with cancel.scope():
            out = run_steps([Step("held", held)], parallel=False, teardown_s=TEARDOWN_S)
            returned = time.monotonic()
            still_held = not gate.is_set()
    finally:
        gate.set()
    assert still_held
    assert out["held"][0].detail == "stage still running at teardown cutoff"
    stop = stopped_at[0]
    assert returned - stop <= TEARDOWN_S + WAKE_ALLOWANCE_S, returned - stop


class _WrapperError(OSError):
    """Labelled double: the wrapper's formatter raises on its first call."""

    calls = 0

    def __str__(self) -> str:
        type(self).calls += 1
        if type(self).calls == 1:
            raise ValueError("wrapper formatter refused")
        return "wrapper"


def test_wave_uses_projection_exception_in_place_of_published_exit() -> None:
    """Named after the reviewer's defect probe; asserts that the published exact exit wins."""
    _WrapperError.calls = 0

    def stage() -> list[Outcome]:
        try:
            raise SystemExit(7)
        except SystemExit as inner:
            raise _WrapperError("wrapped") from inner

    with cancel.scope():
        with pytest.raises(SystemExit) as caught:
            run_steps([Step("wrapped", stage)], parallel=False, teardown_s=0.5)
    exit_ = caught.value
    assert type(exit_) is SystemExit and exit_.code == 7
    notes = getattr(exit_, "__notes__", [])
    assert any("wrapper formatter refused" in note for note in notes), notes
