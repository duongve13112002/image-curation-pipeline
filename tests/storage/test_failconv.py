"""T-FAILCONV (review 9 F24, F25; decision 523): a caught exception is ranked from its real type and MRO, never from
an overridable `__class__`, and its rendered text is kept only as an exact `str` (no received object survives)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

import storage_fixtures  # noqa: F401 - registers and loads the derandomized `ci` Hypothesis profile
from curation import cancel
from curation.storage import pool as pool_mod
from curation.storage.completion import Completion, StopClock
from curation.storage.errors import StorageError
from curation.storage.shards import ShardWriter
from curation.teardown import RecordedInterrupt


def _claiming(base: type[BaseException], claim: object) -> type[BaseException]:
    """TEST DOUBLE: a received class whose `__class__` lies (`claim` a class) or raises (`claim == "raise"`)."""
    if claim == "raise":

        def getter(self: object) -> type:
            raise RuntimeError("getter raised")

        return type("Thrower", (base,), {"__class__": property(getter)})
    return type("Liar", (base,), {"__class__": property(lambda self: claim)})


class _Echo(str):
    """TEST DOUBLE: a rendering that keeps a reference to its exception (F25)."""

    owner: object = None


def _echoing(base: type[BaseException]) -> type[BaseException]:
    def render(self: BaseException) -> str:
        text = _Echo("source failed")
        text.owner = self
        return text

    return type("Echoing", (base,), {"__str__": render})


def _pool() -> pool_mod.BoundedPool:
    return pool_mod.BoundedPool(2, "failconv", map_timeout_s=30.0, teardown_timeout_s=1.0)


@pytest.mark.parametrize("where", ["unit failure", "source failure"])
def test_a_failure_whose_class_claims_an_interrupt_is_reported_as_the_source_failure(where: str) -> None:
    liar = _claiming(ValueError, KeyboardInterrupt)

    def fn(item: int) -> int:
        if where == "unit failure" and item == 1:
            raise liar("source failed")
        return item

    def items() -> Iterator[int]:
        yield 0
        if where == "source failure":
            raise liar("source failed")
        yield 1

    pool = _pool()
    try:
        with pytest.raises(BaseException) as info:  # noqa: PT011 - an escaped interrupt is the defect under test
            pool.map(fn, items())
    finally:
        pool.close()
    assert type(info.value) is StorageError, type(info.value)
    assert "source failed" in str(info.value)


def test_a_sealed_failure_holds_exact_text_never_the_received_rendering() -> None:
    record: Completion[int] = Completion("failconv read", StopClock(1.0))
    record.fail(_echoing(ValueError)("source failed"))
    assert record.error is not None
    text = record.error.args[0]
    assert type(text) is str and text == "source failed"


_BASES: tuple[type[BaseException], ...] = (
    ValueError,
    RuntimeError,
    OSError,
    KeyError,
    StorageError,
    Exception,
    cancel.Cancelled,
    KeyboardInterrupt,
    SystemExit,
    GeneratorExit,
    RecordedInterrupt,
    BaseException,
)


def _expected(base: type[BaseException]) -> type[BaseException]:
    """The oracle: `teardown._kind`'s order over the real MRO, mapped to the type `converted_failure` builds for a
    received subclass (never one of the exact kept types)."""
    if issubclass(base, cancel.Cancelled):
        return cancel.Cancelled
    if issubclass(base, SystemExit):
        return SystemExit
    if issubclass(base, KeyboardInterrupt):
        return KeyboardInterrupt
    if not issubclass(base, Exception):
        return RecordedInterrupt
    return StorageError


@given(
    base=st.sampled_from(_BASES),
    claim=st.sampled_from([None, "raise", *_BASES]),
    echo=st.booleans(),
    text=st.text(max_size=12),
)
def test_the_rank_of_a_converted_failure_is_its_real_type_whatever_it_claims_or_renders(
    base: type[BaseException], claim: object, echo: bool, text: str
) -> None:
    cls = _echoing(base) if echo else base
    if claim is not None:
        cls = _claiming(cls, claim)
    elif not echo:
        cls = type("Received", (base,), {})
    exc = cls(text)
    result = pool_mod.converted_failure(exc)
    assert result is not exc
    assert type(result) is _expected(base)
    assert all(type(arg) is not _Echo for arg in BaseException.__dict__["args"].__get__(result))


def test_a_shard_writer_exit_ranks_the_body_failure_by_its_real_type() -> None:
    aborted: list[bool] = []
    writer: Any = ShardWriter.__new__(ShardWriter)  # TEST DOUBLE state: only `__exit__`'s collaborators
    writer.abort = lambda: aborted.append(True)
    writer._end = lambda: None
    thrower = _claiming(ValueError, "raise")("body failed")
    # a raising `__class__` getter must not replace the body failure
    writer.__exit__(type(thrower), thrower, None)
    interrupt = _claiming(KeyboardInterrupt, ValueError)()
    writer.__exit__(type(interrupt), interrupt, None)  # an interrupt claiming to be ordinary is not aborted
    assert aborted == [True]
