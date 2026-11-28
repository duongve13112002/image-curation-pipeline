"""T-GPUSTART fix round 1 (R2-1, D2-3, W1, W13; decisions 415, 520, 531): the wave waits for a GPU step's own settle
bound (`Step.settle_s`, from `WorkerBounds.settle_after_stop`), a non-GPU step keeps stop + the CPU clock, and the wave
end moves the observation epoch so the facts and the final close are not cut by an expired stop + C. The stage bodies
are labelled TEST DOUBLES (plain functions); no GPU and no subprocess."""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest

from curation import cancel
from curation.cli import outcome as oc
from curation.cli.compose import Step, run_steps
from curation.cli.outcome import Outcome

C = 0.1  # test-only: the CPU teardown clock
SETTLE = 1.2  # test-only: a GPU step's settle bound, far above C


def _settling(name: str, after_stop: float) -> Step:
    """TEST DOUBLE of a GPU stage: it runs until a stop, then settles for `after_stop` seconds and reports done."""

    def body() -> list[Outcome]:
        while not cancel.requested():
            time.sleep(0.01)
        time.sleep(after_stop)
        return [Outcome(name, oc.DONE, "settled")]

    return Step(name, body, settle_s=SETTLE)


def _stop_soon() -> None:
    threading.Timer(0.05, cancel.request, ("test: stop",)).start()


def test_a_gpu_step_settling_inside_its_bound_after_the_stop_keeps_its_own_outcome() -> None:
    # T3 (R2-1): it needs 0.4 s after the stop, C is 0.1 s: the old wave reported it still running at stop + C
    with cancel.scope():
        _stop_soon()
        by_name = run_steps([_settling("S2 gpu_pass", 0.4)], parallel=True, teardown_s=C)
    assert [o.status for o in by_name["S2 gpu_pass"]] == [oc.DONE], by_name


def test_a_hung_cpu_step_in_the_same_wave_is_cut_at_stop_plus_c_not_at_the_gpu_bound() -> None:
    # T4: per-step cutoffs; the wave ends when the GPU step settled and the CPU step's own cutoff passed
    release = threading.Event()

    def hung() -> list[Outcome]:
        release.wait(5)
        return [Outcome("S4 cpu", oc.DONE, "late")]

    try:
        with cancel.scope():
            _stop_soon()
            began = time.monotonic()
            by_name = run_steps(
                [_settling("S2 gpu_pass", 0.3), Step("S4 cpu", hung)], parallel=True, teardown_s=C
            )
            took = time.monotonic() - began
    finally:
        release.set()
    assert [o.status for o in by_name["S2 gpu_pass"]] == [oc.DONE], by_name
    assert by_name["S4 cpu"][0].detail == "stage still running at teardown cutoff"
    assert took < SETTLE, took


def test_a_gpu_step_past_its_own_bound_is_reported_still_running() -> None:
    # refusal side of `settle_s`: a stage that outlives its bound is cut at stop + settle_s (+ one poll)
    release = threading.Event()

    def stuck() -> list[Outcome]:
        while not cancel.requested():
            time.sleep(0.01)
        release.wait(5)
        return [Outcome("S2 gpu_pass", oc.DONE, "late")]

    try:
        with cancel.scope():
            _stop_soon()
            began = time.monotonic()
            by_name = run_steps([Step("S2 gpu_pass", stuck, settle_s=0.3)], parallel=True, teardown_s=C)
            took = time.monotonic() - began
    finally:
        release.set()
    assert by_name["S2 gpu_pass"][0].detail == "stage still running at teardown cutoff"
    assert 0.3 <= took < 0.3 + 1.0, took


def test_the_stop_a_terminal_step_asks_for_is_anchored_at_its_terminal_publication(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # R1-P3-1 (D2-3, compose half): `first_stop()` must be `terminal_at`, never the owner's later wake. The compose
    # clock is a labelled TEST DOUBLE running 1 s behind, so `terminal_at` lies 1 s before the real now and a stop
    # stamped at the wake (no `at=`) is told apart without a race
    import curation.cli.compose as compose_mod

    class Behind:
        def __getattr__(self, name: str) -> Any:
            return getattr(time, name)

        @staticmethod
        def monotonic() -> float:
            return time.monotonic() - 1.0

    def terminal() -> list[Outcome]:
        raise SystemExit(3)

    monkeypatch.setattr(compose_mod, "time", Behind())
    with cancel.scope():
        with pytest.raises(SystemExit):
            run_steps([Step("S1 terminal", terminal)], parallel=True, teardown_s=C)
        stop = cancel.first_stop()
        assert stop is not None and stop < time.monotonic() - 0.5, stop


def test_the_wave_end_after_a_gpu_settle_moves_the_observation_epoch() -> None:
    # T3b / T13d: after a wave that waited past stop + C, the facts and `store.close` read observe_cutoff from the
    # wave end, so they keep one C instead of an expired stop + C
    with cancel.scope():
        _stop_soon()
        run_steps([_settling("S2 gpu_pass", 0.4)], parallel=True, teardown_s=C)
        ended = time.monotonic()
        stop = cancel.first_stop()
        cut = cancel.observe_cutoff(C)
        assert stop is not None and cut is not None
        assert cut >= ended + C - 0.05 > stop + C
