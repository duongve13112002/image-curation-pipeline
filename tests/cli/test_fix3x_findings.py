"""T-030PP extra round 1: permanent regressions for Codex re-review 3 (RR3-1 to RR3-4). Each failed on `5d4062e`.

RR3-1: a formatter that raises after a stage published its terminal never replaces it, nor turns an ordinary
failure into a terminal. RR3-2/RR3-4: `teardown.copy_diagnostic` runs no code of the received class on an owner and
keeps the structured `OSError` fields. RR3-3: a start held between its START mapping and its stream mappings is in
command custody, so a forced seal publishes its row and names the missing stream backing without waiting.
"""

from __future__ import annotations

import json
import mmap
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation import cancel, exit_record
from curation.cli import compose
from curation.cli import outcome as oc
from curation.storage.layer import Storage
from curation.teardown import copy_diagnostic


def _wrapped_exit(fail: type[BaseException]) -> tuple[object, list[int]]:
    """A stage that raises a wrapper hiding `SystemExit(7)`; the wrapper's formatter raises `fail` once."""
    calls: list[int] = []

    class Wrapper(OSError):
        def __str__(self) -> str:
            calls.append(threading.get_ident())
            raise fail() if fail is not SystemExit else SystemExit(9)

    def stage() -> list[oc.Outcome]:
        try:
            raise SystemExit(7)
        except SystemExit as terminal:
            raise Wrapper("legitimate wrapper") from terminal

    with cancel.scope():
        try:
            result = compose.run_steps([compose.Step("wrapped", stage)], parallel=False, teardown_s=0.05)
        except BaseException as error:  # noqa: BLE001 - the public result under test
            return error, calls
    return result, calls


@pytest.mark.parametrize(
    "fail", [SystemExit, KeyboardInterrupt, cancel.Cancelled], ids=["exit9", "interrupt", "cancel"]
)
def test_rr3_1_formatter_terminal_never_replaces_published_exit(fail: type[BaseException]) -> None:
    error, calls = _wrapped_exit(fail)
    assert len(calls) == 1  # the formatter ran once, on the stage body
    assert type(error) is SystemExit and error.code == 7, (type(error), getattr(error, "code", None))
    notes = " ".join(getattr(error, "__notes__", ()))
    assert "hidden by: Wrapper: unrenderable diagnostic" in notes


def test_rr3_1_formatter_terminal_keeps_an_ordinary_failure_ordinary() -> None:
    """Class member: an ordinary failure whose formatter raises `KeyboardInterrupt` stays a failed outcome; the
    run is not stopped and the next independent step still runs."""

    class Loud(ValueError):
        def __str__(self) -> str:
            raise KeyboardInterrupt

    def bad() -> list[oc.Outcome]:
        raise Loud("ordinary")

    ran: list[bool] = []

    def good() -> list[oc.Outcome]:
        ran.append(True)
        return [oc.Outcome("good", oc.DONE)]

    with cancel.scope():
        result = compose.run_steps(
            [compose.Step("bad", bad), compose.Step("good", good)], parallel=False, teardown_s=0.05
        )
    assert [o.status for o in result["bad"]] == [oc.FAILED]
    assert result["bad"][0].detail.startswith("Loud")
    assert ran == [True] and [o.status for o in result["good"]] == [oc.DONE]
    assert compose.RUN_KEY not in result


class _Meta(type):
    def __getattribute__(cls, name: str) -> Any:  # a hook the copy must never reach
        _HOOKS.append(f"meta.{name}")
        return type.__getattribute__(cls, name)


_HOOKS: list[str] = []


class _Hostile(OSError, metaclass=_Meta):
    def __new__(cls, *args: object) -> _Hostile:
        _HOOKS.append("new")
        return super().__new__(cls, *args)

    def __init__(self, *args: object) -> None:
        _HOOKS.append("init")
        super().__init__(*args)

    def __getattribute__(self, name: str) -> Any:
        _HOOKS.append(f"get.{name}")
        return object.__getattribute__(self, name)

    def __setattr__(self, name: str, value: object) -> None:
        _HOOKS.append(f"set.{name}")
        object.__setattr__(self, name, value)

    def add_note(self, note: str) -> None:
        _HOOKS.append("add_note")


def test_rr3_2_copy_diagnostic_runs_no_received_code() -> None:
    """Every owner-side `copy_diagnostic` (class of RR3-2): 0 constructor, accessor, metaclass or note hooks."""
    error = _Hostile(2, "missing", "fixture-backend.parquet")
    BaseException.add_note(error, "kept note")
    BaseException.__dict__["__dict__"].__get__(error)["report"] = ("value", 1)
    _HOOKS.clear()
    copied = copy_diagnostic(error)
    assert _HOOKS == []
    hooks_after = list(_HOOKS)
    assert type(copied) is _Hostile and copied is not error
    assert (copied.args, copied.errno, copied.strerror, copied.filename) == (
        (2, "missing"),
        2,
        "missing",
        "fixture-backend.parquet",
    )
    assert copied.__notes__ == ["kept note"] and copied.report == ("value", 1)
    assert copied.__traceback__ is None and copied.__cause__ is None and copied.__context__ is None
    assert hooks_after == []


def _storage_with_close_failure(failure: BaseException, teardown: float) -> Storage:
    def refuse() -> None:
        raise failure

    layer = Storage.__new__(Storage)
    layer.settings = SimpleNamespace(teardown_timeout_s=teardown)  # type: ignore[assignment]
    layer._authority = SimpleNamespace(close=lambda: None)  # type: ignore[assignment]
    layer._close_deadline = None
    layer._close_error = None
    layer._close_done = threading.Event()
    layer._leases = 0
    pool = SimpleNamespace(fence=lambda _: None, close=lambda: None, wait_released=lambda: None)
    layer.read_pool = layer.write_pool = pool  # type: ignore[assignment]
    layer.backend = SimpleNamespace(close=refuse)
    return layer


def test_rr3_2_storage_close_never_constructs_on_its_owner() -> None:
    """A backend `OSError` subclass whose constructor would hold: the public close returns by its 0.05 s cutoff
    with 0 constructor entries on the owner, and raises a copy of the right type."""
    release = threading.Event()
    calls: list[int] = []

    class BackendCloseError(OSError):
        def __init__(self, message: str) -> None:
            calls.append(threading.get_ident())
            if len(calls) > 1:
                release.wait(3)
            super().__init__(message)

    layer = _storage_with_close_failure(BackendCloseError("fixture close failure"), 0.05)
    owner: list[int] = []
    errors: list[BaseException] = []
    done = threading.Event()

    def close() -> None:
        owner.append(threading.get_ident())
        try:
            layer.close()
        except BaseException as error:  # noqa: BLE001 - the public result under test
            errors.append(error)
        finally:
            done.set()

    started = time.monotonic()
    thread = threading.Thread(target=close, daemon=True)
    thread.start()
    try:
        returned = done.wait(0.05 + 0.5)
        elapsed = time.monotonic() - started
    finally:
        release.set()
        assert done.wait(3)
        thread.join(1)
    assert returned, f"close still running {elapsed:.3f} s after entry on a 0.05 s clock"
    assert calls.count(owner[0]) == 0 and len(calls) == 1
    assert len(errors) == 1 and type(errors[0]) is BackendCloseError
    assert errors[0].args == ("fixture close failure",)


def test_rr3_4_storage_close_keeps_the_oserror_filename() -> None:
    layer = _storage_with_close_failure(FileNotFoundError(2, "missing", "fixture-backend.parquet"), 0.05)
    with pytest.raises(FileNotFoundError) as caught:
        layer.close()
    assert (caught.value.errno, caught.value.filename) == (2, "fixture-backend.parquet")
    assert "fixture-backend.parquet" in str(caught.value)


def test_rr3_3_start_held_before_stream_reservation_is_in_the_forced_seal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib

    from curation.external import ExternalCommand

    cli = importlib.import_module("curation.cli.main")
    entered, release, done = threading.Event(), threading.Event(), threading.Event()
    launches: list[bool] = []
    maps: list[mmap.mmap] = []
    starter: list[int] = []
    command = ExternalCommand("pending CPU double", {"stdout": lambda _: ""})

    with cancel.scope():
        report = cancel.children.report = exit_record.ExitRecord(tmp_path, "staged")
        reserve, reserve_streams = report.reserve, report.reserve_streams

        def capture(*args: Any) -> mmap.mmap:
            mapping = reserve(*args)
            maps.append(mapping)
            return mapping

        def gate(*args: Any) -> None:
            entered.set()
            assert release.wait(3)
            reserve_streams(*args)

        def entry() -> None:
            starter.append(threading.get_ident())
            try:
                command._start("cpu-double", lambda: launches.append(True))
            finally:
                done.set()

        monkeypatch.setattr(report, "reserve", capture)
        monkeypatch.setattr(report, "reserve_streams", gate)
        thread = threading.Thread(target=entry, daemon=True)
        thread.start()
        try:
            assert entered.wait(2)
            cancel.children.close()
            deadline = time.monotonic()
            sweep = cancel.children.sweep(deadline)
            cli._publish_exit(
                1, cancel.Notices(), forced=True, ended=False, delivered=False, deadline=deadline
            )
            sealed_in = time.monotonic() - deadline
            (start,) = list(report.folder.glob("start-*.bin"))
            raw = start.read_bytes()
            streams = list(report.folder.glob("stream-*.bin"))
            header = exit_record.HEADER.unpack_from(report.header)
            marker, owner, pid, *_ = exit_record.START.unpack_from(raw)
            meta = json.loads(raw[exit_record.START.size :])
            assert not done.is_set() and not launches  # still held: nothing waited for the stream mapping
        finally:
            release.set()
            assert done.wait(3)
            thread.join(1)
            for mapping in maps:
                mapping.close()
            for stream in command.streams.values():
                if stream.backing is not None:
                    stream.backing.close()
            report.header.close()
    assert (header[0], header[4]) == (1, 1)
    assert (marker, owner, pid) == (1, starter[0], 0)
    assert meta["streams"] == ["stdout"] and streams == []
    assert len(sweep) == 1 and "record backing unavailable: stream stdout" in sweep[0], sweep
    assert f"starter {starter[0]}, no pid" in sweep[0]
    assert sealed_in < 0.5
    assert not launches and command.start_error is not None  # the late starter was refused on release
