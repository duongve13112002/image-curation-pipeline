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

import sys
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from curation import cancel
from curation.cancel import POLL_S, Cancelled

Step = tuple[str, Callable[[], None]]

PRIMARY = "pass"  # protocol-bound: label of the pass's own error in a diagnostic line
COLLECTED = "stage"  # protocol-bound: label of an error the stage collected from its threads

safe_point = cancel.check  # a stage's safe point: raises `Cancelled` when a stop was recorded
child_start = cancel.children.starting  # announce a child start; `adopt` the handle when the start returns


def is_interrupt(exc: BaseException) -> bool:
    """`KeyboardInterrupt`, `SystemExit` and the like: never an ordinary failure, never converted into one."""
    return not isinstance(exc, Exception)


def describe(exc: BaseException) -> str:
    """`Type: message`, then the notes attached to it (`add_note`), on one line."""
    head = f"{type(exc).__name__}: {exc}".rstrip(": ")
    return "; ".join([" ".join(head.split()), *getattr(exc, "__notes__", ())])


def attach(exc: BaseException, report: object) -> None:
    """Give the exception a pass leaves with its report (`.report`), whatever its type: `score` reads it."""
    try:
        exc.report = report  # type: ignore[attr-defined]
    except AttributeError:  # a class with `__slots__`: its message still propagates
        pass


def terminal_in(
    exc: BaseException, outer: BaseException | None = None, also: BaseException | None = None
) -> BaseException | None:
    """The terminal exception `exc` hides: the oldest non-`Exception` reachable from it over `__context__` and
    `__cause__` (cycle-guarded), never through `outer`, the exception that was already in flight when the operation
    began, nor through `also` (the operation's own error, when `exc` is the error of the cleanup after it). None
    when there is none; `exc` itself is not looked at."""
    seen = {id(exc)}
    found: BaseException | None = None
    found_depth = 0
    stack: list[tuple[BaseException, int]] = [(exc, 0)]
    while stack:
        node, depth = stack.pop()
        for link in (node.__context__, node.__cause__):
            if link is None or link is outer or link is also or id(link) in seen:
                continue
            seen.add(id(link))
            if is_interrupt(link) and depth + 1 > found_depth:
                found, found_depth = link, depth + 1
            stack.append((link, depth + 1))
    return found


replaced_interrupt = terminal_in  # the name of extra round 1 (both chains since round 2)


def first_terminal(
    primary: BaseException,
    later: BaseException | None = None,
    *,
    what: str = "the cleanup failed",
    outer: BaseException | None = None,
) -> BaseException:
    """The one precedence rule of every cleanup and note site: the first genuine terminal exception wins and every
    other error is secondary evidence. `primary` is the operation's error, `later` the error of the cleanup that
    ran after it (None: it succeeded, or there was none), `outer` the exception in flight before the operation.
    Candidates in the order they were raised: the terminal `primary` hides, `primary`, the terminal `later` hides,
    `later`. Returned: the first terminal one that is not `Cancelled` (a real `SystemExit` or `KeyboardInterrupt`
    outranks the vehicle of a cooperative stop), else the first `Cancelled`, else `primary`. `primary` and `later`
    become notes of the returned one when they are not it. The caller raises the result."""
    hidden = terminal_in(primary, outer)
    late_hidden = None if later is None else terminal_in(later, outer, primary)
    ordered = [c for c in (hidden, primary, late_hidden, later) if c is not None]
    terminal = [c for c in ordered if is_interrupt(c)]
    chosen = next((c for c in terminal if not isinstance(c, Cancelled)), None)
    if chosen is None:
        chosen = terminal[0] if terminal else primary
    if chosen is hidden:
        chosen.add_note(f"hidden by: {describe(primary)}")
    elif chosen is not primary:
        chosen.add_note(f"raised while cleaning up after: {describe(primary)}")
    if later is not None and chosen is late_hidden:
        chosen.add_note(f"hidden by: {describe(later)}")
    elif later is not None and chosen is not later:
        chosen.add_note(f"{what}: {describe(later)}")
    return chosen


def raise_hidden(exc: BaseException, outer: BaseException | None = None) -> None:
    """First statement of an `except Exception` that turns the error into a note: when `exc` hides a terminal
    exception, raise that one, with `exc` as its note, instead of going on (`first_terminal` with no cleanup)."""
    chosen = first_terminal(exc, outer=outer)
    if chosen is not exc:
        raise chosen


class Body:
    """The completion record of one thread body. `ended` is set in the body's own `finally`, after `result` or
    `error` was stored, whatever the target did. `settled`: the body ended, or it never ran (never started, or the
    thread start raised an `Exception`); any other body is unsettled until `ended`. There is no revoke."""

    def __init__(self, name: str, target: Callable[[], Any]) -> None:
        self.name = name
        self._target = target
        self.ended = threading.Event()
        self.started = False
        self.result: Any = None
        self.error: BaseException | None = None
        self.thread: threading.Thread | None = None

    def run(self) -> None:
        try:
            self.result = self._target()
        except BaseException as exc:  # noqa: BLE001 - recorded; the owner of the record decides what it means
            self.error = exc
        finally:
            self.ended.set()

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

    @property
    def settled(self) -> bool:
        return self.ended.is_set() or not self.started


class Record(Protocol):
    """What a wait needs of a completion record: `Body`, or a stage's own record (S3 `ParentStep`)."""

    ended: threading.Event

    @property
    def settled(self) -> bool: ...


def wait_ended(bodies: Iterable[Record], *, poll_s: float = POLL_S, deadline: float | None = None) -> bool:
    """Poll until every body is settled; False when `deadline` (monotonic) passed first. The predicate is re-read
    every `poll_s`: nothing is taken from a join or from `is_alive()`."""
    records = list(bodies)
    while True:
        waiting = next((b for b in records if not b.settled), None)
        if waiting is None:
            return True
        if deadline is not None and time.monotonic() >= deadline:
            return False
        waiting.ended.wait(poll_s)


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
            if kept is not exc:
                kept.add_note(f"hidden by: {describe(exc)}")
            self.failures.append((name, kept))
            self._lines[id(kept)] = f"{name}: {describe(kept)}"
            self.diagnostics.append(self._lines[id(kept)])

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
        chosen = next((exc for exc in terminal if not isinstance(exc, Cancelled)), None)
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
                lines.append(f"{name}: {describe(exc)}")
                self.diagnostics.append(lines[-1])
        for line in lines:
            chosen.add_note(line)
        return chosen
