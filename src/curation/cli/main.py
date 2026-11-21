"""`python -m curation <mode> --profile P --project-root R --run-id ID`: run one mode of docs/execution.md#run-modes.

Modes: score, route, review-export, review-run, review-import, decide, context-export (stage chains of `compose.py`) and fit (passed through, unchanged
arguments, to `python -m curation.fit`). `apply` is the separate apply script and is not a mode here. A mode refuses, with the
key paths named, only the sentinels of keys its own stages read (`curation.profile.MODES`). The command never moves, copies or
deletes an image. Exit codes: 0 every stage done or resumed, 1 refused, 2 bad command line, 3 a stage failed, 4 a `not_run`
is present (docs/run-guide.md).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from curation.profile import ProfileError, load_profile
from curation.profile.paths import run_id_problem
from curation.profile.problems import Problem

from . import outcome as oc
from .compose import MODES, PROFILE_MODES, Refused, Runners, default_runners, run_mode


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


def main(argv: list[str] | None = None, *, runners: Runners | None = None) -> int:
    """`runners` replaces the stage run functions (tests pass labelled doubles); by default the real ones are loaded."""
    for stream in (sys.stdout, sys.stderr):
        # a folder or file name in any language (R-011) must never crash the report on a console that cannot encode it
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="backslashreplace")
    args_in = list(sys.argv[1:] if argv is None else argv)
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
    for o in outcomes:
        print(o.text())
    code = oc.exit_code(outcomes)
    print(f"curate {mode}: exit {code} ({_MEANING[code]})")
    return code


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
    try:
        key, lines = summarize(store, args.run_id)
    finally:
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
