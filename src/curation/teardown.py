"""Ordered teardown of a pass (T-030 Part 1): every step runs, in a fixed order, whatever an earlier step did.

A pass ends with required steps (stop the workers, stop the sampler, the VRAM return check) and optional ones (evidence
writes). Written as statements of one `finally`, a step that raises or is interrupted decides whether the next one
runs. `Teardown.run` gives each step its own `try/finally` (by recursion, so the interpreter guarantees the next step,
not a loop an interrupt could leave); a step's `Exception` is recorded and an interrupt (a `BaseException` that is not
an `Exception`: `KeyboardInterrupt`, `SystemExit`) is held. `Teardown.resolve` then names the one exception the pass
raises; every other failure is a text line the pass report keeps, written the moment it happens. The recursion
halves the step list, so the interpreter's `finally` guarantee holds at a small stack depth.

The helper orders step entry only. A step that owns a resource finishes it or accounts for it itself: a thread is
joined to its end through repeated interrupts (`finish`, `join_threads`), a process is checked for liveness."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

Step = tuple[str, Callable[[], None]]

PRIMARY = "pass"  # protocol-bound: label of the pass's own error in a diagnostic line
COLLECTED = "stage"  # protocol-bound: label of an error the stage collected from its threads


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


def replaced_interrupt(exc: BaseException, outer: BaseException | None) -> BaseException | None:
    """The interrupt `exc` replaced while a cleanup ran: the first non-`Exception` on its `__context__` chain, up to
    (never including) `outer`, the exception that was already being handled when the operation began."""
    seen: set[int] = set()
    link = exc.__context__
    while link is not None and link is not outer and id(link) not in seen:
        if is_interrupt(link):
            return link
        seen.add(id(link))
        link = link.__context__
    return None


def finish(action: Callable[[], None], on_interrupt: Callable[[BaseException], None]) -> None:
    """Run a resumable `action` (a thread join, an executor wait) to its end through repeated interrupts: each one is
    handed to `on_interrupt` and the action is called again. A thread cannot be killed, so only its end keeps what it
    uses (the shared store) valid; the process ends when it ends, as it would anyway for a non-daemon thread. An
    `Exception` propagates."""
    while True:
        try:
            action()
            return
        except Exception:
            raise
        except BaseException as exc:  # noqa: BLE001 - held by the caller, raised after the action ended
            on_interrupt(exc)


def join_threads(threads: Iterable[threading.Thread]) -> None:
    """Join every started thread to its end. An interrupt in one join neither skips the later joins nor ends this
    one early; the first interrupt is raised after the last thread ended."""
    held: list[BaseException] = []
    for thread in threads:
        if thread.ident is not None:  # never started (a start loop that was interrupted): nothing to join
            finish(thread.join, held.append)
    if held:
        raise held[0]


@dataclass
class Teardown:
    """One teardown sequence. `primary`: what the pass body raised, if anything. `diagnostics`: the report's list of
    secondary errors; each step failure is appended as `step: Type: message` when it happens, so it is kept even if
    an interrupt later lands between two steps."""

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
        try:
            action()
        except BaseException as exc:  # noqa: BLE001 - recorded (an interrupt: held); `resolve` raises the right one
            self.failures.append((name, exc))
            self._lines[id(exc)] = f"{name}: {describe(exc)}"
            self.diagnostics.append(self._lines[id(exc)])

    def ok(self, name: str) -> bool:
        return all(step != name for step, _ in self.failures)

    def resolve(self, collected: Sequence[BaseException] = ()) -> BaseException | None:
        """The exception the pass raises, or None. Order: the pass's own error, the errors the stage collected from
        its threads (`collected`), the step failures in step order; the first interrupt among them wins (a Ctrl-C
        during teardown outranks an earlier ordinary error: returning that error would let the caller go on), else
        the first of them. Every other one stays in `diagnostics` and is added to the chosen one as a note."""
        candidates: list[tuple[str, BaseException]] = []
        if self.primary is not None:
            candidates.append((PRIMARY, self.primary))
        candidates.extend((COLLECTED, exc) for exc in collected)
        candidates.extend(self.failures)
        if not candidates:
            return None
        chosen = next((exc for _, exc in candidates if is_interrupt(exc)), candidates[0][1])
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
