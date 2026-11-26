"""`python -m curation <mode> --profile P --project-root R --run-id ID`: run one mode of docs/execution.md#run-modes.

Modes: score, route, review-export, review-run, review-import, decide, context-export (stage chains of `compose.py`) and fit (passed through, unchanged
arguments, to `python -m curation.fit`). `apply` is the separate apply script and is not a mode here. A mode refuses, with the
key paths named, only the sentinels of keys its own stages read (`curation.profile.MODES`). The command never moves, copies or
deletes an image. Exit codes: 0 every stage done or resumed, 1 refused (or the forced exit of a third Ctrl-C), 2 bad command
line, 3 a stage failed, 4 a `not_run` is present (docs/run-guide.md).

Ctrl-C (docs/execution.md#ctrl-c): for the run modes the calling thread is a supervisor that only installs the recorder
(`curation.cancel`), polls the command body and acts on the presses; everything else (profile load, stage imports, the
store, the stages, the report) is the command body on the daemon thread `curate-command`. `main()` is the in-process
contract and never hard-exits; `entry()` is the process entry of the `curate` script and of `python -m curation`.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, NoReturn

from curation import cancel, exit_record, teardown
from curation.profile import ProfileError, load_profile
from curation.profile.paths import run_id_problem
from curation.profile.problems import Problem
from curation.teardown import Body, detached_describe, detached_exit, first_terminal

from . import outcome as oc
from .compose import INTERRUPTED, MODES, PROFILE_MODES, RUN_KEY, Refused, Runners, default_runners, run_mode

EXIT_FORCED = oc.EXIT_REFUSED  # protocol-bound: the forced exit of a third Ctrl-C shares exit code 1
_exit = os._exit  # the hard exit of the process entry (a labelled test seam wraps it)
_LOCK = threading.Lock()
_pending: Body | None = None  # the command body of the last supervised `main()`, while it has not ended
# the notice writer a forced in-process return left blocked on its stream
_notices: cancel.Notices | None = None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m curation",
        usage="python -m curation <mode> --profile PROFILE --project-root PROJECT_ROOT --run-id RUN_ID",
        description=__doc__,
        epilog=(
            f"modes (the first argument): {', '.join(MODES)}; `fit` takes the arguments of `python -m curation.fit`; "
            "`timings` runs no stage and summarizes the timing files of --run-id"
        ),
    )
    parser.add_argument(
        "--profile",
        required=True,
        type=Path,
        help="profile file (a relative path is read against the current directory)",
    )
    parser.add_argument("--project-root", required=True, type=Path, help="project root (never searched for)")
    parser.add_argument(
        "--run-id",
        required=True,
        type=_run_id,
        help="one path component naming this run in the registry (letters, digits, '-', '_' or '.', not starting with '.')",
    )
    return parser


def _run_id(text: str) -> str:
    """Refused at argument time (exit 2) with the rule the review stages use, not late inside a stage."""
    problem = run_id_problem(text)
    if problem is not None:
        raise argparse.ArgumentTypeError(problem)
    return text


def _refuse(message: str) -> int:
    print(f"refused: {message}", file=sys.stderr)
    return oc.EXIT_REFUSED


def _refuse_pending(message: str) -> int:
    """Called under _LOCK. A refusal shares the recorded writer, including one blocked in stderr."""
    global _notices
    if _notices is None:
        _notices = cancel.Notices()
    _notices.put(f"refused: {message}")
    _notices.finish()
    return oc.EXIT_REFUSED


def main(argv: list[str] | None = None, *, runners: Runners | None = None) -> int:
    """The in-process contract: returns the exit code and never hard-exits, also after a forced exit (the command
    body then finishes its cleanup on its own thread; `pending()` is its record). `runners` replaces the stage run
    functions (tests pass labelled doubles); by default the real ones are loaded."""
    return _main(list(sys.argv[1:] if argv is None else argv), runners, hard=False)


def entry() -> None:
    """The process entry (`curate`, `python -m curation`): `main` over `sys.argv`, except that a forced exit ends the
    process at once (`os._exit`) with the recorder still installed, and every child process ends with this one."""
    sys.exit(_main(list(sys.argv[1:]), None, hard=True))


@dataclass(frozen=True, slots=True)
class PendingCommand:
    ended: cancel.Completion


def pending() -> PendingCommand | None:
    """The command body of a `main()` that returned through the forced exit and has not finished its cleanup (it
    closes the store once every stage body has ended), else None. A caller waits on its `ended`."""
    with _LOCK:
        body = _pending
    return (
        PendingCommand(cancel.Completion(body.ended))
        if body is not None and not body.ended.is_set()
        else None
    )


def _main(args_in: list[str], runners: Runners | None, *, hard: bool) -> int:
    # The mode is decided here and nowhere else: the first argument. The parser below never sees it, so a mode word anywhere
    # else is an option value or an unrecognized argument, never a second opinion about what to run.
    mode = args_in[0] if args_in else ""
    if mode in ("-h", "--help"):
        _parser().parse_args(args_in)  # prints the help and exits 0
    if mode == "apply":
        print(
            "error: `apply` is not a mode of this command: it is the separate apply script (docs/execution.md#apply-script)",
            file=sys.stderr,
        )
        return oc.EXIT_USAGE
    if mode == "fit":
        from curation.fit.__main__ import main as fit_main

        return (
            oc.EXIT_OK if fit_main(args_in[1:]) == 0 else oc.EXIT_REFUSED
        )  # its 2 (refusal) is this command's 1
    if mode == "timings":  # T-030: read-only timing summary of one run (curation.timing), no stage runs
        return _timings(_parser().parse_args(args_in[1:]))
    if mode not in PROFILE_MODES:
        _parser().error(
            f"the first argument must be a mode ({', '.join(MODES)}), got {mode!r}; "
            "the mode is written before the options"
        )  # exits 2
    args = _parser().parse_args(args_in[1:])
    # only the run modes are supervised: help, `apply`, `fit` and `timings` keep the caller's SIGINT handler
    return _supervise(partial(_command, mode, args, runners, hard=hard), hard=hard)


def _poll_hook() -> None:
    """Called once per supervisor poll, before the presses are read. A labelled test seam; in production: nothing."""


def _await(done: Callable[[], bool]) -> bool:
    """One supervisor observation: True when `done`; otherwise wait for the next publication (a press, a body or
    notice-writer end) or the `cancel.POLL_S` heartbeat, then False so the caller reads the presses."""
    with cancel.publications:  # held from the check to the wait: no publication between them is lost
        if not done():
            cancel.wait_due(cancel.publications, None, heartbeat=cancel.POLL_S)
        return done()


def _supervise(command: Callable[[], int], *, hard: bool) -> int:
    """Run `command` as the command body and observe the presses. This thread never opens, closes, joins, imports or
    writes to a stream: it waits for the body's completion record or a press (`_await`), queues notices and, at the third
    handled press, runs the forced route. The caller's handler is restored on every return and raised result; at
    the hard process entry the forced route never returns."""
    global _pending, _notices
    with _LOCK:
        if _pending is not None and not _pending.ended.is_set():
            return _refuse_pending(
                "an earlier `curate` command of this process returned through the forced exit and is still "
                "cleaning up (curation.cli.pending())"
            )
        if _notices is not None and not _notices.settled:
            return _refuse_pending(
                "the notice writer of an earlier `curate` command of this process is still blocked on its stream "
                "(curation.cli.pending_notices())"
            )
        _notices = None
        restore = cancel.install()
        cancel.children.begin_bootstrap()
        notices = cancel.Notices()

        def run_command() -> int:
            try:
                return command()
            except SystemExit as exc:
                status, diagnostic = detached_exit(exc)
                if diagnostic is not None:
                    notices.put(diagnostic)
                elif type(exc) is SystemExit:
                    for note in getattr(exc, "__notes__", ()):
                        if type(note) is str:
                            notices.put(note)
            raise SystemExit(status)

        body = Body("curate-command", run_command)
        _pending = body
    try:
        body.start_disposable()
        # The press relay, the body end and the notice writer end all notify `cancel.publications`: a third press
        # is acted on at its wake, not at the next heartbeat (fix round 3, class a).
        while not _await(body.ended.is_set):
            _poll_hook()
            count = cancel.presses()
            if count >= cancel.FORCE_AT:
                return _force(notices, restore, body, hard=hard)
            _notify(count, notices)
            cancel.acknowledge(count)
        # The body ended: its result was decided against the recorder at its own cutoff (`cancel.cutoff`), the
        # same list this loop reads. Completion is accepted only once the notice writer has ended too (R6-2):
        # a blocked stream is waited for, and a third press still forces the exit meanwhile.
        notices.finish()
        while not _await(lambda: notices.settled):
            _poll_hook()
            if cancel.presses() >= cancel.FORCE_AT:
                return _force(notices, restore, body, hard=hard)
        if not hard:
            restore()  # in process: from here a press belongs to the caller's handler
        # The completion boundary (R6-1, R7-1): after the body and the notices ended, the recorder is sealed, and
        # the completion is decided on the sealed count alone. A third press delivered before the seal (also one
        # the wake-up of the body's end never read) forces the exit; a delivery after it is evidence
        # (`cancel.late_presses`) that no later read can turn into a result. At the hard entry the recorder stays
        # installed and non-raising until the process ends. Nothing is written to a stream after the seal: a line
        # would need a second settlement of the notice writer and reopen the boundary.
        if cancel.seal() >= cancel.FORCE_AT:
            return _force(notices, restore, body, hard=hard)
    except BaseException as exc:
        if not body.started:  # the thread never ran: nothing is pending
            with _LOCK:
                _pending = None
        # the forced route owns its own exit; only a labelled `_exit` double returns from it
        if hard and type(exc) is not SystemExit and not cancel.forced():
            _hard_end(exc, body)  # never returns; the recorder stays installed, as on the forced route
        restore()
        raise
    if hard and body.error is not None and type(body.error) is not SystemExit:
        # T-HANG F3: the crash route first, so the exit record is sealed once, from it, with its notice writer and
        # its cutoff, and an abandonment cannot end the process before the crash notice (before `cancel.end()`,
        # which drops the published clock)
        _hard_end(body.error, body)
    if hard and cancel.children.report is not None:
        status = body.result if body.error is None else 1
        if type(body.error) is SystemExit:
            status = body.error.code or 0
        _publish_exit(
            status, notices, forced=False, ended=True, delivered=notices.drain(time.monotonic()), deadline=0.0
        )
        # An abandoned executor worker (`teardown.await_settled`) would hold the interpreter's exit join (N210).
        # The exit record and the notice writer are written above; `_exit` skips every `atexit` handler and every
        # stdio flush, so `_flush_outputs` runs first, bounded by the published cutoff (the project registers no
        # handler; the skipped library ones: N210; the stream buffers: T-GPUSTART K3).
        if teardown.abandoned():
            _flush_outputs(cancel.forced_deadline())
            _exit(status)
        if any(
            child.state != cancel.START_FAILED
            and (
                child.code is None
                or child.signal_pending
                or child.resource_phase not in (exit_record.RESERVED, exit_record.RELEASED)
            )
            for child in cancel.children.snapshot()
        ):
            _flush_outputs(cancel.forced_deadline())
            _exit(status)
    cancel.end()
    with _LOCK:
        _pending = None
    if body.error is not None:
        raise body.error  # a stage's `SystemExit`, an argument error: raised here, after the handler is restored
    code: int = body.result
    return code


def _hard_end(exc: BaseException, body: Body) -> NoReturn:
    """T-HANG G1: the hard entry never re-raises a non-`SystemExit` exception, because the interpreter's exit then
    joins every non-daemon thread and executor worker without a timeout (docs/note N210). Inside the one forced
    cutoff (`cancel.forced_deadline()`): close child admission and sweep, write one owner-rendered line through a
    notice writer, publish the exit record, flush `logging` in what is left of the cutoff, end with the existing
    code of a command exception (1). The line is rendered from the detached record (`detached_describe`): no code
    of the received exception runs here (T-HANG F2)."""
    deadline = cancel.forced_deadline()
    cancel.children.close()
    swept = cancel.children.sweep(deadline)
    notices = cancel.Notices()
    lines = [
        f"curate: the command raised {detached_describe(exc)}; the process ends without waiting for threads"
    ]
    lines += [f"  {line}" for line in swept]
    notices.put("\n".join(lines))
    delivered = notices.drain(deadline)
    _publish_exit(
        oc.EXIT_REFUSED,
        notices,
        forced=False,
        ended=body.ended.is_set(),
        delivered=delivered,
        deadline=deadline,
    )
    _flush_outputs(deadline)
    _exit(oc.EXIT_REFUSED)
    raise AssertionError("unreachable: os._exit returned")  # only a labelled test seam returns


def _flush_outputs(deadline: float) -> None:
    """Everything `_exit` skips: the flush of `sys.stdout` and `sys.stderr` (a stream that goes to a file or a pipe is
    block-buffered, so the outcome lines of a finished run were lost, T-GPUSTART K3) and the `atexit` handler of
    `logging` (N210). One disposable lane per target (T-HANG F1): `logging.shutdown` takes every handler lock and
    the module lock with no timeout and runs handler I/O (CPython `Lib/logging/__init__.py` `shutdown`,
    `Handler.acquire`), and a stream flush blocks on a full pipe, so one held target never keeps the others or the
    process: the lanes are waited for until the later of `deadline` (absolute monotonic, fixed by the caller) and one
    command clock (`runtime.teardown_timeout_s`) from now, because a stop clock already spent by a slow teardown
    must not turn the record into a loss (PM decision pending user review). Then the caller exits whether the
    flushes ended, failed or are still held. The forced route (the third press) uses the same window: its deadline,
    first stop + C, has passed at almost any human third press, and a flush cut there loses the buffered outcome lines
    of a redirected run (code fix round 1, R1-P2-1; PM decision pending user review); the lanes are disposable, so the
    exit is still bounded. The original streams (`sys.__stdout__`, `sys.__stderr__`) get their own lanes when they
    differ from the current ones (D2-5)."""
    window = max(deadline, time.monotonic() + (cancel.teardown_seconds() or 0.0))
    # a stream may be None (no console, `pythonw`): it has nothing to flush
    candidates = [
        ("stdout", sys.stdout),
        ("stderr", sys.stderr),
        ("original-stdout", sys.__stdout__),
        ("original-stderr", sys.__stderr__),
    ]
    streams: list[tuple[str, Any]] = []
    for name, stream in candidates:
        if stream is not None and all(stream is not s for _, s in streams):
            streams.append((name, stream))
    lanes = [Body(f"curate-flush-{name}", stream.flush) for name, stream in streams]
    lanes.append(Body("curate-logging-flush", logging.shutdown))
    started: list[Body] = []
    for lane in lanes:
        try:
            lane.start_disposable()
        except BaseException:  # noqa: BLE001 - no lane, no flush: the exit must still happen
            continue
        started.append(lane)
    teardown.wait_ended(started, deadline=window)


def _notify(count: int, notices: cancel.Notices) -> None:
    acted = cancel.acted()
    if acted < cancel.CANCEL_AT <= count:
        notices.put(
            "curate: interrupt received; the running stages stop at their next safe point "
            "(Ctrl-C again lists what still runs)"
        )
    if acted < cancel.LIST_AT <= count:
        lines = [f"  {line}" for line in cancel.outstanding()]
        tail = "  a third Ctrl-C forces the exit: no teardown is waited for"
        notices.put("\n".join(["curate: second interrupt; still running:", *lines, tail]))


def pending_notices() -> cancel.Completion | None:
    """The notice writer of a `main()` that returned through the forced exit while its stream was blocked, else
    None. This record is its cleanup owner: a caller waits on it (`wait`, `settled`), and a new command is refused
    until it has ended."""
    with _LOCK:
        notices = _notices
    return notices.completion() if notices is not None and not notices.settled else None


def _publish_exit(
    status: int, notices: cancel.Notices, *, forced: bool, ended: bool, delivered: bool, deadline: float
) -> None:
    with cancel.publications:
        report = cancel.children.report
        if report is not None and not report.header[0]:
            report.freeze()  # RR4-3: the published artifact set is fixed before the rows are sealed
            for child in cancel.children.snapshot():
                child.publish()
            report.seal(
                status,
                forced=forced,
                ended=ended,
                delivered=delivered,
                deadline=deadline,
                writer_id=notices.writer_id,
            )


def _force(notices: cancel.Notices, restore: Callable[[], None], body: Body, *, hard: bool) -> int:
    """The forced route, on the supervisor, every step inside the one forced cutoff `cancel.forced_deadline()` (the
    first stop plus `runtime.teardown_timeout_s`; immediate before the clock is published): close child admission
    and kill every registered child without an exit code by handle; queue the report and wait for it to be
    written. Then the hard exit (the recorder stays installed through it: a further press is only recorded), or, in
    process, the caller's handler is restored and 1 is returned while the command body stays the cleanup owner and
    a notice writer that has not ended stays recorded (`pending_notices`). A body that had ended when the third
    press was read changes the report, never the result: three recorded presses are never a success. The route
    seals the recorder first: a press delivered while it runs is counted in the report and changes nothing."""
    global _pending, _notices
    cancel.seal()
    cancel.force()
    cancel.acknowledge(cancel.presses())
    ended = body.ended.is_set()
    deadline = cancel.forced_deadline()
    before = cancel.outstanding()
    cancel.children.close()
    swept = cancel.children.sweep(deadline)
    if ended:
        own = "command exception" if body.error is not None else f"exit {body.result}"
        lines = [
            "curate: third interrupt: forced exit. The command had ended and its teardown had completed; its own "
            f"result ({own}) is superseded:"
        ]
        lines += [f"  {line}" for line in swept]
        lines.append(f"  committed shards stay and a rerun resumes (exit {EXIT_FORCED})")
    else:
        lines = [
            "curate: third interrupt: forced exit, teardown not completed. Still running at that moment:"
        ]
        lines += [f"  {line}" for line in before]
        if cancel.phase() == cancel.CLOSING:
            lines.append("  the storage close had started and was not seen to finish")
        lines += [f"  {line}" for line in swept]
        lines.append(
            "  storage not closed, VRAM return not verified; committed shards stay and a rerun resumes "
            f"(exit {EXIT_FORCED})"
        )
    late = cancel.late_presses()
    if late:
        lines.append(f"  {late} further interrupt(s) arrived after the forced exit began: recorded only")
    notices.put("\n".join(lines))
    delivered = notices.drain(deadline)
    if hard:
        # R2-4 (D2-5): the buffered output of the run is the evidence of what finished before the force: flushed
        # before the exit record is sealed; the drain and the seal end by the forced deadline, the flush lanes by
        # the later of it and one command clock from now (R1-P2-1)
        _flush_outputs(deadline)
        _publish_exit(EXIT_FORCED, notices, forced=True, ended=ended, delivered=delivered, deadline=deadline)
        _exit(EXIT_FORCED)
    settled = notices.close(deadline)
    restore()
    with _LOCK:
        if not settled:
            _notices = notices  # a blocked stream: the writer stays owned by this record
        if ended:
            _pending = None
    if ended:
        cancel.end()
    return EXIT_FORCED


def _command(mode: str, args: argparse.Namespace, runners: Runners | None, *, hard: bool = False) -> int:
    """The command body: everything that can block or print. Every return path takes the result cutoff."""
    try:
        if hard:
            try:
                cancel.children.report = exit_record.ExitRecord(args.project_root, args.run_id)
            except (OSError, ValueError) as exc:
                return _refuse(f"cannot reserve the command exit record: {exc}")
        for stream in (sys.stdout, sys.stderr):
            # a folder or file name in any language (R-011) must never crash the report on a console that cannot encode it
            reconfigure = getattr(stream, "reconfigure", None)
            if reconfigure is not None:
                reconfigure(errors="backslashreplace")
        if hard:
            note = cancel.contain_children()
            if note:
                print(f"warning: child containment is not active: {note}", file=sys.stderr)
        return _run(mode, args, runners)
    finally:
        cancel.cutoff()


def _run(mode: str, args: argparse.Namespace, runners: Runners | None) -> int:
    cancel.set_phase(cancel.STARTUP)
    root = args.project_root
    profile = args.profile if args.profile.is_absolute() else Path.cwd() / args.profile
    try:
        config = load_profile(profile, project_root=root)
        problems: list[Problem] = []
        seen: set[str] = set()
        for profile_mode in PROFILE_MODES[mode]:
            for p in config.check_mode(profile_mode, root.resolve()):
                if p.format() not in seen:  # a key read by two of the profile modes is named once
                    seen.add(p.format())
                    problems.append(p)
        if problems:
            raise ProfileError(problems)
        cancel.bind_teardown(config.get("runtime.teardown_timeout_s"))
    except cancel.Cancelled:
        return oc.EXIT_REFUSED
    except ProfileError as exc:
        return _refuse(str(exc))
    try:
        stage_runners = runners or default_runners()
    except (
        ImportError
    ) as exc:  # a missing library of the environment profile: nothing ran, not a stage failure
        return _refuse(f"a stage module cannot be imported: {type(exc).__name__}: {exc}")
    try:
        outcomes = run_mode(mode, config, root.resolve(), args.run_id, stage_runners)
    except Refused as exc:
        return _refuse(str(exc))
    cancel.set_phase(cancel.REPORT)
    for o in outcomes:
        print(o.text())
    code = oc.exit_code(outcomes)
    # The result cutoff, immediately before the exit line: a stop recorded before it (the handler's own list, read
    # here and not through the supervisor) makes the result a failure; a press after it changes nothing.
    if cancel.cutoff() and code != oc.EXIT_FAILED:
        late = oc.Outcome(RUN_KEY, oc.FAILED, f"{INTERRUPTED}: Ctrl-C received before the run finished")
        print(late.text())
        code = oc.EXIT_FAILED
    print(f"curate {mode}: exit {code} ({_MEANING[code]})")
    return code


def _schedule(store: Any, config: Any) -> Any:
    """The schedule of the timing report: the mode is the profile's `gpu_pass.schedule.mode` (never inferred from the
    rows on the root), `verified` when the stored early S2 shards were made under this profile. A profile whose S2
    settings cannot be built (a template) still reports its mode, as not verified."""
    from curation.gpu_pass import GpuPassSettings
    from curation.gpu_pass.reader import schedule_verified
    from curation.profile.config import schedule_mode
    from curation.timing import Schedule

    mode = schedule_mode(config.values)
    try:
        verified, why = schedule_verified(store, GpuPassSettings.from_config(config))
    except (ProfileError, ValueError) as exc:
        verified, why = False, f"the S2 settings of the profile could not be built: {exc}"
    return Schedule(mode, verified, why)


def _timings(args: argparse.Namespace) -> int:
    """Write `timings/<run_id>/timings.parquet` under the data root and print the summary (evidence, no stage)."""
    from curation.storage import Storage, StorageError, StorageSettings
    from curation.timing import summarize

    root = args.project_root.resolve()
    profile = args.profile if args.profile.is_absolute() else Path.cwd() / args.profile
    try:
        config = load_profile(profile, project_root=root)
        store = Storage.open(StorageSettings.from_config(config), root, args.run_id)
    except (ProfileError, StorageError) as exc:
        return _refuse(str(exc))
    failure: BaseException | None = None
    try:
        key, lines = summarize(store, args.run_id, _schedule(store, config))
    except BaseException as exc:  # noqa: BLE001 - raised below, after the close
        late: BaseException | None = None
        try:
            store.close(args.run_id)
        except BaseException as close_exc:  # noqa: BLE001 - ranked below, never dropped
            late = close_exc
        # the first terminal of the summary and the close (direct or hidden) is the one raised (R6-6); with none,
        # the summary's own error, and the other one is its note
        failure = first_terminal(exc, late, what="the storage close failed")
    if failure is not None:
        raise failure
    store.close(args.run_id)
    for line in lines:
        print(line)
    print(f"timings: wrote {key}")
    return oc.EXIT_OK


_MEANING = {
    oc.EXIT_OK: "every stage done or resumed",
    oc.EXIT_FAILED: "a stage failed",
    oc.EXIT_NOT_RUN: "no failure, at least one stage or filter is not_run",
}
