"""Fix round 3 (T-030PP): the forced route inherits the first stop's clock (Claude F2) and its sweep waits for a
signal call still pending after the child's observed exit (Claude F3). Doubles are labelled; no process is signalled.
"""

from __future__ import annotations

import threading
import time

from curation import cancel

CLOCK = 0.2  # test-only teardown clock


def test_third_press_inherits_first_stop_clock() -> None:
    with cancel.scope():
        cancel.bind_teardown(CLOCK)
        cancel.request("first stop")
        first = cancel.first_stop()
        assert first is not None
        time.sleep(0.05)  # test-only: the forced read happens several clock ticks after the first stop
        assert cancel.forced_deadline() == first + CLOCK


def _exited_child_with_pending_signal() -> cancel.Child:
    """Labelled double: the OS exit was observed while its kill call has not returned."""
    child = cancel.Child("worker", "probe")
    child.handle, child.pid, child.code = object(), 97, 0
    child.issued = time.monotonic()
    return child


def test_sweep_waits_for_signal_pending_after_exit() -> None:
    child = _exited_child_with_pending_signal()
    registry = cancel.Children()
    registry._entries.append(child)

    def finish_signal() -> None:
        time.sleep(0.1)  # test-only: the kill call returns after the sweep began waiting
        with cancel.publications:
            child.entered = child.issued
            child.kill_returned = True
            child.signal_finished = True
            cancel.publications.notify_all()

    threading.Thread(target=finish_signal, daemon=True).start()
    lines = registry.sweep(time.monotonic() + 2.0)
    assert lines == [f"killed and confirmed: {child.text()} (exit code 0)"], lines


def test_sweep_reports_unsettled_signal_at_deadline() -> None:
    child = _exited_child_with_pending_signal()
    registry = cancel.Children()
    registry._entries.append(child)
    began = time.monotonic()
    lines = registry.sweep(began + CLOCK)
    assert time.monotonic() - began >= CLOCK - 0.02  # test-only: one clock tick of tolerance
    assert lines == [f"signal call unsettled: {child.text()} (exit code 0)"], lines
