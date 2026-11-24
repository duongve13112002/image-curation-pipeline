"""T-TESTHYG H3: the process-global registries of unsettled external commands start every test empty, so a test that
expects exactly one row does not meet the row an earlier test left on purpose. The first test leaves a row, the second
(the next one in this file) must not see it. Under `-n` they may run on different workers, where the second passes
trivially; the serial run is the check."""

from __future__ import annotations

from typing import Any

from curation import timing
from curation.gpu_pass import devices


class Unsettled:
    """TEST DOUBLE: a command record that never settles."""

    settled = False


def test_a_test_may_leave_unsettled_rows_in_both_registries() -> None:
    left: Any = Unsettled()
    timing._abandoned.append((left, "timing-row"))  # type: ignore[arg-type]
    devices._owned.append((left, "device-row"))  # type: ignore[arg-type]
    assert [*timing.unsettled(), *devices.unsettled()] == ["timing-row", "device-row"]  # type: ignore[comparison-overlap]


def test_the_next_test_starts_with_both_registries_empty() -> None:
    assert timing.unsettled() == [] and devices.unsettled() == []
