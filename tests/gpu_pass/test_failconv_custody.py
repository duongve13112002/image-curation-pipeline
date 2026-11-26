"""T-FAILCONV (decision 523): a worker lane whose start fails with a throwing `__class__` getter reports the failure;
`start()` never returns with no worker and no error."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest

from curation import cancel
from curation.gpu_pass.bounds import WorkerBounds
from curation.gpu_pass.custody import WorkerLane
from curation.storage.errors import ReadOnlyError, StorageError


def _thrower(text: str) -> BaseException:
    """TEST DOUBLE: an ordinary received failure whose `__class__` getter raises."""

    def getter(self: object) -> type:
        raise RuntimeError("getter raised")

    failure: BaseException = type("Thrower", (ValueError,), {"__class__": property(getter)})(text)
    return failure


def _unfielded(text: str) -> BaseException:
    """TEST DOUBLE: an exact `ReadOnlyError` built without its fields: the rendering conversion raises on it."""
    return ReadOnlyError.__new__(ReadOnlyError, text)


class _FailingLauncher:
    """TEST DOUBLE launcher: the job queue cannot be created, so no process ever starts."""

    def __init__(self, make: Callable[[str], BaseException]) -> None:
        self.make = make

    def new_queue(self) -> Any:
        raise self.make("job queue creation failed")


@pytest.mark.parametrize("make", [_thrower, _unfielded], ids=["throwing getter", "unfielded"])
def test_a_lane_start_failed_by_a_throwing_getter_raises_the_failure(
    make: Callable[[str], BaseException],
) -> None:
    lane = WorkerLane("failconv", "scores", 0, _FailingLauncher(make))  # type: ignore[arg-type]
    with cancel.scope(), pytest.raises(BaseException) as info:  # noqa: PT011 - a silent return is the defect
        lane.start(SimpleNamespace, None, WorkerBounds(2.0, 2.0, 2.0, 2.0))  # test-only bounds
    assert lane.ended and not lane.started
    assert type(info.value) is StorageError, type(info.value)
    assert "job queue creation failed" in str(info.value)
