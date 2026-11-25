"""T-CIFIX6 RV1, RV3: the first shard failure signals the stop before its exception is rendered, so a rendering that
blocks cannot hold the decode pass past its teardown bound, and the record it reserves keeps the chain's terminal
rank, the exact type and the linked types. Real coordinator, shard runner and local store; `InlinePool` (through
`h.run_inline`) and the exceptions with blocking or failing hooks are labelled test doubles."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import stage_helpers as h
from curation.storage import Storage, StorageError
from curation.storage.errors import ReadOnlyError
from curation.storage.pool import detached_failure, reserved_failure, same_record
from curation.teardown import Body, describe

TEARDOWN_S = 0.5  # test-only: the profile's `runtime.teardown_timeout_s` for this pass
RETURN_S = 2.0  # test-only: the bound the pass must return in (four teardown intervals)
WAIT_S = 12.0  # test-only: the bound of every other wait of the test
UNSETTLED = "unsettled decode producers or shard writers at teardown cutoff"

entered, release = threading.Event(), threading.Event()


def _hold() -> None:
    entered.set()
    release.wait(WAIT_S)


def _pass_failing_with(
    root: Path,
    inp: Path,
    store: Storage,
    monkeypatch: pytest.MonkeyPatch,
    error: Callable[[], BaseException],
    hooked: bool = True,
) -> tuple[bool, BaseException | None]:
    """Run a one-image pass whose shard writer raises `error()`; return (ended within `RETURN_S` while a blocking hook
    was still held, the pass's error). The hold is released in `finally` and the pass waited for. `hooked=False`: no
    received code runs on the path any more (T-FAILCONV: the rank is read from the real type), so nothing is held."""
    entered.clear()
    release.clear()
    h.write_tree(inp, {"a/00.png": h.png(0, size=(40, 30))})
    settings = replace(h.settings_of(h.profile_values(root, inp)), teardown_timeout_s=TEARDOWN_S)

    def fail_to_open(*args: Any, **kwargs: Any) -> Any:
        raise error()

    monkeypatch.setattr(Storage, "shard_writer", fail_to_open)
    body = Body("cifix6-decode-pass", lambda: h.run_inline(store, settings))
    body.start()
    try:
        if hooked:
            assert entered.wait(WAIT_S), body.error
        returned = body.ended.wait(RETURN_S)  # c4f60a6: still running, the stop waited for the rendering
    finally:
        release.set()
        assert body.ended.wait(WAIT_S)
    return returned, body.error


def test_a_blocking_failure_rendering_never_holds_the_pass_past_its_teardown_bound(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    class SlowRenderError(RuntimeError):  # TEST DOUBLE: an exception whose rendering blocks
        def __str__(self) -> str:
            _hold()
            return "could not open shard"

    returned, error = _pass_failing_with(root, inp, store, monkeypatch, SlowRenderError)
    assert returned
    assert error is not None and not isinstance(error, KeyboardInterrupt)
    assert "SlowRenderError" in describe(error) and UNSETTLED in describe(error)


def test_a_hidden_interrupt_keeps_its_terminal_rank_while_the_rendering_blocks(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    # TEST DOUBLE: a blocking `__class__`; since T-FAILCONV no conversion reads it, so the pass is not held at all
    class SlowInterrupt(KeyboardInterrupt):
        @property  # type: ignore[misc]
        def __class__(self) -> type:
            _hold()
            return type(self)

    def masked() -> BaseException:
        try:
            raise SlowInterrupt("worker interrupted")
        except SlowInterrupt as interrupt:
            error = RuntimeError("cleanup masked the interruption")
            error.__cause__ = interrupt
            return error

    returned, error = _pass_failing_with(root, inp, store, monkeypatch, masked, hooked=False)
    assert returned and not entered.is_set()
    assert type(error) is KeyboardInterrupt  # 00cc0ab: a plain `Exception`, the interrupt lost its rank
    assert "hidden by: RuntimeError: cleanup masked the interruption" in describe(error)


def test_a_blocked_rendering_keeps_the_exact_type_and_the_linked_types(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    class BlockingArgument:  # TEST DOUBLE: an argument whose rendering blocks
        def __str__(self) -> str:
            _hold()
            return "shard 7"

    def caused() -> BaseException:
        error = RuntimeError(BlockingArgument())
        error.__cause__ = ValueError("bad shard header")
        return error

    returned, error = _pass_failing_with(root, inp, store, monkeypatch, caused)
    assert returned
    assert type(error) is RuntimeError  # 00cc0ab: a plain `Exception` with no message and no cause
    assert str(BaseException.__str__(error)) == "<BlockingArgument>"
    assert "linked: ValueError: bad shard header" in describe(error) and UNSETTLED in describe(error)


def test_a_failed_projection_leaves_the_named_record_and_no_second_failure(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    # TEST DOUBLE: its `__class__` getter and its rendering raise (T-FAILCONV: the conversion reads only the
    # rendering, whose failure leaves the record's own text, so no projection failure remains to note)
    class BrokenClassError(RuntimeError):
        @property  # type: ignore[misc]
        def __class__(self) -> type:
            raise OSError("class accessor failed")

        def __str__(self) -> str:
            entered.set()
            raise OSError("rendering failed")

    returned, error = _pass_failing_with(
        root, inp, store, monkeypatch, lambda: BrokenClassError("open failed")
    )
    assert returned
    assert type(error) is StorageError  # 00cc0ab: a generic `Exception` placeholder
    text = describe(error)
    assert text.startswith("StorageError: open failed") and UNSETTLED not in text
    assert "stage: " not in text  # no second collected failure


def test_an_exit_raised_by_the_rendering_never_becomes_the_outcome(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    # TEST DOUBLE: its `__class__` getter and its rendering raise `SystemExit(0)`
    class ExitDiagnostic(RuntimeError):
        @property  # type: ignore[misc]
        def __class__(self) -> type:
            raise SystemExit(0)

        def __str__(self) -> str:
            entered.set()
            raise SystemExit(0)

    returned, error = _pass_failing_with(
        root, inp, store, monkeypatch, lambda: ExitDiagnostic("storage write failed")
    )
    assert returned
    assert (
        type(error) is StorageError
    )  # 5efe9cb: `SystemExit(0)`, a diagnostic access ended the pass "cleanly"
    text = describe(error)  # T-FAILCONV: the failed rendering leaves the record's text; nothing to note
    assert text.startswith("StorageError: storage write failed") and "stage: " not in text


def test_a_rendering_that_impersonates_an_interrupt_never_replaces_the_reserved_failure(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    class ImpersonatingDiagnostic(RuntimeError):  # TEST DOUBLE: its `__class__` claims `KeyboardInterrupt`
        @property  # type: ignore[misc]
        def __class__(self) -> type:
            return KeyboardInterrupt

        def __str__(self) -> str:
            entered.set()
            return "storage write failed"

    returned, error = _pass_failing_with(
        root, inp, store, monkeypatch, lambda: ImpersonatingDiagnostic("storage write failed")
    )
    assert returned
    assert type(error) is StorageError  # 5efe9cb: a manufactured `KeyboardInterrupt()` replaced it
    # T-FAILCONV: the projection ranks by the real type, so it agrees with the reservation
    text = describe(error)
    assert text.startswith("StorageError: storage write failed") and "stage: " not in text


def test_the_reservation_keeps_a_read_only_error_like_the_projection() -> None:
    error = ReadOnlyError("write", "shards/example", "local")
    reserved, projected = reserved_failure(error), detached_failure(error)
    assert type(reserved) is ReadOnlyError and type(projected) is ReadOnlyError  # 5efe9cb: `StorageError`
    fields = ("operation", "key", "backend")
    assert [getattr(reserved, f) for f in fields] == [getattr(projected, f) for f in fields]
    assert str(reserved) == str(projected) and same_record(projected, reserved)


# ---- T-TESTHYG H4: `same_record` compares the exit code of two exits -------------------------------------------------
@pytest.mark.parametrize(
    ("projected", "reserved", "agree"),
    [
        (SystemExit(3), SystemExit(3), True),
        (SystemExit(3), SystemExit(4), False),  # the mutant that drops the exit-code comparison says True
        (SystemExit(0), SystemExit(None), False),  # `SystemExit(None).code` stays None, not 0
        (SystemExit(None), SystemExit(None), True),
        (SystemExit(3), RuntimeError("x"), False),
        (RuntimeError("x"), SystemExit(3), False),
        (RuntimeError("x"), RuntimeError("y"), True),  # same exact type: the text is not compared
        (ValueError("x"), RuntimeError("x"), False),
        (KeyboardInterrupt(), SystemExit(2), False),
    ],
    ids=[
        "same-code",
        "different-code",
        "zero-against-none",
        "none-both",
        "exit-against-ordinary",
        "ordinary-against-exit",
        "same-type-other-text",
        "other-type",
        "interrupt-against-exit",
    ],
)
def test_same_record_compares_the_exact_type_and_the_exit_code(
    projected: BaseException, reserved: BaseException, agree: bool
) -> None:
    assert same_record(projected, reserved) is agree


def test_same_record_reads_a_non_integer_exit_payload_as_code_one() -> None:
    assert same_record(SystemExit("quit"), SystemExit(1)) and same_record(
        SystemExit("quit"), SystemExit("other")
    )
    assert not same_record(SystemExit("quit"), SystemExit(2))


# ---- T-TESTHYG H5: the payload note of a non-integer exit is recorded once -------------------------------------------
def test_a_non_integer_exit_payload_note_is_recorded_once_when_the_projection_agrees(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    def quits() -> BaseException:
        entered.set()  # the helper waits for a hook; this failure has none
        return SystemExit("shard writer quit")

    returned, error = _pass_failing_with(root, inp, store, monkeypatch, quits)
    assert returned and type(error) is SystemExit and error.code == 1
    assert list(getattr(error, "__notes__", ())).count("shard writer quit") == 1


def test_a_linked_failure_note_is_recorded_once_when_the_projection_agrees(
    root: Path, inp: Path, store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    def caused() -> BaseException:
        entered.set()
        error = RuntimeError("could not open shard")
        error.__cause__ = ValueError("bad shard header")
        return error

    returned, error = _pass_failing_with(root, inp, store, monkeypatch, caused)
    assert returned and type(error) is RuntimeError
    assert list(getattr(error, "__notes__", ())).count("linked: ValueError: bad shard header") == 1
