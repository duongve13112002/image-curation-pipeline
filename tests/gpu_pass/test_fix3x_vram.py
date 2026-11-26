"""T-030PP extra round 1, step 2: the VRAM availability wait is bound to the recorded stop clock (class a, design B07).

Failed on `5d4062e`: the lane slept its whole `poll_s` past the stop, re-probed after the owner had returned, and the
owner returned only at the teardown cutoff with an abandoned row.
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from typing import Any, cast

from curation import cancel
from curation.gpu_pass import devices

TEARDOWN_S = 0.3  # test-only: the stop clock (`runtime.teardown_timeout_s`)
POLL_S = 0.5  # test-only: `runtime.vram_check.poll_s`, longer than the stop clock
STOP_AFTER_S = 0.05  # test-only: when the stop is recorded, during the first pause


class _Busy:
    """A probe double: GPU 0 always has 1 MiB free of 8192, so the availability wait never ends by itself."""

    allowance_s = (
        0.0  # test-only: the `VramProbe` member; 0.0 is the fallback `read_allowance` already applied
    )

    def __init__(self) -> None:
        self.reads: list[float] = []

    def read(self) -> dict[int, devices.VramReading]:
        self.reads.append(time.monotonic())
        return {0: devices.VramReading(0, 8191.0, 8192.0)}


def test_stop_during_the_availability_wait_ends_it_by_the_cutoff() -> None:
    settings = SimpleNamespace(
        gpus=(0,),
        teardown_timeout_s=TEARDOWN_S,
        vram_budget_gb=1.0,
        vram_check=SimpleNamespace(before=True, query_timeout_s=1.0, wait_timeout_s=60.0, poll_s=POLL_S),
    )
    probe = _Busy()
    errors: list[BaseException] = []
    stops: list[float] = []

    def stop() -> None:
        time.sleep(STOP_AFTER_S)
        stops.append(time.monotonic())
        cancel.request("test stop during the availability wait")

    with cancel.scope():
        stopper = threading.Thread(target=stop, daemon=True)
        stopper.start()
        try:
            devices.device_baseline(cast(Any, settings), probe, sleep=time.sleep, clock=time.monotonic)
        except BaseException as error:  # noqa: BLE001 - the public result under test
            errors.append(error)
        returned = time.monotonic()
        stopper.join(1)
        reads_at_return = len(probe.reads)
        time.sleep(POLL_S + TEARDOWN_S)  # past the next poll the old code would make
    assert len(errors) == 1 and isinstance(errors[0], cancel.Cancelled), errors
    assert "availability" in str(errors[0])
    assert returned - stops[0] < TEARDOWN_S, f"returned {returned - stops[0]:.3f} s after the stop"
    # 1 discovery read + 1 availability read; no probe after the stop, neither before nor after the return
    assert reads_at_return == 2 and len(probe.reads) == 2, probe.reads
