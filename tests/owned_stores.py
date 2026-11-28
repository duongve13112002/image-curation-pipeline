"""Stores a test helper opened for the test that asked for it, closed by the root conftest when that test ends, on every
outcome (T-TESTHYG2). A helper that returns a store and a test that raises before its own close left the store's pool
threads alive until a later garbage collection; the pool-thread guard of `tests/conftest.py` names such a test.

Module- and session-scoped fixtures open their stores before the per-test mark, so the per-test close never touches them.
Platform note: nothing here depends on the OS."""

from __future__ import annotations

from typing import TypeVar

from curation.storage import Storage

S = TypeVar("S", bound=Storage)
_OWNED: list[Storage] = []


def own(store: S) -> S:
    """Register `store` with the running test and return it unchanged."""
    _OWNED.append(store)
    return store


def mark() -> int:
    """The position after which a store belongs to the test that starts now."""
    return len(_OWNED)


def close_since(position: int) -> None:
    """Close every store registered after `position` (a repeated close of a closed store is a no-op); the first failure
    is raised after every store was tried."""
    failures: list[BaseException] = []
    while len(_OWNED) > position:
        try:
            _OWNED.pop().close()
        except BaseException as exc:  # noqa: BLE001 - re-raised below, after every store was tried
            failures.append(exc)
    if failures:
        raise failures[0]
