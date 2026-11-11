"""One bounded retry helper for the Windows `PermissionError` of a state-file read that races another writer's replace
(storage layer follow-up F3: the layer does not retry its reads)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


def retry_permission_error(fn: Callable[[], T], *, retries: int, wait_s: float) -> T:
    """Call `fn`; on `PermissionError` wait `wait_s` and call again, at most `retries` more times (both profile
    values: `runtime.retry_limit` and `storage.posix.replace_retries.backoff_s`), then raise it."""
    attempts = retries + 1
    for n in range(attempts):
        try:
            return fn()
        except PermissionError:
            if n == attempts - 1:
                raise
            time.sleep(wait_s)
    raise AssertionError("unreachable")
