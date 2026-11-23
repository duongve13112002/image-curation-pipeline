"""Signal and exit custody through public DecodePool.close. Numeric handles here are labelled doubles."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from decode_lifecycle_doubles import Handle, open_pool

from curation.cancel import Cancelled
from curation.decode.pool import PoolError


@pytest.mark.parametrize("error", [RuntimeError("signal refused"), OSError("native signal failed")])
@pytest.mark.parametrize("held", [True, False])
def test_failed_or_held_signal_cannot_delay_another_pid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception, held: bool
) -> None:
    first, second = Handle(701, failure=error), Handle(702)
    if held:
        first.hold = threading.Event()
    pool = open_pool(monkeypatch, [first, second], tmp_path)
    try:
        with pytest.raises(PoolError, match="unresolved"):
            pool.close()
        (row,) = pool.unsettled
        assert row.pid == 701 and row.issued is not None and row.signal_entered is not None
        assert row.exit_code is None and bool(row.signal_error) is (not held)
        assert second.entered.is_set() and second.code == -9
        assert first.kills == second.kills == 1
        assert threading.get_ident() not in second.reads
        with pytest.raises(PoolError):
            pool.close()
        assert pool.unsettled == (row,) and first.kills == second.kills == 1
    finally:
        first.exit(0)
        if first.hold:
            first.hold.set()


def test_an_unreadable_status_and_peer_signal_share_one_cutoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    children = [Handle(40 + i, unknown=True) for i in range(4)]
    pool = open_pool(monkeypatch, children, tmp_path)
    began = time.monotonic()
    with pytest.raises(PoolError):
        pool.close()
    elapsed = time.monotonic() - began
    assert 0.1 <= elapsed < 0.8
    assert [r.pid for r in pool.unsettled] == [40, 41, 42, 43]
    assert len({r.deadline for r in pool.unsettled}) == 1
    for handle in children:
        assert handle.kills == 1 and threading.get_ident() not in handle.reads
    with pytest.raises(PoolError):
        pool.close()
    assert all(h.kills == 1 for h in children)


@pytest.mark.parametrize("genuine", [False, True])
def test_terminal_signal_outranks_other_failures_after_all_tickets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, genuine: bool
) -> None:
    one = Handle(31, failure=Cancelled("stop"))
    two = Handle(32, failure=KeyboardInterrupt() if genuine else RuntimeError("failed"))
    three = Handle(33)
    pool = open_pool(monkeypatch, [one, two, three], tmp_path)
    try:
        with pytest.raises(KeyboardInterrupt if genuine else Cancelled) as caught:
            pool.close()
        assert type(caught.value) is (KeyboardInterrupt if genuine else Cancelled)
        assert "TimeoutExpired" not in str(caught.value)
        assert three.code == -9 and [h.kills for h in (one, two, three)] == [1, 1, 1]
    finally:
        one.exit(0)
        two.exit(0)


def test_an_already_confirmed_exit_is_never_signalled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    child = Handle(51)
    pool = open_pool(monkeypatch, [child], tmp_path)
    monkeypatch.setattr(pool, "_scan", lambda g: 0.05)  # hold replacement admission at the observation seam
    child.exit(0)
    end = pool._history[0].end
    assert end is not None and end.observed.wait(3) and end.code == 0
    pool.close()
    pool.close()
    assert child.kills == 0 and pool.alive_pids() == []
