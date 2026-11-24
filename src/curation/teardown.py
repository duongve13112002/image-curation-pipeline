"""Ordered teardown of a pass (T-030 Part 1): every step runs, in a fixed order, whatever an earlier step did.

A pass ends with required steps (stop the workers, stop the sampler, the VRAM return check) and optional ones (evidence
writes). Written as statements of one `finally`, a step that raises decides whether the next one runs. `Teardown.run`
gives each step its own `try/finally` (by recursion, so the interpreter guarantees the next step); a step's
`Exception` is recorded and a terminal exception (a `BaseException` that is not an `Exception`: `KeyboardInterrupt`,
`SystemExit`, the cooperative `Cancelled`) is held. `Teardown.resolve` then names the one exception the pass raises;
every other failure is a text line the pass report keeps, written the moment it happens. The recursion halves the
step list, so the interpreter's `finally` guarantee holds at a small stack depth.

Completion is proved by records, never by a join (extra round 2): a `Body` wraps one thread body and sets `ended`
in its own `finally`; a waiter polls that record (`wait_ended`), re-reading the predicate every poll, so no wake-up
can be lost and nothing is decided from `is_alive()`, `done()` or a join that returned. Under cooperative
cancellation (`curation.cancel`) no thread of a run receives an asynchronous exception, so a body's `finally` is
its positive record. A process is proved ended by the exit code its OS wait stored."""

from __future__ import annotations

import _thread
import pathlib
import sys
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from curation import cancel
from curation.cancel import POLL_S, Cancelled

Step = tuple[str, Callable[[], None]]

PRIMARY = "pass"  # protocol-bound: label of the pass's own error in a diagnostic line
COLLECTED = "stage"  # protocol-bound: label of an error the stage collected from its threads

safe_point = cancel.check  # a stage's safe point: raises `Cancelled` when a stop was recorded
child_start = cancel.children.starting  # announce a child start; `adopt` the handle when the start returns


def is_interrupt(exc: BaseException) -> bool:
    """`KeyboardInterrupt`, `SystemExit` and the like: never an ordinary failure, never converted into one."""
    return not _is(type(exc), Exception)  # trusted MRO identity (class b): no `__class__` lookup


class RecordedInterrupt(BaseException):
    """A local ranking candidate. Its argument is the diagnostic finished by the reader."""


class RecordedCancellation(RecordedInterrupt, Cancelled):
    """A recorded interrupt with cooperative priority."""


def detached_exit(exc: SystemExit) -> tuple[int | None, str | None]:
    """Read the built-in member, bypassing subclass accessors and payload conversion hooks."""
    value = vars(SystemExit)["code"].__get__(exc)
    if value is None or type(value) is int:
        return value, None
    if type(value) is bool:
        return int(value), None
    return 1, value if type(value) is str else "non-integer SystemExit payload"


# Trusted built-in accessors (extra round 1, RR3-2): reading a received exception through these runs no code of its
# class, its metaclass or its instance hooks (`__getattribute__`, `__init__`, `__new__`, `add_note`, `__setattr__`).
_HEAP_TYPE = 1 << 9  # protocol-bound: CPython `Py_TPFLAGS_HEAPTYPE`, set on every class defined in Python
_mro = type.__dict__["__mro__"].__get__
_type_flags = type.__dict__["__flags__"].__get__
_type_name = type.__dict__["__name__"].__get__
_args = BaseException.__dict__["args"].__get__
_instance_dict = BaseException.__dict__["__dict__"].__get__
# protocol-bound: the structured `OSError` members a copy keeps (RR3-4); `args` holds only (errno, strerror)
_OS_FIELDS = tuple(
    name for name in ("errno", "strerror", "filename", "filename2", "winerror") if name in OSError.__dict__
)


_type_module = type.__dict__["__module__"].__get__
_set_traceback = BaseException.__dict__["__traceback__"].__set__  # no received `__setattr__`
_context = BaseException.__dict__["__context__"].__get__
_cause = BaseException.__dict__["__cause__"].__get__
_group_message = BaseExceptionGroup.__dict__["message"].__get__
_group_members = BaseExceptionGroup.__dict__["exceptions"].__get__
_GROUP_DEPTH = 8  # protocol-bound: groups nested deeper are summarized, never walked (bounded record)
_UNDETACHABLE = "undetachable diagnostic"  # protocol-bound: text of the trusted fallback failure
# exact immutable value types (stdlib paths included: a teardown line keeps its file name)
_PATHS = (pathlib.PurePosixPath, pathlib.PureWindowsPath, pathlib.PosixPath, pathlib.WindowsPath)
_PRIMITIVES = (str, int, float, bool, bytes, type(None), *_PATHS)


def _is(cls: type, base: type) -> bool:
    """`issubclass` by identity over the built-in MRO: no `__class__`, `__instancecheck__` or metaclass `__eq__`."""
    return any(c is base for c in _mro(cls))


def _primitive(value: object) -> bool:
    kind = type(value)
    if kind is tuple:
        items: tuple[object, ...] = value  # type: ignore[assignment]
        return all(_primitive(item) for item in tuple.__iter__(items))
    return any(kind is t for t in _PRIMITIVES)


def _trusted_value(value: object) -> bool:
    """A value attribute a copy may carry by reference: an exact primitive, or an instance of a project-defined
    value type (`report`, `ReadOnlyError.operation`); never a received exception or a received object."""
    if _primitive(value):
        return True
    kind = type(value)
    module = _type_module(kind)
    return type(module) is str and str.startswith(module, "curation.") and not _is(kind, BaseException)


@dataclass(frozen=True, slots=True)
class Diagnostic:
    """The closed record of a received failure (extra round 2, class b): type identity and primitive values only,
    read through built-in descriptors on the producing lane. An owner reads this record; it never inspects the
    received instance. `kind` is the trusted rank: cancelled, exit, interrupt, os, ordinary or base."""

    cls: type[BaseException]
    base: type[BaseException]
    kind: str
    args: tuple[object, ...]
    os_fields: tuple[tuple[str, object], ...]
    notes: tuple[str, ...]
    attrs: tuple[tuple[str, object], ...]
    members: tuple[Diagnostic, ...] | None = None
    message: str = ""
    exit_code: int | None = None

    def rebuild(self) -> BaseException:
        """A fresh instance of the received type, built by its nearest built-in base from primitive values only,
        so no constructor, accessor or hook of the received class runs. Total: when even the built-in refuses,
        the trusted fallback of the same rank is returned (RR4-2), never a raise."""
        try:
            return self._rich()
        except Exception:  # noqa: BLE001 - a refused rebuild is a fallback, never a lost failure
            return self.fallback()

    def _rich(self) -> BaseException:
        if self.members is not None:
            args: tuple[object, ...] = (self.message, tuple(m.rebuild() for m in self.members))
        else:
            args = self.args
        try:
            copied: BaseException = self.base.__new__(self.cls, *args)
            self.base.__init__(copied, *args)
        except Exception:  # noqa: BLE001 - values the built-in refuses: keep them unparsed, same type
            if self.members is not None:
                raise
            copied = self.base.__new__(self.cls)
            BaseException.__dict__["args"].__set__(copied, args)
        for name, value in self.os_fields:
            OSError.__dict__[name].__set__(copied, value)
        target = _instance_dict(copied)
        for key, value in self.attrs:
            target[key] = value
        if self.notes:
            target["__notes__"] = list(self.notes)
        return copied

    def fallback(self) -> BaseException:
        """The trusted failure of the same rank: a project or built-in type, a fixed text and the notes."""
        text = f"{_type_name(self.cls)}: {_UNDETACHABLE}"
        if self.args and type(self.args[0]) is str:
            text = f"{text} ({self.args[0]})"
        made: BaseException
        if self.kind == "cancelled":
            made = Cancelled(text)
        elif self.kind == "exit":
            made = SystemExit(self.exit_code)
            BaseException.add_note(made, text)
        elif self.kind == "interrupt":
            made = KeyboardInterrupt(text)
        elif self.kind == "os":
            made = OSError(text)
        elif self.kind == "ordinary":
            made = Exception(text)
        else:
            made = BaseException(text)
        for note in self.notes:
            BaseException.add_note(made, note)
        return made

    def text(self) -> str:
        """`Type: message; notes` rendered by built-in code from the record (an owner's `describe`)."""
        if self.cls is RecordedInterrupt or self.cls is RecordedCancellation:
            head = self.args[0] if self.args and type(self.args[0]) is str else ""
        else:
            head = f"{_type_name(self.cls)}: {self._builtin_text()}".rstrip(": ")
        return "; ".join([" ".join(head.split()), *self.notes])

    def _builtin_text(self) -> str:
        if self.members is not None:
            count = len(self.members)
            return f"{self.message} ({count} sub-exception{'' if count == 1 else 's'})"
        try:
            probe = self.base.__new__(self.base, *self.args)
            self.base.__init__(probe, *self.args)
            for name, value in self.os_fields:
                OSError.__dict__[name].__set__(probe, value)
            rendered = self.base.__str__(probe)
            if type(rendered) is str:
                return rendered
        except Exception:  # noqa: BLE001, S110 - the built-in refused these values: render them plainly
            pass
        return ", ".join(repr(value) for value in self.args)


def _kind(cls: type) -> str:
    if _is(cls, Cancelled):
        return "cancelled"
    if _is(cls, SystemExit):
        return "exit"
    if _is(cls, KeyboardInterrupt):
        return "interrupt"
    if _is(cls, OSError):
        return "os"
    return "ordinary" if _is(cls, Exception) else "base"


def snapshot(error: BaseException, depth: int = 0) -> Diagnostic:
    """Project a received failure into a `Diagnostic` without running its code: `type()` and the MRO for identity
    and rank, `BaseException.args`, `__dict__` items scanned for exact `str` keys (no lookup that compares a
    received key), the `OSError` and group member descriptors. A non-primitive argument becomes `<Type>`, a
    non-trusted attribute is dropped, group members are snapshots themselves (no received child survives)."""
    cls = type(error)
    kind = _kind(cls)
    base = next(c for c in _mro(cls) if not _type_flags(c) & _HEAP_TYPE)
    args = tuple(v if _primitive(v) else f"<{_type_name(type(v))}>" for v in tuple.__iter__(_args(error)))
    os_fields: list[tuple[str, object]] = []
    if kind == "os" or _is(cls, OSError):
        for name in _OS_FIELDS:
            value = OSError.__dict__[name].__get__(error)
            if value is not None and _primitive(value):
                os_fields.append((name, value))
    notes: tuple[str, ...] = ()
    attrs: list[tuple[str, object]] = []
    for key, value in list(dict.items(_instance_dict(error))):
        if type(key) is not str:
            continue
        if str.__eq__(key, "__notes__"):
            if type(value) is list:
                notes = tuple(n for n in list.copy(value) if type(n) is str)
        elif _trusted_value(value):
            attrs.append((key, value))
    members: tuple[Diagnostic, ...] | None = None
    message = ""
    if _is(cls, BaseExceptionGroup):
        raw_message = _group_message(error)
        message = raw_message if type(raw_message) is str else f"<{_type_name(type(raw_message))}>"
        raw = _group_members(error)
        if depth < _GROUP_DEPTH and type(raw) is tuple:
            members = tuple(snapshot(m, depth + 1) for m in tuple.__iter__(raw))
        else:
            members = ()
            notes = (*notes, f"{_type_name(cls)}: nested group summarized below depth {_GROUP_DEPTH}")
    exit_code = detached_exit(error)[0] if kind == "exit" else None  # type: ignore[arg-type]
    fields = tuple(os_fields)
    return Diagnostic(cls, base, kind, args, fields, notes, tuple(attrs), members, message, exit_code)


def _fallback_for(cls: type) -> BaseException:
    """The trusted failure when even the snapshot failed: rank from the MRO, type name only."""
    return Diagnostic(cls, BaseException, _kind(cls), (), (), (), ()).fallback()


def copy_diagnostic(error: BaseException) -> BaseException:
    """The one rule for a failure that crosses an abandonment boundary (fix round 3, class c): custody stores a
    copy and every caller raises its own copy, so a raise never attaches caller frames to custody and no two
    callers share an instance. The copy is `snapshot(error).rebuild()` (extra round 2, class b): type identity,
    primitive arguments, the `OSError` fields, exact string notes, trusted value attributes and detached group
    members; no traceback, cause, context or received reference, and no code of the received class runs. Total:
    a failed projection returns the trusted fallback of the same rank."""
    cls = type(error)
    try:
        return snapshot(error).rebuild()
    except Exception:  # noqa: BLE001 - the record itself could not be built: the trusted fallback stands
        return _fallback_for(cls)


def trusted_failure(errors: Sequence[BaseException], what: str) -> BaseException:
    """The failure a producer publishes before it projects received errors (RR4-2): the classified rank of the
    list (the first genuine terminal, else the first cancellation, else the first error) as a trusted fallback,
    read from the MRO only, so a projection that later fails can never leave the operation reported as a success."""
    kinds = [(_kind(type(e)), e) for e in errors]
    chosen = next((p for p in kinds if p[0] in ("exit", "interrupt")), None)
    chosen = chosen or next((p for p in kinds if p[0] == "cancelled"), None) or kinds[0]
    kind, error = chosen
    code = detached_exit(error)[0] if kind == "exit" else None  # type: ignore[arg-type]
    return Diagnostic(type(error), BaseException, kind, (what,), (), (), (), exit_code=code).fallback()


def detached_describe(error: BaseException) -> str:
    """`describe` for an owner (class b): the text comes from the record, rendered by built-in code only."""
    try:
        return snapshot(error).text()
    except Exception:  # noqa: BLE001 - an unreadable record still names its type
        return f"{_type_name(type(error))}: {_UNDETACHABLE}"


def detached_line(exc: BaseException) -> str:
    """`describe(exc)` under an independent guard, for a disposable lane that renders a received diagnostic after
    its terminal rank was published (extra round 1, RR3-1). A formatter that raises anything, `SystemExit`,
    `KeyboardInterrupt` and `Cancelled` included, has failed to format: the caller gets a type-only line, never the
    formatter's exception, so it can neither replace the published terminal nor reach the terminal publisher. The
    formatter's failure is kept as detached evidence: its type and an exact built-in text argument (RR2-2)."""
    try:
        text = describe(exc)
        if type(text) is str:
            return text
    except BaseException as failed:  # noqa: BLE001 - a failed rendering is a diagnostic, never an outcome
        return unrenderable_line(exc, failed)
    return unrenderable_line(exc, None)


def unrenderable_line(exc: BaseException, failed: BaseException | None) -> str:
    """The fallback line after one failed rendering (RR4-4): built from the formatter's caught failure and the
    trusted type name, with no second call of any received formatter."""
    reason = "non-text rendering"
    if failed is not None:
        args = _args(failed)
        detail = args[0] if args and type(args[0]) is str else ""
        reason = f"{_type_name(type(failed))}: {detail}".rstrip(": ")
    return f"{_type_name(type(exc))}: unrenderable diagnostic ({reason})"


def settle_terminal(candidate: BaseException | None, projected: BaseException | None) -> BaseException | None:
    """The one terminal-candidate rule (fix round 3, class b). A terminal result published by the producing lane
    (`terminal_candidate`) decides the type and exit code; projection, which may have failed or rendered something
    else, can only enrich an agreeing result. A disagreeing projection becomes a detached note on a copy of the
    candidate. Without a candidate the projection stands."""
    if candidate is None:
        return projected
    if projected is not None and type(projected) is type(candidate):
        agrees = True
        if _is(type(candidate), SystemExit):
            agrees = detached_exit(projected)[0] == detached_exit(candidate)[0]  # type: ignore[arg-type]
        if agrees:
            return projected
    settled = copy_diagnostic(candidate)
    if projected is not None:  # read through the trusted accessors (class b): `projected` is received
        args = _args(projected)
        text = args[0] if args and type(args[0]) is str else ""
        add_note(settled, f"stage outcome projection: {_type_name(type(projected))}: {text}".rstrip(": "))
    return settled


def add_note(exc: BaseException, note: str) -> None:
    """`add_note` for a detached copy on an owner (class b). `BaseException.add_note` looks `__notes__` up through
    the instance's class, which runs a received class's `__getattribute__`; this writes the instance dict, whose
    keys a copy built itself (exact `str`), so no received code runs."""
    target = _instance_dict(exc)
    for key, value in list(dict.items(target)):
        if type(key) is str and str.__eq__(key, "__notes__") and type(value) is list:
            list.append(value, note)
            return
    dict.__setitem__(target, "__notes__", [note])


def terminal_candidate(winner: BaseException) -> BaseException | None:
    """Copy terminal priority and an exact exit code without rendering any received diagnostic."""
    if _is(type(winner), SystemExit):
        status, note = detached_exit(winner)  # type: ignore[arg-type]
        candidate = SystemExit(status)
        if note is not None:
            BaseException.add_note(candidate, note)
        return candidate
    if _is(type(winner), Cancelled):
        return Cancelled("operation cancelled")
    return KeyboardInterrupt() if is_interrupt(winner) else None


def describe(exc: BaseException) -> str:
    """`Type: message`, then the notes attached to it (`add_note`), on one line."""
    if type(exc) is RecordedInterrupt or type(exc) is RecordedCancellation:
        head = exc.args[0]
    else:
        head = f"{type(exc).__name__}: {exc}".rstrip(": ")
    return "; ".join([" ".join(head.split()), *getattr(exc, "__notes__", ())])


def attach(exc: BaseException, report: object) -> None:
    """Give the exception a pass leaves with its report (`.report`), whatever its type: `score` reads it."""
    try:
        exc.report = report  # type: ignore[attr-defined]
    except AttributeError:  # a class with `__slots__`: its message still propagates
        pass


def is_genuine(exc: BaseException) -> bool:
    """A real terminal exception (`SystemExit`, `KeyboardInterrupt`): never the vehicle of a cooperative stop."""
    return is_interrupt(exc) and not _is(type(exc), Cancelled)


def _oldest_terminal(exc: BaseException, skip: Sequence[BaseException | None]) -> BaseException | None:
    """Walk every `__context__` and `__cause__` link below `exc` and return the oldest genuine terminal exception;
    a cooperative marker (`Cancelled`) only when the whole walk met no genuine one (R7-3: a marker deeper in a chain
    never outranks a real interrupt above it).

    Never through an exception of `skip`, nor through the exception being handled when this is called
    (`sys.exception()`): an error raised inside a handler, or inside a `finally` an exception is passing through,
    takes that exception as its implicit context, and it is the caller's exception still in flight, never a
    terminal the error hides (R8-2).

    Oldest is causal (R8-5): a link points at an older exception, so the age of a node is its longest path from
    `exc`, and a terminal that a younger one links to is always the older of the two, also when a shorter path
    reaches it first. Cycles (only assigned links make one): the walk is depth-first, `__context__` before
    `__cause__`, and a link back to a node still on the current path is dropped. Equal age: the first one met."""
    barred = {id(s) for s in (*skip, sys.exception()) if s is not None}

    def links(node: BaseException) -> list[BaseException]:
        return [n for n in (_context(node), _cause(node)) if n is not None and id(n) not in barred]

    # the links of each node met, without the link that closes a cycle
    kept: dict[int, list[BaseException]] = {id(exc): []}
    on_path = {id(exc)}
    met: list[BaseException] = [exc]  # in the order first met
    finished: list[BaseException] = []  # in the order the walk left them
    walk: list[tuple[BaseException, list[BaseException]]] = [(exc, links(exc))]
    while walk:
        node, todo = walk[-1]
        if not todo:
            walk.pop()
            on_path.discard(id(node))
            finished.append(node)
            continue
        link = todo.pop(0)
        if id(link) in on_path:
            continue
        kept[id(node)].append(link)
        if id(link) not in kept:
            kept[id(link)] = []
            on_path.add(id(link))
            met.append(link)
            walk.append((link, links(link)))
    age = {id(exc): 0}
    for node in reversed(finished):  # every node after all the nodes that link to it
        for link in kept[id(node)]:
            age[id(link)] = max(age.get(id(link), 0), age[id(node)] + 1)
    genuine: BaseException | None = None
    marker: BaseException | None = None
    for node in met[1:]:
        if is_genuine(node):
            if genuine is None or age[id(node)] > age[id(genuine)]:
                genuine = node
        elif is_interrupt(node) and (marker is None or age[id(node)] > age[id(marker)]):
            marker = node
    return genuine if genuine is not None else marker


def terminal_in(
    exc: BaseException, outer: BaseException | None = None, also: BaseException | None = None
) -> BaseException | None:
    """The terminal exception `exc` hides: the oldest genuine non-`Exception` reachable from it over `__context__`
    and `__cause__` (cycle-guarded), else the oldest cooperative marker; never through `outer`, the exception that
    was already in flight when the operation began, nor through `also` (the operation's own error, when `exc` is the
    error of the cleanup after it). None when there is none; `exc` itself is not looked at."""
    return _oldest_terminal(exc, (outer, also))


replaced_interrupt = terminal_in  # the name of extra round 1 (both chains since round 2)


def rank(
    errors: Sequence[BaseException],
    *,
    what: str = "the cleanup failed",
    outer: BaseException | None = None,
    describe_error: Callable[[BaseException], str] = describe,
) -> BaseException:
    """The one precedence rule of every cleanup, record and note site: the first genuine terminal exception wins
    and every other error is secondary evidence. `errors` (not empty) are the errors of one operation in the order
    they were raised: its own, then those of the cleanup steps after it; `outer` is the exception in flight before
    the operation. Candidates in time order, for each error: the terminal it hides (its whole chain is walked, never
    through `outer`, the exception being handled by the caller, or an earlier error of the list), then the error
    itself. Returned: the first genuine terminal
    (a real `SystemExit` or `KeyboardInterrupt` outranks the vehicle of a cooperative stop wherever either sits),
    else the first `Cancelled`, else the first error. Every error of the list that is not the returned one becomes
    its note. The caller raises the result."""
    hidden = [_oldest_terminal(exc, (outer, *errors[:i])) for i, exc in enumerate(errors)]
    ordered = [c for pair in zip(hidden, errors, strict=True) for c in pair if c is not None]
    chosen = next((c for c in ordered if is_genuine(c)), None)
    if chosen is None:
        chosen = next((c for c in ordered if is_interrupt(c)), errors[0])
    for i, exc in enumerate(errors):
        if chosen is exc:
            continue
        if chosen is hidden[i]:
            add_note(chosen, f"hidden by: {describe_error(exc)}")
        elif i == 0:
            add_note(chosen, f"raised while cleaning up after: {describe_error(exc)}")
        else:
            add_note(chosen, f"{what}: {describe_error(exc)}")
    return chosen


def first_terminal(
    primary: BaseException,
    later: BaseException | None = None,
    *,
    what: str = "the cleanup failed",
    outer: BaseException | None = None,
) -> BaseException:
    """`rank` for one operation and at most one cleanup: `primary` is the operation's error, `later` the error of
    the cleanup that ran after it (None: it succeeded, or there was none)."""
    return rank([primary] if later is None else [primary, later], what=what, outer=outer)


def raise_hidden(exc: BaseException, outer: BaseException | None = None) -> None:
    """First statement of an `except Exception` that turns the error into a note: when `exc` hides a terminal
    exception, raise that one, with `exc` as its note, instead of going on (`rank` with no cleanup)."""
    chosen = rank([exc], outer=outer)
    if chosen is not exc:
        raise chosen


T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class Abandoned:
    """Value-only record. Both timestamps use time.monotonic() seconds in this process."""

    stage: str
    operation: str
    thread_id: int
    deadline: float
    observed_at: float


class OperationCutoff(TimeoutError):
    """An operation did not publish a result within the caller's close budget."""


def observe_preflight(
    stage: str,
    operation: str,
    interval: float,
    action: Callable[[], T],
    *,
    discard: Callable[[T], None] | None = None,
    project_error: Callable[[BaseException], BaseException] | None = None,
    close_deadline: float | None = None,
    operation_deadline: float | None = None,
) -> T:
    """Run pre-admission work privately. A recorded stop bounds the caller even during a native read.

    A completion and the final observation serialize on a local condition. An abandoned operation
    retains its private inputs until it unwinds. Nothing it returns can publish into the pass report.
    """
    if close_deadline is None:
        cancel.check(stage)
    elif time.monotonic() >= close_deadline:
        raise OperationCutoff(f"{stage}: {operation} was not started before the teardown cutoff")
    results: list[T] = []
    failures: list[BaseException] = []
    finished_at: float | None = None
    sealed = False

    def work() -> None:
        nonlocal finished_at
        try:
            value = action()
        except BaseException as exc:
            # Drop the native stack before publication. Preflight exceptions are stage-local.
            error = exc if project_error is None else project_error(exc)
            error.__traceback__ = None
            with cancel.publications:
                if not sealed:
                    failures.append(error)
                finished_at = time.monotonic()
                cancel.publications.notify_all()
        else:
            with cancel.publications:
                abandoned = sealed
                if not abandoned:
                    results.append(value)
                finished_at = time.monotonic()
                cancel.publications.notify_all()
            if abandoned and discard is not None:
                discard(value)

    # The native start returns its ID without Thread.start's peer-dependent bootstrap handshake.
    thread_id = _thread.start_new_thread(work, ())
    with cancel.publications:
        while True:
            start = cancel.first_stop()
            now = time.monotonic()
            deadline = (
                (now if start is None else start) + interval if close_deadline is None else close_deadline
            )
            if operation_deadline is not None:
                deadline = min(deadline, operation_deadline)
            if finished_at is not None and finished_at <= deadline:
                break
            if not cancel.wait_due(cancel.publications, deadline):
                sealed = True
                if operation_deadline is not None and deadline == operation_deadline:
                    error_at_cutoff = OperationCutoff(
                        f"{stage}: unsettled {operation} at operation cutoff on thread {thread_id}"
                    )
                    attach(error_at_cutoff, Abandoned(stage, operation, thread_id, deadline, now))
                    raise error_at_cutoff
                if close_deadline is not None:
                    raise OperationCutoff(
                        f"{stage}: unsettled {operation} on thread {thread_id} at teardown cutoff"
                    )
                row = Abandoned(stage, operation, thread_id, deadline, now)
                error = Cancelled(f"{stage}: unsettled {operation} at teardown cutoff")
                attach(error, row)
                raise error
    if failures:
        raise failures.pop()
    if discard is None and close_deadline is None:
        cancel.check(stage)
    return results.pop()  # a completed acquisition transfers its cleanup obligation to the caller


def _spent() -> None:
    """What a `Body` holds in place of its target once the target has run."""


class Body:
    """The completion record of one thread body. `ended` is set in the body's own `finally`, after `result` or
    `error` was stored, whatever the target did. `settled`: the body ended, or it never ran (never started, or the
    thread start raised an `Exception`); any other body is unsettled until `ended`. There is no revoke. The record
    keeps the exception object, never its text, and names the terminal exception it is or hides (`terminal`)."""

    def __init__(self, name: str, target: Callable[[], Any]) -> None:
        self.name = name
        self._target = target
        self.ended = threading.Event()
        self.started = False
        self.result: Any = None
        self.error: BaseException | None = None
        # the terminal exception the body ended with: `error` itself or the one it hides (`rank`, applied once,
        # when the error is recorded); an owner reads it before `error` becomes text (R7-4)
        self.terminal: BaseException | None = None
        self.thread: threading.Thread | None = None

    _describe_error = staticmethod(describe)

    def _record_error(self, exc: BaseException) -> None:
        self.error = exc
        ranked = rank([exc], describe_error=self._describe_error)
        self.terminal = ranked if is_interrupt(ranked) else None

    def run(self) -> None:
        try:
            self.result = self._target()
        except BaseException as exc:  # noqa: BLE001 - recorded; the owner of the record decides what it means
            self._record_error(exc)
        finally:
            # A completion record can outlive its caller; release the target after the call.
            self._target = _spent
            self.ended.set()
            with cancel.publications:  # owners wait on `publications` (`cancel.wait_due`), never on `ended`
                cancel.publications.notify_all()

    def start(self) -> None:
        """Run the body on a daemon thread named after the record. A start that raises an `Exception` leaves the
        record settled (the thread never ran) and propagates."""
        self.thread = threading.Thread(target=self.run, name=self.name, daemon=True)
        self.started = True
        try:
            self.thread.start()
        except Exception:
            self.started = False
            raise

    def start_disposable(self) -> None:
        """The completion flag owns this start; there is no Thread.start bootstrap wait."""
        self.started = True
        try:
            _thread.start_new_thread(self.run, ())
        except BaseException:
            self.started = False
            raise

    @property
    def settled(self) -> bool:
        return self.ended.is_set() or not self.started


class Record(Protocol):
    """What a wait needs of a completion record: `Body`, or a stage's own record (S3 `ParentStep`)."""

    ended: threading.Event

    @property
    def settled(self) -> bool: ...


def wait_ended(
    bodies: Iterable[Record],
    *,
    poll_s: float = POLL_S,
    deadline: float | Callable[[], float | None] | None = None,
) -> bool:
    """Wait until every body is settled; False when the deadline (monotonic) is due first. `deadline` may be a
    callable, re-read after every wake, so a stop recorded during the wait moves the cutoff. A `Body` end, a stop
    and a terminal publication notify `cancel.publications`; `poll_s` is only the heartbeat for a record that
    does not notify, and never extends the cutoff. Nothing is taken from a join or from `is_alive()`."""
    records = list(bodies)
    with cancel.publications:
        while True:
            if all(b.settled for b in records):
                return True
            due = deadline() if callable(deadline) else deadline
            if not cancel.wait_due(cancel.publications, due, heartbeat=poll_s):
                return False


# T-HANG: the abandonments of `await_settled` in this process, read by the hard entry (`cli/main.py`): an abandoned
# executor worker is non-daemon and the interpreter's exit joins it without a timeout (docs/note N210).
_ABANDONED: list[Abandoned] = []


def abandoned() -> tuple[Abandoned, ...]:
    with cancel.publications:
        return tuple(_ABANDONED)


def close_deadline(seconds: float, entered: float) -> float:
    """The cutoff of an owner join or shutdown that began at `entered` (monotonic): the earlier of the first recorded
    stop and `entered`, plus `seconds` (`runtime.teardown_timeout_s`, the rule of `storage/layer.py` close). Fixed
    at entry except that a stop recorded during the wait moves it earlier, never later."""
    stop = cancel.first_stop()
    return (entered if stop is None else min(entered, stop)) + seconds


def await_settled(
    stage: str,
    operation: str,
    done: Callable[[], bool],
    deadline: Callable[[], float | None],
    *,
    thread_id: int = 0,
) -> None:
    """Wait until `done()` (project or stdlib state only: it runs under `cancel.publications`, held from the check
    to the wait as `_await` does). `deadline` is re-read after every wake; None waits for a stop (no watchdog,
    decision 467). A completion that does not notify is seen at the `POLL_S` heartbeat. When the deadline is due
    first, the operation is abandoned: an `Abandoned` row is kept and attached to the raised error, `Cancelled` once
    a stop is recorded, else `OperationCutoff`. `thread_id` 0: pool tasks with no single thread."""
    with cancel.publications:
        while not done():
            due = deadline()
            if not cancel.wait_due(cancel.publications, due, heartbeat=POLL_S):
                assert due is not None  # wait_due returns False only for a due deadline
                row = Abandoned(stage, operation, thread_id, due, time.monotonic())
                _ABANDONED.append(row)
                kind = Cancelled if cancel.requested() else OperationCutoff
                error = kind(f"{stage}: unsettled {operation} on thread {thread_id} at teardown cutoff")
                attach(error, row)
                raise error


def join_bounded(thread: threading.Thread, seconds: float, stage: str, operation: str) -> None:
    """`thread.join()` bounded by `close_deadline(seconds, now)`; `await_settled` raises at the cutoff."""
    entered = time.monotonic()
    await_settled(
        stage,
        operation,
        lambda: not thread.is_alive(),
        lambda: close_deadline(seconds, entered),
        thread_id=thread.ident or 0,
    )


def join_in_command(thread: threading.Thread, stage: str, operation: str) -> None:
    """`join_bounded` by the published command clock, for a helper thread whose owner holds no stage settings (the
    claim heartbeats). Outside a command (no clock: a library call or a unit test) there is no teardown budget and
    the join waits for the thread, as before (T-HANG, PM decision pending user review)."""
    seconds = cancel.teardown_seconds()
    if seconds is None:
        await_settled(
            stage, operation, lambda: not thread.is_alive(), lambda: None, thread_id=thread.ident or 0
        )
        return
    join_bounded(thread, seconds, stage, operation)


def wake(_: object) -> None:
    """A future's done callback: owners wait on `publications`, so a completion wakes them at once."""
    with cancel.publications:
        cancel.publications.notify_all()


def exit_settled(inflight: BaseException | None, settle: Callable[[], None]) -> None:
    """Run `settle` in an `__exit__` or `except` path. With an exception in flight, a cutoff becomes its note
    (owner-safe `add_note`, `detached_describe`) and the in-flight one propagates; without one, it is raised."""
    try:
        settle()
    except (OperationCutoff, Cancelled) as cutoff:
        if inflight is None:
            raise
        add_note(inflight, f"teardown: {detached_describe(cutoff)}")


@dataclass
class Teardown:
    """One teardown sequence. `primary`: what the pass body raised, if anything. `diagnostics`: the report's list of
    secondary errors; each step failure is appended as `step: Type: message` when it happens."""

    primary: BaseException | None = None
    diagnostics: list[str] = field(default_factory=list)
    failures: list[tuple[str, BaseException]] = field(default_factory=list)
    _lines: dict[int, str] = field(default_factory=dict)  # id(step failure) -> its line in `diagnostics`

    def run(self, steps: Sequence[Step]) -> None:
        """Run the steps in order. The list is halved, the first half in a `try` and the second in its `finally`:
        the same guarantee as one `try/finally` per step, at a stack depth of log2(steps)."""
        if not steps:
            return
        if len(steps) == 1:
            self._one(*steps[0])
            return
        mid = len(steps) // 2
        try:
            self.run(steps[:mid])
        finally:
            self.run(steps[mid:])

    def _one(self, name: str, action: Callable[[], None]) -> None:
        # in flight before the step: never mistaken for the step's own
        outer = sys.exception() or self.primary
        try:
            action()
        except BaseException as exc:  # noqa: BLE001 - recorded (a terminal one: held); `resolve` raises the right one
            # an ordinary error that hides a terminal one (a cleanup that raised over an interrupt, a wrapper raised
            # `from` it) is recorded as that terminal one: it must not become a note of an ordinary failure
            kept = exc if is_interrupt(exc) else terminal_in(exc, outer) or exc
            # The runner is an owner (the pass's own thread, e.g. `gpu_pass/run.py:902`): it renders and notes
            # through the record and the instance dict only, never a received `__str__`/`add_note` (class b, D16)
            if kept is not exc:
                add_note(kept, f"hidden by: {detached_describe(exc)}")
            # custody keeps the failure without its stack: the stack's frames reach the caller through `f_back`,
            # and failure -> traceback -> this frame -> self.failures is a cycle (fix round 3, class c)
            _set_traceback(kept, None)
            self.failures.append((name, kept))
            self._lines[id(kept)] = f"{name}: {detached_describe(kept)}"
            self.diagnostics.append(self._lines[id(kept)])
            del kept

    def ok(self, name: str) -> bool:
        return all(step != name for step, _ in self.failures)

    def resolve(self, collected: Sequence[BaseException] = ()) -> BaseException | None:
        """The exception the pass raises, or None. Order: the pass's own error, the errors the stage collected from
        its threads (`collected`), the step failures in step order. The first terminal one that is not `Cancelled`
        wins (a real `SystemExit` or `KeyboardInterrupt` outranks the vehicle of a cooperative stop), else the
        first `Cancelled`, else the first of them all. Every other one stays in `diagnostics` and is added to the
        chosen one as a note."""
        candidates: list[tuple[str, BaseException]] = []
        if self.primary is not None:
            candidates.append((PRIMARY, self.primary))
        candidates.extend((COLLECTED, exc) for exc in collected)
        candidates.extend(self.failures)
        if not candidates:
            return None
        terminal = [exc for _, exc in candidates if is_interrupt(exc)]
        chosen = next((exc for exc in terminal if not _is(type(exc), Cancelled)), None)
        if chosen is None:
            chosen = terminal[0] if terminal else candidates[0][1]
        lines: list[str] = []
        for name, exc in candidates:
            line = self._lines.get(id(exc))
            if exc is chosen:
                if line is not None and line in self.diagnostics:
                    self.diagnostics.remove(line)  # it is the headline, not a secondary error
            elif line is not None:
                lines.append(line)
            else:
                lines.append(f"{name}: {detached_describe(exc)}")
                self.diagnostics.append(lines[-1])
        for line in lines:
            add_note(chosen, line)  # an owner (class b): the instance dict, no received `add_note`
        return chosen
