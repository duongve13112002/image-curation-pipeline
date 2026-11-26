"""Fix round 3 (T-030PP): abandoned custody never retains a caller frame (RR2-3, design B line 1109), and a pre-PID
sampler start is bounded from admission (Claude F1, design lines 1021 and 1078).

Every fault is a labelled in-process double; no child process is created and every gate is released in `finally`.
"""

from __future__ import annotations

import gc
import queue
import threading
import time
import weakref
from types import SimpleNamespace
from typing import Any

from curation import cancel
from curation.gpu_pass.channel import ResultChannel
from curation.gpu_pass.errors import GpuPassError
from curation.gpu_pass.run import PassReport, teardown
from curation.timing import UtilizationSampler

CLOCK = 0.3  # test-only: the dev profile's teardown_timeout_s (decision 445)
ALLOWANCE = 0.15  # test-only: host wake-up allowance; the defect kept waiting for 5 x CLOCK


class _Sentinel:
    """A caller-owned object; its weak reference must clear when the caller frame ends."""


def test_abandoned_worker_channel_retains_caller_frame() -> None:
    """Named after the reviewer's defect probe; asserts zero caller references in custody."""
    gate = threading.Event()

    class HeldRaw:
        """Labelled double: the native result read stays held until the test releases it."""

        def get(self, timeout: float | None = None) -> Any:
            gate.wait(10)
            raise queue.Empty

        def get_nowait(self) -> Any:
            return self.get()

    launcher: Any = SimpleNamespace(close_queue=lambda value: None)
    from curation.gpu_pass.bounds import WorkerBounds

    results = ResultChannel(HeldRaw(), WorkerBounds(0.2, 0.05, 0.2, 0.2))  # test-only bounds

    def caller() -> weakref.ref[_Sentinel]:
        sentinel = _Sentinel()
        ref = weakref.ref(sentinel)
        try:
            teardown({}, results, launcher, 0.05, PassReport("probe"))
        except GpuPassError as exc:
            assert results.settle_failure is not exc
            assert results.settle_failure is not None and results.settle_failure.__traceback__ is None
        else:
            raise AssertionError("a held result reader must fail the settlement")
        try:
            teardown({}, results, launcher, 0.05, PassReport("probe"))
        except GpuPassError as exc:
            assert exc is not results.settle_failure  # every caller receives its own diagnostic
        else:
            raise AssertionError("a repeated settlement reports the sealed failure")
        return ref

    gc.disable()
    try:
        with cancel.scope():
            ref = caller()
            held = not gate.is_set()
            assert held and ref() is None
    finally:
        gc.enable()
        gate.set()
        results.retire()


def test_held_pre_pid_sampler_start_is_bounded() -> None:
    """With no stop recorded, a spawn held before a PID exists ends at admission + teardown_timeout_s."""
    gate = threading.Event()
    out: dict[str, Any] = {}

    def held_popen(argv: Any, **_kw: Any) -> Any:
        gate.wait(30)
        raise OSError("probe gate released: no process was created")

    sampler = UtilizationSampler("probe-sampler", 1.0, [0], popen=held_popen, teardown_timeout_s=CLOCK)

    def start() -> None:
        began = time.monotonic()
        try:
            sampler.start()
            out["outcome"] = "returned"
        except BaseException as exc:  # noqa: BLE001 - recorded for the assertion
            out["outcome"] = type(exc).__name__
        out["elapsed_s"] = time.monotonic() - began

    thread = threading.Thread(target=start, daemon=True)
    try:
        thread.start()
        thread.join(CLOCK + ALLOWANCE)
        during_hold = dict(out)
    finally:
        gate.set()
        thread.join(10)
    assert during_hold.get("outcome") not in (None, "returned"), during_hold
    assert during_hold["elapsed_s"] <= CLOCK + ALLOWANCE, during_hold
