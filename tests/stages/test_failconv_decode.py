"""T-FAILCONV (decision 523): the decode manager and the decode preflight settle a failure whose `__class__` getter
raises: the manager publishes its failure and fences; the preflight seals with the converted failure."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import pytest

from curation import cancel
from curation.decode import pool as decode_pool
from curation.decode import run as decode_run
from curation.storage.errors import ReadOnlyError, StorageError
from curation.teardown import observe_preflight


def _thrower(text: str) -> BaseException:
    """TEST DOUBLE: an ordinary received failure whose `__class__` getter raises."""

    def getter(self: object) -> type:
        raise RuntimeError("getter raised")

    failure: BaseException = type("Thrower", (ValueError,), {"__class__": property(getter)})(text)
    return failure


def test_the_decode_manager_publishes_and_fences_when_its_clock_raises_a_throwing_getter() -> None:
    fenced: list[float] = []

    def clock() -> float:
        raise _thrower("injected clock failed")

    manager: Any = decode_pool.DecodePool.__new__(decode_pool.DecodePool)  # TEST DOUBLE state: `_run` only
    manager._closed = False
    manager._observe_retirements = lambda began: None
    manager._workers = [object()]
    manager._clock = clock
    manager._manager_terminal = None
    manager._failed = None
    manager._interval = 0.1
    manager._fence = fenced.append
    manager._manager_done = False
    try:
        manager._run()
    except BaseException as exc:  # noqa: BLE001 - the defect: the handler itself raised
        raised: BaseException | None = exc
    else:
        raised = None
    assert manager._manager_done
    assert type(manager._failed) is decode_pool.PoolError, f"handler raised {type(raised).__name__}"
    assert "Thrower" in str(manager._failed)  # a non-`PoolError` failure is reported by its real type name
    assert len(fenced) == 1 and raised is None


def _unfielded(text: str) -> BaseException:
    """TEST DOUBLE: an exact `ReadOnlyError` built without its fields: the rendering conversion raises on it, so
    only the total conversion (its trusted record) settles it."""
    return ReadOnlyError.__new__(ReadOnlyError, text)


@pytest.mark.parametrize("make", [_thrower, _unfielded], ids=["throwing getter", "unfielded"])
def test_a_preflight_failure_with_a_throwing_getter_seals_with_the_converted_failure(
    make: Callable[[str], BaseException],
) -> None:
    def action() -> None:
        raise make("preflight read failed")

    # Unsealed, the owner's deadline renews on every wake and the wait never ends: `operation_deadline` bounds the
    # test, so the defect shows as `OperationCutoff` instead of a hang.
    with cancel.scope(), pytest.raises(BaseException) as info:  # noqa: PT011 - an unsealed wait is the defect
        observe_preflight(
            "S1",
            "failconv preflight",
            2.0,
            action,
            project_error=decode_run._decode_failure,
            operation_deadline=time.monotonic() + 5.0,
        )
    assert type(info.value) is StorageError, type(info.value)
    assert "preflight read failed" in str(info.value)
