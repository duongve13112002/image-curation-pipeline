"""T-030PP extra round 2 (decision 450): re-review 4 findings RR4-1..RR4-4 and the Codex M1 control.

RR4-1 and its class (b): one hostile received class (instance and metaclass `__getattribute__`, a `__class__`
property, an `__index__` argument, a foreign `__notes__` key, a group member with a traceback) runs against every
owner helper of `curation.teardown` and the storage close owner; 0 hooks may run on the owner thread. RR4-2: a
group whose `args` were reduced still closes as a failure. RR4-3: a starter held before its first file is visible
in the pre-mapped pending table after a forced seal, and writes nothing once released. RR4-4: a failed formatter is
called once. Labelled CPU doubles only."""

from __future__ import annotations

import ast
import importlib
import inspect
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from curation import cancel, exit_record, teardown
from curation.storage.layer import Storage
from curation.storage.pool import Unsettled

HOOKS: list[tuple[int, str]] = []


def _hook(name: str) -> None:
    HOOKS.append((threading.get_ident(), name))


class _Meta(type):
    def __getattribute__(cls, name: str) -> Any:
        _hook(f"meta.{name}")
        return type.__getattribute__(cls, name)

    def __eq__(cls, other: object) -> bool:
        _hook("meta.__eq__")
        return type.__eq__(cls, other)

    __hash__ = type.__hash__


class _Index:
    def __index__(self) -> int:
        _hook("index")
        return 0

    def __str__(self) -> str:
        _hook("index.str")
        return "index"

    __repr__ = __str__


class _Key(str):
    """A foreign `__dict__` key whose hash equals `"__notes__"`: a dict lookup by that name compares with it."""

    def __hash__(self) -> int:
        return hash("__notes__")

    def __eq__(self, other: object) -> bool:
        _hook("key.__eq__")
        return str.__eq__(self, other)


class _Hostile(RuntimeError, metaclass=_Meta):
    def __getattribute__(self, name: str) -> Any:
        _hook(f"get.{name}")
        return object.__getattribute__(self, name)

    @property  # type: ignore[misc]
    def __class__(self) -> type:
        _hook("property.__class__")
        return ValueError

    def __str__(self) -> str:
        _hook("str")
        return "hostile"

    def __setattr__(self, name: str, value: object) -> None:
        _hook(f"set.{name}")
        object.__setattr__(self, name, value)


def _leaf() -> Exception:
    try:
        raise _Hostile("leaf")
    except _Hostile as error:
        return error


def _hostile() -> _Hostile:
    error = _Hostile("received", _Index())
    target = BaseException.__dict__["__dict__"].__get__(error)
    dict.__setitem__(target, "__notes__", ["kept", 7])
    dict.__setitem__(target, _Key("__notes_"), ["injected"])  # same hash, different text: compared on lookup
    HOOKS.clear()
    return error


OWNER_CALLS: dict[str, Callable[[BaseException, list[BaseException], BaseException], object]] = {
    "copy": lambda h, copies, group: teardown.copy_diagnostic(h),
    "describe": lambda h, copies, group: teardown.detached_describe(h),
    "classify": lambda h, copies, group: (teardown.is_interrupt(h), teardown.is_genuine(h)),
    "settle": lambda h, copies, group: teardown.settle_terminal(SystemExit(7), h),
    "rank-copies": lambda h, copies, group: teardown.rank(copies, describe_error=teardown.detached_describe),
    "trusted": lambda h, copies, group: teardown.trusted_failure([h], "fixture"),
    "candidate": lambda h, copies, group: teardown.terminal_candidate(h),
    "group": lambda h, copies, group: teardown.copy_diagnostic(group),
    "group-describe": lambda h, copies, group: teardown.detached_describe(group),
    "note-on-copy": lambda h, copies, group: teardown.add_note(copies[0], "owner note"),
}


@pytest.mark.parametrize("site", list(OWNER_CALLS))
def test_rr4_1_hostile_class_runs_no_received_code_at_any_owner_helper(site: str) -> None:
    copies = [teardown.copy_diagnostic(_hostile()), teardown.copy_diagnostic(_hostile())]
    group = ExceptionGroup("received group", [_leaf()])
    hostile = _hostile()  # clears the hooks its own construction ran
    OWNER_CALLS[site](hostile, copies, group)
    assert [name for tid, name in HOOKS if tid == threading.get_ident()] == []


def test_rr4_1_copy_is_a_closed_record_of_the_received_failure() -> None:
    copied = teardown.copy_diagnostic(_hostile())
    raw = BaseException.__dict__["__dict__"].__get__(copied)
    args = BaseException.__dict__["args"].__get__(copied)
    assert type(copied) is _Hostile and args == ("received", "<_Index>")
    assert raw == {"__notes__": ["kept"]}  # the foreign key and the non-text note are dropped
    leaf = _leaf()
    group = teardown.copy_diagnostic(ExceptionGroup("received group", [leaf]))
    (member,) = BaseExceptionGroup.__dict__["exceptions"].__get__(group)
    assert member is not leaf and member.__traceback__ is None and type(member) is _Hostile


def _storage_with_close_failure(failure: BaseException, teardown_s: float) -> Storage:
    def refuse() -> None:
        raise failure

    layer = Storage.__new__(Storage)
    layer.settings = SimpleNamespace(teardown_timeout_s=teardown_s)  # type: ignore[assignment]
    layer._authority = SimpleNamespace(close=lambda: None)  # type: ignore[assignment]
    layer._close_deadline = None
    layer._close_error = None
    layer._close_done = threading.Event()
    layer._leases = 0
    pool = SimpleNamespace(fence=lambda _: None, close=lambda: None, wait_released=lambda: None)
    layer.read_pool = layer.write_pool = pool  # type: ignore[assignment]
    layer.backend = SimpleNamespace(close=refuse)
    return layer


def test_rr4_1_storage_close_owner_never_reparses_an_index_argument() -> None:
    """Probe line 74: a held `__index__` in `UnicodeDecodeError.args` held the owner past T + 0.137 s."""
    owner: list[int] = []
    calls: list[int] = []
    release, done = threading.Event(), threading.Event()
    errors: list[BaseException] = []

    class Index:
        def __index__(self) -> int:
            calls.append(threading.get_ident())
            if threading.get_ident() in owner:
                release.wait(3)
            return 0

    received = UnicodeDecodeError("utf-8", b"x", 0, 1, "fixture")
    received.args = ("utf-8", b"x", Index(), 1, "fixture")
    layer = _storage_with_close_failure(received, 0.05)

    def close() -> None:
        owner.append(threading.get_ident())
        try:
            layer.close()
        except BaseException as failure:  # noqa: BLE001 - the public result under test
            errors.append(failure)
        finally:
            done.set()

    thread = threading.Thread(target=close, daemon=True)
    thread.start()
    try:
        returned = done.wait(0.05 + 0.5)
    finally:
        release.set()
        assert done.wait(3)
        thread.join(1)
    assert returned and calls.count(owner[0]) == 0
    assert len(errors) == 1 and type(errors[0]) is UnicodeDecodeError


def test_rr4_1_storage_close_owner_runs_no_hook_of_a_hostile_close_error() -> None:
    layer = _storage_with_close_failure(_hostile(), 0.05)
    raised: list[BaseException] = []
    try:
        layer.close()
    except BaseException as error:  # noqa: BLE001 - no pytest helper may touch the instance before the check
        on_owner = [name for tid, name in HOOKS if tid == threading.get_ident()]
        raised.append(error)
    assert on_owner == [] and type(raised[0]) is _Hostile


def test_rr4_2_reduced_group_args_still_close_as_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    received = ExceptionGroup("labelled close group", [OSError("leaf")])
    received.args = ("altered base args",)
    unraisable: list[str] = []
    monkeypatch.setattr(sys, "unraisablehook", lambda args: unraisable.append(args.exc_type.__name__))
    layer = _storage_with_close_failure(received, 0.5)
    with pytest.raises(ExceptionGroup) as caught:
        layer.close()
    (leaf,) = caught.value.exceptions
    assert type(leaf) is OSError and leaf.args == ("leaf",) and unraisable == []
    assert layer._close_error is not None


def test_rr4_2_a_ranking_that_fails_keeps_the_trusted_close_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two close errors make `rank` render the second; its formatter raises. The trusted failure stands."""

    class Unrenderable(OSError):
        def __str__(self) -> str:
            raise RuntimeError("formatter refused")

    def read_close() -> None:
        raise OSError("read pool close failed")

    layer = _storage_with_close_failure(Unrenderable("backend"), 0.5)
    layer.read_pool = SimpleNamespace(  # type: ignore[assignment]
        fence=lambda _: None, close=read_close, wait_released=lambda: None
    )
    unraisable: list[str] = []
    monkeypatch.setattr(sys, "unraisablehook", lambda args: unraisable.append(args.exc_type.__name__))
    with pytest.raises(OSError) as caught:
        layer.close()
    assert caught.value.args == ("OSError: undetachable diagnostic (closing the storage layer failed)",)
    assert unraisable == []


@pytest.mark.parametrize("window", ["start file", "stream files"])
def test_rr4_3_held_starter_is_in_the_pending_table_and_writes_nothing_after_seal(
    window: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.external import ExternalCommand
    from curation.teardown import Body

    cli = importlib.import_module("curation.cli.main")
    entered, release, done = threading.Event(), threading.Event(), threading.Event()
    launches: list[bool] = []
    starter: list[int] = []
    outcome: list[BaseException] = []
    exit_codes: list[int] = []
    command = ExternalCommand("pending CPU double", {"stdout": lambda _: ""})

    class HardExit(BaseException):
        pass

    def exit_(status: int) -> None:
        exit_codes.append(status)
        raise HardExit()

    with cancel.scope():
        report = cancel.children.report = exit_record.ExitRecord(tmp_path, "pending")
        real: Callable[..., Any] = report.reserve if window == "start file" else report.reserve_streams

        def gate(*args: Any) -> Any:
            entered.set()
            assert release.wait(3)
            return real(*args)

        def entry() -> None:
            starter.append(threading.get_ident())
            try:
                command._start("cpu-double", lambda: launches.append(True))
            except BaseException as error:  # noqa: BLE001 - the late starter's refusal under test
                outcome.append(error)
            finally:
                done.set()

        monkeypatch.setattr(report, "reserve" if window == "start file" else "reserve_streams", gate)
        monkeypatch.setattr(cli, "_exit", exit_)
        notices = SimpleNamespace(lines=[], writer_id=0, drain=lambda deadline: False)
        notices.put = notices.lines.append
        thread = threading.Thread(target=entry, daemon=True)
        thread.start()
        try:
            assert entered.wait(2)
            cancel.bind_teardown(0.05)
            cancel.request("pending-table fixture")
            with pytest.raises(HardExit):
                cli._force(notices, lambda: None, Body("held body", lambda: None), hard=True)
            sealed = sorted(p.name for p in report.folder.iterdir())
            pending = Path(report.folder / "pending.bin").read_bytes()
            (held,) = [c.start_id for c in cancel.children.snapshot()]
        finally:
            release.set()
            assert done.wait(3)
            thread.join(1)
            after = sorted(p.name for p in report.folder.iterdir())
            for stream in command.streams.values():
                if stream.backing is not None:
                    stream.backing.close()
            report.header.close()
            report.pending.close()
    head = exit_record.PENDING_HEAD.size
    state, start_id, thread_id, phase, admitted, kind = exit_record.PENDING.unpack_from(pending, head)
    assert exit_codes == [1] and not launches
    assert (state, start_id, thread_id) == (exit_record.SLOT_PENDING, held, starter[0]) and held > 0
    assert admitted > 0
    assert exit_record.PENDING_PHASES[phase] == window and kind == b"pending CPU double"[:16]
    assert after == sealed  # the published set is frozen: the released starter created nothing
    error = command.start_error  # `_start` keeps the starter's failure; nothing escapes the starter thread
    assert outcome == [] and isinstance(error, cancel.Cancelled) and "exit record is sealed" in str(error)


def test_rr4_4_failed_formatter_is_called_once_and_the_next_step_runs() -> None:
    from curation.cli.compose import Step, run_steps

    calls: list[int] = []
    ran: list[bool] = []

    class OrdinaryError(OSError):
        def __str__(self) -> str:
            calls.append(threading.get_ident())
            if len(calls) == 1:
                raise KeyboardInterrupt()
            time.sleep(0.5)  # a second call would hold the wave
            return "rendered on a second call"

    def fail() -> list[Any]:
        raise OrdinaryError("labelled stage failure")

    def independent() -> list[Any]:
        ran.append(True)
        return []

    with cancel.scope():
        began = time.monotonic()
        out = run_steps(
            [Step("fail", fail), Step("independent", independent)],
            parallel=False,
            teardown_s=0.05,
        )
        elapsed = time.monotonic() - began
    assert len(calls) == 1 and ran == [True] and elapsed < 0.4
    assert out["fail"][0].detail == "OrdinaryError: unrenderable diagnostic (KeyboardInterrupt)"


def test_first_candidate_is_needed_if_renderer_mutates_the_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Codex re-review 4, M1 control: with assignment in place of `setdefault`, a renderer that mutates its chained
    `SystemExit` changes the public exit from 7 to 9."""
    from curation.cli import compose

    calls: list[object] = []

    def stage() -> list[Any]:
        terminal = SystemExit(7)

        class Wrapper(OSError):
            def __str__(self) -> str:
                calls.append(terminal.code)
                terminal.code = 9
                return "labelled renderer mutated its chained exception"

        raise Wrapper("fixture") from terminal

    def exit_code() -> object:
        with cancel.scope(), pytest.raises(SystemExit) as caught:
            compose.run_steps([compose.Step("fixture", stage)], parallel=False, teardown_s=0.05)
        return caught.value.code

    control = exit_code()
    original = inspect.getsource(compose._run_wave)
    old = "candidates.setdefault(name, candidate)"
    assert original.count(old) == 1
    mutant = ast.parse(original.replace(old, "candidates[name] = candidate"))
    namespace = dict(vars(compose))
    exec(compile(mutant, "<first-candidate mutant>", "exec"), namespace)  # noqa: S102 - labelled mutant
    monkeypatch.setattr(compose, "_run_wave", namespace["_run_wave"])
    assert (control, exit_code(), calls) == (7, 9, [7, 7])


class _Blocking(RuntimeError):
    """A received failure whose rendering and notes hold: an owner that calls either is delayed 0.5 s."""

    def __str__(self) -> str:
        time.sleep(0.5)
        return "blocking"

    def add_note(self, note: str) -> None:
        time.sleep(0.5)


def test_teardown_runner_runs_no_received_code_and_meets_its_cutoff() -> None:
    """Class b member (D16): `Teardown._one` and `resolve` run on the pass's own thread (an owner, e.g.
    `gpu_pass/run.py:902`). Hostile and blocking step failures, one hiding a `KeyboardInterrupt`."""

    def hostile() -> None:
        raise _hostile()

    def hiding() -> None:
        raise _hostile() from KeyboardInterrupt()

    def blocking() -> None:
        raise _Blocking("held")

    seq = teardown.Teardown(primary=_Blocking("primary"))
    began = time.monotonic()
    HOOKS.clear()
    seq.run([("hostile", hostile), ("hiding", hiding), ("blocking", blocking)])
    chosen = seq.resolve([_Blocking("collected")])
    elapsed = time.monotonic() - began
    assert [name for tid, name in HOOKS if tid == threading.get_ident()] == []
    assert elapsed < 0.2, f"teardown runner held {elapsed:.3f} s by received code"
    assert type(chosen) is KeyboardInterrupt and len(seq.diagnostics) == 4  # the headline is not secondary


def test_result_channel_release_ranks_hostile_failures_without_their_code() -> None:
    """M9: the owner `rank` of `ResultChannel.release` (`gpu_pass/channel.py:311`) renders from records."""
    from curation.gpu_pass.channel import ResultChannel

    channel = ResultChannel.__new__(ResultChannel)
    channel.condition = cancel.publications
    channel.launcher = SimpleNamespace()  # release lanes already started
    channel.released = threading.Event()
    channel.released.set()
    channel.release_errors = [_hostile(), _hostile()]
    channel.retire = lambda: True  # type: ignore[method-assign]
    raised: list[BaseException] = []
    HOOKS.clear()
    try:
        channel.release(SimpleNamespace(), time.monotonic() + 1.0)
    except BaseException as error:  # noqa: BLE001 - the ranked public failure
        on_owner = [name for tid, name in HOOKS if tid == threading.get_ident()]
        raised.append(error)
    assert on_owner == [] and type(raised[0]) is _Hostile
    notes = BaseException.__dict__["__dict__"].__get__(raised[0])["__notes__"]
    assert notes[-1] == "releasing the result queue failed: _Hostile: ('received', '<_Index>'); kept"


class _HostileCommand:
    """TEST DOUBLE of `ExternalCommand` (T-HANG R1, R4): a command that timed out and reports two hostile failures."""

    deadline = None
    child = None
    settled = True

    def __init__(self, *_: object) -> None:
        self.received = [_hostile(), _hostile()]

    def limit_status(self, deadline: float) -> None: ...

    def start(self, *_: object) -> None: ...

    def kill(self) -> None: ...

    def wait(self, *_: object, **__: object) -> bool:
        return False

    def seal(self, deadline: float) -> SimpleNamespace:
        return SimpleNamespace(pid=7)

    def failures(self) -> list[BaseException]:
        HOOKS.clear()  # from here on, every hook is a call of received code
        return list(self.received)


def _owner_raise(call: Callable[[], object]) -> tuple[BaseException, list[str], float]:
    start = time.monotonic()
    try:
        call()
    except BaseException as error:  # noqa: BLE001 - the ranked public failure
        on_owner = [name for tid, name in HOOKS if tid == threading.get_ident()]
        return error, on_owner, time.monotonic() - start
    raise AssertionError("the owner site did not raise")


def _notes(error: BaseException) -> list[object]:
    notes: list[object] = BaseException.__dict__["__dict__"].__get__(error)["__notes__"]
    return notes


def test_r1_sampler_stop_ranks_hostile_failures_without_their_code() -> None:
    """T-030 item 10, R1: the owner `rank` of `UtilizationSampler.stop` (`timing.py`) renders from records."""
    from curation.timing import UtilizationSampler

    sampler = UtilizationSampler.__new__(UtilizationSampler)
    sampler._command = _HostileCommand()  # type: ignore[assignment]
    sampler._sealed = None
    sampler._stop_deadline = None
    sampler.teardown_timeout_s = 0.3
    error, on_owner, elapsed = _owner_raise(lambda: sampler.stop(deadline=time.monotonic() + 0.3))
    assert on_owner == [] and type(error) is _Hostile and elapsed < 0.2
    assert "ending the GPU utilization sampler failed: _Hostile" in str(_notes(error)[-1])


def test_r4_vram_probe_ranks_hostile_failures_without_their_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """T-030 item 10, R4: the owner `rank` of `devices._run` renders from records."""
    from curation.gpu_pass import devices

    monkeypatch.setattr(devices, "ExternalCommand", _HostileCommand)
    monkeypatch.setattr(devices, "_record_probe", lambda end, deadline: SimpleNamespace(text=lambda: "probe"))
    error, on_owner, elapsed = _owner_raise(lambda: devices._run(["probe"], 0.3, teardown_s=0.3))
    assert on_owner == [] and type(error) is _Hostile and elapsed < 0.2
    assert _notes(error)[-1] == "probe"
    assert "ending the VRAM probe failed: _Hostile" in str(_notes(error)[-2])


def test_r3_prefetch_release_ranks_hostile_failures_without_their_code() -> None:
    """T-030 item 10, R3: the owner `rank` in the `prefetch` `finally` (`storage/layer.py`): a hostile load error
    and a hostile orphan close are ranked on the consumer thread without their code."""
    import contextlib

    from curation.storage.pool import BoundedPool

    closed = threading.Event()

    class Orphan:
        def close(self) -> None:
            closed.set()
            raise _hostile()

    def load(item: int) -> object:
        if item == 0:
            return "received"
        if item == 2:
            return Orphan()  # loaded, never received: the producer closes it
        time.sleep(0.05)  # depth 3: item 2 was submitted with items 0 and 1, before this failure
        raise _hostile()

    # T-MAPTO decision 498: a real pool, since a prefetch load's ticket is admitted by the pool that queues it
    pool = BoundedPool(2, "r3-prefetch", map_timeout_s=5.0, teardown_timeout_s=0.3)
    layer = SimpleNamespace(
        settings=SimpleNamespace(
            map_timeout_s=5.0, teardown_timeout_s=0.3, read=SimpleNamespace(prefetch_shards=3)
        ),
        lease=contextlib.nullcontext,
        read_pool=pool,
        _abandon=lambda: None,
    )
    generator = Storage.prefetch(layer, [0, 1, 2], load)  # type: ignore[arg-type]
    try:
        assert next(generator) == "received"
        # the producer fails on item 1, closes the orphan of item 2 and ends; waited for, never a fixed sleep: a loaded
        # runner was still inside the producer after 0.3 s (CI 47536016707, close took 0.266 s, T-CIFIX-1205B)
        assert closed.wait(5.0)
        HOOKS.clear()
        error, on_owner, _elapsed = _owner_raise(generator.close)
    finally:
        pool.close()
    # The release contract is its cutoff (`teardown_timeout_s`, layer.py `prefetch`): a producer that has not ended by
    # then raises `Unsettled`, never the ranked failure checked below, so no wall-clock bound is asserted here.
    assert on_owner == [] and not issubclass(type(error), Unsettled)  # `type`: no hostile `__class__` call
    notes = [n for n in _notes(error) if isinstance(n, str)]
    assert any(n.startswith("releasing prefetched values failed: ") for n in notes), notes


def test_writer_fence_is_not_created_after_admission_closed(tmp_path: Path) -> None:
    """Class c member: a worker start held before its writer-fence file creates none once the forced exit closed
    child admission (`gpu_pass/custody.py`, `Slot.check_open`)."""
    with cancel.scope():
        with cancel.children.starting("worker", "fence-fixture", standalone=True) as slot:
            cancel.children.close()
            with pytest.raises(cancel.Cancelled):
                slot.check_open()
    assert list(tmp_path.iterdir()) == []
    from curation.gpu_pass import custody

    source = inspect.getsource(custody)
    create = source.index('.open("x+b") as gate')
    before, after = source.rfind("slot.check_open()", 0, create), source.find("slot.check_open()", create)
    assert 0 < before < create < after, "the fence file must be bracketed by admission checks"


# The owner helpers of class (b): they may touch a received failure only through the trusted accessors.
OWNER_HELPERS = set(
    "_is _primitive _trusted_value _kind snapshot copy_diagnostic detached_describe trusted_failure"
    " settle_terminal add_note terminal_candidate is_interrupt is_genuine _fallback_for Diagnostic"
    " Teardown".split()
)
# owner `rank` sites (module, enclosing function): each must render with `detached_describe`
OWNER_RANKS = {
    ("curation.gpu_pass.channel", "release"),
    ("curation.gpu_pass.devices", "_run"),
    ("curation.timing", "stop"),
    ("curation.storage.layer", "prefetch"),
}


def test_owner_rank_sites_render_from_records() -> None:
    """Structural guard for M9's member: every listed owner `rank` call passes `describe_error=detached_describe`;
    a listed site that disappears fails too, so a renamed function is re-audited."""
    found: set[tuple[str, str]] = set()
    for module, function in OWNER_RANKS:
        tree = ast.parse(inspect.getsource(importlib.import_module(module)))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef) or node.name != function:
                continue
            for call in ast.walk(node):
                if isinstance(call, ast.Call) and ast.unparse(call.func) == "rank":
                    keywords = {k.arg: ast.unparse(k.value) for k in call.keywords}
                    assert keywords.get("describe_error") == "detached_describe", (module, function)
                    found.add((module, function))
    assert found == OWNER_RANKS


FORBIDDEN = {"isinstance", "issubclass", "getattr", "hasattr", "vars", "setattr"}


def test_owner_helpers_use_only_trusted_accessors() -> None:
    """A structural guard for new members of class (b): an owner helper that calls `isinstance`, `getattr` and the
    like, reads `.args`, `.__notes__`, `.__context__` or `.__cause__` as an attribute, calls `dict.get`, or calls
    `.add_note` on anything but `BaseException` would run received code."""
    tree = ast.parse(inspect.getsource(teardown))
    found: list[str] = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.ClassDef)) or node.name not in OWNER_HELPERS:
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id in FORBIDDEN:
                found.append(f"{node.name}: {sub.func.id}()")
            if (
                isinstance(sub, ast.Attribute)
                and sub.attr in ("args", "__notes__", "__context__", "__cause__")
                and ast.unparse(sub.value) != "self"  # the record's own fields
            ):
                found.append(f"{node.name}: .{sub.attr}")
            if isinstance(sub, ast.Attribute) and sub.attr == "get" and ast.unparse(sub.value) == "dict":
                found.append(f"{node.name}: dict.get")
            if (
                isinstance(sub, ast.Attribute)
                and sub.attr == "add_note"
                and ast.unparse(sub.value) != "BaseException"
            ):
                found.append(f"{node.name}: {ast.unparse(sub)}")
    assert found == [], found
