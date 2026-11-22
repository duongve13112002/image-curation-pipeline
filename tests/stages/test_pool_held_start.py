"""Public close races a replacement reservation, future cancellation and late adoption."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from decode_lifecycle_doubles import Handle, open_pool

from curation import cancel
from curation.decode.pool import PoolError


def test_late_start_owns_its_pid_after_immutable_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, late = Handle(71), Handle(72)
    gate = threading.Event()
    pool = open_pool(monkeypatch, [first, late], tmp_path, workers=1, late=gate)
    future = pool.submit(b"queued")
    first.exit(9)
    try:
        deadline = time.monotonic() + 4
        with cancel.publications:
            while len(pool._history) < 2 or pool._history[1].end is None:
                remaining = deadline - time.monotonic()
                assert remaining > 0
                cancel.publications.wait(min(0.05, remaining))
        with pytest.raises(PoolError, match="unresolved"):
            pool.close()
        (row,) = pool.unsettled
        assert row.pid is None and row.issued is None and row.generation == 2
        assert isinstance(future.exception(timeout=0), PoolError)
        assert isinstance(pool.submit(b"late").exception(timeout=0), PoolError)
        assert late.kills == 0
    finally:
        gate.set()
    assert late.entered.wait(4) and late.kills == 1
    with pytest.raises(PoolError):
        pool.close()
    assert pool.unsettled == (row,)


def test_close_fails_pending_and_preserves_cancelled_future(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = open_pool(monkeypatch, [Handle(73)], tmp_path)
    one, two = pool.submit(b"a"), pool.submit(b"b")
    assert one.cancel()
    pool.close()
    assert one.cancelled() and isinstance(two.exception(timeout=0), PoolError)
    pool.close()
