"""Rewind a process environment variable that production code sets on purpose (T-CIFIX-1205B), used by the root
conftest around every test. Platform note: `os.environ` behaves the same on Windows and Linux for these names."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def rewound(name: str) -> Iterator[None]:
    """Leave `os.environ[name]` as it was on entry (absent stays absent), whatever the body wrote or removed."""
    before = os.environ.get(name)
    try:
        yield
    finally:
        if before is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = before
