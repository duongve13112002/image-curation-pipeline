"""T-CIFIX6 F4: a pass that stops its own clock after a failure is not a cooperative cancellation.

`Completion.value()` waits on a completion no thread finishes; the stop comes either from the owner's `StopClock`
(a failure of another thread of the pass) or from a recorded command stop. Only the second is `Cancelled`, which is
a `KeyboardInterrupt` and outranks every error in `Teardown.resolve`."""

from __future__ import annotations

import threading
from collections.abc import Callable

from curation import cancel
from curation.storage.completion import Completion, StopClock
from curation.storage.pool import Unsettled
from curation.teardown import Teardown

INTERVAL_S = 5.0  # test-only: longer than the test, so only the stop under test can end the wait
WAIT_S = 10.0  # test-only: the bound of every join


def _value_after(stop: Callable[[StopClock], object]) -> BaseException:
    """Run `value()` on an unfinished completion in a thread, apply `stop` once it waits, return what it raised."""
    clock = StopClock(INTERVAL_S)
    pending: Completion[int] = Completion("held read", clock)
    raised: list[BaseException] = []

    def consume() -> None:
        try:
            pending.value()
        except BaseException as exc:  # noqa: BLE001 - the outcome under test
            raised.append(exc)

    worker = threading.Thread(target=consume, name="cifix6-consumer", daemon=True)
    worker.start()
    stop(clock)
    worker.join(WAIT_S)
    assert not worker.is_alive() and len(raised) == 1
    assert pending.discarded and pending.finished  # the abandoned wait gave the completion up
    return raised[0]


def test_a_clock_stopped_by_the_owner_raises_an_ordinary_error_that_never_outranks_the_cause() -> None:
    raised = _value_after(lambda clock: clock.stop())
    assert type(raised) is Unsettled and not isinstance(raised, KeyboardInterrupt)  # 99166e7: `Cancelled`
    assert "held read abandoned" in str(raised)
    cause = RuntimeError("disk on fire")
    chosen = Teardown(None, []).resolve([cause, raised])
    assert chosen is cause  # 99166e7: the induced `Cancelled` won and the pass raised a `KeyboardInterrupt`


def test_a_recorded_stop_still_raises_the_cooperative_cancellation() -> None:
    def recorded_stop(clock: StopClock) -> None:
        cancel.request("cifix6 stop")
        clock.stop()

    with cancel.scope():
        raised = _value_after(recorded_stop)
    assert type(raised) is cancel.Cancelled
    assert "stopped while waiting for held read" in str(raised)
